# cdk-library-certbot

[![build](https://github.com/RenovoSolutions/cdk-library-certbot/actions/workflows/build.yml/badge.svg)](https://github.com/RenovoSolutions/cdk-library-certbotactions/workflows/build.yml)

A CDK Construct Library to automate the creation and renewal of Let's Encrypt certificates.

## Features

- Creates a Lambda function that uses Certbot to request a certificate from
  Let's Encrypt
- Uploads the resulting certificate data to S3 for later retrieval
- Imports the certificate to AWS Certificate Manager for tracking expiration
- Creates a trigger to renew certificates expiring within a configurable
  number of days (30 by default)

The handler reports Certbot and storage failures as failed invocations.
It refreshes ACM lookups between invocations and rejects unsupported storage
methods.

## API Doc

See [API](API.md)

## References

The Lambda code was adapted from this
[original gist](https://gist.github.com/arkadiyt/5d764c32baa43fc486ca16cb8488169a).

## Examples

This construct uses a Route 53 hosted zone lookup, so your stack must have
[an account and region configured][cdk-environments].

[cdk-environments]: https://docs.aws.amazon.com/cdk/latest/guide/environments.html

## Typescript

### Typescript with Default Setup

```typescript
import * as cdk from '@aws-cdk/core';
import { Certbot } from '@renovosolutions/cdk-library-certbot';
import { Architecture } from '@aws-cdk/aws-lambda';

export class CdkExampleCertsStack extends cdk.Stack {
  constructor(scope: cdk.Construct, id: string, props?: cdk.StackProps) {
    super(scope, id, props);

    let domains = [
      'example.com',
      'www.example.com'
    ]

    new Certbot(this, 'cert', {
      letsencryptDomains: domains.join(','),
      letsencryptEmail: 'webmaster+letsencrypt@example.com',
      hostedZoneNames: [
        'example.com'
      ]
    })
  }
}
```

### Typescript with alternate storage location (Secrets Manager)

```typescript
import * as cdk from '@aws-cdk/core';
import { Certbot, CertificateStorageType } from '@renovosolutions/cdk-library-certbot';
import { Architecture } from '@aws-cdk/aws-lambda';

export class CdkExampleCertsStack extends cdk.Stack {
  constructor(scope: cdk.Construct, id: string, props?: cdk.StackProps) {
    super(scope, id, props);

    let domains = [
      'example.com',
      'www.example.com'
    ]

    new Certbot(this, 'cert', {
      letsencryptDomains: domains.join(','),
      letsencryptEmail: 'webmaster+letsencrypt@example.com',
      hostedZoneNames: [
        'example.com'
      ]
      certificateStorage: CertificateStorageType.SECRETS_MANAGER
      // Optional path
      secretsManagerPath: '/path/to/secret/'
    })
  }
}
```

### Typescript with alternate storage location (Parameter Store)

```typescript
import * as cdk from '@aws-cdk/core';
import { Certbot, CertificateStorageType } from '@renovosolutions/cdk-library-certbot';
import { Architecture } from '@aws-cdk/aws-lambda';

export class CdkExampleCertsStack extends cdk.Stack {
  constructor(scope: cdk.Construct, id: string, props?: cdk.StackProps) {
    super(scope, id, props);

    let domains = [
      'example.com',
      'www.example.com'
    ]

    new Certbot(this, 'cert', {
      letsencryptDomains: domains.join(','),
      letsencryptEmail: 'webmaster+letsencrypt@example.com',
      hostedZoneNames: [
        'example.com'
      ]
      certificateStorage: CertificateStorageType.SSM_SECURE
      // Optional path
      ssmSecurePath: '/path/to/secret/'
    })
  }
}
```

### Typescript with zone creation in the same stack

```typescript
import * as cdk from '@aws-cdk/core';
import * as route53 from '@aws-cdk/aws_route53';
import { Certbot } from '@renovosolutions/cdk-library-certbot';
import { Architecture } from '@aws-cdk/aws-lambda';

export class CdkExampleCertsStack extends cdk.Stack {
  constructor(scope: cdk.Construct, id: string, props?: cdk.StackProps) {
    super(scope, id, props);

    const hostedZone = new r53.HostedZone(this, 'authZone', {
      zoneName: 'auth.example.com',
    });

    let domains = [
      'example.com',
      'www.example.com',
      'auth.example.com'
    ]

    new Certbot(this, 'cert', {
      letsencryptDomains: domains.join(','),
      letsencryptEmail: 'webmaster+letsencrypt@example.com',
      hostedZoneNames: [
        'example.com'
      ],
      hostedZones: [
        hostedZone,
      ]
    })
  }
}
```

## Python

```python
from aws_cdk import (
    core as cdk
)
from certbot import Certbot

class CdkExampleCertsStack(cdk.Stack):

    def __init__(self, scope: cdk.Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        Certbot(self, "certbot",
            letsencrypt_email="webmaster+letsencrypt@example.com",
            letsencrypt_domains="example.com",
            hosted_zone_names=["example.com"]
        )
```

## ECDSA curve selection and migration

New ECDSA certificates use P-384 (`secp384r1`), Certbot's default. Existing
certificates keep the curve they were issued with, and renewals reuse it
because ACM rejects a reimport that changes the key type.

To move an existing P-256 certificate to P-384:

1. Set `ellipticCurve: 'secp384r1'` and deploy. `ellipticCurve` requires
   `keyType: 'ecdsa'`.
2. The next run issues a new certificate with a new ACM ARN. Stored files
   (S3, Secrets Manager, Parameter Store, or EFS) are overwritten.
3. Find the new ARN in ACM, move consumers to it, then delete the old
   certificate.
4. Keep `ellipticCurve` set until the old certificate is deleted. Without it,
   the old certificate may be renewed again.

To move from RSA to ECDSA, remove `keyType: 'rsa'` **and** set
`ellipticCurve`. This also issues a new certificate with a new ACM ARN. Changing
only `keyType` does nothing until renewal is due. The renewal then overwrites the
stored files with an ECDSA certificate and fails at the ACM import.

## Testing the handler in this project

Install Python 3.13 and [uv](https://docs.astral.sh/uv/), then run:

```sh
uv run --directory function --frozen --group test pytest -v
```

The Python project in `function/pyproject.toml` declares runtime dependencies
and a `test` dependency group. Commit `function/uv.lock` when updating them.
Lambda bundling uses a pinned uv Docker image and installs only locked runtime
dependencies as binary wheels for the selected Lambda architecture.

Use pnpm 12 for the CDK library:

```sh
pnpm install --frozen-lockfile
pnpm build
```

`pnpm build` includes the Lambda tests. Docker is required for Lambda bundling.

The tests use `moto` to mock AWS services and verify each storage type.
