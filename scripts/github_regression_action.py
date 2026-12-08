"""Run the composite action with an isolated evaluator install."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def _write_report(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(data)


def main() -> int:
    root = Path(os.environ["BA_ACTION_ROOT"]).resolve(strict=True)
    workspace = Path(os.environ["BA_REGRESSION_WORKSPACE"]).resolve(strict=True)
    manifest = Path(os.environ["BA_REGRESSION_MANIFEST"]).resolve(strict=True)
    report = Path(os.environ["BA_REGRESSION_REPORT"])
    if report.exists() or report.is_symlink():
        raise ValueError("report destination already exists")
    baseline_input = os.environ.get("BA_REGRESSION_BASELINE")
    baseline = Path(baseline_input).resolve(strict=True) if baseline_input else None
    if baseline is not None:
        diff = Path(os.environ["BA_REGRESSION_MANIFEST_DIFF"])
        if diff.exists() or diff.is_symlink() or diff.resolve() == report.resolve():
            raise ValueError("manifest diff requires a new path distinct from the verdict report")
    wheel = os.environ.get("BA_REGRESSION_WHEEL")
    expected_wheel_digest = os.environ.get("BA_REGRESSION_WHEEL_SHA256", "")
    if expected_wheel_digest and (
        not wheel or not re.fullmatch(r"[a-fA-F0-9]{64}", expected_wheel_digest)
    ):
        raise ValueError("wheel-sha256 requires wheel-path and a 64-digit hexadecimal SHA-256")
    package = Path(wheel).resolve(strict=True) if wheel else root
    if wheel and (package.suffix != ".whl" or not package.is_file()):
        raise ValueError("wheel-path must be a local wheel file")

    runtime_lock = root / "scripts" / "action-runtime.txt"
    lock_digest = hashlib.sha256(runtime_lock.read_bytes()).hexdigest()
    tested_wheel_digest = None
    with TemporaryDirectory(prefix="benchmark-action-") as temporary:
        scratch = Path(temporary)
        env = scratch / "venv"
        if wheel:
            # Install only the private snapshot whose digest the action measured.
            wheel_dir = scratch / "wheel"
            wheel_dir.mkdir()
            package = Path(shutil.copyfile(package, wheel_dir / package.name))
            with package.open("rb") as stream:
                tested_wheel_digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if expected_wheel_digest and tested_wheel_digest != expected_wheel_digest.lower():
                raise ValueError("wheel SHA-256 differs from wheel-sha256")
        if baseline is not None:
            # Grade the same candidate bytes that passed the manifest comparison.
            baseline = Path(shutil.copyfile(baseline, scratch / "baseline.json"))
            manifest = Path(shutil.copyfile(manifest, scratch / "candidate.json"))
        subprocess.run([sys.executable, "-m", "venv", str(env)], check=True, timeout=120)
        python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        pip = [str(python), "-I", "-m", "pip", "--isolated", "--disable-pip-version-check"]
        requirements = ["--requirement", str(runtime_lock)]
        if not wheel:
            requirements.extend(["--requirement", str(root / "scripts" / "action-build.txt")])
        subprocess.run(
            [*pip, "install", "--require-hashes", "--only-binary=:all:", *requirements],
            check=True,
            timeout=180,
        )
        subprocess.run(
            [*pip, "install", "--no-deps", "--no-build-isolation", str(package)],
            check=True,
            timeout=180,
        )
        subprocess.run([*pip, "check"], check=True, timeout=30)
        cli = [str(python), "-I", "-m", "benchmark_anything"]
        if baseline is not None:
            comparison = subprocess.run(
                [
                    *cli,
                    "compare-regression-manifests",
                    str(baseline),
                    str(manifest),
                    "--fail-on-change",
                ],
                cwd=scratch,
                stdout=subprocess.PIPE,
                check=False,
                timeout=120,
            )
            if comparison.returncode in (0, 1):
                _write_report(diff, comparison.stdout)
            if comparison.returncode:
                if comparison.returncode == 1:
                    print("Frozen manifest changed. See the manifest diff report.")
                return comparison.returncode
        process = subprocess.run(
            [
                *cli,
                "check-regression",
                str(workspace),
                "--manifest",
                str(manifest),
            ],
            cwd=scratch,
            stdout=subprocess.PIPE,
            check=False,
            timeout=120,
        )
    if process.returncode not in (0, 1):
        return process.returncode

    result = json.loads(process.stdout)
    _write_report(report, process.stdout)

    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        output.write(
            f"passed={str(result['passed']).lower()}\n"
            f"checked={result['checked']}\n"
            f"matched={result['matched']}\n"
            f"runtime-lock-sha256={lock_digest}\n"
        )
        if tested_wheel_digest is not None:
            output.write(f"tested-wheel-sha256={tested_wheel_digest}\n")
    print(f"Evaluator checks matched {result['matched']}/{result['checked']}")
    return process.returncode


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(f"BenchmarkAnything action failed: {error}", file=sys.stderr)
        sys.exit(2)
