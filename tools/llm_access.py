"""Stateless, single-attempt text adapters for the anagram benchmark tooling."""
from dataclasses import dataclass, field
from http.client import HTTPConnection, HTTPException
import json
import math
import os
from pathlib import Path
from time import perf_counter

from dotenv import dotenv_values
from openai import APIError, DefaultHttpxClient, OpenAI


ROOT = Path(__file__).resolve().parents[1]
OPENAI_MODELS = ("gpt-6.2-astra", "gpt-6-luna")
LOCAL_MODELS = ("qwen3:8b", "gemma3:12b")


@dataclass
class Result:
    requested_model: str
    reported_model: str | None = None
    text: str = ""
    reasoning: str = ""
    usage: dict = field(default_factory=dict)
    elapsed_seconds: float = 0.0
    attempts: int = 0
    error: str | None = None
    finish_reason: str | None = None


def api_key(env_file=ROOT / ".env"):
    value = os.environ.get("OPENAI_API_KEY")
    if value is None:
        value = dotenv_values(env_file, interpolate=False, encoding="utf-8-sig").get("OPENAI_API_KEY")
    return (value or "").strip()


def validate(model, output_tokens, timeout):
    if not model.strip() or output_tokens < 1 or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Provide a model ID, positive output-token budget and positive finite timeout.")


def ollama(prompt, model=LOCAL_MODELS[0], *, output_tokens=128, timeout=90, context=2048, thinking=None):
    validate(model, output_tokens, timeout)
    if context < 1:
        raise ValueError("Context length must be positive.")
    payload = dict(model=model, messages=[dict(role="user", content=prompt)], stream=False,
                   options=dict(num_ctx=context, num_predict=output_tokens))
    if model.split(":")[0] == "qwen3":
        if thinking is not None and not isinstance(thinking, bool):
            raise ValueError("Qwen thinking must be a boolean.")
        payload["think"] = False if thinking is None else thinking
    elif thinking is not None:
        raise ValueError("Explicit thinking is supported here for Qwen3 only.")
    result = Result(model, attempts=1)
    begin = perf_counter()
    connection = HTTPConnection("127.0.0.1", 11434, timeout=timeout)
    try:
        connection.request("POST", "/api/chat", json.dumps(payload), {"Content-Type": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            result.error = f"Ollama HTTP {response.status}"
        else:
            data = json.loads(response.read())
            message = data["message"]
            result.reported_model = data["model"]
            result.text = message["content"]
            result.reasoning = message.get("thinking", "")
            result.usage = {k: data[k] for k in ("prompt_eval_count", "eval_count") if k in data}
            result.finish_reason = data.get("done_reason")
            if not data.get("done") or result.finish_reason == "length":
                result.error = "Incomplete response"
            elif not result.text.strip():
                result.error = "Empty final answer"
    except (OSError, HTTPException, ValueError, KeyError, TypeError) as exc:
        result.error = type(exc).__name__
    finally:
        connection.close()
        result.elapsed_seconds = perf_counter() - begin
    return result


def openai_text(prompt, model=OPENAI_MODELS[0], *, output_tokens=128, timeout=90,
                effort=None, env_file=ROOT / ".env"):
    validate(model, output_tokens, timeout)
    result = Result(model)
    key = api_key(env_file)
    if not key:
        result.error = "OpenAI not configured"
        return result
    options = {}
    if effort is not None:
        allowed = {"low", "medium", "high", "xhigh", "max"}
        if model == "gpt-6-luna":
            allowed.add("none")
        if model in OPENAI_MODELS and effort not in allowed:
            raise ValueError(f"Unsupported reasoning effort for {model}.")
        options["reasoning"] = {"effort": effort}
    begin = perf_counter()
    try:
        with OpenAI(api_key=key, base_url="https://api.openai.com/v1", max_retries=0, timeout=timeout,
                    http_client=DefaultHttpxClient(follow_redirects=False, timeout=timeout)) as client:
            result.attempts = 1
            response = client.responses.create(model=model, input=[{"role":"user","content":prompt}],
                        tools=[], tool_choice="none", store=False, max_output_tokens=output_tokens, **options)
            result.reported_model = response.model
            result.text = response.output_text
            result.usage = response.usage.model_dump(exclude_none=True) if response.usage else {}
            result.finish_reason = response.status
            if response.status != "completed":
                detail = getattr(response.incomplete_details, "reason", None)
                result.error = detail or response.status or "Unknown response status"
            elif not result.text.strip():
                result.error = "Empty final answer"
    except APIError as exc:
        status = getattr(exc, "status_code", None)
        result.error = f"OpenAI HTTP {status}" if status else type(exc).__name__
    finally:
        result.elapsed_seconds = perf_counter() - begin
    return result
