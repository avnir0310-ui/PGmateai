"""Google Gemini conversational agent with SQLite tool calling and confirmation guardrails."""

from __future__ import annotations

from typing import Any

from google import genai
from google.genai import types

from agent.guardrails import (
    check_tool_permission,
    format_action_preview,
    is_write_tool,
)
from agent.prompts import build_system_prompt
from agent.tools import GEMINI_TOOL_DECLARATIONS, execute_tool
from config import get_llm_api_key, get_llm_model


def _create_gemini_client(api_key: str) -> genai.Client:
    """Create a google-genai Client for the Google Gemini API."""
    return genai.Client(api_key=api_key)


def _friendly_api_error(exc: Exception) -> str:
    msg = str(exc)
    lower = msg.lower()
    if "api_key_invalid" in lower or "api key not valid" in lower or "401" in lower or "403" in lower or "unauthenticated" in lower:
        return (
            "Your Google Gemini API key could not be authenticated. Please check `LLM_API_KEY` in "
            "**Settings → AI & API Key** (or `.env`) and ensure you pasted a valid Gemini API key."
        )
    if "quota" in lower or "429" in lower or "resource_exhausted" in lower:
        return "Gemini API rate limit or quota was reached. Please wait a moment and try again."
    if "timeout" in lower or "timed out" in lower:
        return "The AI request timed out. Please try again in a few seconds."
    return f"The AI assistant could not complete that request right now: {msg}"


def _build_contents(chat_history: list[dict[str, str]], user_message: str) -> list[types.Content]:
    contents: list[types.Content] = []
    # Keep recent conversation turns for context while limiting token usage
    for msg in chat_history[-10:]:
        role = "user" if msg["role"] == "user" else "model"
        text = str(msg.get("content") or "").strip()
        if text:
            contents.append(types.Content(role=role, parts=[types.Part.from_text(text=text)]))
    contents.append(types.Content(role="user", parts=[types.Part.from_text(text=user_message)]))
    return contents


def run_agent_turn(
    user_message: str,
    chat_history: list[dict[str, str]],
    ctx: dict[str, Any],
) -> dict[str, Any]:
    """Run one conversational turn with Gemini function calling + RBAC + write confirmation."""
    api_key = get_llm_api_key()
    if not api_key:
        return {
            "reply": (
                "Google Gemini API key is not configured yet. Go to **Settings → AI & API Key** "
                "(or edit `.env`) to add your `LLM_API_KEY`. All other property management pages "
                "continue to work normally."
            ),
            "pending_action": None,
            "tools_used": [],
        }

    model_name = get_llm_model()
    system_instruction = build_system_prompt(ctx)
    contents = _build_contents(chat_history, user_message)
    config = types.GenerateContentConfig(
        system_instruction=system_instruction,
        tools=[types.Tool(function_declarations=GEMINI_TOOL_DECLARATIONS)],
        temperature=0.2,
    )

    client = _create_gemini_client(api_key)
    tools_used: list[str] = []

    def _call_model(current_contents: list[types.Content]) -> Any:
        return client.models.generate_content(
            model=model_name,
            contents=current_contents,
            config=config,
        )

    try:
        for _ in range(5):
            response = _call_model(contents)
            fn_calls = response.function_calls or []

            if not fn_calls:
                reply_text = (response.text or "").strip()
                if not reply_text:
                    reply_text = "I checked your records, but could not generate a summary. Please try rephrasing your question."
                return {
                    "reply": reply_text,
                    "pending_action": None,
                    "tools_used": tools_used,
                }

            # Append model's tool-call turn
            if response.candidates and response.candidates[0].content:
                contents.append(response.candidates[0].content)

            fn_response_parts: list[types.Part] = []

            for call in fn_calls:
                tool_name = call.name
                tool_args = dict(call.args or {})
                perm_err = check_tool_permission(tool_name, ctx)
                if perm_err:
                    fn_response_parts.append(
                        types.Part.from_function_response(
                            name=tool_name,
                            response={"ok": False, "error": perm_err},
                        )
                    )
                    continue

                # Intercept ANY write tool for explicit user confirmation!
                if is_write_tool(tool_name):
                    preview = format_action_preview(tool_name, tool_args)
                    return {
                        "reply": (
                            "Before I save this change to the database, please review and confirm:\n\n"
                            f"{preview}\n\n"
                            "Click **Confirm & Execute** below to proceed, or **Cancel** to discard."
                        ),
                        "pending_action": {
                            "tool_name": tool_name,
                            "args": tool_args,
                            "preview": preview,
                        },
                        "tools_used": tools_used,
                    }

                tools_used.append(tool_name)
                result = execute_tool(tool_name, tool_args, ctx)
                fn_response_parts.append(
                    types.Part.from_function_response(
                        name=tool_name,
                        response=result,
                    )
                )

            contents.append(types.Content(role="user", parts=fn_response_parts))

        return {
            "reply": "I reached the maximum tool lookup steps for this message. Please try asking a more specific question.",
            "pending_action": None,
            "tools_used": tools_used,
        }
    except Exception as exc:
        return {
            "reply": _friendly_api_error(exc),
            "pending_action": None,
            "tools_used": tools_used,
        }


def confirm_and_execute_action(
    pending_action: dict[str, Any], ctx: dict[str, Any]
) -> dict[str, Any]:
    """Execute a previously staged write action after explicit user confirmation."""
    tool_name = str(pending_action.get("tool_name") or "")
    tool_args = dict(pending_action.get("args") or {})
    perm_err = check_tool_permission(tool_name, ctx)
    if perm_err:
        return {"ok": False, "error": perm_err}
    return execute_tool(tool_name, tool_args, ctx)
