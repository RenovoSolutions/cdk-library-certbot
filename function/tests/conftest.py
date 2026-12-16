"""Isolated environment configuration for Lambda tests."""
import os
from unittest.mock import patch

import pytest


@pytest.fixture(autouse=True)
def set_env_vars(tmp_path):
    """Restore all environment changes after each test."""
    with patch.dict(os.environ, {
        "LETSENCRYPT_EMAIL": "email@example.com",
        "LETSENCRYPT_DOMAINS": "example.com",
        "PREFERRED_CHAIN": "ISRG Root X1",
        "CERTIFICATE_BUCKET": "example-cert-bucket",
        "CERTIFICATE_STORAGE": "s3",
        "CERTIFICATE_SECRET_PATH": "/example/path/",
        "CERTIFICATE_PARAMETER_PATH": "/example/path/",
        "KEY_TYPE": "ecdsa",
        "NOTIFICATION_SNS_ARN": "arn:aws:sns:us-east-1:123456789012:example-topic",
        "REISSUE_DAYS": "30",
        "DRY_RUN": "False",
        "AWS_DEFAULT_REGION": "us-east-1",
        "AWS_REGION": "us-east-1",
        "AWS_ACCESS_KEY_ID": "fake",
        "AWS_SECRET_ACCESS_KEY": "fake",
        "OBJECT_PREFIX": "",
        "EFS_PATH": str(tmp_path / "efs"),
    }):
        yield
