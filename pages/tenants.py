"""Tenants registration, profile management, room transfer, and check-out page."""

from __future__ import annotations

from datetime import date
import pandas as pd
import streamlit as st

from database import DatabaseError
from modules.property_service import list_properties, list_rooms
from modules.tenant_service import (
    GENDERS,
    TENANT_STATUSES,
    checkout_tenant,
    create_tenant,
    list_tenants,
    update_tenant,
)
from utils.helpers import format_currency, format_date_display
from utils.session import get_session_context, is_manager_or_admin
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
        title="Tenants",
        subtitle="Register tenants, assign beds, manage leases, and process move-outs with live occupancy sync",
        badge=f"Role: {role}",
    )

    if role == "Tenant" and active_tenant_id is None:
        st.warning(
            "You are in **Tenant** role preview without a selected tenant profile. "
            "Pick a tenant profile in **Settings** to view your own details."
        )
        return

    try:
        properties = list_properties(property_id=scoped_prop_id)
        all_tenants = list_tenants(
            property_id=scoped_prop_id,
            tenant_id=active_tenant_id if role == "Tenant" else None,
        )
    except DatabaseError as exc:
        st.error(f"Could not load tenants: {exc}")
        return

    active_cnt = sum(1 for t in all_tenants if t["status"] == "Active")
    notice_cnt = sum(1 for t in all_tenants if t["status"] == "Notice Period")
    moved_out_cnt = sum(1 for t in all_tenants if t["status"] == "Moved Out")
    deposits_held = sum(float(t["security_deposit"]) for t in all_tenants if t["status"] != "Moved Out")

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card("Active Tenants", active_cnt, "Currently residing", "navy")
    with k2:
        render_kpi_card("Notice Period", notice_cnt, "Upcoming move-outs", "amber")
    with k3:
        render_kpi_card("Past Tenants", moved_out_cnt, "Historical records kept", "teal")
    with k4:
        render_kpi_card("Deposits Held", format_currency(deposits_held), "Active security deposits", "green")

    tab_names = ["Tenant Directory"]
    if is_manager_or_admin():
        tab_names.extend(["Register Tenant", "Edit / Check-Out"])
    tabs = st.tabs(tab_names)

    # ------------------------------------------------------------------
    # Tab 1: Directory & Profile View
    # ------------------------------------------------------------------
    with tabs[0]:
        prop_filter_map = {"All Properties": scoped_prop_id}
        for p in properties:
            prop_filter_map[p["name"]] = p["id"]

        f1, f2, f3 = st.columns([1.8, 1.1, 1.1])
        with f1:
            search = st.text_input("Search tenants", placeholder="Name, phone, email, Tenant ID, or room #", key="ten_search")
        with f2:
            sel_prop = st.selectbox("Property", list(prop_filter_map.keys()), key="ten_prop_filter")
        with f3:
            sel_status = st.selectbox("Status", ["All Statuses"] + TENANT_STATUSES, key="ten_status_filter")

        filtered = list_tenants(
            property_id=prop_filter_map[sel_prop],
            status=sel_status,
            search=search,
            tenant_id=active_tenant_id if role == "Tenant" else None,
        )

        if not filtered:
            render_empty_state(
                "No tenants found",
                "Register a tenant using the 'Register Tenant' tab or adjust your search filters.",
            )
        else:
            df = pd.DataFrame(
                [
                    {
                        "Tenant ID": t["tenant_code"],
                        "Name": t["full_name"],
                        "Phone": t["phone"],
                        "Property": t["property_name"],
                        "Room": t["room_number"],
                        "Join Date": format_date_display(t["move_in_date"]),
                        "Rent": format_currency(t["rent_amount"]),
                        "Deposit": format_currency(t["security_deposit"]),
                        "Status": t["status"],
                    }
                    for t in filtered
                ]
            )
            render_dataframe(df, hide_index=True)

            with st.expander("View Tenant Profile", expanded=False):
                t_map = {f"{t['tenant_code']} — {t['full_name']} ({t['property_name']}, Room {t['room_number']})": t for t in filtered}
                chosen = st.selectbox("Select Tenant", list(t_map.keys()), key="ten_profile_sel")
                t = t_map[chosen]
                p1, p2 = st.columns(2)
                with p1:
                    st.markdown(f"**Tenant ID:** `{t['tenant_code']}`")
                    st.markdown(f"**Full Name:** {t['full_name']}")
                    st.markdown(f"**Phone:** {t['phone']}")
                    st.markdown(f"**Email:** {t['email'] or '—'}")
                    st.markdown(f"**Gender:** {t['gender'] or '—'}")
                    st.markdown(f"**ID Proof Ref:** {t['id_proof'] or '—'}")
                    st.markdown(f"**Emergency Contact:** {t['emergency_contact'] or '—'}")
                with p2:
                    st.markdown(f"**Property / Room:** {t['property_name']} / Room {t['room_number']}")
                    st.markdown(f"**Status:** {t['status']}")
                    st.markdown(f"**Join Date:** {format_date_display(t['move_in_date'])}")
                    st.markdown(f"**Move-Out Date:** {format_date_display(t['move_out_date'])}")
                    st.markdown(f"**Monthly Rent:** {format_currency(t['rent_amount'])}")
                    st.markdown(f"**Security Deposit:** {format_currency(t['security_deposit'])}")
                    st.markdown(f"**Lease Duration:** {t['lease_duration_months']} month(s)")
                if t.get("notes"):
                    st.info(f"**Notes:** {t['notes']}")

    # ------------------------------------------------------------------
    # Tab 2: Register Tenant
    # ------------------------------------------------------------------
    if is_manager_or_admin():
        with tabs[1]:
            if not properties:
                render_empty_state("Add a property and rooms first", "Create a property and at least one room before registering tenants.")
            else:
                st.markdown('<div class="pg-section-title">New Tenant Registration</div>', unsafe_allow_html=True)
                prop_map = {f"{p['name']} ({p['city']})": p["id"] for p in properties}
                sel_prop_lbl = st.selectbox("Select Property *", list(prop_map.keys()), key="reg_ten_prop")
                chosen_prop_id = prop_map[sel_prop_lbl]

                avail_rooms = list_rooms(property_id=chosen_prop_id, only_available=True)
                if not avail_rooms:
                    st.warning("No vacant rooms available in this property. Add a room or free an existing bed first.")
                else:
                    room_map = {
                        f"Room {r['room_number']} ({r['room_type']} · {r['vacant_beds']} vacant bed(s) · {format_currency(r['rent_amount'])})": r
                        for r in avail_rooms
                    }
                    sel_room_lbl = st.selectbox("Assign Room / Bed *", list(room_map.keys()), key="reg_ten_room")
                    chosen_room = room_map[sel_room_lbl]

                    with st.form("register_tenant_form", clear_on_submit=True):
                        c1, c2 = st.columns(2)
                        with c1:
                            full_name = st.text_input("Full Name *", placeholder="e.g., Aarav Sharma")
                            phone = st.text_input("Phone Number *", placeholder="e.g., 9876543210")
                            email = st.text_input("Email", placeholder="e.g., aarav@example.com")
                            gender = st.selectbox("Gender (optional)", GENDERS)
                            id_proof = st.text_input("ID Proof Reference (e.g., Aadhaar/PAN last 4)", placeholder="Aadhaar-XXXX-4521")
                        with c2:
                            emergency_contact = st.text_input("Emergency Contact", placeholder="Name & phone")
                            move_in_date = st.date_input("Join / Move-in Date *", value=date.today())
                            rent_amount = st.number_input(
                                "Monthly Rent *",
                                min_value=0.0,
                                value=float(chosen_room["rent_amount"]),
                                step=500.0,
                            )
                            security_deposit = st.number_input(
                                "Security Deposit",
                                min_value=0.0,
                                value=float(chosen_room["rent_amount"]) * 2,
                                step=500.0,
                            )
                            lease_months = st.number_input("Lease Duration (Months)", min_value=1, max_value=60, value=11)
                        notes = st.text_area("Notes", height=70)
                        reg_submit = st.form_submit_button("Register Tenant & Assign Bed", type="primary")

                    if reg_submit:
                        try:
                            _, code = create_tenant(
                                full_name=full_name,
                                phone=phone,
                                email=email,
                                gender=gender,
                                id_proof=id_proof,
                                emergency_contact=emergency_contact,
                                property_id=chosen_prop_id,
                                room_id=chosen_room["id"],
                                move_in_date=move_in_date.isoformat(),
                                rent_amount=float(rent_amount),
                                security_deposit=float(security_deposit),
                                lease_duration_months=int(lease_months),
                                notes=notes,
                                user_role=role,
                            )
                            st.success(f"Tenant registered ({code}) and assigned to Room {chosen_room['room_number']}.")
                            st.rerun()
                        except (ValueError, DatabaseError) as exc:
                            st.error(str(exc))

        # ------------------------------------------------------------------
        # Tab 3: Edit / Room Transfer / Check-Out
        # ------------------------------------------------------------------
        with tabs[2]:
            if not all_tenants:
                render_empty_state("No tenants to manage", "Register a tenant first.")
            else:
                t_map = {
                    f"{t['tenant_code']} — {t['full_name']} ({t['property_name']} / Room {t['room_number']} · {t['status']})": t
                    for t in all_tenants
                }
                sel_t_lbl = st.selectbox("Select Tenant", list(t_map.keys()), key="edit_ten_sel")
                t = t_map[sel_t_lbl]

                # Check-out section for active/notice tenants
                if t["status"] != "Moved Out":
                    st.markdown('<div class="pg-section-title">Check-Out / Vacate Tenant</div>', unsafe_allow_html=True)
                    co1, co2 = st.columns([1, 2])
                    with co1:
                        out_date = st.date_input("Move-Out Date", value=date.today(), key=f"co_date_{t['id']}")
                    with co2:
                        co_notes = st.text_input("Check-Out Notes (deposit settlement, keys returned)", key=f"co_notes_{t['id']}")
                    confirm_co = st.checkbox(
                        f"Confirm vacating {t['full_name']} from Room {t['room_number']} (frees 1 bed automatically)",
                        key=f"confirm_co_{t['id']}",
                    )
                    if st.button("Confirm Check-Out", type="secondary", disabled=not confirm_co, key=f"btn_co_{t['id']}"):
                        try:
                            checkout_tenant(t["id"], out_date.isoformat(), co_notes, user_role=role)
                            st.success(f"{t['full_name']} checked out. Room occupancy updated automatically.")
                            st.rerun()
                        except (ValueError, DatabaseError) as exc:
                            st.error(str(exc))
                    st.divider()

                st.markdown('<div class="pg-section-title">Edit Tenant Details & Room Assignment</div>', unsafe_allow_html=True)
                prop_rooms = list_rooms(property_id=t["property_id"])
                room_choices = [
                    r for r in prop_rooms
                    if r["id"] == t["room_id"] or (int(r["occupied_beds"]) < int(r["capacity"]) and r["status"] != "Maintenance")
                ]
                room_choice_map = {
                    f"Room {r['room_number']} ({r['room_type']} · {r['occupied_beds']}/{r['capacity']} beds)": r["id"]
                    for r in room_choices
                }
                room_labels = list(room_choice_map.keys())
                default_room_idx = 0
                for idx, r in enumerate(room_choices):
                    if r["id"] == t["room_id"]:
                        default_room_idx = idx
                        break

                with st.form(f"edit_tenant_form_{t['id']}"):
                    c1, c2 = st.columns(2)
                    with c1:
                        e_name = st.text_input("Full Name *", value=t["full_name"])
                        e_phone = st.text_input("Phone *", value=t["phone"])
                        e_email = st.text_input("Email", value=t["email"] or "")
                        g_idx = GENDERS.index(t["gender"]) if t["gender"] in GENDERS else 0
                        e_gender = st.selectbox("Gender", GENDERS, index=g_idx)
                        e_id_proof = st.text_input("ID Proof Ref", value=t.get("id_proof") or "")
                        e_emerg = st.text_input("Emergency Contact", value=t["emergency_contact"] or "")
                    with c2:
                        e_room_lbl = (
                            st.selectbox("Assigned Room", room_labels, index=default_room_idx)
                            if room_labels
                            else None
                        )
                        s_idx = TENANT_STATUSES.index(t["status"]) if t["status"] in TENANT_STATUSES else 0
                        e_status = st.selectbox("Tenant Status", TENANT_STATUSES, index=s_idx)
                        e_rent = st.number_input("Monthly Rent *", min_value=0.0, value=float(t["rent_amount"]), step=500.0)
                        e_dep = st.number_input("Security Deposit", min_value=0.0, value=float(t["security_deposit"]), step=500.0)
                        e_lease = st.number_input("Lease Duration (Months)", min_value=1, max_value=60, value=int(t["lease_duration_months"]))
                    e_notes = st.text_area("Notes", value=t["notes"] or "", height=70)
                    save_t = st.form_submit_button("Save Tenant Changes", type="primary")

                if save_t:
                    try:
                        target_room_id = room_choice_map[e_room_lbl] if e_room_lbl else t["room_id"]
                        update_tenant(
                            tenant_id=t["id"],
                            full_name=e_name,
                            phone=e_phone,
                            email=e_email,
                            gender=e_gender,
                            id_proof=e_id_proof,
                            emergency_contact=e_emerg,
                            property_id=t["property_id"],
                            room_id=target_room_id,
                            rent_amount=float(e_rent),
                            security_deposit=float(e_dep),
                            lease_duration_months=int(e_lease),
                            status=e_status,
                            notes=e_notes,
                            user_role=role,
                        )
                        st.success(f"Updated tenant {t['tenant_code']} successfully.")
                        st.rerun()
                    except (ValueError, DatabaseError) as exc:
                        st.error(str(exc))
