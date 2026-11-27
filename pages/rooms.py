"""Rooms & Availability management page."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from database import DatabaseError
from modules.property_service import (
    ROOM_STATUSES,
    ROOM_TYPES,
    change_room_status,
    create_room,
    delete_room,
    list_properties,
    list_rooms,
    update_room,
)
from utils.helpers import format_currency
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
        title="Rooms & Availability",
        subtitle="Manage rooms, bed capacities, live occupancy, rent pricing, and availability status",
        badge=f"Role: {role}",
    )

    try:
        properties = list_properties(property_id=scoped_prop_id)
        all_rooms = list_rooms(property_id=scoped_prop_id)
    except DatabaseError as exc:
        st.error(f"Could not load rooms: {exc}")
        return

    total_rooms = len(all_rooms)
    available_rooms = sum(1 for r in all_rooms if int(r["occupied_beds"]) < int(r["capacity"]) and r["status"] != "Maintenance")
    occupied_rooms = sum(1 for r in all_rooms if int(r["occupied_beds"]) > 0)
    vacant_beds = sum(
        max(int(r["capacity"]) - int(r["occupied_beds"]), 0)
        for r in all_rooms
        if r["status"] != "Maintenance"
    )

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card("Total Rooms", total_rooms, "Across active scope", "navy")
    with k2:
        render_kpi_card("Rooms With Vacancy", available_rooms, "Ready for booking", "green")
    with k3:
        render_kpi_card("Occupied Rooms", occupied_rooms, "At least 1 bed occupied", "teal")
    with k4:
        render_kpi_card("Vacant Beds", vacant_beds, "Excluding maintenance rooms", "blue")

    tab_names = ["Room Availability"]
    if is_manager_or_admin():
        tab_names.extend(["Add Room", "Edit / Change Status"])
    tabs = st.tabs(tab_names)

    # ------------------------------------------------------------------
    # Tab 1: Room Inventory & Filters
    # ------------------------------------------------------------------
    with tabs[0]:
        prop_filter_map = {"All Properties": scoped_prop_id}
        for p in properties:
            prop_filter_map[p["name"]] = p["id"]

        f1, f2, f3, f4 = st.columns([1.4, 1.1, 1.1, 1.1])
        with f1:
            sel_prop = st.selectbox("Property", list(prop_filter_map.keys()), key="room_prop_filter")
        with f2:
            sel_type = st.selectbox("Room Type", ["All Types"] + ROOM_TYPES, key="room_type_filter")
        with f3:
            sel_status = st.selectbox("Status", ["All Statuses"] + ROOM_STATUSES, key="room_status_filter")
        with f4:
            st.markdown("<div style='height:1.75rem;'></div>", unsafe_allow_html=True)
            only_avail = st.checkbox("Vacant beds only", value=False, key="room_only_avail")

        filtered = list_rooms(
            property_id=prop_filter_map[sel_prop],
            room_type=sel_type,
            status=sel_status,
            only_available=only_avail,
        )

        if not filtered:
            render_empty_state(
                "No rooms match your filter",
                "Add rooms using the 'Add Room' tab or relax your search filters.",
            )
        else:
            df = pd.DataFrame(
                [
                    {
                        "Property": r["property_name"],
                        "Room #": r["room_number"],
                        "Type": r["room_type"],
                        "Capacity": r["capacity"],
                        "Occupied Beds": r["occupied_beds"],
                        "Vacant Beds": 0 if r["status"] == "Maintenance" else r["vacant_beds"],
                        "Rent / Bed": format_currency(r["rent_amount"]),
                        "Status": r["status"],
                        "Amenities": r["amenities"] or "—",
                    }
                    for r in filtered
                ]
            )
            render_dataframe(df, hide_index=True)

    # ------------------------------------------------------------------
    # Tab 2: Add Room
    # ------------------------------------------------------------------
    if is_manager_or_admin():
        with tabs[1]:
            if not properties:
                render_empty_state(
                    "Add a property first",
                    "Every room must belong to a property. Create one on the Properties page first.",
                )
            else:
                st.markdown('<div class="pg-section-title">Add New Room</div>', unsafe_allow_html=True)
                prop_map = {f"{p['name']} ({p['city']})": p["id"] for p in properties}
                with st.form("add_room_form", clear_on_submit=True):
                    c1, c2 = st.columns(2)
                    with c1:
                        prop_label = st.selectbox("Property *", list(prop_map.keys()))
                        room_number = st.text_input("Room Number *", placeholder="e.g., 101 or A-204")
                        room_type = st.selectbox("Room Type *", ROOM_TYPES)
                    with c2:
                        capacity = st.number_input("Bed Capacity *", min_value=1, max_value=20, value=2, step=1)
                        rent_amount = st.number_input("Monthly Rent per Bed *", min_value=0.0, value=8500.0, step=500.0)
                        status = st.selectbox("Initial Status", ["Available", "Maintenance"])
                    amenities = st.text_input("Room Amenities", placeholder="AC, Attached Bath, Balcony, Desk, Wardrobe")
                    submit_room = st.form_submit_button("Add Room", type="primary")

                if submit_room:
                    try:
                        create_room(
                            property_id=prop_map[prop_label],
                            room_number=room_number,
                            room_type=room_type,
                            capacity=int(capacity),
                            rent_amount=float(rent_amount),
                            amenities=amenities,
                            status=status,
                            user_role=role,
                        )
                        st.success(f"Room '{room_number.strip()}' added successfully.")
                        st.rerun()
                    except (ValueError, DatabaseError) as exc:
                        st.error(str(exc))

        # ------------------------------------------------------------------
        # Tab 3: Edit / Status Change / Delete
        # ------------------------------------------------------------------
        with tabs[2]:
            if not all_rooms:
                render_empty_state("No rooms to edit", "Add a room first.")
            else:
                room_map = {
                    f"{r['property_name']} — Room {r['room_number']} ({r['occupied_beds']}/{r['capacity']} beds · {r['status']})": r
                    for r in all_rooms
                }
                selected_label = st.selectbox("Select Room", list(room_map.keys()), key="edit_room_sel")
                room = room_map[selected_label]

                st.markdown('<div class="pg-section-title">Quick Status Update</div>', unsafe_allow_html=True)
                qs1, qs2 = st.columns([2, 1])
                with qs1:
                    quick_options = ["Available", "Occupied", "Maintenance"]
                    default_q = room["status"] if room["status"] in quick_options else ("Occupied" if room["occupied_beds"] > 0 else "Available")
                    new_quick_status = st.selectbox(
                        "Room Status",
                        quick_options,
                        index=quick_options.index(default_q),
                        key=f"quick_status_{room['id']}",
                    )
                with qs2:
                    st.markdown("<div style='height:1.75rem;'></div>", unsafe_allow_html=True)
                    if st.button("Update Status", key=f"btn_quick_status_{room['id']}"):
                        try:
                            change_room_status(room["id"], new_quick_status, user_role=role)
                            st.success(f"Room {room['room_number']} status updated.")
                            st.rerun()
                        except (ValueError, DatabaseError) as exc:
                            st.error(str(exc))

                st.divider()
                st.markdown('<div class="pg-section-title">Edit Room Details</div>', unsafe_allow_html=True)
                with st.form(f"edit_room_form_{room['id']}"):
                    c1, c2 = st.columns(2)
                    with c1:
                        e_num = st.text_input("Room Number *", value=room["room_number"])
                        t_idx = ROOM_TYPES.index(room["room_type"]) if room["room_type"] in ROOM_TYPES else 0
                        e_type = st.selectbox("Room Type *", ROOM_TYPES, index=t_idx)
                        e_cap = st.number_input(
                            "Bed Capacity *",
                            min_value=max(1, int(room["occupied_beds"])),
                            max_value=20,
                            value=int(room["capacity"]),
                            step=1,
                        )
                    with c2:
                        e_rent = st.number_input("Monthly Rent *", min_value=0.0, value=float(room["rent_amount"]), step=500.0)
                        s_idx = ROOM_STATUSES.index(room["status"]) if room["status"] in ROOM_STATUSES else 0
                        e_status = st.selectbox("Status", ROOM_STATUSES, index=s_idx)
                        e_amen = st.text_input("Amenities", value=room["amenities"] or "")
                    save_room = st.form_submit_button("Save Room Changes", type="primary")

                if save_room:
                    try:
                        update_room(
                            room_id=room["id"],
                            room_number=e_num,
                            room_type=e_type,
                            capacity=int(e_cap),
                            rent_amount=float(e_rent),
                            amenities=e_amen,
                            status=e_status,
                            user_role=role,
                        )
                        st.success(f"Room '{e_num.strip()}' updated.")
                        st.rerun()
                    except (ValueError, DatabaseError) as exc:
                        st.error(str(exc))

                st.divider()
                confirm_del = st.checkbox(
                    f"I confirm I want to delete Room {room['room_number']} from {room['property_name']}",
                    key=f"confirm_del_room_{room['id']}",
                )
                if st.button("Delete Room", disabled=not confirm_del, key=f"del_room_btn_{room['id']}"):
                    try:
                        delete_room(room["id"], user_role=role)
                        st.success(f"Room {room['room_number']} deleted.")
                        st.rerun()
                    except (ValueError, DatabaseError) as exc:
                        st.error(str(exc))
