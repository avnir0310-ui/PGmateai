"""Rental Inquiries pipeline, lead tracking, and one-click Convert to Tenant page."""

from __future__ import annotations

from datetime import date, datetime
import pandas as pd
import streamlit as st

from database import DatabaseError
from modules.inquiry_service import (
    INQUIRY_SOURCES,
    INQUIRY_STATUSES,
    convert_inquiry_to_tenant,
    create_inquiry,
    delete_inquiry,
    get_pipeline_counts,
    list_inquiries,
    update_inquiry,
)
from modules.property_service import ROOM_TYPES, list_properties, list_rooms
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

    render_page_header(
        title="Rental Inquiries",
        subtitle="Manage prospective leads, schedule property visits, and convert inquiries into tenants",
        badge=f"Role: {role}",
    )

    if role == "Tenant":
        st.info(
            "Rental leads and inquiry pipelines are visible to Admins and Property Managers. "
            "If you are looking for room availability, check **Rooms & Availability** or ask the **AI Assistant**."
        )
        return

    try:
        properties = list_properties(property_id=scoped_prop_id)
        pipeline = get_pipeline_counts(property_id=scoped_prop_id)
        all_inquiries = list_inquiries(property_id=scoped_prop_id)
    except DatabaseError as exc:
        st.error(f"Could not load inquiries: {exc}")
        return

    # Pipeline KPI row
    p1, p2, p3, p4, p5 = st.columns(5)
    with p1:
        render_kpi_card("New Leads", pipeline.get("New", 0), "Awaiting contact", "blue")
    with p2:
        render_kpi_card("Contacted", pipeline.get("Contacted", 0), "In discussion", "navy")
    with p3:
        render_kpi_card("Visit Scheduled", pipeline.get("Visit Scheduled", 0), "Upcoming tours", "amber")
    with p4:
        render_kpi_card("Converted", pipeline.get("Converted", 0) + pipeline.get("Booked", 0), "Onboarded tenants", "green")
    with p5:
        render_kpi_card("Lost / Closed", pipeline.get("Lost", 0) + pipeline.get("Closed", 0), "Archived leads", "teal")

    tab_list, tab_add, tab_manage, tab_convert = st.tabs(
        ["Inquiry Pipeline", "Add Lead", "Update / Schedule Visit", "Convert to Tenant"]
    )

    # ------------------------------------------------------------------
    # Tab 1: Pipeline List
    # ------------------------------------------------------------------
    with tab_list:
        prop_filter_map = {"All Properties": scoped_prop_id}
        for p in properties:
            prop_filter_map[p["name"]] = p["id"]

        f1, f2, f3 = st.columns([1.8, 1.1, 1.1])
        with f1:
            search = st.text_input("Search leads", placeholder="Name, phone, email, or notes...", key="inq_search")
        with f2:
            sel_prop = st.selectbox("Preferred Property", list(prop_filter_map.keys()), key="inq_prop_filter")
        with f3:
            sel_status = st.selectbox("Pipeline Stage", ["All Statuses"] + INQUIRY_STATUSES, key="inq_status_filter")

        filtered = list_inquiries(
            property_id=prop_filter_map[sel_prop],
            status=sel_status,
            search=search,
        )

        if not filtered:
            render_empty_state(
                "No rental inquiries yet",
                "Add a prospective tenant lead using the 'Add Lead' tab.",
            )
        else:
            df = pd.DataFrame(
                [
                    {
                        "ID": f"INQ-{i['id']:03d}",
                        "Name": i["name"],
                        "Phone": i["phone"],
                        "Preferred Property": i["preferred_property_name"],
                        "Room Type": i["preferred_room_type"] or "Any",
                        "Budget": format_currency(i["budget"]),
                        "Visit Date": format_date_display(i["visit_date"]),
                        "Move-In": format_date_display(i["move_in_date"]),
                        "Source": i["source"],
                        "Status": i["status"],
                        "Converted ID": i["converted_tenant_code"] or "—",
                    }
                    for i in filtered
                ]
            )
            render_dataframe(df, hide_index=True)

    # ------------------------------------------------------------------
    # Tab 2: Add Lead
    # ------------------------------------------------------------------
    with tab_add:
        st.markdown('<div class="pg-section-title">Capture New Rental Inquiry</div>', unsafe_allow_html=True)
        prop_opts: dict[str, int | None] = {"Any Property": None}
        for p in properties:
            prop_opts[f"{p['name']} ({p['city']})"] = p["id"]

        with st.form("add_inquiry_form", clear_on_submit=True):
            c1, c2 = st.columns(2)
            with c1:
                name = st.text_input("Prospect Name *", placeholder="e.g., Rahul Deshpande")
                phone = st.text_input("Phone Number *", placeholder="e.g., 9811122233")
                email = st.text_input("Email (optional)", placeholder="rahul@example.com")
                budget = st.number_input("Monthly Budget", min_value=0.0, value=8500.0, step=500.0)
                occupants = st.number_input("Occupants", min_value=1, max_value=10, value=1)
            with c2:
                pref_prop_lbl = st.selectbox("Preferred Property", list(prop_opts.keys()))
                pref_room_type = st.selectbox("Preferred Room Type", ["Any"] + ROOM_TYPES)
                source = st.selectbox("Inquiry Source", INQUIRY_SOURCES)
                has_visit = st.checkbox("Schedule a property visit date", value=False)
                visit_dt = st.date_input("Visit Date", value=date.today())
                move_in_dt = st.date_input("Expected Move-In Date", value=date.today())
            notes = st.text_area("Notes / Requirements", placeholder="e.g., Needs AC, vegetarian meals, near metro", height=75)
            add_btn = st.form_submit_button("Add Rental Inquiry", type="primary")

        if add_btn:
            try:
                inq_id = create_inquiry(
                    name=name,
                    phone=phone,
                    email=email,
                    budget=float(budget),
                    preferred_property_id=prop_opts[pref_prop_lbl],
                    preferred_room_type="" if pref_room_type == "Any" else pref_room_type,
                    move_in_date=move_in_dt.isoformat(),
                    visit_date=visit_dt.isoformat() if has_visit else "",
                    occupants=int(occupants),
                    source=source,
                    notes=notes,
                    user_role=role,
                )
                st.success(f"Inquiry INQ-{inq_id:03d} added for {name.strip()}.")
                st.rerun()
            except (ValueError, DatabaseError) as exc:
                st.error(str(exc))

    # ------------------------------------------------------------------
    # Tab 3: Update Status / Schedule Visit / Delete
    # ------------------------------------------------------------------
    with tab_manage:
        if not all_inquiries:
            render_empty_state("No inquiries to update", "Add a lead first.")
        else:
            inq_map = {
                f"INQ-{i['id']:03d} — {i['name']} ({i['phone']} · {i['status']})": i
                for i in all_inquiries
            }
            sel_inq_lbl = st.selectbox("Select Inquiry", list(inq_map.keys()), key="upd_inq_sel")
            inq = inq_map[sel_inq_lbl]

            default_visit = date.today()
            if inq.get("visit_date"):
                try:
                    default_visit = datetime.strptime(inq["visit_date"][:10], "%Y-%m-%d").date()
                except ValueError:
                    pass

            with st.form(f"update_inq_form_{inq['id']}"):
                u1, u2 = st.columns(2)
                with u1:
                    s_idx = INQUIRY_STATUSES.index(inq["status"]) if inq["status"] in INQUIRY_STATUSES else 0
                    new_status = st.selectbox("Stage / Status", INQUIRY_STATUSES, index=s_idx)
                    new_budget = st.number_input("Budget", min_value=0.0, value=float(inq["budget"] or 0), step=500.0)
                with u2:
                    set_visit = st.checkbox("Include / Update Visit Date", value=bool(inq.get("visit_date")))
                    new_visit = st.date_input("Visit Date", value=default_visit)
                new_notes = st.text_area("Notes", value=inq["notes"] or "", height=75)
                upd_btn = st.form_submit_button("Save Inquiry Update", type="primary")

            if upd_btn:
                try:
                    update_inquiry(
                        inquiry_id=inq["id"],
                        status=new_status,
                        visit_date=new_visit.isoformat() if set_visit else "",
                        notes=new_notes,
                        budget=float(new_budget),
                        user_role=role,
                    )
                    st.success(f"Inquiry INQ-{inq['id']:03d} updated to '{new_status}'.")
                    st.rerun()
                except (ValueError, DatabaseError) as exc:
                    st.error(str(exc))

            if is_manager_or_admin():
                st.divider()
                confirm_del = st.checkbox(
                    f"Confirm permanently deleting inquiry INQ-{inq['id']:03d} ({inq['name']})",
                    key=f"del_inq_chk_{inq['id']}",
                )
                if st.button("Delete Inquiry", disabled=not confirm_del, key=f"del_inq_btn_{inq['id']}"):
                    try:
                        delete_inquiry(inq["id"], user_role=role)
                        st.success("Inquiry deleted.")
                        st.rerun()
                    except (ValueError, DatabaseError) as exc:
                        st.error(str(exc))

    # ------------------------------------------------------------------
    # Tab 4: One-Click Convert to Tenant
    # ------------------------------------------------------------------
    with tab_convert:
        convertible = [
            i for i in all_inquiries
            if not i.get("converted_tenant_id") and i["status"] not in ("Converted", "Lost", "Rejected", "Closed")
        ]
        if not convertible:
            render_empty_state(
                "No open leads ready for conversion",
                "Active inquiries (New, Contacted, Visit Scheduled, Interested) appear here for one-click conversion.",
            )
        elif not properties:
            render_empty_state("Add a property and rooms first", "You need at least one available room to convert an inquiry.")
        else:
            st.markdown('<div class="pg-section-title">Convert Inquiry into Tenant</div>', unsafe_allow_html=True)
            conv_map = {
                f"INQ-{i['id']:03d} — {i['name']} ({i['phone']} · Budget {format_currency(i['budget'])})": i
                for i in convertible
            }
            sel_conv_lbl = st.selectbox("Select Inquiry to Convert", list(conv_map.keys()), key="conv_inq_sel")
            lead = conv_map[sel_conv_lbl]

            prop_map = {f"{p['name']} ({p['city']})": p["id"] for p in properties}
            prop_labels = list(prop_map.keys())
            default_p_idx = 0
            for idx, p in enumerate(properties):
                if p["id"] == lead.get("preferred_property_id"):
                    default_p_idx = idx
                    break

            chosen_prop_lbl = st.selectbox("Target Property *", prop_labels, index=default_p_idx, key="conv_prop_sel")
            chosen_prop_id = prop_map[chosen_prop_lbl]
            avail_rooms = list_rooms(property_id=chosen_prop_id, only_available=True)

            if not avail_rooms:
                st.warning("No vacant rooms available in this property. Choose another property or add a room.")
            else:
                room_map = {
                    f"Room {r['room_number']} ({r['room_type']} · {r['vacant_beds']} vacant bed(s) · {format_currency(r['rent_amount'])})": r
                    for r in avail_rooms
                }
                chosen_room_lbl = st.selectbox("Assign Available Room *", list(room_map.keys()), key="conv_room_sel")
                chosen_room = room_map[chosen_room_lbl]

                default_move_in = date.today()
                if lead.get("move_in_date"):
                    try:
                        default_move_in = datetime.strptime(lead["move_in_date"][:10], "%Y-%m-%d").date()
                    except ValueError:
                        pass

                with st.form(f"convert_lead_form_{lead['id']}"):
                    c1, c2 = st.columns(2)
                    with c1:
                        c_move_in = st.date_input("Join / Move-in Date *", value=default_move_in)
                        c_rent = st.number_input("Monthly Rent *", min_value=0.0, value=float(chosen_room["rent_amount"]), step=500.0)
                        c_dep = st.number_input("Security Deposit", min_value=0.0, value=float(chosen_room["rent_amount"]) * 2, step=500.0)
                    with c2:
                        c_id_proof = st.text_input("ID Proof Reference", placeholder="e.g., Aadhaar-XXXX-1234")
                        c_emerg = st.text_input("Emergency Contact", placeholder="Name & phone")
                        c_lease = st.number_input("Lease Duration (Months)", min_value=1, max_value=60, value=11)
                    convert_btn = st.form_submit_button("Convert to Tenant", type="primary")

                if convert_btn:
                    try:
                        _, t_code = convert_inquiry_to_tenant(
                            inquiry_id=lead["id"],
                            property_id=chosen_prop_id,
                            room_id=chosen_room["id"],
                            rent_amount=float(c_rent),
                            security_deposit=float(c_dep),
                            move_in_date=c_move_in.isoformat(),
                            id_proof=c_id_proof,
                            emergency_contact=c_emerg,
                            lease_duration_months=int(c_lease),
                            user_role=role,
                        )
                        st.success(
                            f"Converted {lead['name']} into Tenant {t_code} (Room {chosen_room['room_number']})!"
                        )
                        st.rerun()
                    except (ValueError, DatabaseError) as exc:
                        st.error(str(exc))
