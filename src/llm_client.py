"""Synchronous, bounded LM Studio transport. No fallback model or generated answers."""
import json
import os
import re
import time
from contextlib import contextmanager
from pathlib import Path

import requests
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .data_loader import ROOT

load_dotenv(ROOT / ".env")


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    model: str = Field(default_factory=lambda: os.getenv("VERITAS_MODEL", "phi-4-mini-instruct"), min_length=1)
    temperature: float = Field(default_factory=lambda: float(os.getenv("VERITAS_TEMPERATURE", "0")), ge=0, le=2)
    max_tokens: int = Field(default_factory=lambda: int(os.getenv("VERITAS_MAX_TOKENS", "256")), ge=16, le=4096)
    timeout: float = Field(default_factory=lambda: float(os.getenv("VERITAS_TIMEOUT", "120")), ge=1, le=600)
    retries: int = Field(default=1, ge=0, le=2)


class InferenceError(RuntimeError):
    def __init__(self, kind, detail, trace=None):
        self.kind, self.trace = kind, trace or {}
        super().__init__(detail)


@contextmanager
def exclusive(path: Path, *, wait=0):
    """OS releases the advisory lock after a crash. Shared by CLI and API processes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        if not stream.seek(0, 2):
            stream.write(b"0")
            stream.flush()
        end = time.monotonic() + wait
        while True:
            stream.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= end:
                    raise InferenceError("busy", "Local inference resource is busy")
                time.sleep(0.1)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)


class LMClient:
    def __init__(self, settings=None, base_url=None):
        self.settings = settings or Settings()
        self.base_url = (base_url or os.getenv("VERITAS_LM_URL", "http://localhost:1234/v1")).rstrip("/")
        token = os.getenv("VERITAS_LM_TOKEN")
        self.headers = {"Authorization": f"Bearer {token}"} if token else {}

    def models(self):
        try:
            response = requests.get(self.base_url + "/models", headers=self.headers, timeout=(3, 5))
            response.raise_for_status()
            return [item["id"] for item in response.json()["data"]]
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            raise InferenceError("connectivity", f"Model discovery failed: {exc}") from exc

    def discover(self):
        ids = self.models()
        if self.settings.model in ids:
            return self.settings.model
        key = re.sub(r"[^a-z0-9]", "", self.settings.model.lower())
        matches = [i for i in ids if key in re.sub(r"[^a-z0-9]", "", i.lower()) and "embed" not in i.lower()]
        if len(matches) == 1:
            return matches[0]
        raise InferenceError("model_unavailable", f"Requested {self.settings.model!r}; available identifiers: {ids}")

    def complete(self, model, messages, schema, *, allowed_answer=None):
        spec = schema.model_json_schema()
        if allowed_answer is not None:
            spec["properties"]["answer"]["enum"] = [allowed_answer]
        payload = dict(model=model, messages=messages, temperature=self.settings.temperature,
                       max_tokens=self.settings.max_tokens, stream=False,
                       response_format={"type": "json_schema", "json_schema": {"name": schema.__name__, "schema": spec}})
        started = time.perf_counter()
        with exclusive(ROOT / "results/.locks/inference", wait=self.settings.timeout):
            for attempt in range(1, self.settings.retries + 2):
                try:
                    response = requests.post(self.base_url + "/chat/completions", headers=self.headers, json=payload,
                                             timeout=(min(5, self.settings.timeout), self.settings.timeout))
                    response.raise_for_status()
                    break
                except requests.RequestException as exc:
                    status = exc.response.status_code if exc.response is not None else None
                    transient = status is None or status in (408, 429, 500, 502, 503, 504)
                    if attempt > self.settings.retries or not transient:
                        detail = exc.response.text[:400] if exc.response is not None else str(exc)
                        raise InferenceError("inference_error", detail, {"attempts": attempt, "http_status": status,
                                             "latency_s": time.perf_counter() - started}) from exc
                    time.sleep(0.25 * attempt)
        trace = {"latency_s": time.perf_counter() - started, "attempts": attempt}
        try:
            data = response.json()
            choice = data["choices"][0]
            raw = choice["message"]["content"]
            trace.update(raw=raw, usage=data.get("usage"), finish_reason=choice.get("finish_reason"),
                         returned_model=data.get("model"))
            if not isinstance(raw, str):
                raise ValueError("Expected a text content field")
            value = re.sub(r"^" + chr(96)*3 + r"(?:json)?\s*|\s*" + chr(96)*3 + "$", "", raw.strip())
            parsed = schema.model_validate(json.loads(value))
            if allowed_answer is not None and parsed.answer != allowed_answer:
                raise ValueError("Formulated answer changed the verified value")
            return parsed, trace
        except (ValueError, KeyError, TypeError, IndexError, ValidationError) as exc:
            raise InferenceError("malformed_response", str(exc)[:600], trace) from exc
