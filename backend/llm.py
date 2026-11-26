from __future__ import annotations

import json
from dataclasses import dataclass

import anthropic
from anthropic import Anthropic

from backend.errors import LLMError


def complete(client: Anthropic, *, model: str, system: str, user: str, max_tokens: int) -> str:
    message = _create(client, model=model, system=system, user=user, max_tokens=max_tokens)
    return _text(message)


@dataclass(frozen=True)
class ToolReply:
    """What the model passed to the tool, or None when it called none; `text` is what it wrote
    besides, and `raw` its whole answer, for a look at what went wrong."""

    input: dict | None
    text: str
    raw: str


def call_tool(
    client: Anthropic, *, model: str, system: str, user: str, max_tokens: int, tool: dict
) -> ToolReply:
    """The model's answer through `tool`, which it is made to call: the API holds it to the schema."""
    message = _create(
        client,
        model=model,
        system=system,
        user=user,
        max_tokens=max_tokens,
        tools=[tool],
        tool_choice={"type": "tool", "name": tool["name"]},
    )
    calls = [block for block in message.content if block.type == "tool_use" and block.name == tool["name"]]
    tool_input = calls[0].input if calls and isinstance(calls[0].input, dict) else None
    text = _text(message)
    raw = "\n".join(
        [f"stop_reason: {getattr(message, 'stop_reason', None)}"]
        + [json.dumps(call.input, ensure_ascii=False, indent=2) for call in calls]
        + [text]
    )
    return ToolReply(input=tool_input, text=text, raw=raw)


def _create(client: Anthropic, *, model: str, system: str, user: str, max_tokens: int, **tool_options):
    try:
        return client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            **tool_options,
        )
    except anthropic.APIStatusError as error:
        raise LLMError(_status_error_message(error, model)) from error
    except anthropic.APIConnectionError as error:
        raise LLMError(
            f"Could not reach the Anthropic API ({error}). Check your internet connection "
            "and try again."
        ) from error


def _text(message) -> str:
    return "".join(block.text for block in message.content if block.type == "text")


def _status_error_message(error: anthropic.APIStatusError, model: str) -> str:
    detail = _api_message(error)
    if isinstance(error, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
        return (
            f"The Anthropic API rejected the API key ({detail}). Check ANTHROPIC_API_KEY "
            "in your .env file and try again."
        )
    if "credit balance" in detail.lower():
        return (
            "The Anthropic account has no credit left, so nothing could be generated. "
            "Top up the balance under Plans & Billing in the Anthropic Console, then try again."
        )
    if isinstance(error, anthropic.NotFoundError):
        return (
            f"The Anthropic API does not know the model '{model}' ({detail}). "
            "Set ANTHROPIC_MODEL in your .env file to a model your account can use."
        )
    if isinstance(error, anthropic.RateLimitError):
        return f"The Anthropic API rate limit was hit ({detail}). Wait a minute and try again."
    if error.status_code >= 500:
        return (
            f"The Anthropic API is currently unavailable ({detail}). "
            "This is a problem on their side — try again in a few minutes."
        )
    return f"The Anthropic API refused the request ({detail})."


def _api_message(error: anthropic.APIStatusError) -> str:
    body = getattr(error, "body", None)
    if isinstance(body, dict):
        inner = body.get("error")
        if isinstance(inner, dict) and isinstance(inner.get("message"), str):
            return inner["message"]
    return str(error)
