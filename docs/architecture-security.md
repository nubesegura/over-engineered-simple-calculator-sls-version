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
        APIGW["API Gateway Custom Domain (TLS 1.2+)<br/>execute-api endpoint disabled<br/>No regional web ACL on this API today"]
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
        KMS["AWS KMS Customer Managed Key<br/>alias/kms-useast2-oecalc-#lt;env#gt;"]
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

The DynamoDB table, the SQS queues and the SNS topic are encrypted at rest with the environment's **Customer Managed Key (CMK)**, which rotates automatically every year. CloudWatch log groups use the default CloudWatch Logs encryption and the EventBridge event archive uses service-managed encryption; neither uses the CMK. Queue and topic resource policies deny requests that do not use TLS.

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
| **Edge Protection** | REST API custom domain, `execute-api` endpoint disabled, stage throttling, request validation, no regional web ACL is associated with this API in either environment today (deviation APIGW-10-PROD-WAF; this concerns the calculator API only, the web portal has its own protection in its own repository; the association parameter is not wired in `stacks.json`; enabling it needs a repository change plus a web ACL published by the account add-ons) | Direct endpoint bypass, floods |
| **Authentication** | API Gateway Cognito user pool authorizer | Unauthorized API invocation |
| **Claim Verification** | Inbound adapter verifies `token_use == 'id'` and `aud == COGNITO_APP_CLIENT_ID` | Token substitution |
| **Data at Rest** | One customer managed KMS key per environment (`alias/kms-<region code>-oecalc-<env>`), automatic rotation, used by the table, queues and topic; log groups and the event archive do not use it | Exposure of stored data |
| **Data in Transit** | TLS 1.2 on the custom domain; SQS and SNS policies deny `aws:SecureTransport: false` | Eavesdropping |
| **Least Privilege** | One execution role per function with the account permissions boundary and an inline policy limited to its log group, bus, queue, table and key (`kms:ViaService`); no managed policy; the key policy has no `kms:*` | Over-broad permissions, lateral movement |
| **Pipeline Security** | GitHub Actions OIDC (`assume-role-with-web-identity`), no static keys; the trust policy matches the subject `repo:<owner>@*/*:environment:<env>` for two GitHub owners, so it pins the environment name but not the repository or branch; the deploy role carries `PowerUserAccess` and has no permissions boundary of its own; the GitHub environments have no required reviewers (the branch check is in the workflow); the deployment verifies the target account; installs are hash-locked; the build runs before any credential exists; values are masked and no identifier is printed | Credential exfiltration from the CI runner, tampered dependencies |
| **Change Control** | Change set with a guard that refuses replacements and removals (dev also has a review-only mode that executes nothing; prod has none), a check that the nested templates CloudFormation holds equal the packaged ones, and in prod a root stack policy, nested stack policies on the history table and the key, and termination protection; prod is protected by the guard, the template hash check, the stack policies and termination protection | Unreviewed or destructive changes |
| **Log Hygiene** | The API access log records the client IP address and the Cognito `sub`; functions log the `sub`; request headers, the `Authorization` value and tokens are not logged. IP and `sub` are pseudonymous personal data kept for the log retention period (14 days dev, 90 days prod) | Token leakage in logs |

---

## 4. Environment Isolation

- The AWS environments (`dev`, `prod`) run in distinct AWS accounts. The branch decides which environment a deployment targets (`develop` deploys dev, `main` deploys prod), and each environment assumes only its own role.
- Lambda execution roles list only the actions and resources each function needs, one role per function.
- Destroy exists for dev only; prod is never destroyed by a workflow or script.

---

## 5. Differences Between Environments

The same templates and code deploy both environments; the differences come from parameters, template rules and workflows.

| Protection | dev | prod |
|---|---|---|
| Table point-in-time recovery | off | on, 35 days |
| Table deletion protection | off | on |
| KMS key deletion window | 7 days | 30 days |
| Log retention | 14 days | 90 days |
| Stack policies | none on the root; nested policies allow all | root, data and security stacks deny replace and delete |
| Termination protection | off | root and the four nested stacks |
| CORS origin | `*` | one web origin (a rule refuses `*`) |
| Throttling (rate / burst) | 20 / 40 | 50 / 100 |
| Alarms in this stack | 19 | 20 (adds API 4XX) |
| Cognito user pool deletion protection | inactive | active |
| Deployment modes | deploy, review-only, destroy | deploy only |

## 6. Detection and Backup Services

These accounts have no CloudTrail trail, GuardDuty, Security Hub, AWS Config recorder or AWS Backup plan. Activity history relies on the 90-day CloudTrail event history, and table recovery in prod relies on point-in-time recovery.
