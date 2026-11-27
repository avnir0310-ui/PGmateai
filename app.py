"""Main Streamlit entry point for PGmate AI."""

from __future__ import annotations

import streamlit as st

from config import APP_NAME, APP_VERSION
from database import DatabaseError, init_db
from pages import (
    ai_assistant,
    complaints,
    dashboard,
    inquiries,
    maintenance,
    payments,
    properties,
    reports,
    rooms,
    settings,
    tenants,
)
from utils.ui import inject_custom_css, render_sidebar_brand

st.set_page_config(
    page_title=APP_NAME,
    page_icon="🏢",
    layout="wide",
    initial_sidebar_state="expanded",
)

NAV_PAGES = {
    "📊 Overview Dashboard": dashboard.render,
    "🤖 AI Assistant": ai_assistant.render,
    "🏠 Properties": properties.render,
    "🛏️ Rooms & Availability": rooms.render,
    "👥 Tenants": tenants.render,
    "📋 Rental Inquiries": inquiries.render,
    "💳 Rent & Payments": payments.render,
    "🔧 Maintenance": maintenance.render,
    "📢 Complaints": complaints.render,
    "📈 Reports": reports.render,
    "⚙️ Settings": settings.render,
}


def _ensure_session_defaults() -> None:
    if "user_role" not in st.session_state:
        st.session_state["user_role"] = "Admin"
    if "assigned_property_id" not in st.session_state:
        st.session_state["assigned_property_id"] = None
    if "active_tenant_id" not in st.session_state:
        st.session_state["active_tenant_id"] = None


def main() -> None:
    inject_custom_css()
    _ensure_session_defaults()

    # Initialize SQLite database automatically on startup
    try:
        init_db()
    except DatabaseError as exc:
        st.error(f"Database initialization error: {exc}")
        st.stop()

    render_sidebar_brand()
    st.sidebar.markdown("---")

    selected_label = st.sidebar.radio(
        label="Navigation",
        options=list(NAV_PAGES.keys()),
        label_visibility="collapsed",
    )

    st.sidebar.markdown("---")
    st.sidebar.caption(f"Role: **{st.session_state['user_role']}**")
    st.sidebar.caption(f"{APP_NAME} · {APP_VERSION}")

    render_page = NAV_PAGES[selected_label]
    render_page()


if __name__ == "__main__":
    main()
