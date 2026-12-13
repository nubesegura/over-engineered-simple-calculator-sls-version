"""Smoke test of the API through its custom domain, without depending on public DNS.

curl connects to the regional endpoint (``--connect-to``) while SNI and Host stay the custom domain:

1. An unauthenticated POST must answer exactly 401. A 403 means a missing base path mapping or a WAF block;
   a TLS error means a wrong certificate.
2. An OPTIONS request without a token must answer 2xx with the CORS allow-origin header.

Usage: python smoke_test.py --domain <ApiDomainName> --regional-domain <ApiRegionalDomainName>
       [--origin https://example.org] [--tries 10] [--interval 15]
Exit code 0 when both checks pass within the tries, 1 when they do not, 2 on invalid input.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

POST_PATH = "/api/sls/v1/add"
DEFAULT_TRIES = 10
DEFAULT_INTERVAL_SECONDS = 15
CURL_TIMEOUT_SECONDS = 10
CORS_HEADER = "access-control-allow-origin"

TLS_EXIT_CODES = {35, 51, 53, 54, 58, 59, 60, 64, 66, 77, 80, 82, 83, 90, 91}
CURL_MEANINGS = {
    6: "domain does not resolve",
    7: "connection refused",
    28: "request timed out",
}


@dataclass(frozen=True)
class CurlResult:
    """Outcome of one curl run."""

    returncode: int
    stdout: str
    stderr: str


Runner = Callable[[Sequence[str]], CurlResult]
Sleeper = Callable[[float], None]


# Standalone by design: the smoke test runs from the workflow with no AWS client and no other script, so it keeps
# its own error type and runner instead of importing `iac_common` (which loads boto3).
class SmokeTestError(Exception):
    """Raised when the smoke test cannot pass; the message states the meaning of the failure."""


def run_curl(args: Sequence[str]) -> CurlResult:
    """Run curl without a shell and capture its output."""
    try:
        completed = subprocess.run(
            list(args), capture_output=True, text=True, check=False, timeout=CURL_TIMEOUT_SECONDS + 5
        )
    except subprocess.TimeoutExpired as exc:
        raise SmokeTestError("curl did not finish in time") from exc
    except OSError as exc:
        raise SmokeTestError(f"curl could not be run ({type(exc).__name__})") from exc
    return CurlResult(completed.returncode, completed.stdout, completed.stderr)


def validate_name(label: str, value: str | None) -> str:
    """Return a usable host name or fail at once for an empty or ``None`` value."""
    cleaned = (value or "").strip()
    if not cleaned or cleaned.lower() == "none" or any(c in cleaned for c in "/: \t"):
        raise SmokeTestError(f"{label} is empty, 'None' or not a bare host name")
    return cleaned


def build_command(domain: str, regional_domain: str, method: str, extra: Sequence[str] = ()) -> list[str]:
    """Build the curl command: connect to the regional endpoint, SNI and Host = custom domain."""
    return [
        "curl",
        "--silent",
        "--show-error",
        "--max-time",
        str(CURL_TIMEOUT_SECONDS),
        "--connect-to",
        f"{domain}:443:{regional_domain}:443",
        "--request",
        method,
        "--dump-header",
        "-",
        "--output",
        "/dev/null",
        *extra,
        f"https://{domain}{POST_PATH}",
    ]


def parse_response(result: CurlResult) -> tuple[int, dict[str, str]]:
    """Return the status code and lower-cased headers, or raise with the meaning of a curl error."""
    if result.returncode != 0:
        if result.returncode in TLS_EXIT_CODES:
            raise SmokeTestError(f"TLS error (curl exit {result.returncode}): wrong or untrusted certificate")
        meaning = CURL_MEANINGS.get(result.returncode, "curl failed")
        raise SmokeTestError(f"{meaning} (curl exit {result.returncode})")
    status = 0
    headers: dict[str, str] = {}
    for line in result.stdout.splitlines():
        if line.startswith("HTTP/"):
            parts = line.split()
            status = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
            headers = {}
        elif ":" in line:
            name, _, value = line.partition(":")
            headers[name.strip().lower()] = value.strip()
    if status == 0:
        raise SmokeTestError("no HTTP status in the response")
    return status, headers


def check_unauthenticated_post(domain: str, regional_domain: str, runner: Runner) -> None:
    """The POST without a token must answer exactly 401."""
    extra = ["--header", "Content-Type: application/json", "--data", '{"a":1,"b":2}']
    status, _ = parse_response(runner(build_command(domain, regional_domain, "POST", extra)))
    if status == 403:
        raise SmokeTestError("POST answered 403: missing base path mapping or WAF block")
    if status != 401:
        raise SmokeTestError(f"POST answered {status}, expected exactly 401")


def check_cors_preflight(domain: str, regional_domain: str, origin: str, runner: Runner) -> None:
    """The OPTIONS without a token must answer 2xx with the CORS allow-origin header."""
    extra = [
        "--header",
        f"Origin: {origin}",
        "--header",
        "Access-Control-Request-Method: POST",
    ]
    status, headers = parse_response(runner(build_command(domain, regional_domain, "OPTIONS", extra)))
    if not 200 <= status < 300:
        raise SmokeTestError(f"OPTIONS answered {status}, expected 2xx")
    if not headers.get(CORS_HEADER):
        raise SmokeTestError("OPTIONS answered without the CORS allow-origin header")


def run_smoke_test(
    domain: str | None,
    regional_domain: str | None,
    origin: str,
    runner: Runner | None = None,
    sleep: Sleeper | None = None,
    tries: int = DEFAULT_TRIES,
    interval: float = DEFAULT_INTERVAL_SECONDS,
) -> None:
    """Run both checks up to ``tries`` times; raise with the last failure when none succeeds."""
    host = validate_name("API domain name", domain)
    target = validate_name("API regional domain name", regional_domain)
    run_command = runner or run_curl
    wait = sleep or time.sleep
    last_error = "no attempt made"
    for attempt in range(1, tries + 1):
        try:
            check_unauthenticated_post(host, target, run_command)
            check_cors_preflight(host, target, origin, run_command)
        except SmokeTestError as error:
            last_error = str(error)
            print(f"attempt {attempt}/{tries} failed: {last_error}")
            if attempt < tries:
                wait(interval)
        else:
            print(f"attempt {attempt}/{tries} passed: POST 401 and OPTIONS 2xx with CORS header on {host}")
            return
    raise SmokeTestError(f"smoke test failed after {tries} tries: {last_error}")


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint."""
    parser = argparse.ArgumentParser(description="Smoke test of the API custom domain")
    parser.add_argument("--domain", required=True, help="ApiDomainName")
    parser.add_argument("--regional-domain", required=True, help="ApiRegionalDomainName")
    parser.add_argument("--origin", default="https://example.org", help="Origin header of the preflight")
    parser.add_argument("--tries", type=int, default=DEFAULT_TRIES)
    parser.add_argument("--interval", type=float, default=DEFAULT_INTERVAL_SECONDS)
    args = parser.parse_args(argv)
    if args.tries < 1:
        print("--tries must be at least 1", file=sys.stderr)
        return 2
    try:
        run_smoke_test(args.domain, args.regional_domain, args.origin, tries=args.tries, interval=args.interval)
    except SmokeTestError as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: unexpected {type(exc).__name__} in the smoke test", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
