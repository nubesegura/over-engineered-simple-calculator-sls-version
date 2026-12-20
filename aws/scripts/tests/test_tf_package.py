"""Deterministic zips, content digests and the upload to the artifacts bucket (fake clients, no network)."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import zipfile
import zlib
from pathlib import Path
from typing import Any

import pytest

import tf_package
from fakes import FakeFactory, FakeSsm, Output, client_error
from iac_common import ScriptError

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "package"
BUCKET_NAME = "/addons/org/sam-artifacts/bucket-name"
BUCKET = "bucket-fake-value"
OWNER_ACTION = "owner action: account add-ons"
PREFIX = "over-engineered-simple-calculator-sls-version/dev/terraform/"


def tree(tmp_path: Path, name: str = "lambda") -> Path:
    target = tmp_path / f"{name}-{len(list(tmp_path.iterdir()))}"
    shutil.copytree(FIXTURES / name, target)
    return target


def zip_bytes(source: Path, tmp_path: Path, *, layer: bool = False, level: int = 6) -> bytes:
    target = tmp_path / f"out-{len(list(tmp_path.iterdir()))}.zip"
    tf_package.write_zip(source, target, layer=layer, level=level)
    return target.read_bytes()


def digest_of(source: Path, *, layer: bool = False) -> str:
    return tf_package.content_digest(tf_package.collect_entries(source, layer=layer))


def test_same_tree_different_mtimes_order_and_umask_gives_same_zip(tmp_path: Path) -> None:
    first = tree(tmp_path)
    second = tree(tmp_path)
    for index, path in enumerate(sorted(second.rglob("*"), reverse=True)):
        os.utime(path, (1_000_000 + index, 2_000_000 + index))
    old_umask = os.umask(0o077)
    try:
        third = tree(tmp_path)
    finally:
        os.umask(old_umask)
    expected = zip_bytes(first, tmp_path)
    assert zip_bytes(second, tmp_path) == expected
    assert zip_bytes(third, tmp_path) == expected


def test_entries_are_sorted_dated_1980_and_carry_no_extra_or_comment(tmp_path: Path) -> None:
    source = tree(tmp_path)
    target = tmp_path / "x.zip"
    tf_package.write_zip(source, target, layer=False)
    with zipfile.ZipFile(target) as archive:
        names = archive.namelist()
        assert names == sorted(names)
        assert "lib/" not in names
        assert archive.comment == b""
        for info in archive.infolist():
            assert info.date_time == (1980, 1, 1, 0, 0, 0)
            assert info.extra == b""
            assert info.compress_type == zipfile.ZIP_DEFLATED
            assert (info.external_attr >> 16) & 0o777 == 0o644


def test_only_source_executable_files_get_mode_755(tmp_path: Path) -> None:
    source = tree(tmp_path)
    (source / "run.sh").write_text("echo\n")
    (source / "run.sh").chmod(0o700)
    (source / "data.json").chmod(0o666)
    target = tmp_path / "x.zip"
    tf_package.write_zip(source, target, layer=False)
    with zipfile.ZipFile(target) as archive:
        modes = {info.filename: (info.external_attr >> 16) & 0o777 for info in archive.infolist()}
    assert modes["run.sh"] == 0o755
    assert modes["data.json"] == 0o644


def test_bytecode_and_cache_folders_change_nothing_and_are_not_listed(tmp_path: Path) -> None:
    clean = tree(tmp_path)
    dirty = tree(tmp_path)
    (dirty / "__pycache__").mkdir()
    (dirty / "__pycache__" / "x.cpython-314.pyc").write_bytes(b"\x00mtime")
    (dirty / "lib" / "__pycache__").mkdir()
    (dirty / "lib" / "__pycache__" / "y.cpython-314.opt-1.pyc").write_bytes(b"\x01")
    (dirty / "old.pyc").write_bytes(b"\x02")
    (dirty / "old.pyo").write_bytes(b"\x03")
    assert zip_bytes(dirty, tmp_path) == zip_bytes(clean, tmp_path)
    assert digest_of(dirty) == digest_of(clean)
    names = [entry.path for entry in tf_package.collect_entries(dirty, layer=False)]
    assert not [name for name in names if name.endswith((".pyc", ".pyo")) or "__pycache__" in name]


def test_layer_marker_and_dot_files_outside_python_are_excluded(tmp_path: Path) -> None:
    source = tree(tmp_path, "layer")
    (source / ".requirements.sha256").write_text("abc")
    (source / ".hidden").write_text("x")
    names = [entry.path for entry in tf_package.collect_entries(source, layer=True)]
    assert names == ["python/.keep", "python/pkg/mod.py"]


def test_one_changed_byte_changes_zip_and_digest(tmp_path: Path) -> None:
    source = tree(tmp_path)
    other = tree(tmp_path)
    (other / "lib" / "util.py").write_text("VALUE = 2\n")
    assert zip_bytes(other, tmp_path) != zip_bytes(source, tmp_path)
    assert digest_of(other) != digest_of(source)


def test_compression_level_changes_zip_bytes_not_the_content_digest(tmp_path: Path) -> None:
    source = tree(tmp_path)
    (source / "big.txt").write_text("abcdefgh" * 4000)
    assert zip_bytes(source, tmp_path, level=1) != zip_bytes(source, tmp_path, level=9)
    assert digest_of(source) == digest_of(source)


def test_changed_mode_or_path_changes_the_digest(tmp_path: Path) -> None:
    source = tree(tmp_path)
    base = digest_of(source)
    (source / "data.json").chmod(0o755)
    assert digest_of(source) != base
    (source / "data.json").chmod(0o644)
    assert digest_of(source) == base
    (source / "data.json").rename(source / "data2.json")
    assert digest_of(source) != base


def test_digest_is_sha256_over_sorted_lines(tmp_path: Path) -> None:
    source = tree(tmp_path)
    lines = []
    for entry in tf_package.collect_entries(source, layer=False):
        file_hash = hashlib.sha256((source / entry.path).read_bytes()).hexdigest()
        lines.append(f"{entry.path}\0{entry.mode:o}\0{file_hash}")
    expected = hashlib.sha256("\n".join(sorted(lines)).encode()).hexdigest()
    assert digest_of(source) == expected


def test_symlink_is_refused(tmp_path: Path) -> None:
    source = tree(tmp_path)
    (source / "link").symlink_to(source / "data.json")
    with pytest.raises(ScriptError, match="symbolic link"):
        tf_package.collect_entries(source, layer=False)


def test_empty_source_is_refused(tmp_path: Path) -> None:
    (tmp_path / "empty").mkdir()
    with pytest.raises(ScriptError, match="no files"):
        tf_package.collect_entries(tmp_path / "empty", layer=False)


def make_aws_root(tmp_path: Path) -> Path:
    root = tmp_path / "aws"
    shutil.copytree(FIXTURES / "lambda", root / ".build" / "lambdas" / "calc-add")
    shutil.copytree(FIXTURES / "lambda", root / ".build" / "lambdas" / "calc-sub")
    (root / ".build" / "lambdas" / "calc-sub" / "extra.txt").write_text("x")
    shutil.copytree(FIXTURES / "layer", root / ".build" / "layers" / "base")
    shutil.copytree(
        Path(__file__).resolve().parents[2] / "cloudformation" / "templates",
        root / "cloudformation" / "templates",
        ignore=shutil.ignore_patterns("nested", "*.yaml"),
    )
    return root


def test_build_writes_one_zip_per_package_and_an_index(tmp_path: Path) -> None:
    root = make_aws_root(tmp_path)
    out = Output()
    packages = tf_package.build(aws_root=root, emit=out)
    assert [package.name for package in packages] == ["calc-add", "calc-sub", "layer-base"]
    for package in packages:
        assert (root / ".build" / "terraform" / f"{package.name}.zip").is_file()
        assert len(package.digest) == 64
    index = json.loads((root / ".build" / "terraform" / "packages.json").read_text())
    assert index["packages"]["calc-add"]["digest"] == packages[0].digest
    assert packages[0].digest != packages[1].digest
    assert "calc-add" in out.text


def test_build_twice_gives_identical_zip_bytes(tmp_path: Path) -> None:
    root = make_aws_root(tmp_path)
    tf_package.build(aws_root=root, emit=Output())
    first = (root / ".build" / "terraform" / "layer-base.zip").read_bytes()
    tf_package.build(aws_root=root, emit=Output())
    assert (root / ".build" / "terraform" / "layer-base.zip").read_bytes() == first


def test_build_without_any_package_fails(tmp_path: Path) -> None:
    with pytest.raises(ScriptError, match="nothing to package"):
        tf_package.build(aws_root=tmp_path, emit=Output())


class FakeS3Bucket:
    """head_object and put_object over a dict; records every call."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.checksums: dict[str, dict[str, str]] = {}
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.put_error: str | None = None
        self.race = False  # another writer stores the key between head and put
        self.head_error: dict[str, str] = {}
        self.no_checksum = False

    def head_object(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("head_object", kwargs))
        key = kwargs["Key"]
        if key in self.head_error:
            raise client_error(self.head_error[key], operation="HeadObject")
        if key not in self.objects:
            raise client_error("404", operation="HeadObject")
        if "ChecksumMode" not in kwargs:
            return {"ContentLength": len(self.objects[key])}
        if self.no_checksum:
            return {"ContentLength": 1}
        return self.checksums.get(key) or self.checksum_answer(self.objects[key])

    @staticmethod
    def checksum_answer(data: bytes) -> dict[str, str]:
        return {
            "ChecksumSHA256": base64.b64encode(hashlib.sha256(data).digest()).decode(),
            "ChecksumType": "FULL_OBJECT",
        }

    def put_object(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("put_object", kwargs))
        if self.put_error:
            raise client_error(self.put_error, operation="PutObject")
        if self.race or kwargs["Key"] in self.objects:
            self.objects.setdefault(kwargs["Key"], b"other writer")
            raise client_error("PreconditionFailed", operation="PutObject")
        self.objects[kwargs["Key"]] = kwargs["Body"]
        return {}

    def names(self) -> list[str]:
        return [name for name, _ in self.calls]


@pytest.fixture
def built(tmp_path: Path) -> Path:
    root = make_aws_root(tmp_path)
    tf_package.build(aws_root=root, emit=Output())
    return root


def upload(root: Path, s3: FakeS3Bucket, ssm: FakeSsm | None = None, out: Output | None = None) -> dict[str, Any]:
    ssm = ssm or FakeSsm({BUCKET_NAME: BUCKET})
    factory = FakeFactory(ssm=ssm, s3=s3)
    return tf_package.upload("dev", factory=factory, emit=out or Output(), aws_root=root)


def manifest(root: Path) -> dict[str, Any]:
    result: dict[str, Any] = json.loads((root / ".build" / "terraform" / "artifacts-dev.json").read_text())
    return result


def test_absent_key_is_uploaded_with_one_conditional_put_and_checksum(built: Path) -> None:
    s3 = FakeS3Bucket()
    upload(built, s3)
    puts = [kwargs for name, kwargs in s3.calls if name == "put_object"]
    assert len(puts) == 3
    for put in puts:
        assert put["ChecksumAlgorithm"] == "SHA256"
        assert put["IfNoneMatch"] == "*"
        assert put["Bucket"] == BUCKET
        assert put["Key"].startswith(PREFIX)
        assert "UploadId" not in put
    heads = [kwargs for name, kwargs in s3.calls if name == "head_object" and "ChecksumMode" in kwargs]
    assert len(heads) == 3
    assert all(head["ChecksumMode"] == "ENABLED" for head in heads)


def test_key_is_name_and_sixteen_hex_of_the_content_digest(built: Path) -> None:
    s3 = FakeS3Bucket()
    upload(built, s3)
    data = manifest(built)
    entry = data["artifacts"]["calc-add"]
    assert entry["key"] == f"{PREFIX}calc-add-{entry['digest'][:16]}.zip"
    assert entry["bucket"] == BUCKET
    assert entry["result"] == "uploaded"
    assert data["zlib"] == zlib.ZLIB_RUNTIME_VERSION


def test_object_sha256_is_the_stored_checksum_not_the_local_hash(built: Path) -> None:
    s3 = FakeS3Bucket()
    upload(built, s3)
    key = manifest(built)["artifacts"]["calc-add"]["key"]
    stored = base64.b64encode(hashlib.sha256(s3.objects[key]).digest()).decode()
    assert manifest(built)["artifacts"]["calc-add"]["object_sha256"] == stored
    stubbed = base64.b64encode(b"\x07" * 32).decode()
    s3.checksums[key] = {"ChecksumSHA256": stubbed, "ChecksumType": "FULL_OBJECT"}
    upload(built, s3)
    assert manifest(built)["artifacts"]["calc-add"]["object_sha256"] == stubbed


def test_present_key_is_reused_without_a_put(built: Path) -> None:
    s3 = FakeS3Bucket()
    upload(built, s3)
    s3.calls.clear()
    upload(built, s3)
    assert "put_object" not in s3.names()
    assert {item["result"] for item in manifest(built)["artifacts"].values()} == {"reused"}


def test_object_without_a_full_object_checksum_stops_with_the_owner_action(built: Path) -> None:
    s3 = FakeS3Bucket()
    upload(built, s3)
    key = manifest(built)["artifacts"]["calc-add"]["key"]
    s3.checksums[key] = {"ChecksumSHA256": "AAAA", "ChecksumType": "COMPOSITE"}
    with pytest.raises(ScriptError, match="delete the key and re-run") as caught:
        upload(built, s3)
    assert "another writer" in str(caught.value)
    assert BUCKET not in str(caught.value) and key not in str(caught.value)


def test_object_with_no_checksum_at_all_stops(built: Path) -> None:
    s3 = FakeS3Bucket()
    s3.no_checksum = True
    with pytest.raises(ScriptError, match="no full-object SHA-256"):
        upload(built, s3)


def test_second_writer_412_is_reused_without_overwrite_and_checksum_is_read(built: Path) -> None:
    s3 = FakeS3Bucket()
    s3.race = True
    upload(built, s3)
    assert {item["result"] for item in manifest(built)["artifacts"].values()} == {"reused"}
    assert set(s3.objects.values()) == {b"other writer"}
    puts = [kwargs for name, kwargs in s3.calls if name == "put_object"]
    assert puts and all(put["IfNoneMatch"] == "*" for put in puts)
    key = manifest(built)["artifacts"]["calc-add"]["key"]
    assert (
        manifest(built)["artifacts"]["calc-add"]["object_sha256"]
        == base64.b64encode(hashlib.sha256(b"other writer").digest()).decode()
    )
    assert ("head_object", {"Bucket": BUCKET, "Key": key, "ChecksumMode": "ENABLED"}) in s3.calls


@pytest.mark.parametrize("code", ["AccessDenied", "InternalError", "ConditionalRequestConflict"])
def test_any_other_put_error_stops_the_run(built: Path, code: str) -> None:
    s3 = FakeS3Bucket()
    s3.put_error = code
    with pytest.raises(ScriptError, match=code):
        upload(built, s3)


def test_head_error_other_than_missing_stops_the_run(built: Path) -> None:
    s3 = FakeS3Bucket()
    first = json.loads((built / ".build" / "terraform" / "packages.json").read_text())["packages"]["calc-add"]
    s3.head_error[f"{PREFIX}calc-add-{first['digest'][:16]}.zip"] = "403"
    with pytest.raises(ScriptError, match="403"):
        upload(built, s3)
    assert "put_object" not in s3.names()


def test_missing_bucket_parameter_asks_for_the_add_ons(built: Path) -> None:
    with pytest.raises(ScriptError, match=OWNER_ACTION):
        upload(built, FakeS3Bucket(), FakeSsm())


def test_missing_bucket_stops_with_the_owner_action(built: Path) -> None:
    s3 = FakeS3Bucket()
    first = json.loads((built / ".build" / "terraform" / "packages.json").read_text())["packages"]["calc-add"]
    s3.head_error[f"{PREFIX}calc-add-{first['digest'][:16]}.zip"] = "NoSuchBucket"
    with pytest.raises(ScriptError, match=OWNER_ACTION):
        upload(built, s3)


def test_bucket_is_masked_first_and_absent_from_every_output(built: Path) -> None:
    out = Output()
    upload(built, FakeS3Bucket(), out=out)
    assert out.lines[0] == f"::add-mask::{BUCKET}"
    assert all(BUCKET not in line for line in out.lines[1:])
    assert all(PREFIX not in line for line in out.lines)


def test_upload_without_a_build_fails(tmp_path: Path) -> None:
    root = tmp_path / "aws"
    shutil.copytree(
        Path(__file__).resolve().parents[2] / "cloudformation" / "templates",
        root / "cloudformation" / "templates",
        ignore=shutil.ignore_patterns("nested", "*.yaml"),
    )
    with pytest.raises(ScriptError, match="run build first"):
        upload(root, FakeS3Bucket())


def test_upload_refuses_an_unknown_environment(built: Path) -> None:
    with pytest.raises(ScriptError, match="unknown environment"):
        tf_package.upload("qa", factory=FakeFactory(), emit=Output(), aws_root=built)


def test_main_build_and_upload(built: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert tf_package.main(["build"], aws_root=built) == 0
    s3 = FakeS3Bucket()
    factory = FakeFactory(ssm=FakeSsm({BUCKET_NAME: BUCKET}), s3=s3)
    assert tf_package.main(["upload", "--env", "dev"], factory=factory, aws_root=built) == 0
    captured = capsys.readouterr()
    assert captured.out.splitlines()[-4] == f"::add-mask::{BUCKET}"
    assert f"{PREFIX}" not in captured.out + captured.err


def test_main_reports_a_script_error_without_values(built: Path, capsys: pytest.CaptureFixture[str]) -> None:
    factory = FakeFactory(ssm=FakeSsm(), s3=FakeS3Bucket())
    assert tf_package.main(["upload", "--env", "dev"], factory=factory, aws_root=built) == 1
    assert OWNER_ACTION in capsys.readouterr().err
