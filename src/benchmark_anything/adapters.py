"""Candidate adapters. Every adapter receives only the public task."""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import queue
import re
import subprocess
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, ClassVar, Protocol, TypeVar

from .contracts import (
    ANSWER_ENVIRONMENTS,
    Attempt,
    Limits,
    PublicTask,
    canonical,
    proposal_transport_limit,
    strict_json,
)

ModelResult = tuple[str, str, int | None, int | None]
T = TypeVar("T")
_IMAGE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]*@sha256:[0-9a-f]{64}")
_MODEL = re.compile(r"[A-Za-z0-9_.:/-]{1,200}")
_PROMPT = (
    'Return one JSON object of the form {"changes":{"path":"entire replacement text"}}. '
    "Use null as the value to delete a file and an empty changes object for no changes. "
    "Use only paths authorized by the public task. Submit only the JSON object."
)
_PROVIDER_RESPONSE_CAP = 8 * 1024 * 1024
_DOCKER_METADATA_CAP = 64 * 1024
_DOCKER_CLEANUP_SECONDS = 5.0


class Adapter(Protocol):
    """A candidate producer with a stable configuration identifier."""

    @property
    def id(self) -> str: ...

    def propose(self, task: PublicTask) -> Attempt: ...


class _OutputLimit(ValueError):
    pass


class _ProviderFailure(ValueError):
    pass


def _public_task_json(task: PublicTask) -> str:
    public_fields = set(PublicTask.model_fields)
    return json.dumps(
        task.model_dump(mode="json", include=public_fields), ensure_ascii=True, allow_nan=False
    )


def _submission(
    data: bytes,
    max_bytes: int,
    *,
    model: str = "",
    input_tokens: int | None = None,
    output_tokens: int | None = None,
) -> Attempt:
    evidence = {
        "model": model,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
    }
    if len(data) > proposal_transport_limit(max_bytes):
        return Attempt(
            status="invalid_submission", detail="proposal exceeded the byte limit", **evidence
        )
    try:
        value = strict_json(data.decode("utf-8"))
        if not isinstance(value, dict) or value.keys() != {"changes"}:
            raise ValueError("invalid proposal envelope")
        changes = value["changes"]
        if not isinstance(changes, dict) or any(
            not isinstance(change, str) and change is not None for change in changes.values()
        ):
            raise ValueError("invalid file changes")
        if len(canonical(changes)) > max_bytes:
            return Attempt(
                status="invalid_submission", detail="proposal exceeded the byte limit", **evidence
            )
        return Attempt(status="submitted", changes=changes, **evidence)
    except (ValueError, RecursionError):
        return Attempt(status="invalid_submission", detail="malformed proposal JSON", **evidence)


class NoOp:
    """Deterministic baseline that proposes no changes."""

    id = "noop"

    def propose(self, task: PublicTask) -> Attempt:
        return Attempt(status="submitted", model=self.id)


def _bounded_wait(operation: Callable[[], T], timeout: float) -> T:
    result: queue.Queue = queue.Queue(maxsize=1)

    def collect() -> None:
        try:
            result.put((True, operation()))
        except Exception as error:  # noqa: BLE001 - propagate worker exceptions to the caller
            result.put((False, error))

    threading.Thread(target=collect, daemon=True).start()
    try:
        ok, value = result.get(timeout=timeout)
    except queue.Empty:
        raise TimeoutError("operation exceeded the deadline") from None
    if ok:
        return value
    raise value


def _post_json(
    host: str,
    path: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout: float,
    cap: int,
    *,
    tls: bool = True,
    method: str = "POST",
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    body = json.dumps(payload, ensure_ascii=True, allow_nan=False).encode("utf-8")

    def post() -> dict[str, Any]:
        connection_class = http.client.HTTPSConnection if tls else http.client.HTTPConnection
        connection = connection_class(host, timeout=_remaining(deadline))
        try:
            connection.connect()
            if connection.sock is not None:
                connection.sock.settimeout(_remaining(deadline))
            connection.request(
                method,
                path,
                body=body if method == "POST" else None,
                headers={
                    **headers,
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
            )
            response = connection.getresponse()
            if response.status != 200:
                raise _ProviderFailure(f"provider returned HTTP {response.status}")
            with response:
                data = response.read(cap + 1)
            if len(data) > cap:
                raise _ProviderFailure("provider response exceeded the transport byte limit")
            result = strict_json(data.decode("utf-8"))
            if not isinstance(result, dict):
                raise _ProviderFailure("invalid provider response")
            return result
        finally:
            connection.close()

    return _bounded_wait(post, _remaining(deadline))


def _token_count(value: object) -> int | None:
    return value if type(value) is int and value >= 0 else None


@dataclass(frozen=True)
class _Provider:
    model: str

    name: ClassVar[str]
    key_name: ClassVar[str]
    host: ClassVar[str]
    path: ClassVar[str]
    tls: ClassVar[bool] = True

    def __post_init__(self) -> None:
        if not isinstance(self.model, str) or not _MODEL.fullmatch(self.model):
            raise ValueError("a valid provider model identifier is required")

    @property
    def id(self) -> str:
        return f"{self.name}:{self.model}"

    def _request(
        self, key: str, content: str, max_tokens: int
    ) -> tuple[dict[str, str], dict[str, Any]]:
        raise NotImplementedError

    def _result(self, response: dict[str, Any]) -> ModelResult:
        raise NotImplementedError

    def propose(self, task: PublicTask) -> Attempt:
        key = os.environ.get(self.key_name, "") if self.key_name else ""
        if self.key_name and not key:
            return Attempt(
                status="infrastructure_error",
                detail=f"{self.key_name} is unavailable",
                model=self.model,
            )
        content = _public_task_json(task)
        headers, payload = self._request(key, content, task.limits.max_tokens)
        return self._attempt(headers, payload, task.limits)

    def _attempt(
        self,
        headers: dict[str, str],
        payload: dict[str, Any],
        limits: Limits,
        *,
        output_path: str | None = None,
    ) -> Attempt:
        try:
            response = _post_json(
                self.host,
                self.path,
                headers,
                payload,
                limits.timeout_seconds,
                min(_PROVIDER_RESPONSE_CAP, 64 * 1024 + limits.max_output_bytes * 8),
                **({} if self.tls else {"tls": False}),
            )
            proposal, model, input_tokens, output_tokens = self._result(response)
            if output_path is not None:
                proposal = json.dumps({"changes": {output_path: proposal}}, ensure_ascii=True)
            return _submission(
                proposal.encode("utf-8"),
                limits.max_output_bytes,
                model=model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )
        except TimeoutError:
            return Attempt(status="timeout", detail="provider deadline exceeded", model=self.model)
        except _ProviderFailure as error:
            return Attempt(status="infrastructure_error", detail=str(error), model=self.model)
        except (
            OSError,
            http.client.HTTPException,
            KeyError,
            IndexError,
            TypeError,
            ValueError,
            RecursionError,
        ):
            return Attempt(
                status="infrastructure_error",
                detail="provider request or response failed",
                model=self.model,
            )

    def _response_model(self, response: dict[str, Any]) -> str:
        model = response.get("model")
        return model if isinstance(model, str) and _MODEL.fullmatch(model) else self.model


class OpenAI(_Provider):
    """OpenAI Chat Completions adapter. Uses OPENAI_API_KEY when called."""

    name = "openai"
    key_name = "OPENAI_API_KEY"
    host = "api.openai.com"
    path = "/v1/chat/completions"

    def _request(
        self, key: str, content: str, max_tokens: int
    ) -> tuple[dict[str, str], dict[str, Any]]:
        return {"Authorization": f"Bearer {key}"}, {
            "model": self.model,
            "messages": [
                {"role": "system", "content": _PROMPT},
                {"role": "user", "content": content},
            ],
            "max_completion_tokens": max_tokens,
            "response_format": {"type": "json_object"},
            "store": False,
        }

    def _result(self, response: dict[str, Any]) -> ModelResult:
        message = response["choices"][0]["message"]
        proposal = message.get("content")
        usage = response.get("usage") or {}
        return (
            "" if message.get("refusal") or not isinstance(proposal, str) else proposal,
            self._response_model(response),
            _token_count(usage.get("prompt_tokens")),
            _token_count(usage.get("completion_tokens")),
        )


class Anthropic(_Provider):
    """Anthropic Messages adapter. Uses ANTHROPIC_API_KEY when called."""

    name = "anthropic"
    key_name = "ANTHROPIC_API_KEY"
    host = "api.anthropic.com"
    path = "/v1/messages"

    def _request(
        self, key: str, content: str, max_tokens: int
    ) -> tuple[dict[str, str], dict[str, Any]]:
        return {"x-api-key": key, "anthropic-version": "2023-06-01"}, {
            "model": self.model,
            "system": _PROMPT,
            "messages": [{"role": "user", "content": content}],
            "max_tokens": max_tokens,
        }

    def _result(self, response: dict[str, Any]) -> ModelResult:
        texts = [block["text"] for block in response["content"] if block["type"] == "text"]
        usage = response.get("usage") or {}
        return (
            "" if response.get("stop_reason") == "refusal" else "\n".join(texts),
            self._response_model(response),
            _token_count(usage.get("input_tokens")),
            _token_count(usage.get("output_tokens")),
        )


@dataclass(frozen=True)
class Ollama(_Provider):
    """Adapter for installed models on the loopback Ollama server."""

    name = "ollama"
    key_name = ""
    host = "127.0.0.1:11434"
    path = "/api/chat"
    tls = False
    model_digest: str = ""

    def __post_init__(self) -> None:
        super().__post_init__()
        if "cloud" in self.model.casefold() or not re.fullmatch(r"[a-f0-9]{64}", self.model_digest):
            raise ValueError("select an installed local Ollama model with a known digest")

    @classmethod
    def from_installed(cls, model: str) -> Ollama:
        if not _MODEL.fullmatch(model) or "cloud" in model.casefold():
            raise ValueError("select an installed local Ollama model")
        candidates = (model,) if ":" in model.rsplit("/", 1)[-1] else (model, f"{model}:latest")
        try:
            listing = _post_json(
                cls.host, "/api/tags", {}, {}, 3.0, 1_048_576, tls=False, method="GET"
            )
        except (OSError, ValueError, http.client.HTTPException, RecursionError):
            raise ValueError("local Ollama model inventory is unavailable") from None
        models = listing.get("models")
        if isinstance(models, list):
            for item in models:
                if not isinstance(item, dict) or item.get("name") not in candidates:
                    continue
                details = item.get("details")
                if (
                    isinstance(details, dict)
                    and details.get("format") == "gguf"
                    and type(item.get("size")) is int
                    and item["size"] > 0
                    and not item.get("remote_model")
                    and not item.get("remote_host")
                ):
                    model_digest = item.get("digest", "")
                    if isinstance(model_digest, str):
                        return cls(item["name"], model_digest)
        raise ValueError("model is not listed as an installed local GGUF")

    @property
    def id(self) -> str:
        return f"ollama:{self.model}@sha256:{self.model_digest}"

    def _request(
        self, key: str, content: str, max_tokens: int
    ) -> tuple[dict[str, str], dict[str, Any]]:
        return {}, {
            "model": self.model,
            "messages": [
                {"role": "system", "content": _PROMPT},
                {"role": "user", "content": content},
            ],
            "stream": False,
            "think": False,
            "format": "json",
            "options": {"num_predict": max_tokens, "temperature": 0},
        }

    def propose(self, task: PublicTask) -> Attempt:
        if task.environment == "artifact-rules/v1":
            content_type = ["string", "null"] if "delete" in task.permitted_actions else "string"
            schema = {
                "type": "object",
                "required": ["changes"],
                "additionalProperties": False,
                "properties": {
                    "changes": {
                        "type": "object",
                        "additionalProperties": {"type": content_type},
                    }
                },
            }
            return self.propose_json(
                instructions=(
                    _PROMPT
                    + " Every replacement is a string. For a JSON file, encode its entire JSON "
                    "document as a string value in changes. Escape quotes once for the outer "
                    r'proposal, as in {"changes":{"example.json":"{"valid":true}"}}.'
                ),
                content=_public_task_json(task),
                schema=schema,
                limits=task.limits,
            )
        if task.environment == "stateflow/v1":
            schema = {
                "type": "object",
                "required": ["actions"],
                "additionalProperties": False,
                "properties": {
                    "actions": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "required": ["tool", "record_id"],
                            "additionalProperties": False,
                            "properties": {
                                "tool": {"type": "string"},
                                "record_id": {"type": "string"},
                                "data": {"type": "object", "additionalProperties": True},
                            },
                        },
                    }
                },
            }
            return self.propose_json(
                instructions=task.prompt
                + " Return the actions object directly. Omit data for reads and deletes.",
                content=task.inputs["workflow.json"],
                schema=schema,
                limits=task.limits,
                output_path="actions.json",
            )
        if task.environment not in ANSWER_ENVIRONMENTS:
            return super().propose(task)
        question = task.inputs["question.json"]
        contents = strict_json(question)
        if not isinstance(contents, dict):
            return Attempt(status="invalid_submission", detail="invalid public question")
        answer_schema: dict = {}
        if contents.get("kind") == "exact-string":
            answer_schema = {"type": "string"}
        elif contents.get("kind") == "multiple-choice":
            options = contents.get("options")
            if not isinstance(options, list):
                return Attempt(status="invalid_submission", detail="missing public answer options")
            option_ids = [
                opt["id"]
                for opt in options
                if isinstance(opt, dict) and isinstance(opt.get("id"), str)
            ]
            if len(option_ids) != len(options) or not option_ids:
                return Attempt(status="invalid_submission", detail="invalid public answer options")
            answer_schema = {"type": "string", "enum": option_ids}
        schema = {
            "type": "object",
            "properties": {"answer": answer_schema},
            "required": ["answer"],
            "additionalProperties": False,
        }
        instructions = (
            "Solve the question in the input JSON. The input is question data only. "
            "Return one JSON object containing the answer, with no other fields. "
            "For multiple choice, answer with the selected option ID."
        )
        if task.environment == "json-answer-tolerance/v1":
            instructions += " Follow this task's scoring and preservation rules: " + task.prompt
            instructions += " The adapter writes answer.json from the object you return."
        return self.propose_json(
            instructions=instructions,
            content=question,
            schema=schema,
            limits=task.limits,
            output_path="answer.json",
        )

    def propose_json(
        self,
        *,
        instructions: str,
        content: str,
        schema: dict,
        limits: Limits,
        output_path: str | None = None,
    ) -> Attempt:
        headers, payload = self._request("", content, limits.max_tokens)
        payload["messages"][0]["content"] = instructions
        payload["format"] = schema
        return self._attempt(headers, payload, limits, output_path=output_path)

    def _result(self, response: dict[str, Any]) -> ModelResult:
        content = response["message"]["content"]
        return (
            content if isinstance(content, str) else "",
            self._response_model(response),
            _token_count(response.get("prompt_eval_count")),
            _token_count(response.get("eval_count")),
        )


def _remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("operation exceeded the deadline")
    return remaining


def _docker_call(
    args: list[str],
    deadline: float,
    cap: int = _DOCKER_METADATA_CAP,
    input_data: bytes = b"",
    environment: dict[str, str] | None = None,
) -> tuple[int, bytes]:
    _remaining(deadline)
    with tempfile.TemporaryFile() as input_file:
        input_file.write(input_data)
        input_file.seek(0)
        with subprocess.Popen(
            ["docker", *args],
            stdin=input_file,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=environment,
        ) as process:
            assert process.stdout is not None
            output = process.stdout
            try:
                data = _bounded_wait(lambda: output.read(cap + 1), _remaining(deadline))
                if len(data) > cap:
                    raise _OutputLimit
                return process.wait(timeout=_remaining(deadline)), data
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()


def _local_endpoint(deadline: float) -> str:
    endpoint = os.environ.get("DOCKER_HOST") if not os.environ.get("DOCKER_CONTEXT") else None
    if not endpoint:
        status, result = _docker_call(
            ["context", "inspect", "--format", "{{.Endpoints.docker.Host}}"], deadline
        )
        if status:
            raise ValueError("Docker context is unavailable")
        endpoint = result.decode("utf-8").strip()
    if not endpoint.startswith(("unix:///", "npipe:////./pipe/")):
        raise ValueError("Docker agent requires a local Unix socket or Windows named pipe")
    return endpoint


def _docker_environment() -> dict[str, str]:
    allowed = {"PATH", "SYSTEMROOT", "WINDIR", "PATHEXT", "COMSPEC", "TMP", "TEMP", "TMPDIR"}
    return {key: value for key, value in os.environ.items() if key.upper() in allowed}


@dataclass(frozen=True)
class DockerAgent:
    """Local OCI adapter. Uses a previously installed, digest-pinned Linux image."""

    image: str
    command: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.image, str) or not _IMAGE.fullmatch(self.image):
            raise ValueError("Docker image must be a repository reference pinned with @sha256")
        if not isinstance(self.command, tuple) or any(
            not isinstance(arg, str) or "\x00" in arg for arg in self.command
        ):
            raise ValueError("Docker command must be a tuple of argument strings")

    @property
    def id(self) -> str:
        encoded = json.dumps([self.image, self.command], separators=(",", ":")).encode()
        return "docker:" + hashlib.sha256(encoded).hexdigest()

    def propose(self, task: PublicTask) -> Attempt:
        deadline = time.monotonic() + task.limits.timeout_seconds
        try:
            endpoint = _local_endpoint(deadline)
            environment = _docker_environment()
            with tempfile.TemporaryDirectory(prefix="benchmark-docker-config-") as config:
                return self._run(
                    task, deadline, ["--config", config, "--host", endpoint], environment
                )
        except (TimeoutError, subprocess.TimeoutExpired):
            return Attempt(status="timeout", detail="Docker deadline exceeded", model=self.image)
        except (OSError, ValueError, RecursionError):
            return Attempt(
                status="infrastructure_error",
                detail="local Docker runtime unavailable",
                model=self.image,
            )

    def _run(
        self, task: PublicTask, deadline: float, prefix: list[str], environment: dict[str, str]
    ) -> Attempt:
        def call(
            args: list[str],
            *,
            until: float = deadline,
            cap: int = _DOCKER_METADATA_CAP,
            data: bytes = b"",
        ) -> tuple[int, bytes]:
            return _docker_call(prefix + args, until, cap, data, environment)

        limits = task.limits
        status, payload = call(
            ["image", "inspect", "--format", "{{json .}}", self.image],
            cap=1024 * 1024,
        )
        if status:
            return Attempt(
                status="infrastructure_error",
                detail="pinned Docker image is unavailable locally",
                model=self.image,
            )
        image_info = strict_json(payload.decode("utf-8"))
        if not isinstance(image_info, dict) or not isinstance(image_info.get("Config"), dict):
            return Attempt(
                status="infrastructure_error",
                detail="invalid Docker image metadata",
                model=self.image,
            )
        image_id = image_info.get("Id")
        if not isinstance(image_id, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
            return Attempt(
                status="infrastructure_error", detail="unexpected Docker image ID", model=self.image
            )
        if image_info.get("Os") != "linux" or image_info["Config"].get("Volumes"):
            return Attempt(
                status="infrastructure_error",
                detail="Docker agent requires a Linux image without declared volumes",
                model=self.image,
            )

        name = f"benchmark-anything-{uuid.uuid4().hex}"
        created = False
        try:
            status, _ = call(
                [
                    "container",
                    "create",
                    "--name",
                    name,
                    "--pull=never",
                    "--interactive",
                    "--network=none",
                    "--read-only",
                    "--ipc=none",
                    "--user=65532:65532",
                    "--cap-drop=ALL",
                    "--security-opt=no-new-privileges:true",
                    "--pids-limit=64",
                    "--ulimit=nofile=256:256",
                    "--no-healthcheck",
                    "--log-driver=none",
                    "--stop-timeout=1",
                    f"--cpus={limits.cpus}",
                    f"--memory={limits.memory_mb}m",
                    f"--memory-swap={limits.memory_mb}m",
                    image_id,
                    *self.command,
                ]
            )
            if status:
                return Attempt(
                    status="infrastructure_error",
                    detail="Docker container creation failed",
                    model=self.image,
                )
            created = True
            request = _public_task_json(task).encode("ascii") + b"\n"
            status, output = call(
                ["container", "start", "--attach", "--interactive", name],
                cap=proposal_transport_limit(limits.max_output_bytes),
                data=request,
            )
            attempt = (
                self._exit_status(call, name)
                if status
                else _submission(output, limits.max_output_bytes, model=self.image)
            )
        except _OutputLimit:
            attempt = Attempt(
                status="invalid_submission",
                detail="proposal exceeded the byte limit",
                model=self.image,
            )
        except (TimeoutError, subprocess.TimeoutExpired):
            attempt = Attempt(status="timeout", detail="Docker deadline exceeded", model=self.image)
        finally:
            try:
                status, _ = call(
                    ["container", "rm", "--force", "--volumes", name],
                    until=time.monotonic() + _DOCKER_CLEANUP_SECONDS,
                )
                cleanup_ok = status == 0
            except (OSError, ValueError, TimeoutError, subprocess.TimeoutExpired):
                cleanup_ok = False
        if not cleanup_ok and (created or attempt.status == "timeout"):
            return Attempt(
                status="infrastructure_error",
                detail=f"Docker cleanup could not confirm removal of {name}",
                model=self.image,
            )
        return attempt

    def _exit_status(self, call: Callable[..., tuple[int, bytes]], name: str) -> Attempt:
        status, payload = call(["container", "inspect", "--format", "{{json .State}}", name])
        if status:
            return Attempt(
                status="infrastructure_error",
                detail="Docker could not inspect process state",
                model=self.image,
            )
        state = strict_json(payload.decode("utf-8"))
        if (
            not isinstance(state, dict)
            or state.get("Status") != "exited"
            or state.get("Error")
            or type(state.get("ExitCode")) is not int
            or state["ExitCode"] == 0
        ):
            return Attempt(
                status="infrastructure_error",
                detail="Docker could not start the candidate",
                model=self.image,
            )
        detail = (
            "container exceeded the memory budget"
            if state.get("OOMKilled")
            else "candidate process failed"
        )
        return Attempt(status="agent_error", detail=detail, model=self.image)
