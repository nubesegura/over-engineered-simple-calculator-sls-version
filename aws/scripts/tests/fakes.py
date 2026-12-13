"""Small in-memory stand-ins for the AWS clients and the command runner (no network)."""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from typing import Any

from botocore.exceptions import ClientError


def client_error(code: str, message: str = "boom", operation: str = "Op") -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": message}}, operation)


def completed(returncode: int = 0, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


class FakeRunner:
    """Records every command; an action may create files or fail the call."""

    def __init__(self) -> None:
        self.commands: list[list[str]] = []
        self.results: list[subprocess.CompletedProcess[str]] = []
        self.actions: list[Callable[[list[str]], None]] = []

    def __call__(self, command: list[str]) -> subprocess.CompletedProcess[str]:
        self.commands.append(command)
        for action in self.actions:
            action(command)
        return self.results.pop(0) if self.results else completed()


class FakeSsm:
    """get_parameter over a dict; a name in `errors` raises that error code instead."""

    def __init__(self, values: dict[str, str] | None = None, errors: dict[str, str] | None = None) -> None:
        self.values = values or {}
        self.errors = errors or {}
        self.calls: list[dict[str, Any]] = []

    def get_parameter(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        name = kwargs["Name"]
        if name in self.errors:
            raise client_error(self.errors[name], operation="GetParameter")
        if name not in self.values:
            raise client_error("ParameterNotFound", operation="GetParameter")
        return {"Parameter": {"Name": name, "Value": self.values[name]}}


class FakeCfn:
    """CloudFormation change sets: nested change set ids and their original templates."""

    def __init__(self) -> None:
        self.nested: list[tuple[str, str]] = []  # (logical id, nested change set id)
        self.templates: dict[str, Any] = {}  # nested change set id -> TemplateBody
        self.pages: int = 1
        self.deleted: list[dict[str, Any]] = []
        self.get_template_calls: list[dict[str, Any]] = []
        self.delete_error: str | None = None
        self.describe_calls: list[dict[str, Any]] = []

    def _record_describe(self, kwargs: dict[str, Any]) -> None:
        """DescribeChangeSet takes only these inputs; anything else is a ParamValidationError in boto3."""
        unknown = set(kwargs) - {"StackName", "ChangeSetName", "NextToken", "IncludePropertyValues"}
        if unknown:
            raise TypeError(f"unknown DescribeChangeSet parameters: {sorted(unknown)}")
        self.describe_calls.append(kwargs)

    def describe_change_set(self, **kwargs: Any) -> dict[str, Any]:
        self._record_describe(kwargs)
        changes = [
            {
                "Type": "Resource",
                "ResourceChange": {
                    "Action": "Modify",
                    "LogicalResourceId": logical,
                    "ResourceType": "AWS::CloudFormation::Stack",
                    "ChangeSetId": change_set_id,
                },
            }
            for logical, change_set_id in self.nested
        ]
        changes.append(
            {
                "Type": "Resource",
                "ResourceChange": {
                    "Action": "Modify",
                    "LogicalResourceId": "Something",
                    "ResourceType": "AWS::Lambda::Function",
                },
            }
        )
        size = max(1, -(-len(changes) // self.pages))
        token = kwargs.get("NextToken")
        start = int(token) if token else 0
        page: dict[str, Any] = {"Changes": changes[start : start + size]}
        if start + size < len(changes):
            page["NextToken"] = str(start + size)
        return page

    def get_template(self, **kwargs: Any) -> dict[str, Any]:
        self.get_template_calls.append(kwargs)
        return {"TemplateBody": self.templates[kwargs["ChangeSetName"]]}

    def delete_change_set(self, **kwargs: Any) -> dict[str, Any]:
        self.deleted.append(kwargs)
        if self.delete_error:
            raise client_error(self.delete_error, operation="DeleteChangeSet")
        return {}


class _Body:
    """The streaming body of an S3 object."""

    def __init__(self, data: bytes) -> None:
        self.data = data

    def read(self, amount: int | None = None) -> bytes:
        return self.data if amount is None else self.data[:amount]


class FakeS3:
    """get_object over a dict keyed by (bucket, key); an unknown key raises NoSuchKey."""

    def __init__(self, objects: dict[tuple[str, str], bytes] | None = None) -> None:
        self.objects = objects or {}
        self.calls: list[dict[str, Any]] = []
        self.error: str | None = None

    def get_object(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        if self.error:
            raise client_error(self.error, "arn:aws:s3:::secret-bucket-fake " + "9" * 12, "GetObject")
        key = (kwargs["Bucket"], kwargs["Key"])
        if key not in self.objects:
            raise client_error("NoSuchKey", operation="GetObject")
        return {"Body": _Body(self.objects[key])}


class FakeFactory:
    """Callable (service, region) -> client; remembers which clients were requested."""

    def __init__(self, **clients: Any) -> None:
        self.clients = clients
        self.requested: list[tuple[str, str]] = []

    def __call__(self, service: str, region: str) -> Any:
        self.requested.append((service, region))
        return self.clients[service]


class Output:
    """Collects the lines a script would print."""

    def __init__(self) -> None:
        self.lines: list[str] = []

    def __call__(self, line: str) -> None:
        self.lines.append(line)

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


def _stack_missing(name: str) -> ClientError:
    return client_error("ValidationError", f"Stack with id {name} does not exist", "DescribeStacks")


STACK_TYPE = "AWS::CloudFormation::Stack"


class FakeDeployCfn(FakeCfn):
    """A root stack that moves through statuses; every call is recorded in `calls`."""

    def __init__(self, status: str | None = None) -> None:
        super().__init__()
        self.status = status
        self.calls: list[str] = []
        self.kind = "UPDATE"
        self.cs_status = "CREATE_COMPLETE"
        self.cs_reason = ""
        self.cs_changes: dict[str, list[tuple[str, str, str, str]]] = {}
        self.final_status = "CREATE_COMPLETE"
        self.exec_result: str | None = None
        self.in_progress_polls = 1
        self.outputs: dict[str, str] = {}
        self.termination_protection = False
        self.stack_policy: str | None = None
        self.nested_policies: dict[str, str] = {}
        self.policy_error: dict[str, str] = {}
        self.protect_error: str | None = None
        self.nested_status: dict[str, str] = {}
        self.resources: list[dict[str, Any]] = []
        self.deleted_stacks: list[str] = []
        self.delete_status = "DELETE_COMPLETE"
        self.last_create: dict[str, Any] = {}
        self.executed: dict[str, Any] = {}
        self._polls = 0

    def describe_stacks(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append("describe_stacks")
        name = kwargs["StackName"]
        if name in self.nested_status:
            return {"Stacks": [{"StackName": name, "StackStatus": self.nested_status[name]}]}
        if self.status is None or self.status == "DELETE_COMPLETE":
            raise _stack_missing(name)
        status = self.status
        if status.endswith("_IN_PROGRESS") and self._polls >= self.in_progress_polls:
            self.status = status = self.final_status
        elif status.endswith("_IN_PROGRESS"):
            self._polls += 1
        stack: dict[str, Any] = {
            "StackName": name,
            "StackStatus": status,
            "EnableTerminationProtection": self.termination_protection,
            "Outputs": [{"OutputKey": k, "OutputValue": v} for k, v in self.outputs.items()],
        }
        return {"Stacks": [stack]}

    def create_change_set(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append("create_change_set")
        self.last_create = kwargs
        self.kind = kwargs["ChangeSetType"]
        if self.kind == "CREATE" and self.status is None:
            self.status = "REVIEW_IN_PROGRESS"
        return {"Id": "changeset-id", "StackId": "stack-id"}

    def describe_change_set(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append("describe_change_set")
        self._record_describe(kwargs)
        name = kwargs["ChangeSetName"]
        if name in self.cs_changes:
            changes = [
                {
                    "Type": "Resource",
                    "ResourceChange": {
                        "Action": action,
                        "LogicalResourceId": logical,
                        "ResourceType": kind,
                        "Replacement": replacement,
                    },
                }
                for action, logical, kind, replacement in self.cs_changes[name]
            ]
            return {"Status": "CREATE_COMPLETE", "Changes": changes}
        self.describe_calls.pop()
        page = super().describe_change_set(**kwargs)
        page["Status"] = self.cs_status
        page["StatusReason"] = self.cs_reason
        return page

    def delete_change_set(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append("delete_change_set")
        return super().delete_change_set(**kwargs)

    def execute_change_set(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append("execute_change_set")
        self.executed = kwargs
        self.status = "CREATE_IN_PROGRESS" if self.kind == "CREATE" else "UPDATE_IN_PROGRESS"
        self.final_status = self.exec_result or ("CREATE_COMPLETE" if self.kind == "CREATE" else "UPDATE_COMPLETE")
        self._polls = 0
        return {}

    def delete_stack(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append("delete_stack")
        self.deleted_stacks.append(kwargs["StackName"])
        self.status = "DELETE_IN_PROGRESS"
        self.final_status = self.delete_status
        self._polls = 0
        return {}

    def list_stack_resources(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append("list_stack_resources")
        return {"StackResourceSummaries": self.resources}

    def describe_stack_resource(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append("describe_stack_resource")
        return {"StackResourceDetail": {"PhysicalResourceId": "nested-app-stack"}}

    def update_termination_protection(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append("update_termination_protection")
        if self.protect_error:
            raise client_error(self.protect_error, operation="UpdateTerminationProtection")
        self.termination_protection = bool(kwargs["EnableTerminationProtection"])
        return {}

    def set_stack_policy(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append("set_stack_policy")
        name = kwargs["StackName"]
        if name in self.policy_error:
            raise client_error(self.policy_error[name], operation="SetStackPolicy")
        if name in self.nested_names:
            self.nested_policies[name] = kwargs["StackPolicyBody"]
        else:
            self.stack_policy = kwargs["StackPolicyBody"]
        return {}

    def get_stack_policy(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append("get_stack_policy")
        name = kwargs["StackName"]
        body = self.nested_policies.get(name) if name in self.nested_names else self.stack_policy
        return {"StackPolicyBody": body} if body else {}

    @property
    def nested_names(self) -> set[str]:
        """Physical ids of the nested stacks in `resources`."""
        return {str(r["PhysicalResourceId"]) for r in self.resources if r.get("ResourceType") == STACK_TYPE}

    def writes(self) -> list[str]:
        """The recorded calls that change something."""
        read_only = {"describe_stacks", "describe_change_set", "list_stack_resources", "describe_stack_resource"}
        return [call for call in self.calls if call not in read_only and call != "get_stack_policy"]


class PassThroughGuardForTests:
    """Stands in for the change set guard in tests: records the call and accepts every change set."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def __call__(self, cfn: Any, *, stack_name: str, change_set_name: str) -> None:
        self.calls.append((stack_name, change_set_name))


class FakeLambda:
    """get_function_configuration over a dict keyed by (function, qualifier); same config unless changed."""

    def __init__(self, functions: list[str]) -> None:
        self.base: dict[str, Any] = {
            "Environment": {"Variables": {"A": "1"}},
            "TracingConfig": {"Mode": "PassThrough"},
            "Layers": [{"Arn": "layer-arn-fake"}],
            "Timeout": 5,
            "Handler": "handler.handler",
            "MemorySize": 128,
            "Runtime": "python3.14",
            "Architectures": ["arm64"],
            "LoggingConfig": {"LogFormat": "JSON"},
            "FunctionName": "ignored",
        }
        self.functions = functions
        self.overrides: dict[tuple[str, str | None], dict[str, Any]] = {}
        self.calls: list[tuple[str, str | None]] = []

    def get_function_configuration(self, **kwargs: Any) -> dict[str, Any]:
        key = (kwargs["FunctionName"], kwargs.get("Qualifier"))
        self.calls.append(key)
        return {**self.base, **self.overrides.get(key, {})}


class FakeWaf:
    """get_web_acl_for_resource: the ACL ARN attached to every resource, or none."""

    def __init__(self, attached: str | None = None, error: str | None = None) -> None:
        self.attached = attached
        self.error = error
        self.calls: list[str] = []

    def get_web_acl_for_resource(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs["ResourceArn"])
        if self.error:
            raise client_error(self.error, operation="GetWebACLForResource")
        return {"WebACL": {"ARN": self.attached}} if self.attached else {}
