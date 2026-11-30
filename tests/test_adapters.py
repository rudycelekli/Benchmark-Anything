import json
import os
import threading

import pytest

from benchmark_anything import adapters
from benchmark_anything.adapters import Anthropic, DockerAgent, NoOp, OpenAI
from benchmark_anything.contracts import PublicTask

PINNED_IMAGE = "python@sha256:" + "a" * 64


@pytest.fixture
def public_task():
    return PublicTask.model_validate(
        {
            "schema_version": "1",
            "id": "test-task",
            "domain": "file-workflow",
            "family": "archive",
            "split": "development",
            "prompt": "Create result.txt with alpha.",
            "environment": "text-tree/v1",
            "inputs": {"input.txt": "alpha"},
            "permitted_actions": ["write"],
            "limits": {
                "timeout_seconds": 5,
                "max_tokens": 256,
                "max_output_bytes": 512,
                "memory_mb": 128,
                "cpus": 1.0,
            },
            "provenance": {
                "source": "synthetic test",
                "source_sha256": "0" * 64,
                "source_date": "2026-11-30",
                "license": "MIT",
                "permitted_use": "testing",
                "synthetic": True,
                "known_exposure": "unit tests",
            },
            "oracle_ref": "8" * 64,
            "witness_ref": "9" * 64,
        }
    )


def test_noop_is_deterministic(public_task):
    adapter = NoOp()
    assert adapter.id == "noop"
    assert adapter.propose(public_task) == adapter.propose(public_task)
    assert adapter.propose(public_task).changes == {}


@pytest.mark.parametrize(
    "proposal",
    [
        b'{"changes":{"file":"first","file":"second"}}',
        b'{"changes":{},"changes":{}}',
        b'{"changes":{"file":true}}',
        b'{"changes":{"file":Infinity}}',
        b'{"changes":{},"debug":"not part of the contract"}',
        b"\xff",
        b"[" * 1024 + b"]" * 1024,
    ],
)
def test_rejects_ambiguous_or_invalid_proposal(proposal):
    assert adapters._submission(proposal, len(proposal)).status == "invalid_submission"


def test_proposal_enforces_utf8_byte_budget_and_accepts_deletion():
    proposal = '{"changes":{"deleted":null,"result.txt":"caf\u00e9"}}'.encode()
    changes = {"deleted": None, "result.txt": "café"}
    budget = len(adapters.canonical(changes))
    assert len(proposal) > budget
    assert adapters._submission(proposal, budget).changes == changes
    assert adapters._submission(proposal, budget - 1).status == "invalid_submission"


@pytest.mark.parametrize(
    ("adapter_type", "key_name", "response", "expected_host", "requested_limit"),
    [
        (
            OpenAI,
            "OPENAI_API_KEY",
            {
                "model": "example-2026-11-30",
                "choices": [{"message": {"content": '{"changes":{"result.txt":"alpha"}}'}}],
                "usage": {"prompt_tokens": 45, "completion_tokens": 14},
            },
            "api.openai.com",
            "max_completion_tokens",
        ),
        (
            Anthropic,
            "ANTHROPIC_API_KEY",
            {
                "model": "example-2026-11-30",
                "content": [{"type": "text", "text": '{"changes":{"result.txt":"alpha"}}'}],
                "usage": {"input_tokens": 45, "output_tokens": 14},
            },
            "api.anthropic.com",
            "max_tokens",
        ),
    ],
)
def test_provider_contract(
    monkeypatch, public_task, adapter_type, key_name, response, expected_host, requested_limit
):
    monkeypatch.setenv(key_name, "mock-key")

    def post(host, path, headers, payload, timeout, cap):
        assert host == expected_host
        assert path.startswith("/v1/")
        assert any("mock-key" in value for value in headers.values())
        assert json.loads(payload["messages"][-1]["content"]) == public_task.model_dump(mode="json")
        assert payload[requested_limit] == 256
        assert timeout == 5
        assert cap > public_task.limits.max_output_bytes
        return response

    monkeypatch.setattr(adapters, "_post_json", post)
    result = adapter_type("example").propose(public_task)
    assert result.status == "submitted"
    assert result.model == "example-2026-11-30"
    assert result.input_tokens == 45
    assert result.output_tokens == 14
    assert result.changes == {"result.txt": "alpha"}


def test_public_serialization_excludes_extended_task_fields(public_task):
    class OperatorTask(PublicTask):
        operator_note: str

    extended_task = OperatorTask(**public_task.model_dump(), operator_note="a private note")
    serialized = json.loads(adapters._public_task_json(extended_task))
    assert serialized == public_task.model_dump(mode="json")


def test_provider_failure_stays_a_structured_infrastructure_result(monkeypatch, public_task):
    def no_contact(*args):
        pytest.fail("must not contact a provider without a key")

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(adapters, "_post_json", no_contact)
    assert OpenAI("example").propose(public_task).status == "infrastructure_error"

    monkeypatch.setenv("OPENAI_API_KEY", "mock-key")

    def deadline(*args):
        raise TimeoutError

    monkeypatch.setattr(adapters, "_post_json", deadline)
    assert OpenAI("example").propose(public_task).status == "timeout"


def test_wall_deadline_bounds_wait():
    release = threading.Event()
    try:
        with pytest.raises(TimeoutError):
            adapters._bounded_wait(release.wait, 0.01)
    finally:
        release.set()


def test_docker_rejects_floating_image_and_remote_daemon(monkeypatch, public_task):
    with pytest.raises(ValueError, match="pinned"):
        DockerAgent("python:latest")
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)
    monkeypatch.setenv("DOCKER_HOST", "tcp://remote.example:2376")
    result = DockerAgent(PINNED_IMAGE).propose(public_task)
    assert result.status == "infrastructure_error"


def test_docker_hardens_execution_and_removes_timed_out_container(monkeypatch, public_task):
    monkeypatch.setenv("DOCKER_HOST", "unix:///example.sock")
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "must-not-be-copied")
    calls = []

    def invoke(args, deadline, cap, input_data, environment):
        assert args[:1] == ["--config"]
        assert args[2:4] == ["--host", "unix:///example.sock"]
        assert "OPENAI_API_KEY" not in environment
        command = args[4:]
        calls.append(command)
        if command[:2] == ["image", "inspect"]:
            assert command[-1] == PINNED_IMAGE
            return 0, json.dumps(
                {"Id": "sha256:" + "b" * 64, "Os": "linux", "Config": {"Volumes": None}}
            ).encode()
        if command[:2] == ["container", "create"]:
            assert {
                "--network=none",
                "--read-only",
                "--ipc=none",
                "--user=65532:65532",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges:true",
                "--pull=never",
                "--pids-limit=64",
                "--memory-swap=128m",
                "--cpus=1.0",
            } <= set(command)
            assert command[-1] == "sha256:" + "b" * 64
            return 0, b"fake-container"
        if command[:2] == ["container", "start"]:
            assert cap == adapters.proposal_transport_limit(512)
            assert json.loads(input_data) == public_task.model_dump(mode="json")
            raise TimeoutError
        assert command[:4] == ["container", "rm", "--force", "--volumes"]
        return 0, b"removed"

    monkeypatch.setattr(adapters, "_docker_call", invoke)
    result = DockerAgent(PINNED_IMAGE).propose(public_task)
    assert result.status == "timeout"
    assert calls[1][3] == calls[2][-1] == calls[3][-1]


def test_docker_refuses_an_image_with_declared_volume(monkeypatch, public_task):
    monkeypatch.setenv("DOCKER_HOST", "unix:///example.sock")
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)

    def invoke(args, *rest):
        assert args[4:6] == ["image", "inspect"]
        return 0, json.dumps(
            {
                "Id": "sha256:" + "b" * 64,
                "Os": "linux",
                "Config": {"Volumes": {"/scratch": {}}},
            }
        ).encode()

    monkeypatch.setattr(adapters, "_docker_call", invoke)
    result = DockerAgent(PINNED_IMAGE).propose(public_task)
    assert result.status == "infrastructure_error"
    assert "volumes" in result.detail


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (
            (
                "import json, os, sys\n"
                "assert os.getuid() == 65532\n"
                "assert os.environ.get('BENCHMARK_TEST_HOST_SECRET') is None\n"
                "assert os.statvfs('/').f_flag & os.ST_RDONLY\n"
                "routes = open('/proc/net/route').read().splitlines()[1:]\n"
                "assert all(route.split()[1] != '00000000' for route in routes)\n"
                "task = json.load(sys.stdin)\n"
                "print(json.dumps({'changes': {'result.txt': task['inputs']['input.txt']}}))"
            ),
            "submitted",
        ),
        ("raise SystemExit(3)", "agent_error"),
        ("print('x' * 4096)", "invalid_submission"),
        ("import time; time.sleep(60)", "timeout"),
    ],
)
def test_local_docker_smoke(monkeypatch, public_task, code, expected):
    image = os.environ.get("BENCHMARK_TEST_DOCKER_IMAGE")
    if not image:
        pytest.skip(
            "set BENCHMARK_TEST_DOCKER_IMAGE to a locally cached, digest-pinned Python image"
        )
    monkeypatch.setenv("BENCHMARK_TEST_HOST_SECRET", "sentinel")
    adapter = DockerAgent(image, ("python", "-I", "-B", "-c", code))
    # The timeout case deliberately exercises a short deadline. Other cases need time for
    # container startup under host contention without changing the behavior they test.
    task = public_task
    if expected != "timeout":
        task = public_task.model_copy(
            update={"limits": public_task.limits.model_copy(update={"timeout_seconds": 20})}
        )
    result = adapter.propose(task)
    assert result.status == expected, result.detail
    if expected == "submitted":
        assert result.changes == {"result.txt": "alpha"}
