"""Verify exact public distribution bytes, then install and exercise the packaged demo."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

REPOSITORY = "rudycelekli/Benchmark-Anything"
PROJECT = "benchmark-anything"
MAX_BYTES = 25_000_000
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:a[0-9]+|b[0-9]+|rc[0-9]+)?")


def fetch(url: str, maximum: int = MAX_BYTES) -> bytes:
    request = Request(url, headers={"User-Agent": "BenchmarkAnything-publication-verifier"})
    with urlopen(request, timeout=30) as response:
        body = response.read(maximum + 1)
    if len(body) > maximum:
        raise ValueError("remote response exceeds verification byte limit")
    return body


def _manifest(body: bytes, names: set[str]) -> dict[str, str]:
    checksums = {}
    for line in body.decode("ascii").splitlines():
        match = re.fullmatch(r"([a-f0-9]{64})  ([a-z0-9_.-]+)", line)
        if match is None or match[2] in checksums:
            raise ValueError("invalid or duplicate release checksum entry")
        checksums[match[2]] = match[1]
    if set(checksums) != names:
        raise ValueError("release checksum inventory differs from the requested version")
    return checksums


def _verify_pypi(version: str, checksums: dict[str, str], download) -> None:
    package = json.loads(download(f"https://pypi.org/pypi/{PROJECT}/{version}/json", 1_000_000))
    if (package["info"]["name"].lower().replace("_", "-"), package["info"]["version"]) != (
        PROJECT,
        version,
    ):
        raise ValueError("PyPI returned a different project or version")
    files = {item["filename"]: item for item in package["urls"]}
    if len(files) != len(package["urls"]) or files.keys() != checksums.keys():
        raise ValueError("PyPI file inventory differs from GitHub")
    for name, expected in checksums.items():
        item = files[name]
        target = urlsplit(item["url"])
        if (target.scheme, target.netloc) != ("https", "files.pythonhosted.org"):
            raise ValueError("unexpected PyPI artifact origin")
        if item.get("yanked") or item["digests"]["sha256"] != expected:
            raise ValueError(f"PyPI metadata disagrees with the release checksum for {name}")
        if hashlib.sha256(download(item["url"], MAX_BYTES)).hexdigest() != expected:
            raise ValueError(f"PyPI served different bytes for {name}")


def _smoke(wheel: Path, version: str, work: Path, *, pypi: bool) -> None:
    env = work / "installed"
    subprocess.run([sys.executable, "-m", "venv", str(env)], check=True, timeout=90)
    python = env / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    install_report = work / "install.json"
    target = f"{PROJECT}=={version}" if pypi else str(wheel)
    subprocess.run(
        [
            str(python),
            "-m",
            "pip",
            "--isolated",
            "--disable-pip-version-check",
            "install",
            "--index-url",
            "https://pypi.org/simple",
            "--only-binary",
            PROJECT,
            "--report",
            str(install_report),
            target,
        ],
        cwd=work,
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if pypi:
        substitutions = json.loads(install_report.read_text())["install"]
        expected = hashlib.sha256(wheel.read_bytes()).hexdigest()
        selected = [
            item
            for item in substitutions
            if item.get("metadata", {}).get("name", "").lower().replace("_", "-") == PROJECT
        ]
        if (
            len(selected) != 1
            or selected[0]["download_info"]["archive_info"]["hashes"]["sha256"] != expected
        ):
            raise ValueError("pip resolved a different distribution than the verified release")
    reported = subprocess.check_output(
        [str(python), "-I", "-m", "benchmark_anything", "--version"],
        cwd=work,
        text=True,
        timeout=20,
    ).strip()
    if reported != version:
        raise ValueError("installed package version differs from the release")
    result = json.loads(
        subprocess.check_output(
            [str(python), "-I", "-m", "benchmark_anything", "demo", "--format", "json"],
            cwd=work,
            text=True,
            timeout=20,
        )
    )
    if result.get("verified") is not True or result.get("same_terminal_state") is not True:
        raise ValueError("installed demo verification failed")


def verify(version: str, *, pypi: bool = False, download=fetch, smoke=_smoke) -> dict:
    if VERSION.fullmatch(version) is None:
        raise ValueError("provide a numeric release version, such as 0.5.0a1")
    tag = f"v{version}"
    wheel = f"benchmark_anything-{version}-py3-none-any.whl"
    sdist = f"benchmark_anything-{version}.tar.gz"
    release = f"https://github.com/{REPOSITORY}/releases/download/{tag}"
    tag_ref = json.loads(
        download(f"https://api.github.com/repos/{REPOSITORY}/git/ref/tags/{tag}", 20_000)
    )
    source = download(f"{release}/SOURCE_COMMIT", 256).decode("ascii").strip()
    target = tag_ref.get("object", {})
    if target.get("type") == "tag":
        tag_sha = target.get("sha", "")
        if re.fullmatch(r"[a-f0-9]{40}", tag_sha) is None:
            raise ValueError("invalid annotated tag object ID")
        annotation = json.loads(
            download(f"https://api.github.com/repos/{REPOSITORY}/git/tags/{tag_sha}", 64_000)
        )
        if annotation.get("sha") != tag_sha or annotation.get("tag") != tag:
            raise ValueError("annotated tag object differs from its public reference")
        target = annotation.get("object", {})
    if (
        re.fullmatch(r"[a-f0-9]{40}", source) is None
        or tag_ref.get("ref") != f"refs/tags/{tag}"
        or target.get("type") != "commit"
        or target.get("sha") != source
    ):
        raise ValueError("release source commit differs from its public tag")
    checksums = _manifest(download(f"{release}/SHA256SUMS", 4096), {wheel, sdist})
    with tempfile.TemporaryDirectory(prefix="benchmark-publication-") as temporary:
        work = Path(temporary)
        for name, expected in checksums.items():
            body = download(f"{release}/{name}", MAX_BYTES)
            if hashlib.sha256(body).hexdigest() != expected:
                raise ValueError(f"checksum mismatch for GitHub artifact {name}")
            if name == wheel:
                (work / name).write_bytes(body)
        if pypi:
            _verify_pypi(version, checksums, download)
        smoke(work / wheel, version, work, pypi=pypi)
    return {
        "version": version,
        "source_commit": source,
        "github_sha256": checksums,
        "pypi_bytes_verified": pypi,
        "clean_install_demo_verified": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version")
    parser.add_argument("--pypi", action="store_true", help="require matching PyPI artifacts")
    values = parser.parse_args()
    try:
        print(json.dumps(verify(values.version, pypi=values.pypi), indent=2, sort_keys=True))
        return 0
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(f"publication verification failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
