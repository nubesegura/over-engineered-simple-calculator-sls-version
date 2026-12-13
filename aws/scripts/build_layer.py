"""Builds a Lambda layer (Python 3.14 / arm64) from a requirements file.

It downloads prebuilt Linux aarch64 wheels, so it works from Windows, macOS or Linux
x86 without Docker. Terragrunt runs it (before_hook) in the `services/layers` unit.
Usage:

    python aws/scripts/build_layer.py base aws/src/requirements.txt
"""

import argparse
import hashlib
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

AWS_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = AWS_ROOT.parent
LAYERS_DIR = AWS_ROOT / ".build" / "layers"
MARKER_NAME = ".requirements.sha256"

# Must match the Lambda runtime (modules/lambda-service) and the layer's
# compatible_runtimes (modules/lambda-layer).
PYTHON_VERSION = "3.14"


class BuildError(Exception):
    """The layer could not be built; the message names the step and never the command line."""


def build(name: str, requirements: Path) -> Path:
    layer_dir = LAYERS_DIR / name
    marker = layer_dir / MARKER_NAME
    # The Python version is part of the digest: changing the runtime rebuilds the layer.
    digest = hashlib.sha256(PYTHON_VERSION.encode() + requirements.read_bytes()).hexdigest()

    # Unchanged requirements and runtime: no rebuild (the zip hash stays the same).
    if marker.is_file() and marker.read_text() == digest:
        print(f"Layer '{name}' is up to date: {layer_dir}")
        return layer_dir

    shutil.rmtree(layer_dir, ignore_errors=True)
    command = [
        sys.executable,
        "-m",
        "pip",
        "install",
        "--requirement",
        str(requirements),
        # Lambda adds <layer>/python to sys.path.
        "--target",
        str(layer_dir / "python"),
        # The python3.14 runtime runs on Amazon Linux 2023 (glibc 2.34), compatible
        # with manylinux_2_28 and manylinux2014 wheels.
        "--platform",
        "manylinux_2_28_aarch64",
        "--platform",
        "manylinux2014_aarch64",
        "--implementation",
        "cp",
        "--python-version",
        PYTHON_VERSION,
        "--only-binary=:all:",
        "--no-deps",  # The requirements file pins the whole tree: nothing implicit.
        "--no-compile",
        "--quiet",
    ]
    try:
        subprocess.run(command, check=True)
    except subprocess.CalledProcessError as exc:
        raise BuildError(f"pip install failed for layer '{name}' (exit code {exc.returncode})") from exc
    # The marker lives outside python/ and is excluded from the zip (modules/lambda-layer).
    marker.write_text(digest)
    print(f"Layer '{name}' built: {layer_dir}")
    return layer_dir


def resolve_requirements(path: Path) -> Path:
    """The requirements file: absolute, or relative to the repository root, or to `aws/`."""
    if path.is_absolute():
        return path
    for root in (REPO_ROOT, AWS_ROOT):
        if (root / path).is_file():
            return root / path
    return REPO_ROOT / path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("name", help="Layer name (directory under .build/layers)")
    parser.add_argument("requirements", type=Path, help="Path to the requirements file")
    args = parser.parse_args(argv)
    try:
        build(args.name, resolve_requirements(args.requirements))
    except BuildError as exc:
        print(f"layer build failed: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"layer build failed: {type(exc).__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
