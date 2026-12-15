# ruff: noqa: E501 - page text: each sentence stays on one line so a change shows as one line in a diff
"""Stacks scene and the "Stacks and resources" table.

The backend is one root stack per environment (aws/cloudformation/templates/root.yaml) with four nested stacks
(nested/security.yaml, messaging.yaml, data.yaml, app.yaml), listed in templates/stacks.json in deploy order and
deployed by aws/scripts/cfn_deploy.py through one reviewed change set. build.py reads those files: every resource of
the templates must have exactly one entry in RESOURCES (its plain purpose and the node where the page shows it), each
stack of STACKS gets one card of the table, and the links drawn to other repositories are checked against the
templates (dynamic SSM reference of the certificate, published SSM parameters, Cognito parameters, web ACL hook).
The Terraform tree (aws/terraform) is not a stack source of this page.
"""

from typing import Any

from layout import COL, OTH

# The stacks of this repository, drawn in the Stacks scene, in deploy order. `file` is the template (relative to
# aws/cloudformation); `name` is the deployed name with <env> (nested stack names end with a suffix CloudFormation
# generates); `prod` is what differs in prod, shown on the node in the step "Dev and prod".
STACKS: list[dict[str, Any]] = [
    {
        "id": "root",
        "file": "templates/root.yaml",
        "slot": COL(0, 300),
        "title": "Root stack",
        "sub": "stk-...-sls-<env>",
        "name": "{root}",
        "desc": "Holds only the four nested stacks and passes values between them as parameters (no exports). Its rules ProdInvariants and DevInvariants refuse a parameter set that breaks the dev and prod settings. In prod it carries a stack policy and termination protection.",
        "prod": "POLICY + TP",
    },
    {
        "id": "security",
        "file": "templates/nested/security.yaml",
        "slot": COL(1, 100),
        "title": "SecurityStack",
        "sub": "workload key",
        "name": "{root}-SecurityStack-<generated>",
        "desc": "Deployed first: the customer managed key and its alias. Messaging, Data and App receive the key id or ARN from the root template. Deletion window 7 days in dev, 30 in prod; prod stack policy denies replacing or deleting the key and its alias.",
        "prod": "POLICY, 30 D",
    },
    {
        "id": "messaging",
        "file": "templates/nested/messaging.yaml",
        "slot": COL(1, 240),
        "title": "MessagingStack",
        "sub": "bus, queues, topic",
        "name": "{root}-MessagingStack-<generated>",
        "desc": "Event bus, archive, the two rules, the history queue and the two DLQs, the errors topic with its e-mail subscription and the two DLQ alarms. Data and App receive the topic ARN; App also the bus and queue names.",
        "prod": "ARCHIVE 30 D",
    },
    {
        "id": "data",
        "file": "templates/nested/data.yaml",
        "slot": COL(1, 380),
        "title": "DataStack",
        "sub": "history table",
        "name": "{root}-DataStack-<generated>",
        "desc": "The history table with its index and the four throttle alarms. App receives the table name. Prod turns on point-in-time recovery, deletion protection and Contributor Insights; its stack policy denies replacing or deleting the table.",
        "prod": "PITR, POLICY",
    },
    {
        "id": "app",
        "file": "templates/nested/app.yaml",
        "slot": COL(1, 520),
        "title": "AppStack",
        "sub": "API and functions",
        "name": "{root}-AppStack-<generated>",
        "desc": "Base layer, REST API with the Cognito authorizer, custom domain, six functions with their roles, log groups, versions and live aliases, the function and API alarms and the two published SSM parameters. Prod adds the API 4XX alarm and X-Ray; the association of the API web ACL appears only when one is published (the web portal has its own WAF).",
        "prod": "+4XX, X-RAY",
    },
]

# Stacks that these depend on or that depend on them, owned elsewhere. Not part of the table.
OTHER: dict[str, dict[str, Any]] = {
    "s_shared": {
        "slot": OTH(520),
        "title": "Shared edge",
        "sub": "other repo",
        "detail": "Other repository (over-engineered-simple-calculator-shared-resources). Owns the API host names, their certificate (ARN in /oecalc/<env>/api-certificate-arn) and the weighted Route 53 records; reads /oecalc/<env>/api-backends/sls/*.",
    },
    "s_web": {
        "slot": OTH(300),
        "title": "Web page",
        "sub": "Cognito pool",
        "detail": "Other repository. Owns the web page and the Cognito user pool of each environment. Its pool id and app client id are GitHub environment variables here and become the root parameters CognitoUserPoolId and CognitoAppClientId.",
    },
    "s_addons": {
        "slot": COL(0, 120),
        "title": "Add-ons",
        "sub": "and baseline",
        "detail": "Not deployed by this repository: the artifacts bucket of the add-ons (its name is in SSM /addons/org/sam-artifacts/bucket-name; prefix over-engineered-simple-calculator-sls-version/<env>), the permissions boundary, the deploy role and, in prod, the regional web ACL for this API (none is published yet, deviation APIGW-10-PROD-WAF; not the web portal, which has its own WAF in its own repository).",
        "zone": "aws",
    },
}

# Edges of the Stacks scene. build.py checks each one against the templates (key "check").
LINKS: dict[str, dict[str, Any]] = {
    "s_addons__root": {
        "from": "s_addons",
        "to": "s_root",
        "kind": "control",
        "label": "templates",
        "fromSide": "b",
        "toSide": "t",
        "check": "TemplateURL: nested/",
    },
    "s_web__root": {
        "from": "s_web",
        "to": "s_root",
        "kind": "event",
        "fromSide": "r",
        "toSide": "l",
        "check": "CognitoUserPoolId",
    },
    "s_root__security": {
        "from": "s_root",
        "to": "s_security",
        "kind": "control",
        "fromSide": "r",
        "toSide": "l",
        "fromAt": 0.2,
        "via": [[598, 311.2], [598, 128]],
        "check": "TemplateURL: nested/security.yaml",
    },
    "s_root__messaging": {
        "from": "s_root",
        "to": "s_messaging",
        "kind": "control",
        "fromSide": "r",
        "toSide": "l",
        "fromAt": 0.4,
        "via": [[610, 322.4], [610, 268]],
        "check": "TemplateURL: nested/messaging.yaml",
    },
    "s_root__data": {
        "from": "s_root",
        "to": "s_data",
        "kind": "control",
        "fromSide": "r",
        "toSide": "l",
        "fromAt": 0.6,
        "via": [[610, 333.6], [610, 408]],
        "check": "TemplateURL: nested/data.yaml",
    },
    "s_root__app": {
        "from": "s_root",
        "to": "s_app",
        "kind": "control",
        "fromSide": "r",
        "toSide": "l",
        "fromAt": 0.8,
        "via": [[598, 344.8], [598, 548]],
        "check": "TemplateURL: nested/app.yaml",
    },
    "s_security__messaging": {
        "from": "s_security",
        "to": "s_messaging",
        "kind": "event",
        "label": "key id",
        "fromSide": "b",
        "toSide": "t",
        "check": "KmsKeyId: !GetAtt SecurityStack.Outputs.KmsKeyId",
    },
    "s_messaging__data": {
        "from": "s_messaging",
        "to": "s_data",
        "kind": "event",
        "label": "topic ARN",
        "fromSide": "b",
        "toSide": "t",
        "check": "AlarmTopicArn: !GetAtt MessagingStack.Outputs.InternalErrorsTopicArn",
    },
    "s_data__app": {
        "from": "s_data",
        "to": "s_app",
        "kind": "event",
        "label": "table name",
        "fromSide": "b",
        "toSide": "t",
        "check": "HistoryTableName: !GetAtt DataStack.Outputs.HistoryTableName",
    },
    "s_shared__app": {
        "from": "s_shared",
        "to": "s_app",
        "kind": "event",
        "label": "certificate ARN",
        "fromSide": "r",
        "toSide": "l",
        "fromAt": 0.3,
        "toAt": 0.3,
        "labelAt": 0.3,
        "check": "resolve:ssm:/${Context}/${EnvironmentType}/api-certificate-arn",
    },
    "s_app__shared": {
        "from": "s_app",
        "to": "s_shared",
        "kind": "event",
        "label": "published target",
        "fromSide": "l",
        "toSide": "r",
        "fromAt": 0.75,
        "toAt": 0.75,
        "labelAt": 0.3,
        "check": "/api-backends/sls/",
    },
}

STEPS: list[dict[str, Any]] = [
    {
        "title": "Before the stacks: other repositories",
        "text": "shared-resources must have written the certificate ARN, the web page repository owns the Cognito pool whose pool and client ids become root parameters, and the add-ons bucket receives the packaged templates.",
        "edges": ["s_addons__root", "s_web__root", "s_shared__app"],
        "pulse": ["s_shared", "s_web", "s_addons"],
    },
    {
        "title": "stk-useast2-oecalc-sls-<env>",
        "text": "One root stack per environment and account: dev from develop, prod from main. It creates the four nested stacks in order and passes their outputs on as parameters.",
        "edges": ["s_root__security", "s_root__messaging", "s_root__data", "s_root__app"],
        "pulse": ["s_root"],
    },
    {
        "title": "SecurityStack",
        "text": "The workload key and its alias come first, because the queues, the topic and the table are encrypted with it.",
        "edges": ["s_security__messaging"],
        "pulse": ["s_security"],
    },
    {
        "title": "MessagingStack",
        "text": "Bus, archive, rules, queues, the errors topic and the two DLQ alarms. Its topic ARN goes to the alarms of Data and App.",
        "edges": ["s_messaging__data"],
        "pulse": ["s_messaging"],
    },
    {
        "title": "DataStack",
        "text": "The history table and its throttle alarms. Its table name goes to the writer and reader functions of App.",
        "edges": ["s_data__app"],
        "pulse": ["s_data"],
    },
    {
        "title": "AppStack",
        "text": "API, custom domain, functions, roles, logs and alarms. It reads the certificate ARN of shared-resources and publishes its regional target for the weighted record.",
        "edges": ["s_shared__app", "s_app__shared"],
        "pulse": ["s_app"],
    },
    {
        "title": "Dev and prod",
        "text": "Same templates, different parameters: prod adds stack policies, termination protection, PITR, X-Ray, the API 4XX alarm (20 alarms against 19) and longer retention. Pick dev or prod above the table to see the names.",
        "edges": [],
        "pulse": ["s_root", "s_security", "s_data", "s_app"],
        "prodBadges": True,
    },
    {
        "title": "The whole set",
        "text": "To list what is deployed: aws cloudformation list-stack-resources --stack-name stk-useast2-oecalc-sls-<env>, then the same for each nested stack it lists.",
        "edges": list(LINKS),
        "pulse": ["s_root", "s_security", "s_messaging", "s_data", "s_app"],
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
        "History of calculations, on demand, with the by-occurred-at index; PITR, deletion protection and Contributor Insights in prod only.",
        "h_tb",
    ),
    "BaseLayer": (
        "Pinned third-party libraries shared by the six functions, kept when replaced.",
        "r_add",
    ),
    "CalculatorApi": (
        "REST API with the Cognito authorizer on every method, CORS and stage <env>; throttling 20/40 in dev, 50/100 in prod; X-Ray in prod.",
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
        "Regional custom domain, TLS 1.2, certificate of shared-resources; the only way in (the execute-api endpoint is disabled).",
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
        "s_security",
    ),
    "MessagingStack": (
        "Nested stack messaging (templates/nested/messaging.yaml), created by the root stack.",
        "s_messaging",
    ),
    "DataStack": (
        "Nested stack data (templates/nested/data.yaml), created by the root stack.",
        "s_data",
    ),
    "AppStack": (
        "Nested stack app (templates/nested/app.yaml), created by the root stack.",
        "s_app",
    ),
    "HistoryDlqPolicy": (
        "The calculation-performed rule may send dead letters; plain HTTP is denied.",
        "d_dlq",
    ),
    "AlertsDlqNotEmptyAlarm": (
        "Alarm to the errors topic when the alerts DLQ holds a message.",
        "f_adlq",
    ),
    "HistoryDlqNotEmptyAlarm": (
        "Alarm to the errors topic when the history DLQ holds a message.",
        "d_dlq",
    ),
    "HistoryReadThrottlesAlarm": (
        "Alarm to the errors topic on any read throttle of the history table.",
        "h_tb",
    ),
    "HistoryWriteThrottlesAlarm": (
        "Alarm to the errors topic on any write throttle of the history table.",
        "h_tb",
    ),
    "HistoryByOccurredAtReadThrottlesAlarm": (
        "Alarm to the errors topic on any read throttle of the by-occurred-at index.",
        "q_gsi",
    ),
    "HistoryByOccurredAtWriteThrottlesAlarm": (
        "Alarm to the errors topic on any write throttle of the by-occurred-at index.",
        "q_gsi",
    ),
    "CalcAddLogGroup": ("Log group of calc-add, retention LogRetentionDays.", "r_add"),
    "CalcAddRole": ("Execution role of calc-add, with the baseline permissions boundary.", "r_add"),
    "CalcAddErrorsAlarm": ("Alarm to the errors topic on any error of calc-add.", "r_add"),
    "CalcAddThrottlesAlarm": ("Alarm to the errors topic on any throttle of calc-add.", "r_add"),
    "CalcSubLogGroup": ("Log group of calc-sub, retention LogRetentionDays.", "r_sub"),
    "CalcSubRole": ("Execution role of calc-sub, with the baseline permissions boundary.", "r_sub"),
    "CalcSubErrorsAlarm": ("Alarm to the errors topic on any error of calc-sub.", "r_sub"),
    "CalcSubThrottlesAlarm": ("Alarm to the errors topic on any throttle of calc-sub.", "r_sub"),
    "CalcMulLogGroup": ("Log group of calc-mul, retention LogRetentionDays.", "r_mul"),
    "CalcMulRole": ("Execution role of calc-mul, with the baseline permissions boundary.", "r_mul"),
    "CalcMulErrorsAlarm": ("Alarm to the errors topic on any error of calc-mul.", "r_mul"),
    "CalcMulThrottlesAlarm": ("Alarm to the errors topic on any throttle of calc-mul.", "r_mul"),
    "CalcDivLogGroup": ("Log group of calc-div, retention LogRetentionDays.", "r_div"),
    "CalcDivRole": ("Execution role of calc-div, with the baseline permissions boundary.", "r_div"),
    "CalcDivErrorsAlarm": ("Alarm to the errors topic on any error of calc-div.", "r_div"),
    "CalcDivThrottlesAlarm": ("Alarm to the errors topic on any throttle of calc-div.", "r_div"),
    "HistoryWriterLogGroup": ("Log group of history-writer, retention LogRetentionDays.", "h_w"),
    "HistoryWriterRole": (
        "Execution role of history-writer, with the baseline permissions boundary.",
        "h_w",
    ),
    "HistoryWriterErrorsAlarm": (
        "Alarm to the errors topic on any error of history-writer.",
        "h_w",
    ),
    "HistoryWriterThrottlesAlarm": (
        "Alarm to the errors topic on any throttle of history-writer.",
        "h_w",
    ),
    "HistoryReaderLogGroup": (
        "Log group of history-reader, retention LogRetentionDays.",
        "q_reader",
    ),
    "HistoryReaderRole": (
        "Execution role of history-reader, with the baseline permissions boundary.",
        "q_reader",
    ),
    "HistoryReaderErrorsAlarm": (
        "Alarm to the errors topic on any error of history-reader.",
        "q_reader",
    ),
    "HistoryReaderThrottlesAlarm": (
        "Alarm to the errors topic on any throttle of history-reader.",
        "q_reader",
    ),
    "ApiAccessLogGroup": ("Access log group of the REST API, retention LogRetentionDays.", "r_api"),
    "ApiExecutionLogGroup": (
        "Execution log group of the REST API stage, retention LogRetentionDays.",
        "r_api",
    ),
    "ApiWebAclAssociation": (
        "Associates the regional web ACL of WebAclArn with the API stage (the API only, not the web portal).",
        "g_waf",
    ),
    "Api5xxAlarm": ("Alarm to the errors topic on any 5XX answer of the API stage.", "r_api"),
    "Api4xxAlarm": (
        "Alarm to the errors topic when the API stage answers more than 300 4XX in 5 minutes.",
        "r_api",
    ),
}
