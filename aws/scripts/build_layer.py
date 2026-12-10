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
from pathlib import Path

AWS_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = AWS_ROOT.parent
LAYERS_DIR = AWS_ROOT / ".build" / "layers"
MARKER_NAME = ".requirements.sha256"

# Must match the Lambda runtime (modules/lambda-service) and the layer's
# compatible_runtimes (modules/lambda-layer).
PYTHON_VERSION = "3.14"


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
    subprocess.run(
        [
            sys.executable, "-m", "pip", "install",
            "--requirement", str(requirements),
            # Lambda adds <layer>/python to sys.path.
            "--target", str(layer_dir / "python"),
            # The python3.14 runtime runs on Amazon Linux 2023 (glibc 2.34), compatible
            # with manylinux_2_28 and manylinux2014 wheels.
            "--platform", "manylinux_2_28_aarch64",
            "--platform", "manylinux2014_aarch64",
            "--implementation", "cp",
            "--python-version", PYTHON_VERSION,
            "--only-binary=:all:",
            "--no-deps",  # The requirements file pins the whole tree: nothing implicit.
            "--no-compile",
            "--quiet",
        ],
        check=True,
    )
    # The marker lives outside python/ and is excluded from the zip (modules/lambda-layer).
    marker.write_text(digest)
    print(f"Layer '{name}' built: {layer_dir}")
    return layer_dir


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("name", help="Layer name (directory under .build/layers)")
    parser.add_argument("requirements", type=Path, help="Path to the requirements file")
    args = parser.parse_args()
    if args.requirements.is_absolute():
        requirements = args.requirements
    elif (REPO_ROOT / args.requirements).is_file():
        requirements = REPO_ROOT / args.requirements
    elif (AWS_ROOT / args.requirements).is_file():
        requirements = AWS_ROOT / args.requirements
    else:
        requirements = REPO_ROOT / args.requirements
    build(args.name, requirements)
