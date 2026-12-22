"""Lambda that runs certbot to obtain and renew SSL certificates."""

# Modified from original gist https://gist.github.com/arkadiyt/5d764c32baa43fc486ca16cb8488169a

import datetime
import logging
import os
import shutil
import pathlib
import tempfile
from functools import lru_cache

import boto3
import certbot.main
from cryptography import x509
from botocore.exceptions import ClientError

# Certbot sets the root logger to DEBUG, where the AWS SDK logs request bodies, private keys included.
logging.getLogger("botocore").setLevel(logging.INFO)

CURVES = {"EC_prime256v1": "secp256r1", "EC_secp384r1": "secp384r1"}


def store_in_secrets_manager(secret_name, secret_string):
    """Store a secret in AWS Secrets Manager."""
    client = boto3.client("secretsmanager")
    try:
        create_args = {"Name": secret_name, "SecretString": secret_string}

        if "CUSTOM_KMS_KEY_ID" in os.environ:
            create_args["KmsKeyId"] = os.environ["CUSTOM_KMS_KEY_ID"]

        client.create_secret(**create_args)
    except ClientError as e:
        if e.response["Error"]["Code"] != "ResourceExistsException":
            raise
        update_args = {"SecretId": secret_name, "SecretString": secret_string}

        if "CUSTOM_KMS_KEY_ID" in os.environ:
            update_args["KmsKeyId"] = os.environ["CUSTOM_KMS_KEY_ID"]

        client.update_secret(**update_args)


def store_in_parameter_store(param_name, param_value):
    """Store a parameter in AWS Systems Manager Parameter Store."""
    ssm = boto3.client("ssm")
    put_param_args = {
        "Name": param_name,
        "Value": param_value,
        "Type": "SecureString",
        "Overwrite": True,
    }

    if "CUSTOM_KMS_KEY_ID" in os.environ:
        put_param_args["KeyId"] = os.environ["CUSTOM_KMS_KEY_ID"]

    ssm.put_parameter(**put_param_args)


def upload_to_s3(local_path, keyname):
    """Upload a file to an S3 bucket."""
    print(f"INFO: Uploading {keyname} to S3")
    s3 = boto3.resource("s3")
    with open(local_path, "rb") as file:
        data = file.read()
        s3.Bucket(os.environ["CERTIFICATE_BUCKET"]).put_object( # type: ignore
            Key=f"{os.environ['OBJECT_PREFIX']}{keyname}",
            Body=data,  # type: ignore
        )


def copy_to_efs(local_path, filename):
    """Copy a file to EFS."""
    print(f"INFO: Copying {filename} to EFS")

    # If we are using a prefix, we need to create the directory structure
    # We already validated that EFS_PATH is a directory
    pathlib.Path(
        os.environ["EFS_PATH"] + "/" + os.environ["OBJECT_PREFIX"]
    ).mkdir(parents=True, exist_ok=True)

    shutil.copy(
        local_path,
        os.environ["EFS_PATH"] + "/" + os.environ["OBJECT_PREFIX"] + "/" + filename,
    )


def read_and_delete_file(path, filename, storage_method):
    """Read a file, upload it, and delete it afterwards."""
    if not os.getenv("DRY_RUN", "False").lower() in ["true", "1"]:
        with open(path, "rb") as file:
            contents = file.read()

        try:
            string_contents = contents.decode("utf-8")
        except UnicodeDecodeError:
            print(
                f"Error: The file {filename} contains binary data that can't be "
                "decoded as UTF-8."
            )
            raise

        if storage_method == "s3":
            upload_to_s3(path, filename)
        elif storage_method == "secretsmanager":
            store_in_secrets_manager(
                os.environ["CERTIFICATE_SECRET_PATH"] + filename,
                string_contents,
            )
        elif storage_method == "ssm_secure":
            store_in_parameter_store(
                os.environ["CERTIFICATE_PARAMETER_PATH"] + filename,
                string_contents,
            )
        elif storage_method == "efs":
            copy_to_efs(path, filename)
        else:
            raise ValueError(f"Unsupported certificate storage: {storage_method}")

        os.remove(path)
        return contents

    print(f"WARN: Dry run was used so {filename} was not generated.")


def cert_curve(cert):
    """Return the Certbot curve name of an ACM certificate, or None if it is not on a supported curve."""
    key_algorithm = cert["Certificate"]["KeyAlgorithm"].replace("-", "_")
    return CURVES.get(key_algorithm)


def provision_cert(email, domains, storage_method, keytype):
    """Provision a new SSL certificate with Certbot."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        certbot_args = [
            "certonly",  # Obtain a cert but don't install it
            "-n",  # Run in non-interactive mode
            "--agree-tos",  # Agree to the terms of service,
            "--email",
            email,  # Email
            "--dns-route53",  # Use dns challenge with route53
            "-d",
            domains,  # Domains to provision certs for
            "--key-type",
            keytype,  # Key type
            # Override directory paths so script doesn't have to be run as root
            "--config-dir",
            os.path.join(tmp_dir, "config-dir"),
            "--work-dir",
            os.path.join(tmp_dir, "work-dir"),
            "--logs-dir",
            os.path.join(tmp_dir, "logs-dir"),
            "--cert-name",
            "certificate",
            "--preferred-chain",
            os.environ["PREFERRED_CHAIN"],
        ]
        existing_cert = find_existing_cert(domains)
        curve = cert_curve(existing_cert) if existing_cert else os.getenv("ELLIPTIC_CURVE")
        if curve:
            certbot_args += ["--elliptic-curve", curve]
        if os.getenv("DRY_RUN", "False").lower() in ["true", "1"]:
            print("WARN: Dry run was used so --dry-run was added to certbot args.")
            certbot_args.append("--dry-run")

        result = certbot.main.main(certbot_args)
        if result:
            raise RuntimeError("Certbot failed to issue a certificate")

        path = os.path.join(tmp_dir, "config-dir", "live", "certificate") + "/"
        return {
            "certificate": read_and_delete_file(
                path + "cert.pem", "cert.pem", storage_method
            ),
            "private_key": read_and_delete_file(
                path + "privkey.pem", "privkey.pem", storage_method
            ),
            "certificate_chain": read_and_delete_file(
                path + "chain.pem", "chain.pem", storage_method
            ),
        }


def should_provision(domains):
    """
    Determine if a new certificate should be provisioned.
    Returns True if:
      - No existing cert found, or
      - The existing cert expires soon, or
      - The domains differ from those in the current ACM certificate.
    """
    existing_cert = find_existing_cert(domains)
    if existing_cert:
        print("INFO: Cert already exists. Checking domains and expiry date.")

        # --- Check for domain mismatch ---
        existing_domains = set(
            [existing_cert["Certificate"]["DomainName"]]
            + existing_cert["Certificate"].get("SubjectAlternativeNames", [])
        )
        env_domains = set(d.strip() for d in domains.split(','))

        if existing_domains != env_domains:
            print("INFO: Domain mismatch detected.")
            print(f"Existing domains: {existing_domains}")
            print(f"Environment domains: {env_domains}")
            return True

        # --- Check for expiry (reissue days) ---
        now = datetime.datetime.now(datetime.timezone.utc)
        not_after = existing_cert["Certificate"]["NotAfter"]
        reissue_days = int(os.environ["REISSUE_DAYS"])
        reissue = (not_after - now).days <= reissue_days

        if reissue:
            print(f"INFO: Cert will expire in ≤ {reissue_days} days, will be reissued.")
        else:
            print(f"INFO: Cert valid for more than {reissue_days} days, no reissue needed.")
        return reissue

    print("INFO: Cert not found in ACM. Will issue new cert.")
    return True


@lru_cache
def find_existing_cert(domains):
    """Find an existing certificate in ACM."""
    domains = frozenset(name.strip() for name in domains.split(","))

    client = boto3.client("acm")
    paginator = client.get_paginator("list_certificates")
    iterator = paginator.paginate(
        PaginationConfig={"MaxItems": 1000},
        Includes={
            "keyTypes": [
                "RSA_1024",
                "RSA_2048",
                "RSA_3072",
                "RSA_4096",
                "EC_prime256v1",
                "EC_secp384r1",
                "EC_secp521r1",
            ]
        },
    )

    wanted_curve = os.getenv("ELLIPTIC_CURVE")
    for page in iterator:
        for cert in page["CertificateSummaryList"]:
            cert = client.describe_certificate(CertificateArn=cert["CertificateArn"])
            sans = frozenset(cert["Certificate"]["SubjectAlternativeNames"])
            if sans.issubset(domains) and (
                wanted_curve is None or wanted_curve == cert_curve(cert)
            ):
                return cert

    return None


def get_cert_info(certificate):
    """Extract basic information from a certificate."""
    cert = x509.load_pem_x509_certificate(certificate)
    sans = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    cert_info = f"""Certificate info:
    Serial Number: {cert.serial_number}
    Issuer: {cert.issuer.rfc4514_string()}
    Validity:
        Not Before: {cert.not_valid_before_utc}
        Not After: {cert.not_valid_after_utc}
    Subject: {cert.subject.rfc4514_string()}
    Subject Alternative Names: {" ".join(sans.get_values_for_type(x509.DNSName))}
"""
    return cert_info


def notify_via_sns(topic_arn, domains, certificate):
    """Send a notification via SNS."""
    print("INFO: Sending SNS notification")
    cert = get_cert_info(certificate)

    client = boto3.client("sns")
    client.publish(
        TopicArn=topic_arn,
        Subject="Issued new LetsEncrypt certificate",
        Message=(
            "Issued new certificates for domains: "
            + domains
            + "\n\n"
            + cert
        ),
    )


def upload_cert_to_acm(cert, domains):
    """Upload a certificate to AWS Certificate Manager (ACM)."""
    print("INFO: Importing cert to ACM")
    existing_cert = find_existing_cert(domains)
    certificate_arn = (
        existing_cert["Certificate"]["CertificateArn"]
        if existing_cert else None
    )

    client = boto3.client("acm")
    if certificate_arn is None:
        acm_response = client.import_certificate(
            Certificate=cert["certificate"],
            PrivateKey=cert["private_key"],
            CertificateChain=cert["certificate_chain"],
        )
    else:
        acm_response = client.import_certificate(
            CertificateArn=certificate_arn,
            Certificate=cert["certificate"],
            PrivateKey=cert["private_key"],
            CertificateChain=cert["certificate_chain"],
        )

    return None if certificate_arn else acm_response["CertificateArn"]


def handler(_event, _context):
    """Lambda function handler."""
    find_existing_cert.cache_clear()
    storage_method = os.getenv("CERTIFICATE_STORAGE", "s3").lower()
    if storage_method not in {"s3", "secretsmanager", "ssm_secure", "efs"}:
        raise ValueError(f"Unsupported certificate storage: {storage_method}")

    print("CERTIFICATE_STORAGE: " + storage_method)
    print("LETSENCRYPT_DOMAINS: " + os.environ["LETSENCRYPT_DOMAINS"])
    print("LETSENCRYPT_EMAIL: " + os.environ["LETSENCRYPT_EMAIL"])
    print("KEY_TYPE: " + os.environ["KEY_TYPE"])
    print("PREFERRED_CHAIN: " + os.environ["PREFERRED_CHAIN"])
    print("DRY_RUN: " + os.environ["DRY_RUN"])

    if "ELLIPTIC_CURVE" in os.environ and os.environ["KEY_TYPE"] != "ecdsa":
        raise ValueError("ELLIPTIC_CURVE requires KEY_TYPE ecdsa")

    # Check for required environment variables based on storage method
    if storage_method == "s3" and "CERTIFICATE_BUCKET" not in os.environ:
        raise ValueError("S3 storage selected but CERTIFICATE_BUCKET is not set")
    if (
        storage_method == "secretsmanager"
        and "CERTIFICATE_SECRET_PATH" not in os.environ
    ):
        raise ValueError(
            "Secrets Manager storage selected but CERTIFICATE_SECRET_PATH is not set"
        )
    if (
        storage_method == "ssm_secure"
        and "CERTIFICATE_PARAMETER_PATH" not in os.environ
    ):
        raise ValueError(
            "Parameter Store storage selected but CERTIFICATE_PARAMETER_PATH is not set"
        )
    if storage_method == "efs" and "EFS_PATH" not in os.environ:
        raise ValueError("EFS storage selected but EFS_PATH is not set")

    # For EFS, we need the directory to exist.
    # We don't require it to be a real mount point because that breaks tests.
    if storage_method == "efs" and not os.path.isdir(os.environ["EFS_PATH"]):
        raise ValueError("EFS storage selected but EFS_PATH is not a directory")

    domains = os.environ["LETSENCRYPT_DOMAINS"]
    if should_provision(domains):
        cert = provision_cert(
            os.environ["LETSENCRYPT_EMAIL"],
            domains,
            storage_method,
            os.environ["KEY_TYPE"],
        )
        if not os.getenv("DRY_RUN", "False").lower() in ["true", "1"]:
            upload_cert_to_acm(cert, domains)
            notify_via_sns(
                os.environ["NOTIFICATION_SNS_ARN"],
                domains,
                cert["certificate"],
            )
        else:
            print(
                "WARN: Dry run was used so ACM import and storage upload arent tested."
            )
