"""Conversational PGmate AI Assistant page powered by Google Gemini + SQLite tools."""

from __future__ import annotations

import streamlit as st

from agent.agent import confirm_and_execute_action, run_agent_turn
from config import get_llm_model, get_llm_provider, has_llm_api_key
from utils.session import get_session_context
from utils.ui import render_alert_item, render_page_header

EXAMPLE_PROMPTS_ADMIN = [
    "Which rooms are vacant?",
    "Who hasn't paid rent this month?",
    "Summarize today's property status",
    "Add an inquiry for Rahul, 9876543219, budget 8000",
    "Raise a maintenance ticket for room 204: bathroom tap is leaking",
]

EXAMPLE_PROMPTS_TENANT = [
    "Which rooms are currently available?",
    "What is my rent payment status?",
    "Show my open complaints",
    "My bathroom tap is leaking, please raise a maintenance ticket",
]


def _ensure_chat_state() -> None:
    if "ai_chat_messages" not in st.session_state:
        st.session_state["ai_chat_messages"] = []
    if "pending_ai_action" not in st.session_state:
        st.session_state["pending_ai_action"] = None


def _process_user_prompt(prompt: str, ctx: dict) -> None:
    cleaned = prompt.strip()
    if not cleaned:
        return

    # Clear any stale unconfirmed action when starting a new prompt
    st.session_state["pending_ai_action"] = None
    history_before = list(st.session_state["ai_chat_messages"])
    st.session_state["ai_chat_messages"].append({"role": "user", "content": cleaned})

    with st.spinner("PGmate AI is checking your live database..."):
        result = run_agent_turn(cleaned, history_before, ctx)

    st.session_state["ai_chat_messages"].append(
        {
            "role": "assistant",
            "content": result["reply"],
            "tools_used": result.get("tools_used", []),
        }
    )
    if result.get("pending_action"):
        st.session_state["pending_ai_action"] = result["pending_action"]


def render() -> None:
    _ensure_chat_state()
    ctx = get_session_context()
    role = str(ctx["role"])
    api_ok = has_llm_api_key()

    render_page_header(
        title="PGmate AI Assistant",
        subtitle="Ask natural-language questions or request actions backed strictly by live SQLite data",
        badge=f"Gemini · {role}",
    )

    if not api_ok:
        render_alert_item(
            "Google Gemini API key is not configured yet. Go to Settings → AI & API Key (or update .env) "
            "to paste your LLM_API_KEY. All other property management features work normally without it.",
            level="warning",
        )
    else:
        top1, top2 = st.columns([3.5, 1])
        with top1:
            st.caption(
                f"Connected model: `{get_llm_provider()} / {get_llm_model()}` · "
                f"Active permission scope: **{role}** · All write actions require your confirmation."
            )
        with top2:
            if st.button("Clear Chat", key="btn_clear_ai_chat"):
                st.session_state["ai_chat_messages"] = []
                st.session_state["pending_ai_action"] = None
                st.rerun()

    # Quick-try example prompts
    prompts = EXAMPLE_PROMPTS_TENANT if role == "Tenant" else EXAMPLE_PROMPTS_ADMIN
    st.markdown("**Try asking:**")
    cols = st.columns(len(prompts))
    for idx, sample_q in enumerate(prompts):
        with cols[idx]:
            if st.button(sample_q, key=f"ai_sample_{idx}", disabled=not api_ok):
                _process_user_prompt(sample_q, ctx)
                st.rerun()

    st.divider()

    # Chat history
    if not st.session_state["ai_chat_messages"]:
        with st.chat_message("assistant"):
            st.markdown(
                f"Hello! I'm **PGmate AI** (active role: **{role}**). "
                "Ask me about vacant rooms, rent dues, tenant details, inquiries, complaints, or maintenance tickets — "
                "I always query your live SQLite database directly and ask for your confirmation before making any changes."
            )
    else:
        for msg in st.session_state["ai_chat_messages"]:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])
                tools = msg.get("tools_used") or []
                if tools:
                    st.caption(f"Database tools used: `{', '.join(tools)}`")

    # Confirmation guardrail UI for pending write actions
    pending = st.session_state.get("pending_ai_action")
    if pending:
        st.warning("Confirmation required before writing to the database:")
        st.markdown(pending["preview"])
        c1, c2 = st.columns([1, 4])
        with c1:
            if st.button("Confirm & Execute", type="primary", key="btn_confirm_ai_action"):
                outcome = confirm_and_execute_action(pending, ctx)
                st.session_state["pending_ai_action"] = None
                if outcome.get("ok"):
                    msg_text = f"Confirmed and completed: {outcome.get('message', 'Action succeeded.')}"
                    st.session_state["ai_chat_messages"].append({"role": "assistant", "content": msg_text})
                else:
                    msg_text = f"Could not complete action: {outcome.get('error', 'Unknown error')}"
                    st.session_state["ai_chat_messages"].append({"role": "assistant", "content": msg_text})
                st.rerun()
        with c2:
            if st.button("Cancel", key="btn_cancel_ai_action"):
                st.session_state["pending_ai_action"] = None
                st.session_state["ai_chat_messages"].append(
                    {"role": "assistant", "content": "Action cancelled — no changes were made to the database."}
                )
                st.rerun()

    # Chat input
    user_input = st.chat_input(
        "Ask PGmate AI anything about your properties, rooms, tenants, rent, or tickets...",
        disabled=not api_ok,
    )
    if user_input:
        _process_user_prompt(user_input, ctx)
        st.rerun()
