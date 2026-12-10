# Infrastructure Architecture - Topology

This document presents the **Infrastructure Topology** of the serverless calculator backend. Security boundaries are described in [architecture-security.md](architecture-security.md).

---

## 1. API Edge

The calculator backends are interchangeable and sit behind one API host name. Traffic is routed through weighted DNS records owned by the shared-resources repository.

```mermaid
flowchart TB
    Client([Web Client / Browser]) -->|HTTPS: api.calculator.domain| R53[Route 53 Weighted DNS<br/>Shared Resources]
    
    subgraph AWS_Cloud["Amazon Web Services (AWS)"]
        direction TB
        R53 -.->|Weighted Alias| APIGW[API Gateway REST API<br/>/api/v1 and /api/sls/v1]
    end

```

---

## 2. AWS Serverless Infrastructure Topology

In AWS, each environment (`dev`, `prod`) lives in a dedicated AWS account. Within an environment, `_global/` is the place for account-wide units and `<region>/` holds the regional units (`us-east-2`: `platform`, `services`, `edge`).

```mermaid
flowchart TB
    subgraph Account["AWS Account (Isolated per Environment: dev / prod)"]
        
        subgraph Region_Primary["Active Region: us-east-2"]
            direction TB
            
            subgraph Edge_Tier["Edge Tier (edge/api)"]
                APIGW_Inst["API Gateway REST API<br/>Custom Domain + Regional Cert"]
            end
            
            subgraph Service_Tier["Compute Tier (services/)"]
                Lambda_Add["Lambda: calc-add<br/>(ARM64, Python 3.14)"]
                Lambda_Sub["Lambda: calc-sub"]
                Lambda_Mul["Lambda: calc-mul"]
                Lambda_Div["Lambda: calc-div"]
                Lambda_Reader["Lambda: history-reader"]
                Lambda_Writer["Lambda: history-writer"]
            end
            
            subgraph Messaging_Tier["Messaging Tier (platform/messaging & sqs-history)"]
                EVB_Bus["EventBridge Custom Bus<br/>+ Event Archive"]
                SQS_History["SQS History Queue<br/>+ Dead Letter Queue (DLQ)"]
                SNS_Errors["SNS Internal Error Topic<br/>+ Email Alerts"]
                SQS_Alerts_DLQ["SQS Alerts DLQ"]
            end
            
            subgraph Data_Tier["Data Tier (platform/data)"]
                DDB_Table[("DynamoDB History Table<br/>(On-Demand, GSI: by-occurred-at)")]
            end
        end

        subgraph Region_Secondary["Another region: same layout"]
            Secondary_Note["The folder hierarchy accepts another region (e.g., us-west-2) as a sibling of us-east-2"]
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
