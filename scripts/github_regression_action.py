"""Run the composite action with an isolated evaluator install."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def main() -> int:
    root = Path(os.environ["BA_ACTION_ROOT"]).resolve(strict=True)
    workspace = Path(os.environ["BA_REGRESSION_WORKSPACE"]).resolve(strict=True)
    manifest = Path(os.environ["BA_REGRESSION_MANIFEST"]).resolve(strict=True)
    report = Path(os.environ["BA_REGRESSION_REPORT"])
    if report.exists() or report.is_symlink():
        raise ValueError("report destination already exists")
    wheel = os.environ.get("BA_REGRESSION_WHEEL")
    package = Path(wheel).resolve(strict=True) if wheel else root
    if wheel and (package.suffix != ".whl" or not package.is_file()):
        raise ValueError("wheel-path must be a local wheel file")

    with TemporaryDirectory(prefix="benchmark-action-") as temporary:
        env = Path(temporary) / "venv"
        subprocess.run([sys.executable, "-m", "venv", str(env)], check=True, timeout=120)
        python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        subprocess.run(
            [
                str(python),
                "-I",
                "-m",
                "pip",
                "--disable-pip-version-check",
                "install",
                str(package),
            ],
            check=True,
            timeout=180,
        )
        process = subprocess.run(
            [
                str(python),
                "-I",
                "-m",
                "benchmark_anything",
                "check-regression",
                str(workspace),
                "--manifest",
                str(manifest),
            ],
            cwd=temporary,
            stdout=subprocess.PIPE,
            check=False,
            timeout=120,
        )
    if process.returncode not in (0, 1):
        return process.returncode

    result = json.loads(process.stdout)
    report.parent.mkdir(parents=True, exist_ok=True)
    with report.open("xb") as stream:
        stream.write(process.stdout)

    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        output.write(
            f"passed={str(result['passed']).lower()}\n"
            f"checked={result['checked']}\n"
            f"matched={result['matched']}\n"
        )
    print(f"Evaluator checks matched {result['matched']}/{result['checked']}")
    return process.returncode


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(f"BenchmarkAnything action failed: {error}", file=sys.stderr)
        sys.exit(2)
