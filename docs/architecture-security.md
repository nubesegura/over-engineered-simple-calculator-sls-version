# Security Architecture - Trust Boundaries, Identity & Cryptographic Controls

This document presents the **Security Architecture** for the serverless calculator backend, detailing trust boundaries, authentication flows, data protection, and access isolation.

---

## 1. Trust Boundaries & Identity Flow

Every request except the CORS preflight is authenticated at the API edge before it reaches a compute function.

```mermaid
flowchart TD
    subgraph TB1["Trust Boundary 1: Untrusted Internet"]
        Client([Browser / Mobile Client])
    end

    subgraph TB2["Trust Boundary 2: Authenticated Public Edge"]
        APIGW["API Gateway Custom Domain (TLS 1.2+)<br/>execute-api endpoint disabled<br/>Optional regional web ACL (prod)"]
        AuthZ{"Cognito User Pool Authorizer<br/>Token Validation"}
    end

    subgraph Identity_Provider["External Identity Provider"]
        Cognito[(Cognito User Pool<br/>Webpage Repository)]
    end

    subgraph TB3["Trust Boundary 3: Isolated Execution Environment"]
        Lambda["Lambda Service (ARM64)<br/>One IAM role per function<br/>Inbound Adapter Claim Checks:<br/>token_use == 'id'<br/>aud == COGNITO_APP_CLIENT_ID"]
    end

    subgraph TB4["Trust Boundary 4: Secure Data & Messaging Subsystem"]
        direction TB
        KMS["AWS KMS Customer Managed Key<br/>alias/kms-useast2-oecalc-dev"]
        DDB[("DynamoDB Table (Encrypted at Rest)")]
        SQS["SQS History Queue (Encrypted with CMK)"]
        EVB["EventBridge Custom Bus"]
    end

    %% Flows
    Client -->|1. HTTPS Request + Bearer ID Token| APIGW
    APIGW -->|2. Validate Signature & Expiry| AuthZ
    AuthZ -.->|Token Trust| Cognito
    AuthZ -->|3. Forward Claims in RequestContext| Lambda
    
    Lambda -->|4. Authenticated IAM Role| EVB
    EVB -->|5. KMS Envelope Encryption| SQS
    SQS -->|6. Authorized Read| Lambda
    Lambda -->|7. PutItem / Query with CMK| DDB
    
    KMS -.->|Enforces Cryptographic Access| DDB & SQS
```

---

## 2. Cryptographic Encryption Architecture

All data at rest is encrypted using dedicated **Customer Managed Keys (CMK)** with automatic annual rotation. Queue and topic resource policies deny requests that do not use TLS.

```mermaid
flowchart LR
    subgraph KMS_CMK["KMS Customer Managed Key (alias/kms-useast2-oecalc-<env>)"]
        Key_Policy["Key Policy Enforcement:<br/>• Key administration without kms:*<br/>• Usage by account principals only via SQS, SNS and DynamoDB<br/>• Grants only for AWS resources<br/>• events and cloudwatch services with SourceAccount"]
    end

    subgraph Protected_Services["Encrypted Services at Rest"]
        DDB_Store["DynamoDB Table & GSIs"]
        SQS_Queues["SQS Queues & Alert DLQs"]
        SNS_Topics["SNS Notification Topic"]
    end

    subgraph Transport_Protection["In-Transit Security Enforcement"]
        TLS_Policy["aws:SecureTransport == 'false'<br/>Deny Policy on SQS and SNS"]
        Edge_TLS["TLS 1.2+ Minimum Version on Custom Domain"]
    end

    KMS_CMK ==>|Encrypt / Decrypt| Protected_Services
    Transport_Protection -.->|Guards In-Transit Data| Protected_Services
```

---

## 3. Security Controls Matrix

| Control Category | AWS Implementation | Threat Mitigated |
|---|---|---|
| **Edge Protection** | REST API custom domain, `execute-api` endpoint disabled, stage throttling, request validation, regional web ACL association in prod when one is published | Direct endpoint bypass, floods |
| **Authentication** | API Gateway Cognito user pool authorizer | Unauthorized API invocation |
| **Claim Verification** | Inbound adapter verifies `token_use == 'id'` and `aud == COGNITO_APP_CLIENT_ID` | Token substitution |
| **Data at Rest** | One customer managed KMS key per environment (`alias/kms-<region code>-oecalc-<env>`), automatic rotation | Exposure of stored data |
| **Data in Transit** | TLS 1.2 on the custom domain; SQS and SNS policies deny `aws:SecureTransport: false` | Eavesdropping |
| **Least Privilege** | One execution role per function with the account permissions boundary and an inline policy limited to its log group, bus, queue, table and key (`kms:ViaService`); no managed policy; the key policy has no `kms:*` | Over-broad permissions, lateral movement |
| **Pipeline Security** | GitHub Actions OIDC (`assume-role-with-web-identity`), no static keys; the deployment verifies the target account; installs are hash-locked; the build runs before any credential exists; values are masked and no identifier is printed | Credential exfiltration from the CI runner, tampered dependencies |
| **Change Control** | Reviewed change set with a guard that refuses replacements and removals, a check that the nested templates CloudFormation holds equal the packaged ones, and in prod a root stack policy, nested stack policies on the history table and the key, and termination protection | Unreviewed or destructive changes |
| **Log Hygiene** | The `sub` claim is logged; request headers, the `Authorization` value and tokens are not | Token leakage in logs |

---

## 4. Environment Isolation

- The AWS environments (`dev`, `prod`) run in distinct AWS accounts. The branch decides which environment a deployment targets (`develop` deploys dev, `main` deploys prod), and each environment assumes only its own role.
- Lambda execution roles list only the actions and resources each function needs, one role per function.
- Destroy exists for dev only; prod is never destroyed by a workflow or script.
