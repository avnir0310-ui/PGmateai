"""Settings page: Roles & Users, Rent/Late Fee Rules, Safe API Key Setup, Sample Data, Diagnostics."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from config import (
    APP_VERSION,
    get_currency_symbol,
    get_llm_model,
    get_llm_provider,
    has_llm_api_key,
)
from database import DatabaseError, get_db_path, get_table_row_counts
from modules.property_service import list_properties
from modules.settings_service import (
    USER_ROLES,
    clear_sample_data,
    create_user,
    delete_user,
    get_app_settings,
    has_sample_data,
    list_users,
    load_sample_data,
    save_llm_config,
    save_rent_rules,
    toggle_user_active,
)
from modules.tenant_service import list_tenants
from utils.session import is_admin
from utils.ui import (
    render_dataframe,
    render_empty_state,
    render_kpi_card,
    render_page_header,
)

GEMINI_MODELS = [
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.6-flash",
]


def render() -> None:
    render_page_header(
        title="Settings & System Configuration",
        subtitle="Manage roles, users, rent & late fee rules, Gemini API key, and sample test data",
        badge=f"v{APP_VERSION}",
    )

    try:
        table_counts = get_table_row_counts()
        db_connected = True
        properties = list_properties()
        tenants = list_tenants()
    except DatabaseError as exc:
        db_connected = False
        table_counts = {}
        properties = []
        tenants = []
        st.error(f"Database check failed: {exc}")

    api_ready = has_llm_api_key()
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        render_kpi_card("Database", "Connected" if db_connected else "Error", "SQLite (Foreign Keys ON)", "green" if db_connected else "red")
    with c2:
        render_kpi_card("Gemini API Key", "Configured" if api_ready else "Not Set", f"{get_llm_provider()} / {get_llm_model()}", "teal" if api_ready else "amber")
    with c3:
        render_kpi_card("Active Role", st.session_state.get("user_role", "Admin"), "RBAC session context", "navy")
    with c4:
        render_kpi_card("Currency", get_currency_symbol(), "Configured via .env", "blue")

    t_roles, t_rent, t_ai, t_sample = st.tabs(
        ["Roles & Users", "Rent & Late Fee Rules", "AI & API Key", "Sample Data & Diagnostics"]
    )

    # ------------------------------------------------------------------
    # Tab 1: Active Session Role Switcher + User Management
    # ------------------------------------------------------------------
    with t_roles:
        st.markdown('<div class="pg-section-title">Active Session Role (RBAC Switcher)</div>', unsafe_allow_html=True)
        st.caption(
            "Switch roles to test Admin, Property Manager (single-property scope), or Tenant (own-records-only) permissions across pages and the AI Assistant."
        )

        current_role = st.session_state.get("user_role", "Admin")
        r1, r2 = st.columns(2)
        with r1:
            selected_role = st.selectbox(
                "Session Role",
                USER_ROLES,
                index=USER_ROLES.index(current_role) if current_role in USER_ROLES else 0,
                key="settings_role_sel",
            )
        with r2:
            if selected_role == "Property Manager":
                if properties:
                    pmap = {f"{p['name']} ({p['city']})": p["id"] for p in properties}
                    p_labels = list(pmap.keys())
                    cur_pid = st.session_state.get("assigned_property_id")
                    def_idx = next((i for i, p in enumerate(properties) if p["id"] == cur_pid), 0)
                    chosen_plbl = st.selectbox("Assigned Property", p_labels, index=def_idx, key="settings_mgr_prop")
                    st.session_state["assigned_property_id"] = pmap[chosen_plbl]
                else:
                    st.info("Add a property first to scope a Property Manager.")
                    st.session_state["assigned_property_id"] = None
            elif selected_role == "Tenant":
                if tenants:
                    tmap = {f"{t['full_name']} ({t['tenant_code']} · {t['property_name']} Rm {t['room_number']})": t["id"] for t in tenants}
                    t_labels = list(tmap.keys())
                    cur_tid = st.session_state.get("active_tenant_id")
                    def_idx = next((i for i, t in enumerate(tenants) if t["id"] == cur_tid), 0)
                    chosen_tlbl = st.selectbox("Active Tenant Profile", t_labels, index=def_idx, key="settings_ten_prof")
                    st.session_state["active_tenant_id"] = tmap[chosen_tlbl]
                else:
                    st.info("Register a tenant (or load sample data) to preview the Tenant role.")
                    st.session_state["active_tenant_id"] = None

        if selected_role != current_role:
            st.session_state["user_role"] = selected_role
            st.success(f"Active session switched to **{selected_role}**.")
            st.rerun()

        st.divider()
        st.markdown('<div class="pg-section-title">User Directory & Role Assignments</div>', unsafe_allow_html=True)
        users = list_users()
        if users:
            df_u = pd.DataFrame(
                [
                    {
                        "ID": u["id"],
                        "Full Name": u["full_name"],
                        "Email": u["email"],
                        "Role": u["role"],
                        "Assigned Property": u["assigned_property_name"] if u["role"] == "Property Manager" else ("All" if u["role"] == "Admin" else "Own Profile"),
                        "Linked Tenant": u["linked_tenant_name"] or "—",
                        "Status": "Active" if u["is_active"] else "Inactive",
                    }
                    for u in users
                ]
            )
            render_dataframe(df_u, hide_index=True)
        else:
            render_empty_state("No user accounts registered yet", "Add Admin, Property Manager, or Tenant users below.")

        if is_admin():
            with st.form("add_user_form", clear_on_submit=True):
                u1, u2 = st.columns(2)
                with u1:
                    u_name = st.text_input("Full Name *", placeholder="e.g., Priya Menon")
                    u_email = st.text_input("Email *", placeholder="priya@example.com")
                    u_role = st.selectbox("Role *", USER_ROLES)
                with u2:
                    p_opts = {"None / All": None}
                    for p in properties:
                        p_opts[p["name"]] = p["id"]
                    u_prop = st.selectbox("Assigned Property (for Property Manager)", list(p_opts.keys()))

                    t_opts = {"None": None}
                    for t in tenants:
                        t_opts[f"{t['full_name']} ({t['tenant_code']})"] = t["id"]
                    u_ten = st.selectbox("Linked Tenant (for Tenant role)", list(t_opts.keys()))
                add_u = st.form_submit_button("Add User", type="primary")

            if add_u:
                try:
                    create_user(
                        full_name=u_name,
                        email=u_email,
                        role=u_role,
                        assigned_property_id=p_opts[u_prop],
                        tenant_id=t_opts[u_ten],
                        user_role=selected_role,
                    )
                    st.success(f"User '{u_name.strip()}' added.")
                    st.rerun()
                except (ValueError, DatabaseError) as exc:
                    st.error(str(exc))

            if users:
                st.markdown("**Manage Existing User**")
                um = {f"{u['full_name']} ({u['email']} · {u['role']})": u for u in users}
                sel_u_lbl = st.selectbox("Select User", list(um.keys()), key="mng_user_sel")
                sel_u = um[sel_u_lbl]
                b1, b2, b3 = st.columns([1, 1.5, 1])
                with b1:
                    toggle_lbl = "Deactivate User" if sel_u["is_active"] else "Activate User"
                    if st.button(toggle_lbl, key=f"tog_u_{sel_u['id']}"):
                        toggle_user_active(sel_u["id"], not bool(sel_u["is_active"]), user_role=selected_role)
                        st.success("User status updated.")
                        st.rerun()
                with b2:
                    del_chk = st.checkbox(f"Confirm deleting {sel_u['full_name']}", key=f"del_u_chk_{sel_u['id']}")
                with b3:
                    if st.button("Delete User", disabled=not del_chk, key=f"del_u_btn_{sel_u['id']}"):
                        delete_user(sel_u["id"], user_role=selected_role)
                        st.success("User deleted.")
                        st.rerun()

    # ------------------------------------------------------------------
    # Tab 2: Rent Due Day & Late Fee Rules
    # ------------------------------------------------------------------
    with t_rent:
        st.markdown('<div class="pg-section-title">Monthly Billing & Late Fee Configuration</div>', unsafe_allow_html=True)
        rules = get_app_settings()
        if not is_admin():
            st.info(
                f"Rent Due Day: **{rules['rent_due_day']}** | Grace Days: **{rules['late_fee_grace_days']}** | "
                f"Late Fee: **{rules['late_fee_amount']} ({rules['late_fee_type']})**. Switch to Admin role to edit."
            )
        else:
            with st.form("rent_rules_form"):
                c1, c2 = st.columns(2)
                with c1:
                    due_day = st.number_input("Monthly Rent Due Day (1–28)", min_value=1, max_value=28, value=int(rules["rent_due_day"]), step=1)
                    grace_days = st.number_input("Grace Period (Days after due date)", min_value=0, max_value=30, value=int(rules["late_fee_grace_days"]), step=1)
                with c2:
                    fee_type = st.selectbox("Late Fee Calculation Type", ["Flat", "Per Day"], index=0 if rules["late_fee_type"] == "Flat" else 1)
                    fee_amt = st.number_input("Late Fee Amount", min_value=0.0, value=float(rules["late_fee_amount"]), step=50.0)
                save_rules_btn = st.form_submit_button("Save Billing Rules", type="primary")

            if save_rules_btn:
                try:
                    save_rent_rules(int(due_day), float(fee_amt), int(grace_days), fee_type, user_role=selected_role)
                    st.success("Rent due day and late fee rules saved.")
                    st.rerun()
                except (ValueError, DatabaseError) as exc:
                    st.error(str(exc))

    # ------------------------------------------------------------------
    # Tab 3: Safe LLM API Key Configuration
    # ------------------------------------------------------------------
    with t_ai:
        st.markdown('<div class="pg-section-title">Google Gemini AI Configuration (.env)</div>', unsafe_allow_html=True)
        if api_ready:
            st.success(f"LLM_API_KEY is configured and active (`{get_llm_provider()}` / `{get_llm_model()}`).")
        else:
            st.warning("LLM_API_KEY is not configured yet. Enter your Google Gemini API key below to activate the AI Assistant.")

        st.caption("Your API key is saved directly to the local `.env` file (git-ignored) and is never displayed on screen.")
        if not is_admin():
            st.info("Switch to the **Admin** role to update API key settings.")
        else:
            cur_model = get_llm_model()
            model_options = GEMINI_MODELS if cur_model in GEMINI_MODELS else [cur_model] + GEMINI_MODELS
            with st.form("save_api_key_form", clear_on_submit=True):
                new_key = st.text_input(
                    "Google Gemini API Key (leave blank to keep existing key)",
                    type="password",
                    placeholder="Paste your Gemini API key here...",
                )
                chosen_model = st.selectbox("Gemini Model", model_options, index=model_options.index(cur_model))
                save_key_btn = st.form_submit_button("Save AI Settings to .env", type="primary")

            if save_key_btn:
                try:
                    save_llm_config(api_key=new_key, provider="gemini", model=chosen_model, user_role=selected_role)
                    st.success("AI settings saved safely to `.env` and reloaded!")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not save AI settings: {exc}")

    # ------------------------------------------------------------------
    # Tab 4: Sample Data & Database Diagnostics
    # ------------------------------------------------------------------
    with t_sample:
        st.markdown('<div class="pg-section-title">Quick Testing — Sample PG Data</div>', unsafe_allow_html=True)
        st.caption(
            "Load sample properties, rooms, tenants, rent dues, payments, inquiries, maintenance tickets, and complaints to test every page immediately. "
            "Clearing sample data removes ONLY sample rows and keeps any real records you entered."
        )

        sample_loaded = has_sample_data()
        s1, s2 = st.columns(2)
        with s1:
            if st.button("Load Sample Data", type="primary", disabled=sample_loaded or not is_admin(), key="btn_load_sample"):
                try:
                    summary = load_sample_data(user_role=selected_role)
                    st.success(
                        f"Loaded sample data: {summary['properties']} properties, {summary['rooms']} rooms, "
                        f"{summary['tenants']} tenants, {summary['inquiries']} inquiries, "
                        f"{summary['maintenance']} maintenance tickets, {summary['complaints']} complaints."
                    )
                    st.rerun()
                except (ValueError, DatabaseError) as exc:
                    st.error(str(exc))
            if sample_loaded:
                st.info("Sample dataset is currently loaded.")

        with s2:
            confirm_clear = st.checkbox(
                "Confirm clearing all sample data (real user records stay safe)",
                disabled=not sample_loaded or not is_admin(),
                key="chk_clear_sample",
            )
            if st.button("Clear Sample Data", disabled=(not confirm_clear or not sample_loaded or not is_admin()), key="btn_clear_sample"):
                try:
                    removed = clear_sample_data(user_role=selected_role)
                    st.success(f"Removed {removed} sample record(s). Your real data was not touched.")
                    st.rerun()
                except (ValueError, DatabaseError) as exc:
                    st.error(str(exc))

        st.divider()
        st.markdown('<div class="pg-section-title">Database Tables & Row Counts</div>', unsafe_allow_html=True)
        st.caption(f"SQLite file: `{get_db_path()}`")
        if table_counts:
            df = pd.DataFrame([{"Table Name": k, "Records": v} for k, v in table_counts.items()])
            render_dataframe(df, hide_index=True)
