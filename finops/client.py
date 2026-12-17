"""Azure OpenAI Responses API over the standard library. Entra ID only; no keys."""

import json
import os
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from .pricing import Usage

ALLOWED_HOST_SUFFIXES = (".openai.azure.com", ".cognitiveservices.azure.com", ".services.ai.azure.com")
TOKEN_RESOURCE = "https://cognitiveservices.azure.com"
RETRYABLE_STATUS = {408, 409, 429, 500, 502, 503, 504}


@dataclass
class ModelResponse:
    output: list
    usage: Usage
    status: str = "completed"

    @property
    def text(self) -> str:
        return " ".join(
            part.get("text", "")
            for item in self.output if item.get("type") == "message"
            for part in item.get("content", []) if part.get("type") in ("output_text", "text")
        ).strip()

    @property
    def tool_calls(self) -> list[dict]:
        return [item for item in self.output if item.get("type") == "function_call"]


@dataclass
class ModelError(Exception):
    message: str
    status: int | None = None
    retryable: bool = False
    retry_after: float | None = None
    usage: Usage = field(default_factory=Usage)

    def __str__(self) -> str:
        return self.message


def parse_usage(raw: dict | None) -> Usage:
    raw = raw or {}
    details_in = raw.get("input_tokens_details") or {}
    details_out = raw.get("output_tokens_details") or {}
    return Usage(
        input_tokens=raw.get("input_tokens") or 0,
        cached_input_tokens=details_in.get("cached_tokens") or 0,
        cache_write_tokens=details_in.get("cache_write_tokens") or 0,
        output_tokens=raw.get("output_tokens") or 0,
        reasoning_tokens=details_out.get("reasoning_tokens") or 0,
    )


def check_endpoint(endpoint: str) -> str:
    """A bearer token is only ever sent to an Azure AI host over HTTPS."""
    parsed = urllib.parse.urlparse(endpoint)
    host = parsed.hostname or ""
    if parsed.scheme != "https" or parsed.username or not host.endswith(ALLOWED_HOST_SUFFIXES):
        raise ValueError(f"Refusing to send credentials to {endpoint!r}: not an Azure AI endpoint")
    return f"https://{parsed.netloc}"


class AzureCliToken:
    def __init__(self):
        self._token, self._expires = "", 0.0

    def reset(self) -> None:
        self._expires = 0.0

    def __call__(self) -> str:
        if time.time() > self._expires:
            command = ["az", "account", "get-access-token", "--resource", TOKEN_RESOURCE,
                       "--query", "accessToken", "-o", "tsv"]
            if os.environ.get("FINOPS_SUBSCRIPTION"):  # picks the tenant without changing your az default
                command += ["--subscription", os.environ["FINOPS_SUBSCRIPTION"]]
            result = subprocess.run(command, capture_output=True, text=True, check=True)
            self._token, self._expires = result.stdout.strip(), time.time() + 900
        return self._token


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class AzureResponsesClient:
    simulated = False

    def __init__(self, endpoint: str, token=None, timeout: float = 180):
        self.url = check_endpoint(endpoint) + "/openai/v1/responses"
        self.token = token or AzureCliToken()
        self.timeout = timeout
        self._opener = urllib.request.build_opener(_NoRedirect)

    def create(self, model, *, instructions, input, tools=None, max_output_tokens=None, context=None) -> ModelResponse:
        body = {"model": model.deployment, "instructions": instructions, "input": input, "store": False}
        if tools:
            body["tools"] = tools
        if max_output_tokens:
            body["max_output_tokens"] = max_output_tokens
        if model.reasoning:
            body["include"] = ["reasoning.encrypted_content"]
            if model.reasoning_effort:
                body["reasoning"] = {"effort": model.reasoning_effort}
        request = urllib.request.Request(self.url, data=json.dumps(body).encode(), method="POST")
        request.add_header("Authorization", f"Bearer {self.token()}")
        request.add_header("Content-Type", "application/json")
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                result = json.load(response)
        except urllib.error.HTTPError as error:
            if error.code == 401 and hasattr(self.token, "reset"):
                self.token.reset()  # expired mid-run: fetch a new one and try again
            retry_after = error.headers.get("retry-after") if error.headers else None
            raise ModelError(
                f"HTTP {error.code}: {error.read().decode(errors='replace')[:300]}",
                status=error.code, retryable=error.code in RETRYABLE_STATUS | {401},
                retry_after=float(retry_after) if retry_after and retry_after.isdigit() else None,
            ) from None
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as error:
            raise ModelError(f"Request failed: {error}", retryable=True) from None

        usage = parse_usage(result.get("usage"))
        status = result.get("status", "")
        if status == "failed":
            detail = json.dumps(result.get("error"))[:300]
            raise ModelError(f"status=failed: {detail}", status=200, retryable="rate_limit" in detail, usage=usage)
        return ModelResponse(output=result.get("output", []), usage=usage, status=status)
