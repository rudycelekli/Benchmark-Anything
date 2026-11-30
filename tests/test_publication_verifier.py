import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "verify_publication",
    Path(__file__).resolve().parents[1] / "scripts" / "verify_publication.py",
)
assert SPEC is not None and SPEC.loader is not None
verifier = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(verifier)

VERSION = "0.5.0a1"
WHEEL = f"benchmark_anything-{VERSION}-py3-none-any.whl"
SDIST = f"benchmark_anything-{VERSION}.tar.gz"
COMMIT = "a" * 40


def _fixture():
    payloads = {WHEEL: b"fixture wheel", SDIST: b"fixture source"}
    digests = {key: hashlib.sha256(value).hexdigest() for key, value in payloads.items()}
    api = f"https://api.github.com/repos/{verifier.REPOSITORY}/git/ref/tags/v{VERSION}"
    pypi = f"https://pypi.org/pypi/benchmark-anything/{VERSION}/json"
    origin = f"https://github.com/{verifier.REPOSITORY}/releases/download/v{VERSION}"
    body = {
        api: json.dumps(
            {"ref": f"refs/tags/v{VERSION}", "object": {"type": "commit", "sha": COMMIT}}
        ).encode(),
        f"{origin}/SOURCE_COMMIT": COMMIT.encode(),
        f"{origin}/SHA256SUMS": "".join(
            f"{value}  {key}\n" for key, value in digests.items()
        ).encode(),
        pypi: json.dumps(
            {
                "info": {"name": "benchmark-anything", "version": VERSION},
                "urls": [
                    {
                        "filename": key,
                        "url": f"https://files.pythonhosted.org/{key}",
                        "digests": {"sha256": value},
                    }
                    for key, value in digests.items()
                ],
            }
        ).encode(),
    }
    for name, content in payloads.items():
        body[f"{origin}/{name}"] = content
        body[f"https://files.pythonhosted.org/{name}"] = content

    def download(url, limit):
        assert len(body[url]) <= limit
        return body[url]

    return body, download


def test_verifies_both_publication_channels_and_tests_wheel():
    _, download = _fixture()

    def smoke(wheel, version, work, *, pypi):
        assert (
            wheel.parent == work and version == VERSION and wheel.read_bytes() == b"fixture wheel"
        )

    result = verifier.verify(VERSION, pypi=True, download=download, smoke=smoke)
    assert result["pypi_bytes_verified"] and result["source_commit"] == COMMIT


def test_rejects_pypi_payload_tampering_before_install():
    fixtures, download = _fixture()
    fixtures[f"https://files.pythonhosted.org/{WHEEL}"] = b"tampered"

    def smoke(*_, **__):
        pytest.fail("unverified wheel reached the installer")

    with pytest.raises(ValueError, match="different bytes"):
        verifier.verify(VERSION, pypi=True, download=download, smoke=smoke)


def test_checksum_manifest_rejects_duplicate_or_missing_files():
    good = f"{'a' * 64}  {WHEEL}\n".encode()
    with pytest.raises(ValueError, match="duplicate"):
        verifier._manifest(good + good, {WHEEL})
    with pytest.raises(ValueError, match="inventory"):
        verifier._manifest(good, {WHEEL, SDIST})
