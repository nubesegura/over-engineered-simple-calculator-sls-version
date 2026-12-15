"""Prepare the deployment directory of a Lambda: the service handler plus calculator_core.

Terragrunt runs it (before_hook) before plan and apply; the `lambda-service` module zips the
result with `archive_file`. The output goes to `.build/`, outside `src/`, so the source tree
stays clean. Usage:

    python aws/scripts/package_lambda.py calc-add
"""

import argparse
import shutil
from pathlib import Path

AWS_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = AWS_ROOT.parent
SERVICES_DIR = AWS_ROOT / "src" / "services"
CORE_DIR = AWS_ROOT / "src" / "calculator_core" / "src" / "calculator_core"
BUILD_DIR = AWS_ROOT / ".build" / "lambdas"

# A `calculator_core` folder inside a service directory is never copied:
# the core comes from its own package.
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache", "calculator_core")


def package(service: str) -> Path:
    source = SERVICES_DIR / service
    if not (source / "handler.py").is_file():
        raise SystemExit(f"Service '{service}' not found: {source / 'handler.py'} does not exist")

    target = BUILD_DIR / service
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(source, target, ignore=IGNORE)
    shutil.copytree(CORE_DIR, target / "calculator_core", ignore=IGNORE)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("service", help="Name of the directory in aws/src/services")
    print(f"Lambda package ready: {package(parser.parse_args().service)}")
