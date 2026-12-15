"""Tests of the custom-domain smoke test with a fake curl runner; no network."""

from __future__ import annotations

import sys
import time
from collections.abc import Sequence
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import smoke_test as st

DOMAIN = "api.dev.example.org"
REGIONAL = "d-abc123.execute-api.us-east-2.amazonaws.com"
ORIGIN = "https://app.example.org"


def ok_post() -> st.CurlResult:
    return st.CurlResult(0, "HTTP/2 401\r\ncontent-type: application/json\r\n\r\n", "")


def ok_options() -> st.CurlResult:
    return st.CurlResult(0, f"HTTP/2 204\r\nAccess-Control-Allow-Origin: {ORIGIN}\r\n\r\n", "")


class FakeRunner:
    """Answers each call from a script of results, in order; the last one repeats."""

    def __init__(self, script: list[st.CurlResult]) -> None:
        self.script = script
        self.calls: list[list[str]] = []

    def __call__(self, args: Sequence[str]) -> st.CurlResult:
        self.calls.append(list(args))
        index = min(len(self.calls) - 1, len(self.script) - 1)
        return self.script[index]


class FakeSleep:
    def __init__(self) -> None:
        self.delays: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)


def run(runner: FakeRunner, sleep: FakeSleep, tries: int = 10) -> None:
    st.run_smoke_test(DOMAIN, REGIONAL, ORIGIN, runner=runner, sleep=sleep, tries=tries, interval=15)


def test_passes_on_401_and_cors_header() -> None:
    runner, sleep = FakeRunner([ok_post(), ok_options()]), FakeSleep()
    run(runner, sleep)
    assert len(runner.calls) == 2
    assert sleep.delays == []


def test_command_uses_connect_to_and_custom_domain_url() -> None:
    runner = FakeRunner([ok_post(), ok_options()])
    run(runner, FakeSleep())
    post, options = runner.calls
    assert post[post.index("--connect-to") + 1] == f"{DOMAIN}:443:{REGIONAL}:443"
    assert post[-1].startswith(f"https://{DOMAIN}/")
    assert post[post.index("--request") + 1] == "POST"
    assert options[options.index("--request") + 1] == "OPTIONS"
    assert "--insecure" not in post


def test_status_403_fails_with_its_meaning() -> None:
    runner = FakeRunner([st.CurlResult(0, "HTTP/2 403\r\n\r\n", "")])
    with pytest.raises(st.SmokeTestError, match="mapping or WAF"):
        run(runner, FakeSleep(), tries=2)


def test_other_status_is_not_accepted() -> None:
    runner = FakeRunner([st.CurlResult(0, "HTTP/2 200\r\n\r\n", "")])
    with pytest.raises(st.SmokeTestError, match="expected exactly 401"):
        run(runner, FakeSleep(), tries=1)


def test_tls_error_fails_with_its_meaning() -> None:
    runner = FakeRunner([st.CurlResult(60, "", "certificate problem")])
    with pytest.raises(st.SmokeTestError, match="TLS error.*certificate"):
        run(runner, FakeSleep(), tries=1)


def test_retries_then_passes() -> None:
    script = [
        st.CurlResult(0, "HTTP/2 403\r\n\r\n", ""),
        st.CurlResult(7, "", "refused"),
        ok_post(),
        ok_options(),
    ]
    runner, sleep = FakeRunner(script), FakeSleep()
    run(runner, sleep)
    assert len(runner.calls) == 4
    assert sleep.delays == [15, 15]


def test_times_out_after_all_tries() -> None:
    runner, sleep = FakeRunner([st.CurlResult(28, "", "timeout")]), FakeSleep()
    with pytest.raises(st.SmokeTestError, match="after 10 tries.*timed out"):
        run(runner, sleep)
    assert len(runner.calls) == 10
    assert sleep.delays == [15] * 9


@pytest.mark.parametrize("bad", ["", "  ", "None", "none", None, "https://x.example.org", "a b"])
def test_invalid_domain_fails_at_once(bad: str | None) -> None:
    runner, sleep = FakeRunner([ok_post()]), FakeSleep()
    with pytest.raises(st.SmokeTestError, match="API domain name"):
        st.run_smoke_test(bad, REGIONAL, ORIGIN, runner=runner, sleep=sleep)
    assert runner.calls == []
    assert sleep.delays == []


def test_invalid_regional_domain_fails_at_once() -> None:
    runner = FakeRunner([ok_post()])
    with pytest.raises(st.SmokeTestError, match="regional domain name"):
        st.run_smoke_test(DOMAIN, "None", ORIGIN, runner=runner, sleep=FakeSleep())
    assert runner.calls == []


def test_missing_cors_header_fails() -> None:
    runner = FakeRunner([ok_post(), st.CurlResult(0, "HTTP/2 204\r\n\r\n", "")])
    with pytest.raises(st.SmokeTestError, match="CORS allow-origin"):
        run(runner, FakeSleep(), tries=1)


def test_options_non_2xx_fails() -> None:
    runner = FakeRunner([ok_post(), st.CurlResult(0, "HTTP/2 403\r\n\r\n", "")])
    with pytest.raises(st.SmokeTestError, match="expected 2xx"):
        run(runner, FakeSleep(), tries=1)


def test_response_without_status_fails() -> None:
    with pytest.raises(st.SmokeTestError, match="no HTTP status"):
        st.parse_response(st.CurlResult(0, "garbage", ""))


def test_main_exit_codes(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    base = ["--domain", DOMAIN, "--regional-domain", REGIONAL, "--interval", "0"]
    monkeypatch.setattr(st, "run_curl", FakeRunner([ok_post(), ok_options()]))
    monkeypatch.setattr(time, "sleep", lambda _: None)
    assert st.main(base) == 0
    monkeypatch.setattr(st, "run_curl", FakeRunner([st.CurlResult(7, "", "")]))
    assert st.main([*base, "--tries", "2"]) == 1
    assert st.main([*base, "--tries", "0"]) == 2
    assert "FAIL" in capsys.readouterr().err
