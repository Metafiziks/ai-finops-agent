"""Log tokens, latency and outcome for every model call the agent makes.

One JSON line per call, prefixed FINOPS_USAGE, on the normal log stream (and in the file
named by FINOPS_USAGE_LOG, if set). Summarise with: python3 -m finops summarize <log>
No prompts, answers or user identifiers are recorded.
"""

import contextvars
import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone

from agent_framework import ChatContext, ChatMiddleware

logger = logging.getLogger("finops.usage")
_request_id: contextvars.ContextVar[str] = contextvars.ContextVar("finops_request_id", default="")


def _role(message) -> str:
    role = getattr(message, "role", "")
    return str(getattr(role, "value", role))


class UsageLoggingMiddleware(ChatMiddleware):
    async def process(self, context: ChatContext, call_next) -> None:
        # A turn starts when the newest message is the user's; tool follow-ups keep its id.
        if not _request_id.get() or (context.messages and _role(context.messages[-1]) == "user"):
            _request_id.set(uuid.uuid4().hex)
        request_id, started = _request_id.get(), time.monotonic()

        def record(response, outcome: str):
            try:
                self._emit(context, response, request_id, outcome, (time.monotonic() - started) * 1000)
            except Exception:  # logging must never break an answer
                logger.warning("Usage logging failed", exc_info=True)
            return response

        if context.stream:
            context.stream_result_hooks.append(lambda response: record(response, "ok"))
        try:
            await call_next()
        except Exception:
            record(None, "error")
            raise
        if not context.stream:
            record(context.result, "ok")

    @staticmethod
    def _emit(context, response, request_id, outcome, latency_ms) -> None:
        usage = getattr(response, "usage_details", None) or {}
        model = os.environ.get("AZURE_AI_MODEL_DEPLOYMENT_NAME") or getattr(response, "model", "") or ""
        line = json.dumps({
            "ts": datetime.now(timezone.utc).isoformat(),
            "run_id": "runtime",
            "workflow": os.environ.get("FINOPS_WORKFLOW", "search-agent"),
            "model": model,
            "request_id": request_id,
            "outcome": outcome,
            "latency_ms": round(latency_ms, 1),
            "input_tokens": usage.get("input_token_count") or 0,
            "cached_input_tokens": usage.get("cache_read_input_token_count") or 0,
            "cache_write_tokens": usage.get("cache_creation_input_token_count") or 0,
            "output_tokens": usage.get("output_token_count") or 0,
            "reasoning_tokens": usage.get("reasoning_output_token_count") or 0,
        })
        logger.info("FINOPS_USAGE %s", line)
        path = os.environ.get("FINOPS_USAGE_LOG")
        if path:
            with open(path, "a") as handle:
                handle.write(line + "\n")
