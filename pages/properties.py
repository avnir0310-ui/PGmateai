"""Properties management page (list, add, edit, safe delete)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from database import DatabaseError
from modules.property_service import (
    PROPERTY_TYPES,
    create_property,
    delete_property,
    list_properties,
    update_property,
)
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

    render_page_header(
        title="Properties",
        subtitle="Manage PG buildings, addresses, amenities, and owner/manager contacts",
        badge=f"Role: {role}",
    )

    try:
        all_props = list_properties(property_id=scoped_prop_id)
    except DatabaseError as exc:
        st.error(f"Could not load properties: {exc}")
        return

    total_props = len(all_props)
    total_rooms = sum(int(p["total_rooms"]) for p in all_props)
    total_beds = sum(int(p["total_beds"]) for p in all_props)
    occupied_beds = sum(int(p["occupied_beds"]) for p in all_props)

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card("Properties", total_props, "Registered locations", "navy")
    with k2:
        render_kpi_card("Total Rooms", total_rooms, "Across listed properties", "blue")
    with k3:
        render_kpi_card("Total Beds", total_beds, f"{max(total_beds - occupied_beds, 0)} available", "teal")
    with k4:
        render_kpi_card("Occupied Beds", occupied_beds, "Currently occupied", "green")

    tabs = ["Property Directory"]
    if is_admin():
        tabs.append("Add Property")
    if is_manager_or_admin():
        tabs.append("Edit / Delete")

    tab_objs = st.tabs(tabs)

    # ------------------------------------------------------------------
    # Tab 1: Directory
    # ------------------------------------------------------------------
    with tab_objs[0]:
        cities = ["All Cities"] + sorted({p["city"] for p in all_props if p.get("city")})
        f1, f2 = st.columns([2, 1])
        with f1:
            search = st.text_input(
                "Search properties",
                placeholder="Search by property name, address, city, or owner...",
                key="prop_search",
            )
        with f2:
            selected_city = st.selectbox("Filter by City", cities, key="prop_city_filter")

        filtered = list_properties(
            property_id=scoped_prop_id,
            search=search,
            city=selected_city,
        )

        if not filtered:
            render_empty_state(
                "No properties found",
                "Add your first property using the 'Add Property' tab or load sample data from Settings.",
            )
        else:
            df = pd.DataFrame(
                [
                    {
                        "ID": p["id"],
                        "Property Name": p["name"],
                        "Type": p["property_type"],
                        "City": p["city"],
                        "Address": p["address"],
                        "Rooms": p["total_rooms"],
                        "Occupied / Total Beds": f"{p['occupied_beds']} / {p['total_beds']}",
                        "Active Tenants": p["active_tenants"],
                        "Owner / Manager": p["owner_name"] or "—",
                        "Contact": p["owner_phone"] or "—",
                        "Amenities": p["facilities"] or "—",
                    }
                    for p in filtered
                ]
            )
            render_dataframe(df, hide_index=True)

            with st.expander("View Full Property Details", expanded=False):
                prop_map = {f"{p['name']} ({p['city']})": p for p in filtered}
                chosen_label = st.selectbox("Select Property", list(prop_map.keys()), key="prop_detail_sel")
                p = prop_map[chosen_label]
                d1, d2 = st.columns(2)
                with d1:
                    st.markdown(f"**Name:** {p['name']}")
                    st.markdown(f"**Type:** {p['property_type']}")
                    st.markdown(f"**Address:** {p['address']}, {p['city']}")
                    st.markdown(f"**Description:** {p['description'] or '—'}")
                with d2:
                    st.markdown(f"**Owner / Manager:** {p['owner_name'] or '—'}")
                    st.markdown(f"**Phone:** {p['owner_phone'] or '—'}")
                    st.markdown(f"**Email:** {p['owner_email'] or '—'}")
                    st.markdown(f"**Amenities / Facilities:** {p['facilities'] or '—'}")

    # ------------------------------------------------------------------
    # Tab 2: Add Property (Admin)
    # ------------------------------------------------------------------
    if is_admin():
        with tab_objs[1]:
            st.markdown('<div class="pg-section-title">Register a New Property</div>', unsafe_allow_html=True)
            with st.form("add_property_form", clear_on_submit=True):
                c1, c2 = st.columns(2)
                with c1:
                    name = st.text_input("Property Name *", placeholder="e.g., Sunrise Executive PG")
                    address = st.text_input("Street Address *", placeholder="e.g., 42 100 Feet Road, Indiranagar")
                    city = st.text_input("City *", placeholder="e.g., Bengaluru")
                    prop_type = st.selectbox("Property Type *", PROPERTY_TYPES)
                with c2:
                    owner_name = st.text_input("Owner / Manager Name", placeholder="e.g., Rajesh Kulkarni")
                    owner_phone = st.text_input("Contact Phone", placeholder="e.g., 9845012345")
                    owner_email = st.text_input("Contact Email", placeholder="e.g., owner@example.com")
                    facilities = st.text_input(
                        "Amenities / Facilities (comma-separated)",
                        placeholder="Wi-Fi, CCTV, Power Backup, Meals, Laundry, Parking",
                    )
                description = st.text_area(
                    "Description",
                    placeholder="Short overview of location, house rules, or highlights...",
                    height=80,
                )
                submitted = st.form_submit_button("Add Property", type="primary")

            if submitted:
                try:
                    create_property(
                        name=name,
                        address=address,
                        city=city,
                        property_type=prop_type,
                        description=description,
                        facilities=facilities,
                        owner_name=owner_name,
                        owner_phone=owner_phone,
                        owner_email=owner_email,
                        user_role=role,
                    )
                    st.success(f"Property '{name.strip()}' added successfully.")
                    st.rerun()
                except (ValueError, DatabaseError) as exc:
                    st.error(str(exc))

    # ------------------------------------------------------------------
    # Tab 3: Edit / Delete (Admin & Manager)
    # ------------------------------------------------------------------
    if is_manager_or_admin():
        edit_tab = tab_objs[-1]
        with edit_tab:
            if not all_props:
                render_empty_state("No properties to edit", "Add a property first before editing or deleting.")
            else:
                prop_options = {f"{p['name']} ({p['city']})": p for p in all_props}
                selected_key = st.selectbox("Select Property to Edit", list(prop_options.keys()), key="edit_prop_sel")
                prop = prop_options[selected_key]

                with st.form(f"edit_property_form_{prop['id']}"):
                    c1, c2 = st.columns(2)
                    with c1:
                        e_name = st.text_input("Property Name *", value=prop["name"])
                        e_address = st.text_input("Street Address *", value=prop["address"])
                        e_city = st.text_input("City *", value=prop["city"])
                        type_idx = (
                            PROPERTY_TYPES.index(prop["property_type"])
                            if prop["property_type"] in PROPERTY_TYPES
                            else 0
                        )
                        e_type = st.selectbox("Property Type *", PROPERTY_TYPES, index=type_idx)
                    with c2:
                        e_owner = st.text_input("Owner / Manager Name", value=prop["owner_name"] or "")
                        e_phone = st.text_input("Contact Phone", value=prop["owner_phone"] or "")
                        e_email = st.text_input("Contact Email", value=prop["owner_email"] or "")
                        e_fac = st.text_input("Amenities / Facilities", value=prop["facilities"] or "")
                    e_desc = st.text_area("Description", value=prop["description"] or "", height=80)
                    save_btn = st.form_submit_button("Save Property Changes", type="primary")

                if save_btn:
                    try:
                        update_property(
                            property_id=prop["id"],
                            name=e_name,
                            address=e_address,
                            city=e_city,
                            property_type=e_type,
                            description=e_desc,
                            facilities=e_fac,
                            owner_name=e_owner,
                            owner_phone=e_phone,
                            owner_email=e_email,
                            user_role=role,
                        )
                        st.success(f"Updated '{e_name.strip()}' successfully.")
                        st.rerun()
                    except (ValueError, DatabaseError) as exc:
                        st.error(str(exc))

                if is_admin():
                    st.divider()
                    st.markdown('<div class="pg-section-title">Safe Delete Property</div>', unsafe_allow_html=True)
                    st.caption(
                        "Deletion is only allowed when no rooms, tenants, rent records, or tickets are linked to this property."
                    )
                    confirm_del = st.checkbox(
                        f"I confirm I want to permanently delete '{prop['name']}'",
                        key=f"confirm_del_prop_{prop['id']}",
                    )
                    if st.button("Delete Property", type="secondary", disabled=not confirm_del):
                        try:
                            delete_property(prop["id"], user_role=role)
                            st.success(f"Property '{prop['name']}' deleted.")
                            st.rerun()
                        except (ValueError, DatabaseError) as exc:
                            st.error(str(exc))
