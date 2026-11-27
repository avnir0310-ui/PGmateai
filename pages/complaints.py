"""Complaints management page: log complaints, respond, and confirm closure."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from database import DatabaseError
from modules.complaint_service import (
    COMPLAINT_CATEGORIES,
    COMPLAINT_PRIORITIES,
    COMPLAINT_STATUSES,
    create_complaint,
    delete_complaint,
    list_complaints,
    update_complaint,
)
from modules.property_service import list_properties
from modules.tenant_service import get_tenant, list_tenants
from utils.helpers import format_date_display
from utils.session import get_session_context, is_admin, is_manager_or_admin
from utils.ui import (
    render_dataframe,
    render_empty_state,
    render_kpi_card,
    render_page_header,
)


def render() -> None:
    ctx = get_session_context()
    role = str(ctx["role"])
    scoped_prop_id = ctx["assigned_property_id"]
    active_tenant_id = ctx["active_tenant_id"]

    render_page_header(
        title="Complaints",
        subtitle="Log tenant complaints, respond transparently, and track resolution with confirmed closure",
        badge=f"Role: {role}",
    )

    if role == "Tenant" and active_tenant_id is None:
        st.warning("Select a tenant profile in **Settings** to log or track your complaints.")
        return

    try:
        properties = list_properties(property_id=scoped_prop_id)
        all_complaints = list_complaints(
            property_id=scoped_prop_id,
            tenant_id=active_tenant_id if role == "Tenant" else None,
        )
    except DatabaseError as exc:
        st.error(f"Could not load complaints: {exc}")
        return

    open_cnt = sum(1 for c in all_complaints if c["status"] not in ("Resolved", "Closed"))
    urgent_cnt = sum(
        1 for c in all_complaints
        if c["status"] not in ("Resolved", "Closed") and c["priority"] in ("High", "Emergency")
    )
    in_rev_cnt = sum(1 for c in all_complaints if c["status"] in ("Acknowledged", "Under Review", "In Progress"))
    closed_cnt = sum(1 for c in all_complaints if c["status"] in ("Resolved", "Closed"))

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card("Open Complaints", open_cnt, "Needs action", "amber" if open_cnt > 0 else "teal")
    with k2:
        render_kpi_card("High / Emergency", urgent_cnt, "Priority escalations", "red" if urgent_cnt > 0 else "navy")
    with k3:
        render_kpi_card("Under Review / Active", in_rev_cnt, "Being addressed", "blue")
    with k4:
        render_kpi_card("Resolved / Closed", closed_cnt, "Completed complaints", "green")

    tab_names = ["Complaint Tracker", "Log Complaint"]
    if is_manager_or_admin():
        tab_names.append("Respond & Resolve")
    tabs = st.tabs(tab_names)

    # ------------------------------------------------------------------
    # Tab 1: Tracker
    # ------------------------------------------------------------------
    with tabs[0]:
        prop_filter_map = {"All Properties": scoped_prop_id}
        for p in properties:
            prop_filter_map[p["name"]] = p["id"]

        f1, f2, f3, f4 = st.columns(4)
        with f1:
            sel_prop = st.selectbox("Property", list(prop_filter_map.keys()), key="cmp_prop_filter")
        with f2:
            sel_status = st.selectbox("Status", ["All Statuses"] + COMPLAINT_STATUSES, key="cmp_status_filter")
        with f3:
            sel_prio = st.selectbox("Priority", ["All Priorities"] + COMPLAINT_PRIORITIES, key="cmp_prio_filter")
        with f4:
            sel_cat = st.selectbox("Category", ["All Categories"] + COMPLAINT_CATEGORIES, key="cmp_cat_filter")

        filtered = list_complaints(
            property_id=prop_filter_map[sel_prop],
            status=sel_status,
            priority=sel_prio,
            category=sel_cat,
            tenant_id=active_tenant_id if role == "Tenant" else None,
        )

        if not filtered:
            render_empty_state(
                "No complaints found",
                "Complaints submitted by tenants or logged by staff will appear here.",
            )
        else:
            df = pd.DataFrame(
                [
                    {
                        "Complaint ID": c["complaint_code"],
                        "Property": c["property_name"],
                        "Tenant": c["tenant_name"],
                        "Category": c["category"],
                        "Priority": c["priority"],
                        "Status": c["status"],
                        "Submitted": format_date_display(c["submitted_date"]),
                        "Assigned To": c["assigned_to"] or "Unassigned",
                        "Admin Response": c["admin_response"] or "—",
                        "Description": c["description"],
                    }
                    for c in filtered
                ]
            )
            render_dataframe(df, hide_index=True)

    # ------------------------------------------------------------------
    # Tab 2: Log Complaint
    # ------------------------------------------------------------------
    with tabs[1]:
        if role == "Tenant":
            tenant_rec = get_tenant(int(active_tenant_id))
            if not tenant_rec:
                st.error("Active tenant profile not found.")
            else:
                st.markdown('<div class="pg-section-title">Submit a Complaint</div>', unsafe_allow_html=True)
                st.caption(f"Submitting for **{tenant_rec['property_name']}** as **{tenant_rec['full_name']}**")
                with st.form("tenant_cmp_form", clear_on_submit=True):
                    c1, c2 = st.columns(2)
                    with c1:
                        cat = st.selectbox("Category *", COMPLAINT_CATEGORIES)
                    with c2:
                        prio = st.selectbox("Priority *", COMPLAINT_PRIORITIES, index=1)
                    desc = st.text_area("Complaint Details *", placeholder="Explain the concern clearly...", height=95)
                    sub = st.form_submit_button("Submit Complaint", type="primary")
                if sub:
                    try:
                        _, code = create_complaint(
                            property_id=tenant_rec["property_id"],
                            tenant_id=tenant_rec["id"],
                            category=cat,
                            priority=prio,
                            description=desc,
                            user_role=role,
                        )
                        st.success(f"Complaint {code} submitted. Track its status in the 'Complaint Tracker' tab.")
                        st.rerun()
                    except (ValueError, DatabaseError) as exc:
                        st.error(str(exc))
        else:
            if not properties:
                render_empty_state("Add a property first", "Create a property before logging complaints.")
            else:
                st.markdown('<div class="pg-section-title">Log a Tenant Complaint</div>', unsafe_allow_html=True)
                prop_map = {f"{p['name']} ({p['city']})": p["id"] for p in properties}
                sel_prop_lbl = st.selectbox("Property *", list(prop_map.keys()), key="new_cmp_prop")
                chosen_prop_id = prop_map[sel_prop_lbl]

                prop_tenants = list_tenants(property_id=chosen_prop_id)
                ten_opts: dict[str, int | None] = {"General / Anonymous": None}
                for t in prop_tenants:
                    ten_opts[f"{t['full_name']} ({t['tenant_code']} · Rm {t['room_number']})"] = t["id"]

                with st.form("admin_cmp_form", clear_on_submit=True):
                    c1, c2 = st.columns(2)
                    with c1:
                        ten_lbl = st.selectbox("Tenant", list(ten_opts.keys()))
                        cat = st.selectbox("Category *", COMPLAINT_CATEGORIES)
                    with c2:
                        prio = st.selectbox("Priority *", COMPLAINT_PRIORITIES, index=1)
                    desc = st.text_area("Complaint Description *", placeholder="Enter details of the complaint...", height=95)
                    sub = st.form_submit_button("Log Complaint", type="primary")

                if sub:
                    try:
                        _, code = create_complaint(
                            property_id=chosen_prop_id,
                            tenant_id=ten_opts[ten_lbl],
                            category=cat,
                            priority=prio,
                            description=desc,
                            user_role=role,
                        )
                        st.success(f"Complaint {code} logged successfully.")
                        st.rerun()
                    except (ValueError, DatabaseError) as exc:
                        st.error(str(exc))

    # ------------------------------------------------------------------
    # Tab 3: Respond & Resolve (Admin / Manager)
    # ------------------------------------------------------------------
    if is_manager_or_admin():
        with tabs[2]:
            if not all_complaints:
                render_empty_state("No complaints to manage", "Log a complaint first.")
            else:
                c_map = {
                    f"{c['complaint_code']} — {c['property_name']} · {c['category']} ({c['tenant_name']}) [{c['status']}]": c
                    for c in all_complaints
                }
                sel_lbl = st.selectbox("Select Complaint", list(c_map.keys()), key="upd_cmp_sel")
                c = c_map[sel_lbl]

                st.info(
                    f"**Submitted:** {format_date_display(c['submitted_date'])} by {c['tenant_name']}  \n"
                    f"**Description:** {c['description']}"
                )

                with st.form(f"upd_cmp_form_{c['id']}"):
                    u1, u2 = st.columns(2)
                    with u1:
                        s_idx = COMPLAINT_STATUSES.index(c["status"]) if c["status"] in COMPLAINT_STATUSES else 0
                        new_status = st.selectbox("Status", COMPLAINT_STATUSES, index=s_idx)
                        p_idx = COMPLAINT_PRIORITIES.index(c["priority"]) if c["priority"] in COMPLAINT_PRIORITIES else 1
                        new_prio = st.selectbox("Priority", COMPLAINT_PRIORITIES, index=p_idx)
                    with u2:
                        assigned_to = st.text_input("Assigned Person", value=c["assigned_to"] or "")
                        confirm_close = st.checkbox(
                            "Confirm resolution before closing (required if setting status to Closed)",
                            value=False,
                        )
                    admin_resp = st.text_area("Admin Response (visible to tenant)", value=c["admin_response"] or "", height=75)
                    resolution = st.text_area("Resolution Notes", value=c["resolution"] or "", height=75)
                    save_cmp = st.form_submit_button("Save Complaint Update", type="primary")

                if save_cmp:
                    try:
                        update_complaint(
                            complaint_id=c["id"],
                            status=new_status,
                            priority=new_prio,
                            assigned_to=assigned_to,
                            admin_response=admin_resp,
                            resolution=resolution,
                            confirm_close=confirm_close,
                            user_role=role,
                        )
                        st.success(f"Complaint {c['complaint_code']} updated to '{new_status}'.")
                        st.rerun()
                    except (ValueError, DatabaseError) as exc:
                        st.error(str(exc))

                if is_admin():
                    st.divider()
                    chk = st.checkbox(f"Confirm deleting complaint {c['complaint_code']}", key=f"del_cmp_chk_{c['id']}")
                    if st.button("Delete Complaint", disabled=not chk, key=f"del_cmp_btn_{c['id']}"):
                        try:
                            delete_complaint(c["id"], user_role=role)
                            st.success(f"Complaint {c['complaint_code']} deleted.")
                            st.rerun()
                        except (ValueError, DatabaseError) as exc:
                            st.error(str(exc))
