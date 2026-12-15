# ruff: noqa: E501 - page text: each sentence stays on one line so a change shows as one line in a diff
"""Stacks scene and the "Stacks and resources" table.

The backend is one SAM stack: aws/cloudformation/template.yaml, deployed by `sam deploy --config-env <env>` with the
stack names of samconfig.toml. build.py reads both files: every resource of the template must have exactly one entry
in RESOURCES (its plain purpose and the node where the page shows it), and the links drawn to other repositories are
checked against the template (dynamic SSM reference of the certificate, published SSM parameters, Cognito parameters).
The Terraform tree (aws/terraform) is not a stack source of this page.
"""

from typing import Any

from layout import COL, OTH

# The stack of this repository, drawn in the Stacks scene.
STACK: dict[str, Any] = {
    "id": "backend",
    "slot": COL(1, 300),
    "title": "Backend stack",
    "desc": "The whole serverless backend in one SAM stack: workload key, event bus and archive, errors topic and alerts DLQ, history queue and DLQ, history table, base layer, REST API with the Cognito authorizer, six functions, custom domain and the two published SSM parameters. SAM also generates resources that are not in the template: one execution role per function, the Lambda permissions of every API event, the SQS event source mapping of history-writer, and the API deployment and stage.",
}

# Stacks that this one depends on or that depend on it, owned elsewhere. Not part of the table.
OTHER: dict[str, dict[str, Any]] = {
    "s_shared": {
        "slot": OTH(200),
        "title": "Shared edge",
        "sub": "other repo",
        "detail": "Other repository (over-engineered-simple-calculator-shared-resources). Owns the API host names, their certificate (ARN in /oecalc/<env>/api-certificate-arn) and the weighted Route 53 records; reads /oecalc/<env>/api-backends/sls/*.",
    },
    "s_web": {
        "slot": OTH(450),
        "title": "Web page",
        "sub": "Cognito pool",
        "detail": "Other repository. Owns the web page and the Cognito user pool. Its pool id and app client id are the parameters CognitoUserPoolId and CognitoAppClientId of this stack.",
    },
    "s_sam": {
        "slot": COL(0, 560),
        "title": "SAM managed",
        "sub": "SAM CLI stack",
        "detail": "Created in the account by the SAM CLI on the first deployment (resolve_s3 = true in samconfig.toml), not by this repository. Its bucket holds the packaged functions, the layer and the template.",
        "zone": "aws",
    },
}

# Edges of the Stacks scene. build.py checks each one against the template (key "check").
LINKS: dict[str, dict[str, Any]] = {
    "s_shared__backend": {
        "from": "s_shared",
        "to": "s_backend",
        "kind": "event",
        "label": "certificate ARN",
        "fromSide": "r",
        "toSide": "t",
        "fromAt": 0.3,
        "toAt": 0.3,
        "check": "resolve:ssm:/${Context}/${EnvironmentType}/api-certificate-arn",
    },
    "s_backend__shared": {
        "from": "s_backend",
        "to": "s_shared",
        "kind": "event",
        "label": "published target",
        "fromSide": "l",
        "toSide": "b",
        "fromAt": 0.3,
        "toAt": 0.5,
        "check": "/api-backends/sls/",
    },
    "s_web__backend": {
        "from": "s_web",
        "to": "s_backend",
        "kind": "event",
        "label": "pool id, client id",
        "fromSide": "r",
        "toSide": "b",
        "toAt": 0.3,
        "check": "CognitoUserPoolId",
    },
    "s_sam__backend": {
        "from": "s_sam",
        "to": "s_backend",
        "kind": "control",
        "label": "artifacts",
        "fromSide": "r",
        "toSide": "b",
        "toAt": 0.7,
        "check": "",
    },
}

STEPS: list[dict[str, Any]] = [
    {
        "title": "Before the stack: other repositories",
        "text": "shared-resources must have written the certificate ARN, and the web page repository owns the Cognito pool whose ids the stack takes as parameters.",
        "edges": ["s_shared__backend", "s_web__backend"],
        "pulse": ["s_shared", "s_web"],
    },
    {
        "title": "The SAM managed stack",
        "text": "On the first sam deploy of an account, the SAM CLI creates its own stack with the bucket that receives the packaged code and the template.",
        "edges": ["s_sam__backend"],
        "pulse": ["s_sam"],
    },
    {
        "title": "oecalc-sls-backend-<env>",
        "text": "One stack holds every resource of the template (table below), deployed with the parameters of samconfig.toml. It publishes the regional target of its custom domain for shared-resources.",
        "edges": ["s_backend__shared"],
        "pulse": ["s_backend"],
    },
    {
        "title": "The whole set",
        "text": "To list what is deployed: aws cloudformation list-stack-resources --stack-name oecalc-sls-backend-<env>. That list also shows the resources SAM generates from the template.",
        "edges": ["s_shared__backend", "s_web__backend", "s_sam__backend", "s_backend__shared"],
        "pulse": ["s_backend", "s_shared", "s_web", "s_sam"],
    },
]

# Logical id -> (plain purpose, node of the page that shows it; "" = not drawn).
RESOURCES: dict[str, tuple[str, str]] = {
    "MainKmsKey": (
        "Customer managed key of the environment, yearly rotation; encrypts the table, the queues and the errors topic.",
        "h_kms",
    ),
    "MainKmsKeyAlias": ("Readable alias of the workload key.", "h_kms"),
    "MainEventBus": ("Custom bus of the calculation and internal-error events.", "r_bus"),
    "MainEventBusPolicy": ("Only principals of this account may put events on the bus.", "r_bus"),
    "MainEventArchive": (
        "Copy of every event of the bus, 14 days in dev and 30 in prod, for replays.",
        "h_arch",
    ),
    "InternalErrorsTopic": (
        "Errors topic, encrypted, with one e-mail subscription to the SupportEmail parameter.",
        "f_topic",
    ),
    "InternalErrorsTopicPolicy": (
        "EventBridge and CloudWatch alarms of this account may publish; plain HTTP is denied.",
        "f_topic",
    ),
    "AlertsDlq": ("Error events the rule could not deliver to the topic, kept 14 days.", "f_adlq"),
    "AlertsDlqPolicy": ("EventBridge may send dead letters; plain HTTP is denied.", "f_adlq"),
    "InternalErrorsRule": (
        "InternalErrorOccurred events to the errors topic, with retries and the alerts DLQ.",
        "f_rule",
    ),
    "HistoryDlq": ("History messages received 3 times without success, kept 14 days.", "d_dlq"),
    "HistoryQueue": (
        "Buffer between the bus and history-writer: 4 days, visibility 60 s, 3 receives.",
        "h_q",
    ),
    "HistoryQueuePolicy": ("EventBridge may send; plain HTTP is denied.", "h_q"),
    "CalculationPerformedRule": ("CalculationPerformed events to the history queue.", "h_rule"),
    "HistoryTable": (
        "History of calculations, on demand, with the by-occurred-at index; PITR and deletion protection in prod.",
        "h_tb",
    ),
    "BaseLayer": (
        "Pinned third-party libraries shared by the six functions (aws/src/requirements.txt), kept when replaced.",
        "r_add",
    ),
    "CalculatorApi": (
        "REST API with the Cognito authorizer on every method, CORS and stage <env>.",
        "r_api",
    ),
    "CalcAddFunction": ("POST add on three paths; puts CalculationPerformed on the bus.", "r_add"),
    "CalcSubFunction": ("POST sub on three paths; puts CalculationPerformed on the bus.", "r_sub"),
    "CalcMulFunction": ("POST mul on three paths; puts CalculationPerformed on the bus.", "r_mul"),
    "CalcDivFunction": ("POST div on three paths; puts CalculationPerformed on the bus.", "r_div"),
    "HistoryWriterFunction": (
        "Reads the history queue in batches of 10 and writes the table once per calculation.",
        "h_w",
    ),
    "HistoryReaderFunction": (
        "GET history on three paths; pages through the index, newest first.",
        "q_reader",
    ),
    "ApiCustomDomain": (
        "Regional custom domain, TLS 1.2, certificate of shared-resources; only when ApiDomainName is set.",
        "r_dom",
    ),
    "ApiBasePathMapping": (
        "Maps the root of the custom domain to the stage of the environment.",
        "r_dom",
    ),
    "TargetDnsNameParameter": (
        "Publishes the regional domain name of the custom domain for shared-resources.",
        "e_p1",
    ),
    "TargetHostedZoneIdParameter": (
        "Publishes the regional hosted zone of the custom domain for shared-resources.",
        "e_p2",
    ),
    "SecurityStack": (
        "Nested stack security (templates/nested/security.yaml), created by the root stack.",
        "",
    ),
    "MessagingStack": (
        "Nested stack messaging (templates/nested/messaging.yaml), created by the root stack.",
        "",
    ),
    "DataStack": ("Nested stack data (templates/nested/data.yaml), created by the root stack.", ""),
    "AppStack": ("Nested stack app (templates/nested/app.yaml), created by the root stack.", ""),
    "HistoryDlqPolicy": (
        "The calculation-performed rule may send dead letters; plain HTTP is denied.",
        "",
    ),
    "AlertsDlqNotEmptyAlarm": (
        "Alarm to the errors topic when the alerts DLQ holds a message.",
        "",
    ),
    "HistoryDlqNotEmptyAlarm": (
        "Alarm to the errors topic when the history DLQ holds a message.",
        "",
    ),
    "HistoryReadThrottlesAlarm": (
        "Alarm to the errors topic on any read throttle of the history table.",
        "",
    ),
    "HistoryWriteThrottlesAlarm": (
        "Alarm to the errors topic on any write throttle of the history table.",
        "",
    ),
    "HistoryByOccurredAtReadThrottlesAlarm": (
        "Alarm to the errors topic on any read throttle of the by-occurred-at index.",
        "",
    ),
    "HistoryByOccurredAtWriteThrottlesAlarm": (
        "Alarm to the errors topic on any write throttle of the by-occurred-at index.",
        "",
    ),
    "CalcAddLogGroup": ("Log group of calc-add, retention LogRetentionDays.", ""),
    "CalcAddRole": ("Execution role of calc-add, with the baseline permissions boundary.", ""),
    "CalcAddErrorsAlarm": ("Alarm to the errors topic on any error of calc-add.", ""),
    "CalcAddThrottlesAlarm": ("Alarm to the errors topic on any throttle of calc-add.", ""),
    "CalcSubLogGroup": ("Log group of calc-sub, retention LogRetentionDays.", ""),
    "CalcSubRole": ("Execution role of calc-sub, with the baseline permissions boundary.", ""),
    "CalcSubErrorsAlarm": ("Alarm to the errors topic on any error of calc-sub.", ""),
    "CalcSubThrottlesAlarm": ("Alarm to the errors topic on any throttle of calc-sub.", ""),
    "CalcMulLogGroup": ("Log group of calc-mul, retention LogRetentionDays.", ""),
    "CalcMulRole": ("Execution role of calc-mul, with the baseline permissions boundary.", ""),
    "CalcMulErrorsAlarm": ("Alarm to the errors topic on any error of calc-mul.", ""),
    "CalcMulThrottlesAlarm": ("Alarm to the errors topic on any throttle of calc-mul.", ""),
    "CalcDivLogGroup": ("Log group of calc-div, retention LogRetentionDays.", ""),
    "CalcDivRole": ("Execution role of calc-div, with the baseline permissions boundary.", ""),
    "CalcDivErrorsAlarm": ("Alarm to the errors topic on any error of calc-div.", ""),
    "CalcDivThrottlesAlarm": ("Alarm to the errors topic on any throttle of calc-div.", ""),
    "HistoryWriterLogGroup": ("Log group of history-writer, retention LogRetentionDays.", ""),
    "HistoryWriterRole": (
        "Execution role of history-writer, with the baseline permissions boundary.",
        "",
    ),
    "HistoryWriterErrorsAlarm": ("Alarm to the errors topic on any error of history-writer.", ""),
    "HistoryWriterThrottlesAlarm": (
        "Alarm to the errors topic on any throttle of history-writer.",
        "",
    ),
    "HistoryReaderLogGroup": ("Log group of history-reader, retention LogRetentionDays.", ""),
    "HistoryReaderRole": (
        "Execution role of history-reader, with the baseline permissions boundary.",
        "",
    ),
    "HistoryReaderErrorsAlarm": ("Alarm to the errors topic on any error of history-reader.", ""),
    "HistoryReaderThrottlesAlarm": (
        "Alarm to the errors topic on any throttle of history-reader.",
        "",
    ),
    "ApiAccessLogGroup": ("Access log group of the REST API, retention LogRetentionDays.", ""),
    "ApiExecutionLogGroup": (
        "Execution log group of the REST API stage, retention LogRetentionDays.",
        "",
    ),
    "ApiWebAclAssociation": (
        "Associates the regional web ACL of WebAclArn with the API stage.",
        "",
    ),
    "Api5xxAlarm": ("Alarm to the errors topic on any 5XX answer of the API stage.", ""),
    "Api4xxAlarm": (
        "Alarm to the errors topic when the API stage answers more than 300 4XX in 5 minutes.",
        "",
    ),
}
