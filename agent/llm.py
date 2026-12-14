
from __future__ import annotations

import logging
import time
from functools import lru_cache
from typing import TypeVar

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from pydantic import BaseModel

from . import config

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    pass


@lru_cache(maxsize=4)
def _model(name: str):
    from langchain_google_genai import ChatGoogleGenerativeAI

    return ChatGoogleGenerativeAI(model=name, max_retries=1, timeout=45)


def _models() -> list[str]:
    names = [config.GEMINI_MODEL]
    if config.GEMINI_FALLBACK_MODEL and config.GEMINI_FALLBACK_MODEL != config.GEMINI_MODEL:
        names.append(config.GEMINI_FALLBACK_MODEL)
    return names


def _is_overloaded(e: Exception) -> bool:
    text = str(e)
    return any(code in text for code in ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED", "404", "NOT_FOUND"))


def call_structured(schema: type[T], system: str, user: str, attempts: int = 2) -> T:
    msgs = [SystemMessage(system), HumanMessage(user)]
    errors = []
    for name in _models():
        runnable = _model(name).with_structured_output(schema)
        for i in range(attempts):
            try:
                out = runnable.invoke(msgs)
                if isinstance(out, dict):
                    out = schema.model_validate(out)
                if out is None:
                    raise ValueError("model returned no structured output")
                return out
            except Exception as e:  # malformed JSON, validation error, 429, 503, timeout
                errors.append(f"{name} try {i + 1}: {type(e).__name__}: {e}"[:300])
                log.warning(errors[-1][:160])
                if _is_overloaded(e):
                    break  # model is busy or quota is gone: switch to the fallback model now
                time.sleep(1.5 * (i + 1))
    raise LLMError("; ".join(errors))


def call_with_tools(tools: list, messages: list) -> AIMessage:
    """messages: a full chat history (system, human, AI tool calls, tool results)."""
    msgs = messages
    errors = []
    for name in _models():
        try:
            return _model(name).bind_tools(tools).invoke(msgs)
        except Exception as e:
            errors.append(f"{name}: {type(e).__name__}: {e}"[:300])
            log.warning(errors[-1])
    raise LLMError("; ".join(errors))
