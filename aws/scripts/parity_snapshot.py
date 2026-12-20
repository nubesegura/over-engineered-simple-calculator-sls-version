#!/usr/bin/env python3
"""Read-only snapshot of the real resources of this workload in one environment.

The snapshot is the evidence of the parity proof: it is taken once after a CloudFormation deploy and once
after a Terraform deploy, and `parity_compare.py` compares the two files.

Usage: python parity_snapshot.py --env dev --profile <name> --out <path>

Normalized inventory format (shared with `parity_compare.py`)
-------------------------------------------------------------
The output file is UTF-8 JSON with LF line ends: a JSON list of objects

    {"type": str, "name": str, "attributes": {...}, "tags": {str: str}}

* `type` is the snapshot kind (for example `kms_key`, `sqs_queue`, `lambda_function`, `apigateway_method`).
* `name` is the name of the resource by the naming formula (alias, queue name, function name, `<path> <METHOD>`);
  it never holds an id.
* `attributes` holds only the settings that matter for parity, with the service's own key names. Volatile fields
  (dates, revisions, code hashes, version numbers) are never copied. Policy documents are parsed into objects.
  Values that identify the account are replaced by stable placeholders (see `Masker`).
* `tags` is the tag map of the resource (empty when the kind has no tags).
* The list is sorted by (`type`, `name`); keys are sorted; lists whose order has no meaning are sorted; lists whose
  order has a meaning (policy statements, targets by creation) keep the service order.

Masking: account ids, ARN account fields, key ids, API ids, Cognito ids, certificate ARNs, bucket names, S3
locations and e-mail addresses never reach the file. An e-mail subscription is recorded by protocol and
confirmation state only; its endpoint is never read.

Only calls whose name starts with describe_, get_, list_, batch_get_ or lookup_ are made: every client is wrapped
so that any other call is refused before it reaches AWS. The output path must be outside `aws/` and `docs/`, not
tracked and git-ignored.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from botocore.exceptions import BotoCoreError, ClientError

from iac_common import (
    AWS_ROOT,
    PARAMETERS_DIR,
    STACKS_FILE,
    ClientFactory,
    Emit,
    Runner,
    ScriptError,
    aws_error,
    default_runner,
    error_code,
    make_client_factory,
    print_line,
    read_json_object,
    require_environment,
)

REPO_ROOT = AWS_ROOT.parent
READ_PREFIXES = ("describe_", "get_", "list_", "batch_get_", "lookup_")
FORBIDDEN_OUTPUT_DIRS = ("aws", "docs")
MAX_PAGES = 100
FUNCTION_SERVICES = ("calc-add", "calc-sub", "calc-mul", "calc-div", "history-writer", "history-reader")
MISSING_CODES = frozenset(
    {
        "ResourceNotFoundException",
        "NotFoundException",
        "NoSuchEntity",
        "NoSuchEntityException",
        "ParameterNotFound",
        "QueueDoesNotExist",
        "AWS.SimpleQueueService.NonExistentQueue",
        "NotFound",
        "NotFoundFault",
        "ResourceNotFound",
        "ValidationError",
    }
)
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_S3_LOCATION = re.compile(r"s3://[^\s\"']*|https?://(?:[\w.\-]+\.)?s3[\w.\-]*\.amazonaws\.com(?:\.cn)?[^\s\"']*")
_ARN = re.compile(r"arn:aws[a-z\-]*:[A-Za-z0-9:/_.*\-=+@{}$]*")
_KEY_ID = re.compile(r"(?<=key/)[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|mrk-[0-9a-f]{32}")
_ACCOUNT_ID = re.compile(r"(?<!\d)\d{12}(?!\d)")
_SECRET_ENV_VARS = {"COGNITO_APP_CLIENT_ID": "<cognito-client-id>"}


class ReadOnlyClient:
    """A client proxy that refuses every call that is not a read."""

    def __init__(self, client: Any) -> None:
        self._client = client

    def __getattr__(self, name: str) -> Any:
        if not name.startswith(READ_PREFIXES):
            raise ScriptError(f"refused a call that is not a read: {name}")
        return getattr(self._client, name)


def read_only_factory(factory: ClientFactory) -> ClientFactory:
    """The same factory with every client wrapped in a ReadOnlyClient."""
    return lambda service, region: ReadOnlyClient(factory(service, region))


@dataclass
class Masker:
    """Replaces every value that identifies the account with a stable placeholder."""

    literals: dict[str, str] = field(default_factory=dict)

    def add(self, value: object, placeholder: str) -> None:
        if isinstance(value, str) and value:
            self.literals[value] = placeholder

    def text(self, value: str) -> str:
        for literal in sorted(self.literals, key=len, reverse=True):
            value = value.replace(literal, self.literals[literal])
        value = _EMAIL.sub("<email>", value)
        value = _S3_LOCATION.sub("<s3-location>", value)
        value = _ARN.sub(self._arn, value)
        value = _KEY_ID.sub("<key-id>", value)
        return _ACCOUNT_ID.sub("<account-id>", value)

    @staticmethod
    def _arn(match: re.Match[str]) -> str:
        parts = match.group(0).split(":", 5)
        if len(parts) < 6:
            return match.group(0)
        _, partition, service, region, _account, resource = parts
        if service == "acm":
            return "<certificate-arn>"
        if service == "s3":
            return f"arn:{partition}:s3:::<bucket>"
        if service == "cognito-idp":
            resource = re.sub(r"userpool/[\w\-]+", "userpool/<user-pool-id>", resource)
        return f"arn:{partition}:{service}:{region}:<account-id>:{resource}"

    def apply(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, list):
            return [self.apply(item) for item in value]
        if isinstance(value, dict):
            return {self.text(str(key)): self.apply(item) for key, item in value.items()}
        return value


def _pick(source: dict[str, Any], keys: Iterable[str]) -> dict[str, Any]:
    return {key: source[key] for key in keys if key in source and source[key] not in (None, "")}


def _doc(value: Any) -> Any:
    """A policy or pattern held as JSON text (possibly URL-encoded) becomes an object."""
    if isinstance(value, str):
        for text in (value, unquote(value)):
            try:
                return json.loads(text)
            except ValueError:
                continue
    return value


def _tags(raw: Any) -> dict[str, str]:
    if isinstance(raw, dict):
        return {str(key): str(value) for key, value in raw.items()}
    result: dict[str, str] = {}
    for item in raw or []:
        key = item.get("Key", item.get("TagKey", item.get("key")))
        if key is not None:
            result[str(key)] = str(item.get("Value", item.get("TagValue", item.get("value", ""))))
    return result


def _sorted_json(items: Iterable[Any]) -> list[Any]:
    return sorted(items, key=lambda item: json.dumps(item, sort_keys=True))


@dataclass(frozen=True)
class Names:
    """Resource names by the naming formula of the CloudFormation templates."""

    env: str
    region: str
    stripped: str
    context: str
    repo_name: str
    api_domain: str

    @classmethod
    def load(cls, env: str) -> Names:
        require_environment(env)
        params = read_json_object(PARAMETERS_DIR / f"{env}-us-east-2.json", "parameter file")
        registry = read_json_object(STACKS_FILE, "stack registry")
        values = params.get("Parameters", {})
        return cls(
            env=env,
            region=str(registry["environments"][env]["region"]),
            stripped=str(values["StrippedRegion"]),
            context=str(values["Context"]),
            repo_name=str(params["Tags"]["repo-name"]),
            api_domain=str(values["ApiDomainName"]),
        )

    def of(self, prefix: str, middle: str = "") -> str:
        """`<prefix>-<region>-<context>[-<middle>]-<env>`."""
        mid = f"-{middle}" if middle else ""
        return f"{prefix}-{self.stripped}-{self.context}{mid}-{self.env}"

    @property
    def alias(self) -> str:
        return f"alias/kms-{self.stripped}-{self.context}-{self.env}"

    @property
    def queues(self) -> tuple[str, ...]:
        return tuple(self.of("sqs", part) for part in ("alerts-dlq", "history-dlq", "history"))

    @property
    def ssm_names(self) -> tuple[str, ...]:
        return tuple(f"/{self.context}/{self.env}/api-backends/sls/{leaf}" for leaf in ("dns-name", "hosted-zone-id"))

    def function(self, service: str) -> str:
        return self.of("fnc", service)


class Collector:
    """Reads the resources of one environment through injected clients."""

    def __init__(self, factory: ClientFactory, names: Names) -> None:
        self.names = names
        self.masker = Masker()
        self.entries: list[dict[str, Any]] = []
        self._factory = factory
        self._clients: dict[str, Any] = {}
        self._api_id = ""

    # -- plumbing -----------------------------------------------------------------------------

    def client(self, service: str) -> Any:
        if service not in self._clients:
            self._clients[service] = self._factory(service, self.names.region)
        return self._clients[service]

    def call(self, service: str, method: str, **kwargs: Any) -> dict[str, Any] | None:
        """One read. A missing resource gives None; any other failure stops the run, naming only the code."""
        try:
            result = getattr(self.client(service), method)(**kwargs)
        except ClientError as exc:
            if error_code(exc) in MISSING_CODES:
                return None
            raise ScriptError(f"{service}.{method} failed: {aws_error(exc)}") from exc
        except BotoCoreError as exc:
            raise ScriptError(f"{service}.{method} failed: {aws_error(exc)}") from exc
        return result if isinstance(result, dict) else {}

    def paged(self, service: str, method: str, items: str, token_in: str, token_out: str, **kwargs: Any) -> list[Any]:
        found: list[Any] = []
        token: str | None = None
        for _ in range(MAX_PAGES):
            extra = {token_in: token} if token else {}
            page = self.call(service, method, **kwargs, **extra) or {}
            found.extend(page.get(items, []))
            token = page.get(token_out)
            if not token:
                return found
        raise ScriptError(f"{service}.{method} returned more than {MAX_PAGES} pages")

    def add(self, kind: str, name: str, attributes: dict[str, Any], tags: dict[str, str] | None = None) -> None:
        self.entries.append({"type": kind, "name": name, "attributes": attributes, "tags": tags or {}})

    # -- collection ---------------------------------------------------------------------------

    def collect(self) -> list[dict[str, Any]]:
        steps: tuple[Callable[[], None], ...] = (
            self.kms,
            self.event_bus,
            self.topic,
            self.queue_set,
            self.table,
            self.layer,
            self.roles,
            self.functions,
            self.api,
            self.log_groups,
            self.alarms,
            self.parameters,
            self.tagged,
        )
        for step in steps:
            step()
        masked = self.masker.apply(self.entries)
        return sorted(masked, key=lambda entry: (entry["type"], entry["name"]))

    def kms(self) -> None:
        alias_name = self.names.alias
        aliases = self.paged("kms", "list_aliases", "Aliases", "Marker", "NextMarker")
        alias = next((item for item in aliases if item.get("AliasName") == alias_name), None)
        if alias is None:
            return
        self.masker.add(alias.get("TargetKeyId"), "<key-id>")
        self.add("kms_alias", alias_name, {"target_key": "<key-id>"})
        meta = (self.call("kms", "describe_key", KeyId=alias_name) or {}).get("KeyMetadata", {})
        self.masker.add(meta.get("KeyId"), "<key-id>")
        attributes = _pick(
            meta, ("Description", "Enabled", "KeyManager", "KeySpec", "KeyState", "KeyUsage", "MultiRegion", "Origin")
        )
        # These three calls take the key id or ARN only; an alias name is rejected (InvalidArnException).
        key_id = meta.get("KeyId") or alias.get("TargetKeyId")
        rotation = self.call("kms", "get_key_rotation_status", KeyId=key_id) or {}
        attributes["rotation_enabled"] = bool(rotation.get("KeyRotationEnabled"))
        policy = self.call("kms", "get_key_policy", KeyId=key_id, PolicyName="default") or {}
        attributes["policy"] = _doc(policy.get("Policy"))
        tags = self.call("kms", "list_resource_tags", KeyId=key_id) or {}
        self.add("kms_key", alias_name, attributes, _tags(tags.get("Tags")))

    def event_bus(self) -> None:
        bus_name = self.names.of("evb")
        bus = self.call("events", "describe_event_bus", Name=bus_name)
        if bus is None:
            return
        tags = self.call("events", "list_tags_for_resource", ResourceARN=bus.get("Arn", ""))
        attributes = _pick(bus, ("Description", "KmsKeyIdentifier"))
        attributes["policy"] = _doc(bus.get("Policy"))
        self.add("events_bus", bus_name, attributes, _tags((tags or {}).get("Tags")))
        archive_name = self.names.of("evba")
        archive = self.call("events", "describe_archive", ArchiveName=archive_name)
        if archive is not None:
            attributes = _pick(archive, ("Description", "RetentionDays", "State"))
            attributes["event_pattern"] = _doc(archive.get("EventPattern"))
            self.add("events_archive", archive_name, attributes)
        self.rules(bus_name)

    def rules(self, bus_name: str) -> None:
        wanted = {self.names.of("evr", "internal-errors"), self.names.of("evr", "calc-performed")}
        listed = self.paged("events", "list_rules", "Rules", "NextToken", "NextToken", EventBusName=bus_name)
        for rule in (item for item in listed if item.get("Name") in wanted):
            attributes = _pick(rule, ("Description", "ScheduleExpression", "State"))
            attributes["event_pattern"] = _doc(rule.get("EventPattern"))
            targets = self.paged(
                "events",
                "list_targets_by_rule",
                "Targets",
                "NextToken",
                "NextToken",
                Rule=rule["Name"],
                EventBusName=bus_name,
            )
            attributes["targets"] = sorted(
                (
                    _pick(target, ("Id", "Arn", "Input", "InputTransformer", "RetryPolicy", "DeadLetterConfig"))
                    for target in targets
                ),
                key=lambda target: str(target.get("Id")),
            )
            tags = self.call("events", "list_tags_for_resource", ResourceARN=rule.get("Arn", ""))
            self.add("events_rule", rule["Name"], attributes, _tags((tags or {}).get("Tags")))

    def topic(self) -> None:
        name = self.names.of("sns", "internal-errors")
        topics = self.paged("sns", "list_topics", "Topics", "NextToken", "NextToken")
        arn = next((t["TopicArn"] for t in topics if str(t.get("TopicArn", "")).endswith(f":{name}")), None)
        if arn is None:
            return
        raw = (self.call("sns", "get_topic_attributes", TopicArn=arn) or {}).get("Attributes", {})
        attributes = _pick(raw, ("DisplayName", "KmsMasterKeyId", "FifoTopic"))
        attributes["policy"] = _doc(raw.get("Policy"))
        subscriptions = self.paged(
            "sns", "list_subscriptions_by_topic", "Subscriptions", "NextToken", "NextToken", TopicArn=arn
        )
        attributes["subscriptions"] = _sorted_json(
            {
                "protocol": sub.get("Protocol"),
                "state": "pending" if sub.get("SubscriptionArn") == "PendingConfirmation" else "confirmed",
            }
            for sub in subscriptions
        )
        tags = self.call("sns", "list_tags_for_resource", ResourceArn=arn) or {}
        self.add("sns_topic", name, attributes, _tags(tags.get("Tags")))

    def queue_set(self) -> None:
        for name in self.names.queues:
            url = (self.call("sqs", "get_queue_url", QueueName=name) or {}).get("QueueUrl")
            if not url:
                continue
            raw = (self.call("sqs", "get_queue_attributes", QueueUrl=url, AttributeNames=["All"]) or {}).get(
                "Attributes", {}
            )
            attributes = _pick(
                raw,
                (
                    "DelaySeconds",
                    "MaximumMessageSize",
                    "MessageRetentionPeriod",
                    "ReceiveMessageWaitTimeSeconds",
                    "VisibilityTimeout",
                    "KmsMasterKeyId",
                    "KmsDataKeyReusePeriodSeconds",
                    "SqsManagedSseEnabled",
                ),
            )
            for key in ("Policy", "RedrivePolicy", "RedriveAllowPolicy"):
                if key in raw:
                    attributes[key] = _doc(raw[key])
            tags = self.call("sqs", "list_queue_tags", QueueUrl=url) or {}
            self.add("sqs_queue", name, attributes, _tags(tags.get("Tags")))

    def table(self) -> None:
        name = self.names.of("tb", "history")
        table = (self.call("dynamodb", "describe_table", TableName=name) or {}).get("Table")
        if table is None:
            return
        attributes = _pick(table, ("DeletionProtectionEnabled", "TableClassSummary"))
        attributes["billing_mode"] = table.get("BillingModeSummary", {}).get("BillingMode")
        attributes["key_schema"] = table.get("KeySchema", [])
        attributes["attribute_definitions"] = _sorted_json(table.get("AttributeDefinitions", []))
        attributes["global_secondary_indexes"] = sorted(
            (_pick(gsi, ("IndexName", "KeySchema", "Projection")) for gsi in table.get("GlobalSecondaryIndexes", [])),
            key=lambda gsi: str(gsi.get("IndexName")),
        )
        attributes["sse"] = _pick(table.get("SSEDescription", {}), ("Status", "SSEType", "KMSMasterKeyArn"))
        backups = self.call("dynamodb", "describe_continuous_backups", TableName=name) or {}
        pitr = backups.get("ContinuousBackupsDescription", {}).get("PointInTimeRecoveryDescription", {})
        attributes["point_in_time_recovery"] = pitr.get("PointInTimeRecoveryStatus")
        insights = self.call("dynamodb", "describe_contributor_insights", TableName=name) or {}
        attributes["contributor_insights"] = insights.get("ContributorInsightsStatus")
        tags = self.call("dynamodb", "list_tags_of_resource", ResourceArn=table.get("TableArn", "")) or {}
        self.add("dynamodb_table", name, attributes, _tags(tags.get("Tags")))

    def layer(self) -> None:
        name = self.names.of("lyr", "base")
        versions = self.paged("lambda", "list_layer_versions", "LayerVersions", "Marker", "NextMarker", LayerName=name)
        if not versions:
            return
        latest = max(versions, key=lambda item: int(item.get("Version", 0)))
        attributes = _pick(latest, ("Description", "CompatibleRuntimes", "CompatibleArchitectures", "LicenseInfo"))
        attributes["version_count"] = len(versions)
        self.add("lambda_layer", name, attributes)

    def roles(self) -> None:
        for service in FUNCTION_SERVICES:
            name = self.names.of("iamr", service)
            role = (self.call("iam", "get_role", RoleName=name) or {}).get("Role")
            if role is None:
                continue
            attributes = _pick(role, ("Description", "MaxSessionDuration", "Path"))
            attributes["assume_role_policy"] = _doc(role.get("AssumeRolePolicyDocument"))
            boundary = role.get("PermissionsBoundary", {}).get("PermissionsBoundaryArn", "")
            attributes["permissions_boundary"] = boundary.rsplit("/", 1)[-1] or None
            inline = (self.call("iam", "list_role_policies", RoleName=name) or {}).get("PolicyNames", [])
            attributes["inline_policies"] = {
                policy: _doc(
                    (self.call("iam", "get_role_policy", RoleName=name, PolicyName=policy) or {}).get("PolicyDocument")
                )
                for policy in sorted(inline)
            }
            attached = (self.call("iam", "list_attached_role_policies", RoleName=name) or {}).get(
                "AttachedPolicies", []
            )
            attributes["managed_policies"] = sorted(str(item.get("PolicyName")) for item in attached)
            tags = self.call("iam", "list_role_tags", RoleName=name) or {}
            self.add("iam_role", name, attributes, _tags(tags.get("Tags", role.get("Tags"))))

    def functions(self) -> None:
        for service in FUNCTION_SERVICES:
            name = self.names.function(service)
            config = self.call("lambda", "get_function_configuration", FunctionName=name)
            if config is None:
                continue
            attributes = _pick(
                config,
                (
                    "Architectures",
                    "Description",
                    "EphemeralStorage",
                    "Handler",
                    "KMSKeyArn",
                    "LoggingConfig",
                    "MemorySize",
                    "PackageType",
                    "Runtime",
                    "Timeout",
                    "TracingConfig",
                ),
            )
            variables = dict(config.get("Environment", {}).get("Variables", {}))
            for key, placeholder in _SECRET_ENV_VARS.items():
                if key in variables:
                    self.masker.add(variables[key], placeholder)
            attributes["environment"] = variables
            attributes["layers"] = sorted(
                str(layer.get("Arn", "")).split(":layer:")[-1].split(":")[0] for layer in config.get("Layers", [])
            )
            attributes["role"] = str(config.get("Role", "")).rsplit("/", 1)[-1]
            attributes["alias_live"] = self.alias(name)
            attributes["event_source_mappings"] = self.mappings(name)
            policy = self.call("lambda", "get_policy", FunctionName=name, Qualifier="live")
            attributes["alias_policy"] = _doc((policy or {}).get("Policy"))
            tags = self.call("lambda", "list_tags", Resource=config.get("FunctionArn", "")) or {}
            self.add("lambda_function", name, attributes, _tags(tags.get("Tags")))

    def alias(self, function: str) -> dict[str, Any] | None:
        alias = self.call("lambda", "get_alias", FunctionName=function, Name="live")
        return None if alias is None else _pick(alias, ("Name", "Description", "RoutingConfig"))

    def mappings(self, function: str) -> list[Any]:
        found = self.paged(
            "lambda",
            "list_event_source_mappings",
            "EventSourceMappings",
            "Marker",
            "NextMarker",
            FunctionName=f"{function}:live",
        )
        keys = (
            "BatchSize",
            "EventSourceArn",
            "FunctionResponseTypes",
            "MaximumBatchingWindowInSeconds",
            "ScalingConfig",
            "FilterCriteria",
        )
        return _sorted_json(_pick(item, keys) for item in found)

    # -- API Gateway --------------------------------------------------------------------------

    def api(self) -> None:
        name = self.names.of("apig")
        apis = self.paged("apigateway", "get_rest_apis", "items", "position", "position")
        found = next((item for item in apis if item.get("name") == name), None)
        if found is None:
            return
        self._api_id = str(found["id"])
        self.masker.add(self._api_id, "<api-id>")
        api = self.call("apigateway", "get_rest_api", restApiId=self._api_id) or found
        attributes = _pick(
            api,
            ("description", "apiKeySource", "binaryMediaTypes", "disableExecuteApiEndpoint", "minimumCompressionSize"),
        )
        attributes["endpoint_types"] = sorted(api.get("endpointConfiguration", {}).get("types", []))
        self.add("apigateway_rest_api", name, attributes, _tags(api.get("tags")))
        authorizers = self.authorizers()
        validators = self.validators()
        self.models()
        self.gateway_responses()
        self.resources(authorizers, validators)
        self.stage()
        self.domain()

    def _api_items(self, method: str, **kwargs: Any) -> list[Any]:
        return self.paged("apigateway", method, "items", "position", "position", restApiId=self._api_id, **kwargs)

    def authorizers(self) -> dict[str, str]:
        names: dict[str, str] = {}
        for item in self._api_items("get_authorizers"):
            names[str(item.get("id"))] = str(item.get("name"))
            attributes = _pick(
                item, ("type", "identitySource", "providerARNs", "authorizerResultTtlInSeconds", "authType")
            )
            self.add("apigateway_authorizer", str(item.get("name")), attributes)
        return names

    def validators(self) -> dict[str, str]:
        names: dict[str, str] = {}
        for item in self._api_items("get_request_validators"):
            names[str(item.get("id"))] = str(item.get("name"))
            self.add(
                "apigateway_validator",
                str(item.get("name")),
                _pick(item, ("validateRequestBody", "validateRequestParameters")),
            )
        return names

    def models(self) -> None:
        for item in self._api_items("get_models"):
            attributes = _pick(item, ("contentType", "description"))
            attributes["schema"] = _doc(item.get("schema"))
            self.add("apigateway_model", str(item.get("name")), attributes)

    def gateway_responses(self) -> None:
        for item in self._api_items("get_gateway_responses"):
            attributes = _pick(item, ("statusCode", "responseParameters", "responseTemplates"))
            self.add("apigateway_gateway_response", str(item.get("responseType")), attributes)

    def resources(self, authorizers: dict[str, str], validators: dict[str, str]) -> None:
        for resource in self._api_items("get_resources", embed=["methods"]):
            path = str(resource.get("path"))
            methods = sorted(resource.get("resourceMethods", {}))
            self.add("apigateway_resource", path, {"methods": methods})
            for method in methods:
                detail = self.call(
                    "apigateway", "get_method", restApiId=self._api_id, resourceId=resource["id"], httpMethod=method
                )
                if detail is not None:
                    self.add(
                        "apigateway_method", f"{path} {method}", self.method_attributes(detail, authorizers, validators)
                    )

    @staticmethod
    def method_attributes(
        detail: dict[str, Any], authorizers: dict[str, str], validators: dict[str, str]
    ) -> dict[str, Any]:
        attributes = _pick(
            detail, ("authorizationType", "authorizationScopes", "apiKeyRequired", "requestModels", "requestParameters")
        )
        if detail.get("authorizerId"):
            attributes["authorizer"] = authorizers.get(str(detail["authorizerId"]), "<unknown>")
        if detail.get("requestValidatorId"):
            attributes["request_validator"] = validators.get(str(detail["requestValidatorId"]), "<unknown>")
        integration = detail.get("methodIntegration", {})
        attributes["integration"] = {
            **_pick(
                integration, ("type", "httpMethod", "uri", "passthroughBehavior", "requestTemplates", "timeoutInMillis")
            ),
            "responses": {
                code: _pick(item, ("responseParameters", "responseTemplates", "selectionPattern"))
                for code, item in sorted(integration.get("integrationResponses", {}).items())
            },
        }
        attributes["responses"] = {
            code: _pick(item, ("responseParameters", "responseModels"))
            for code, item in sorted(detail.get("methodResponses", {}).items())
        }
        return attributes

    def stage(self) -> None:
        stage = self.call("apigateway", "get_stage", restApiId=self._api_id, stageName=self.names.env)
        if stage is None:
            return
        attributes = _pick(
            stage,
            (
                "description",
                "tracingEnabled",
                "cacheClusterEnabled",
                "accessLogSettings",
                "methodSettings",
                "variables",
                "webAclArn",
            ),
        )
        self.add("apigateway_stage", self.names.env, attributes, _tags(stage.get("tags")))

    def domain(self) -> None:
        domain = self.call("apigateway", "get_domain_name", domainName=self.names.api_domain)
        if domain is None:
            return
        attributes = _pick(domain, ("domainName", "securityPolicy", "regionalCertificateArn", "domainNameStatus"))
        attributes["endpoint_types"] = sorted(domain.get("endpointConfiguration", {}).get("types", []))
        self.add("apigateway_domain", self.names.api_domain, attributes, _tags(domain.get("tags")))
        mappings = self.paged(
            "apigateway", "get_base_path_mappings", "items", "position", "position", domainName=self.names.api_domain
        )
        for item in mappings:
            base = str(item.get("basePath") or "(none)")
            self.add("apigateway_base_path_mapping", base, _pick(item, ("stage", "restApiId")))

    # -- logs, alarms, parameters, tags -------------------------------------------------------

    def log_groups(self) -> None:
        wanted = [f"/aws/lambda/{self.names.function(service)}" for service in FUNCTION_SERVICES]
        wanted.append(f"/aws/apigateway/{self.names.of('apig')}/access")
        if self._api_id:
            wanted.append(f"API-Gateway-Execution-Logs_{self._api_id}/{self.names.env}")
        for name in wanted:
            groups = self.paged(
                "logs", "describe_log_groups", "logGroups", "nextToken", "nextToken", logGroupNamePrefix=name
            )
            group = next((item for item in groups if item.get("logGroupName") == name), None)
            if group is None:
                continue
            attributes = _pick(group, ("retentionInDays", "logGroupClass"))
            attributes["kms_encrypted"] = bool(group.get("kmsKeyId"))
            arn = str(group.get("arn", "")).removesuffix(":*")
            tags = self.call("logs", "list_tags_for_resource", resourceArn=arn) or {}
            self.add("logs_log_group", name, attributes, _tags(tags.get("tags")))

    def alarms(self) -> None:
        prefix = f"alrm-{self.names.stripped}-{self.names.context}-"
        listed = self.paged(
            "cloudwatch",
            "describe_alarms",
            "MetricAlarms",
            "NextToken",
            "NextToken",
            AlarmNamePrefix=prefix,
            AlarmTypes=["MetricAlarm"],
        )
        for alarm in (item for item in listed if str(item.get("AlarmName", "")).endswith(f"-{self.names.env}")):
            attributes = _pick(
                alarm,
                (
                    "AlarmDescription",
                    "ActionsEnabled",
                    "ComparisonOperator",
                    "DatapointsToAlarm",
                    "EvaluationPeriods",
                    "ExtendedStatistic",
                    "MetricName",
                    "Namespace",
                    "Period",
                    "Statistic",
                    "Threshold",
                    "TreatMissingData",
                ),
            )
            attributes["dimensions"] = _sorted_json(alarm.get("Dimensions", []))
            attributes["alarm_actions"] = sorted(alarm.get("AlarmActions", []))
            attributes["ok_actions"] = sorted(alarm.get("OKActions", []))
            tags = self.call("cloudwatch", "list_tags_for_resource", ResourceARN=alarm.get("AlarmArn", "")) or {}
            alarm_tags = _tags(tags.get("Tags"))
            # The name prefix is shared with the other repositories of the family in the same account.
            if alarm_tags.get("repo-name") != self.names.repo_name:
                continue
            self.add("cloudwatch_alarm", alarm["AlarmName"], attributes, alarm_tags)

    def parameters(self) -> None:
        for name in self.names.ssm_names:
            filters = [{"Key": "Name", "Option": "Equals", "Values": [name]}]
            found = (self.call("ssm", "describe_parameters", ParameterFilters=filters) or {}).get("Parameters", [])
            if not found:
                continue
            tags = self.call("ssm", "list_tags_for_resource", ResourceType="Parameter", ResourceId=name) or {}
            self.add(
                "ssm_parameter",
                name,
                _pick(found[0], ("Type", "Tier", "Description", "DataType")),
                _tags(tags.get("TagList")),
            )

    def tagged(self) -> None:
        filters = [
            {"Key": "repo-name", "Values": [self.names.repo_name]},
            {"Key": "env-type", "Values": [self.names.env]},
        ]
        found = self.paged(
            "resourcegroupstaggingapi",
            "get_resources",
            "ResourceTagMappingList",
            "PaginationToken",
            "PaginationToken",
            TagFilters=filters,
        )
        counts: dict[str, int] = {}
        for item in found:
            parts = str(item.get("ResourceARN", "")).split(":", 5)
            if len(parts) < 6:
                continue
            kind = re.split(r"[/:]", parts[5], maxsplit=1)[0]
            key = f"{parts[2]}:{kind}" if parts[5] != kind else parts[2]
            counts[key] = counts.get(key, 0) + 1
        self.add("tagged_resources", self.names.repo_name, {"count_by_kind": dict(sorted(counts.items()))})


# -- output path ------------------------------------------------------------------------------


def check_output_path(out: Path, runner: Runner, repo_root: Path = REPO_ROOT) -> Path:
    """Refuse a path that would put the snapshot into the repository's tracked or published content."""
    target = out.resolve()
    try:
        relative = target.relative_to(repo_root.resolve())
    except ValueError:
        return target
    if relative.parts and relative.parts[0] in FORBIDDEN_OUTPUT_DIRS:
        raise ScriptError(f"refused the output path: inside {relative.parts[0]}/")
    git = ["git", "-C", str(repo_root)]
    if runner([*git, "ls-files", "--error-unmatch", "--", str(relative)]).returncode == 0:
        raise ScriptError("refused the output path: the file is tracked")
    if runner([*git, "check-ignore", "-q", "--", str(relative)]).returncode != 0:
        raise ScriptError("refused the output path: it is not git-ignored")
    return target


def write_inventory(inventory: list[dict[str, Any]], target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(inventory, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    target.write_bytes(text.encode("utf-8"))


def run(env: str, out: Path, factory: ClientFactory, runner: Runner, emit: Emit) -> int:
    """Check the path, read the environment and write the inventory."""
    target = check_output_path(out, runner)
    names = Names.load(env)
    inventory = Collector(read_only_factory(factory), names).collect()
    write_inventory(inventory, target)
    emit(f"snapshot of {env}: {len(inventory)} entries written")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only snapshot of the resources of one environment.")
    parser.add_argument("--env", required=True, choices=("dev", "prod"))
    parser.add_argument("--profile", required=True)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    real: list[ClientFactory] = []

    def factory(service: str, region: str) -> Any:
        """Builds the real session on the first read, so a refused output path never touches credentials."""
        if not real:
            real.append(make_client_factory(args.profile))
        return real[0](service, region)

    try:
        return run(args.env, args.out, factory, default_runner, print_line)
    except ScriptError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
