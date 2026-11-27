"""Maintenance requests page: raise tickets, assign vendors, track resolution."""

from __future__ import annotations

from datetime import date
import pandas as pd
import streamlit as st

from database import DatabaseError
from modules.maintenance_service import (
    MAINTENANCE_CATEGORIES,
    MAINTENANCE_PRIORITIES,
    MAINTENANCE_STATUSES,
    create_maintenance_request,
    delete_maintenance_request,
    list_maintenance_requests,
    update_maintenance_request,
)
from modules.property_service import list_properties, list_rooms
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
        title="Maintenance",
        subtitle="Log repair requests, assign technicians/vendors, and track resolution dates",
        badge=f"Role: {role}",
    )

    if role == "Tenant" and active_tenant_id is None:
        st.warning("Select a tenant profile in **Settings** to raise or view your maintenance tickets.")
        return

    try:
        properties = list_properties(property_id=scoped_prop_id)
        all_tickets = list_maintenance_requests(
            property_id=scoped_prop_id,
            tenant_id=active_tenant_id if role == "Tenant" else None,
        )
    except DatabaseError as exc:
        st.error(f"Could not load maintenance tickets: {exc}")
        return

    open_cnt = sum(1 for t in all_tickets if t["status"] not in ("Resolved", "Closed"))
    urgent_cnt = sum(
        1 for t in all_tickets
        if t["status"] not in ("Resolved", "Closed") and t["priority"] in ("High", "Emergency")
    )
    in_prog_cnt = sum(1 for t in all_tickets if t["status"] in ("Assigned", "In Progress"))
    resolved_cnt = sum(1 for t in all_tickets if t["status"] in ("Resolved", "Closed"))

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card("Open Tickets", open_cnt, "Pending resolution", "amber" if open_cnt > 0 else "teal")
    with k2:
        render_kpi_card("High / Emergency", urgent_cnt, "Immediate attention", "red" if urgent_cnt > 0 else "navy")
    with k3:
        render_kpi_card("In Progress", in_prog_cnt, "Assigned / working", "blue")
    with k4:
        render_kpi_card("Resolved / Closed", resolved_cnt, "Completed tickets", "green")

    tab_names = ["Maintenance Board", "Raise Ticket"]
    if is_manager_or_admin():
        tab_names.append("Assign & Resolve")
    tabs = st.tabs(tab_names)

    # ------------------------------------------------------------------
    # Tab 1: Board & Filters
    # ------------------------------------------------------------------
    with tabs[0]:
        prop_filter_map = {"All Properties": scoped_prop_id}
        for p in properties:
            prop_filter_map[p["name"]] = p["id"]

        f1, f2, f3, f4 = st.columns(4)
        with f1:
            sel_prop = st.selectbox("Property", list(prop_filter_map.keys()), key="mnt_prop_filter")
        with f2:
            sel_status = st.selectbox("Status", ["All Statuses"] + MAINTENANCE_STATUSES, key="mnt_status_filter")
        with f3:
            sel_prio = st.selectbox("Priority", ["All Priorities"] + MAINTENANCE_PRIORITIES, key="mnt_prio_filter")
        with f4:
            sel_cat = st.selectbox("Category", ["All Categories"] + MAINTENANCE_CATEGORIES, key="mnt_cat_filter")

        filtered = list_maintenance_requests(
            property_id=prop_filter_map[sel_prop],
            status=sel_status,
            priority=sel_prio,
            category=sel_cat,
            tenant_id=active_tenant_id if role == "Tenant" else None,
        )

        if not filtered:
            render_empty_state(
                "No maintenance tickets found",
                "Raise a ticket using the 'Raise Ticket' tab or adjust filters.",
            )
        else:
            df = pd.DataFrame(
                [
                    {
                        "Ticket ID": m["ticket_code"],
                        "Property": m["property_name"],
                        "Room": m["room_number"],
                        "Tenant": m["tenant_name"],
                        "Category": m["category"],
                        "Priority": m["priority"],
                        "Status": m["status"],
                        "Assigned To": m["assigned_to"] or "Unassigned",
                        "Reported": format_date_display(m["date_reported"]),
                        "Resolved": format_date_display(m["completion_date"]),
                        "Description": m["description"],
                    }
                    for m in filtered
                ]
            )
            render_dataframe(df, hide_index=True)

    # ------------------------------------------------------------------
    # Tab 2: Raise Maintenance Ticket
    # ------------------------------------------------------------------
    with tabs[1]:
        if role == "Tenant":
            tenant_rec = get_tenant(int(active_tenant_id))
            if not tenant_rec:
                st.error("Active tenant profile not found.")
            else:
                st.markdown('<div class="pg-section-title">Report a Maintenance Issue</div>', unsafe_allow_html=True)
                st.caption(f"Reporting for **{tenant_rec['property_name']} — Room {tenant_rec['room_number']}**")
                with st.form("tenant_mnt_form", clear_on_submit=True):
                    c1, c2 = st.columns(2)
                    with c1:
                        cat = st.selectbox("Issue Category *", MAINTENANCE_CATEGORIES)
                    with c2:
                        prio = st.selectbox("Priority *", MAINTENANCE_PRIORITIES, index=1)
                    desc = st.text_area("Describe the issue *", placeholder="e.g., Bathroom tap is leaking continuously", height=90)
                    sub = st.form_submit_button("Submit Maintenance Request", type="primary")
                if sub:
                    try:
                        _, code = create_maintenance_request(
                            property_id=tenant_rec["property_id"],
                            room_id=tenant_rec["room_id"],
                            tenant_id=tenant_rec["id"],
                            category=cat,
                            priority=prio,
                            description=desc,
                            user_role=role,
                        )
                        st.success(f"Maintenance ticket {code} raised successfully.")
                        st.rerun()
                    except (ValueError, DatabaseError) as exc:
                        st.error(str(exc))
        else:
            if not properties:
                render_empty_state("Add a property first", "Create a property before logging maintenance tickets.")
            else:
                st.markdown('<div class="pg-section-title">Raise New Maintenance Ticket</div>', unsafe_allow_html=True)
                prop_map = {f"{p['name']} ({p['city']})": p["id"] for p in properties}
                sel_prop_lbl = st.selectbox("Property *", list(prop_map.keys()), key="new_mnt_prop")
                chosen_prop_id = prop_map[sel_prop_lbl]

                prop_rooms = list_rooms(property_id=chosen_prop_id)
                room_opts: dict[str, int | None] = {"Common Area / Building": None}
                for r in prop_rooms:
                    room_opts[f"Room {r['room_number']} ({r['room_type']})"] = r["id"]

                prop_tenants = list_tenants(property_id=chosen_prop_id, status="Active")
                ten_opts: dict[str, int | None] = {"Reported by Admin / Staff": None}
                for t in prop_tenants:
                    ten_opts[f"{t['full_name']} ({t['tenant_code']} · Rm {t['room_number']})"] = t["id"]

                with st.form("admin_mnt_form", clear_on_submit=True):
                    c1, c2 = st.columns(2)
                    with c1:
                        room_lbl = st.selectbox("Room / Area", list(room_opts.keys()))
                        cat = st.selectbox("Issue Category *", MAINTENANCE_CATEGORIES)
                        prio = st.selectbox("Priority *", MAINTENANCE_PRIORITIES, index=1)
                    with c2:
                        ten_lbl = st.selectbox("Reported By Tenant (optional)", list(ten_opts.keys()))
                        assigned_to = st.text_input("Assign Vendor / Technician (optional)", placeholder="e.g., Ramesh Plumber")
                    desc = st.text_area("Issue Description *", placeholder="Describe the issue clearly...", height=90)
                    sub = st.form_submit_button("Create Maintenance Ticket", type="primary")

                if sub:
                    try:
                        _, code = create_maintenance_request(
                            property_id=chosen_prop_id,
                            room_id=room_opts[room_lbl],
                            tenant_id=ten_opts[ten_lbl],
                            category=cat,
                            priority=prio,
                            description=desc,
                            assigned_to=assigned_to,
                            user_role=role,
                        )
                        st.success(f"Maintenance ticket {code} created successfully.")
                        st.rerun()
                    except (ValueError, DatabaseError) as exc:
                        st.error(str(exc))

    # ------------------------------------------------------------------
    # Tab 3: Assign / Update Status / Resolve (Admin / Manager)
    # ------------------------------------------------------------------
    if is_manager_or_admin():
        with tabs[2]:
            if not all_tickets:
                render_empty_state("No tickets to update", "Raise a maintenance ticket first.")
            else:
                t_map = {
                    f"{m['ticket_code']} — {m['property_name']} (Rm {m['room_number']}) · {m['category']} [{m['status']}]": m
                    for m in all_tickets
                }
                sel_lbl = st.selectbox("Select Ticket", list(t_map.keys()), key="upd_mnt_sel")
                m = t_map[sel_lbl]

                st.info(f"**Issue:** {m['description']}  \n**Reported:** {format_date_display(m['date_reported'])} by {m['tenant_name']}")

                with st.form(f"upd_mnt_form_{m['id']}"):
                    u1, u2 = st.columns(2)
                    with u1:
                        s_idx = MAINTENANCE_STATUSES.index(m["status"]) if m["status"] in MAINTENANCE_STATUSES else 0
                        new_status = st.selectbox("Status", MAINTENANCE_STATUSES, index=s_idx)
                        p_idx = MAINTENANCE_PRIORITIES.index(m["priority"]) if m["priority"] in MAINTENANCE_PRIORITIES else 1
                        new_prio = st.selectbox("Priority", MAINTENANCE_PRIORITIES, index=p_idx)
                    with u2:
                        new_assigned = st.text_input("Assigned Vendor / Person", value=m["assigned_to"] or "")
                        set_comp = st.checkbox("Set / Override Resolution Date", value=bool(m.get("completion_date")))
                        comp_dt = st.date_input("Resolution Date", value=date.today())
                    res_notes = st.text_area("Resolution Notes", value=m["resolution_notes"] or "", height=80)
                    save_mnt = st.form_submit_button("Update Ticket", type="primary")

                if save_mnt:
                    try:
                        update_maintenance_request(
                            ticket_id=m["id"],
                            status=new_status,
                            priority=new_prio,
                            assigned_to=new_assigned,
                            resolution_notes=res_notes,
                            completion_date=comp_dt.isoformat() if set_comp else None,
                            user_role=role,
                        )
                        st.success(f"Ticket {m['ticket_code']} updated to '{new_status}'.")
                        st.rerun()
                    except (ValueError, DatabaseError) as exc:
                        st.error(str(exc))

                if is_admin():
                    st.divider()
                    chk = st.checkbox(f"Confirm deleting ticket {m['ticket_code']}", key=f"del_mnt_chk_{m['id']}")
                    if st.button("Delete Ticket", disabled=not chk, key=f"del_mnt_btn_{m['id']}"):
                        try:
                            delete_maintenance_request(m["id"], user_role=role)
                            st.success(f"Ticket {m['ticket_code']} deleted.")
                            st.rerun()
                        except (ValueError, DatabaseError) as exc:
                            st.error(str(exc))
