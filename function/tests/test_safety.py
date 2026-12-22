"""Regression tests for certificate storage and issuance failures."""

import datetime
from unittest.mock import MagicMock, patch

import pytest
from botocore.exceptions import ClientError
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from src import index


@pytest.mark.parametrize("error_code", ["AccessDeniedException", "ThrottlingException"])
def test_secret_creation_errors_propagate(error_code):
    client = MagicMock()
    error = ClientError({"Error": {"Code": error_code}}, "CreateSecret")
    client.create_secret.side_effect = error
    with patch.object(index.boto3, "client", return_value=client):
        with pytest.raises(ClientError) as caught:
            index.store_in_secrets_manager("cert.pem", "certificate")
    assert caught.value is error
    client.update_secret.assert_not_called()


@pytest.mark.parametrize("kms_key", [None, "alias/certificates"])
def test_existing_secret_is_updated(monkeypatch, kms_key):
    if kms_key:
        monkeypatch.setenv("CUSTOM_KMS_KEY_ID", kms_key)
    client = MagicMock()
    client.create_secret.side_effect = ClientError(
        {"Error": {"Code": "ResourceExistsException"}}, "CreateSecret"
    )
    with patch.object(index.boto3, "client", return_value=client):
        index.store_in_secrets_manager("cert.pem", "certificate")
    expected = {"SecretId": "cert.pem", "SecretString": "certificate"}
    if kms_key:
        expected["KmsKeyId"] = kms_key
    client.update_secret.assert_called_once_with(**expected)


@pytest.mark.parametrize("result", [1, "issuance failed"])
def test_certbot_failure_does_not_publish_files(result):
    with patch.object(index.certbot.main, "main", return_value=result):
        with patch.object(index, "find_existing_cert", return_value=None):
            with patch.object(index, "read_and_delete_file") as read_file:
                with pytest.raises(RuntimeError, match="Certbot failed"):
                    index.provision_cert("test@example.com", "example.com", "s3", "ecdsa")
    read_file.assert_not_called()


def test_unknown_storage_is_rejected_before_issuance(monkeypatch):
    monkeypatch.setenv("CERTIFICATE_STORAGE", "unknown")
    with patch.object(index, "should_provision") as should_provision:
        with pytest.raises(ValueError, match="Unsupported certificate storage"):
            index.handler({}, {})
    should_provision.assert_not_called()


def test_unknown_storage_preserves_certificate_file(tmp_path):
    cert_file = tmp_path / "cert.pem"
    cert_file.write_text("certificate")
    with pytest.raises(ValueError, match="Unsupported certificate storage"):
        index.read_and_delete_file(cert_file, "cert.pem", "unknown")
    assert cert_file.read_text() == "certificate"


def test_certificate_lookup_is_refreshed_for_each_invocation():
    client = MagicMock()
    client.get_paginator.return_value.paginate.return_value = []
    with (
        patch.object(index.boto3, "client", return_value=client),
        patch.object(index, "provision_cert"),
        patch.object(index, "upload_cert_to_acm"),
        patch.object(index, "notify_via_sns"),
    ):
        index.handler({}, {})
        index.handler({}, {})
    assert client.get_paginator.call_count == 2


def test_certificate_info_finds_sans_without_relying_on_extension_order():
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "example.com")])
    now = datetime.datetime.now(datetime.timezone.utc)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(now)
        .not_valid_after(now + datetime.timedelta(days=90))
        .add_extension(
            x509.SubjectAlternativeName([
                x509.DNSName("example.com"), x509.DNSName("www.example.com")
            ]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    info = index.get_cert_info(certificate.public_bytes(serialization.Encoding.PEM))
    assert "Subject Alternative Names: example.com www.example.com" in info


def test_parameter_store_uses_custom_kms_key(monkeypatch):
    monkeypatch.setenv("CUSTOM_KMS_KEY_ID", "alias/certificates")
    client = MagicMock()
    with patch.object(index.boto3, "client", return_value=client):
        index.store_in_parameter_store("/example/path/cert.pem", "certificate")
    client.put_parameter.assert_called_once_with(
        Name="/example/path/cert.pem",
        Value="certificate",
        Type="SecureString",
        Overwrite=True,
        KeyId="alias/certificates",
    )


def test_binary_certificate_file_is_rejected(tmp_path):
    cert_file = tmp_path / "cert.pem"
    cert_file.write_bytes(b"\xff\xfe")
    with pytest.raises(UnicodeDecodeError):
        index.read_and_delete_file(cert_file, "cert.pem", "s3")
