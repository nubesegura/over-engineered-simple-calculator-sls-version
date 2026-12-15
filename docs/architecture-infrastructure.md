# Infrastructure Architecture - Topology

This document presents the **Infrastructure Topology** of the serverless calculator backend. Security boundaries are described in [architecture-security.md](architecture-security.md).

---

## 1. API Edge

The calculator backends are interchangeable and sit behind one API host name. The API host name is an alias record in a public hosted zone, written by the DNS repository from the values this stack publishes in SSM Parameter Store (`/<context>/<env>/api-backends/sls/dns-name` and `.../hosted-zone-id`).

```mermaid
flowchart TB
    Client([Web Client / Browser]) -->|HTTPS: api.calculator.domain| R53[Route 53 alias record<br/>DNS repository]
    
    subgraph AWS_Cloud["Amazon Web Services (AWS)"]
        direction TB
        R53 -.->|Alias| APIGW[API Gateway REST API<br/>/api/v1 and /api/sls/v1]
    end

```

---

## 2. AWS Serverless Infrastructure Topology

In AWS, each environment (`dev`, `prod`) lives in a dedicated AWS account and is one CloudFormation root stack (`stk-useast2-oecalc-sls-<env>`) in `us-east-2` with four nested stacks: `SecurityStack` (KMS key), `MessagingStack` (event bus, topic, queues), `DataStack` (history table) and `AppStack` (API, functions, alarms). The templates are in `aws/cloudformation/templates/`; the resource list is in [architecture.md](architecture.md).

```mermaid
flowchart TB
    subgraph Account["AWS Account (Isolated per Environment: dev / prod)"]
        
        subgraph Region_Primary["Active Region: us-east-2"]
            direction TB
            
            subgraph Edge_Tier["Edge Tier (AppStack: API)"]
                APIGW_Inst["API Gateway REST API<br/>Custom Domain + Regional Cert"]
            end
            
            subgraph Service_Tier["Compute Tier (AppStack: functions)"]
                Lambda_Add["Lambda: calc-add<br/>(ARM64, Python 3.14)"]
                Lambda_Sub["Lambda: calc-sub"]
                Lambda_Mul["Lambda: calc-mul"]
                Lambda_Div["Lambda: calc-div"]
                Lambda_Reader["Lambda: history-reader"]
                Lambda_Writer["Lambda: history-writer"]
            end
            
            subgraph Messaging_Tier["Messaging Tier (MessagingStack)"]
                EVB_Bus["EventBridge Custom Bus<br/>+ Event Archive"]
                SQS_History["SQS History Queue<br/>+ Dead Letter Queue (DLQ)"]
                SNS_Errors["SNS Internal Error Topic<br/>+ Email Alerts"]
                SQS_Alerts_DLQ["SQS Alerts DLQ"]
            end
            
            subgraph Data_Tier["Data Tier (DataStack)"]
                DDB_Table[("DynamoDB History Table<br/>(On-Demand, GSI: by-occurred-at)")]
            end
        end

        subgraph Region_Secondary["Other regions: not deployed"]
            Secondary_Note["The stacks and scripts are fixed to the aws partition and us-east-2"]
        end
    end

    %% Flow connections
    APIGW_Inst --> Lambda_Add & Lambda_Sub & Lambda_Mul & Lambda_Div
    APIGW_Inst --> Lambda_Reader
    
    Lambda_Add & Lambda_Sub & Lambda_Mul & Lambda_Div -.->|CalculationPerformed| EVB_Bus
    Lambda_Add & Lambda_Sub & Lambda_Mul & Lambda_Div -.->|InternalErrorOccurred| EVB_Bus
    
    EVB_Bus -->|Event Rule| SQS_History
    EVB_Bus -->|Error Rule| SNS_Errors
    
    SQS_History --> Lambda_Writer
    Lambda_Writer --> DDB_Table
    Lambda_Reader --> DDB_Table
```

---
