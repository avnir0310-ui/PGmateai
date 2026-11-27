"""Session role and permission helpers shared across pages and the AI agent."""

from __future__ import annotations

import streamlit as st


def get_session_context() -> dict[str, int | str | None]:
    """Return active role, assigned property (for Managers), and tenant ID (for Tenants)."""
    role = st.session_state.get("user_role", "Admin")
    assigned_property_id = (
        st.session_state.get("assigned_property_id")
        if role == "Property Manager"
        else None
    )
    active_tenant_id = (
        st.session_state.get("active_tenant_id") if role == "Tenant" else None
    )
    return {
        "role": role,
        "assigned_property_id": assigned_property_id,
        "active_tenant_id": active_tenant_id,
    }


def is_admin() -> bool:
    return st.session_state.get("user_role", "Admin") == "Admin"


def is_manager_or_admin() -> bool:
    return st.session_state.get("user_role", "Admin") in ("Admin", "Property Manager")
