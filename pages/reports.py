"""Reports & Analytics page with property/date filters, Plotly charts, and CSV downloads."""

from __future__ import annotations

from datetime import date, timedelta
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from database import DatabaseError
from modules.payment_service import get_available_billing_months
from modules.property_service import list_properties
from modules.report_service import (
    get_complaints_report,
    get_defaulters_report,
    get_inquiry_conversion_report,
    get_maintenance_report,
    get_occupancy_report,
    get_property_performance_report,
    get_rent_collection_report,
    get_tenant_roster_report,
)
from utils.session import get_session_context
from utils.ui import (
    render_dataframe,
    render_empty_state,
    render_page_header,
    render_plotly_chart,
)


def _render_report_table_and_csv(rows: list[dict], filename: str, empty_title: str, empty_desc: str) -> pd.DataFrame | None:
    if not rows:
        render_empty_state(empty_title, empty_desc)
        return None
    df = pd.DataFrame(rows)
    render_dataframe(df, hide_index=True)
    csv_bytes = df.to_csv(index=False).encode("utf-8")
    st.download_button(
        label=f"Download CSV ({filename})",
        data=csv_bytes,
        file_name=filename,
        mime="text/csv",
        key=f"dl_{filename}",
    )
    return df


def render() -> None:
    ctx = get_session_context()
    role = str(ctx["role"])
    scoped_prop_id = ctx["assigned_property_id"]

    render_page_header(
        title="Reports & Analytics",
        subtitle="Filterable occupancy, rent collection, defaulters, maintenance, complaints, and lead reports with CSV export",
        badge=f"Role: {role}",
    )

    if role == "Tenant":
        st.info("Portfolio-wide operational reports are restricted to Admins and Property Managers.")
        return

    try:
        properties = list_properties(property_id=scoped_prop_id)
        months = get_available_billing_months()
    except DatabaseError as exc:
        st.error(f"Could not initialize reports: {exc}")
        return

    prop_map = {"All Properties": scoped_prop_id}
    for p in properties:
        prop_map[p["name"]] = p["id"]

    # Global report filters
    f1, f2, f3, f4 = st.columns([1.4, 1, 1, 1.1])
    with f1:
        sel_prop_lbl = st.selectbox("Filter by Property", list(prop_map.keys()), key="rep_prop")
    with f2:
        start_dt = st.date_input("From Date", value=date.today() - timedelta(days=365), key="rep_start")
    with f3:
        end_dt = st.date_input("To Date", value=date.today(), key="rep_end")
    with f4:
        sel_month = st.selectbox("Defaulters Month", ["All Months"] + months, key="rep_month")

    prop_id = prop_map[sel_prop_lbl]
    start_str = start_dt.isoformat()
    end_str = end_dt.isoformat()
    start_ym = start_dt.strftime("%Y-%m")
    end_ym = end_dt.strftime("%Y-%m")

    t_occ, t_rent, t_def, t_ten, t_perf, t_mnt, t_cmp, t_inq = st.tabs(
        [
            "Occupancy",
            "Rent Collection",
            "Defaulters",
            "Tenant Roster",
            "Property Performance",
            "Maintenance",
            "Complaints",
            "Inquiry Conversion",
        ]
    )

    # 1. Occupancy
    with t_occ:
        rows = get_occupancy_report(property_id=prop_id)
        if rows:
            df_occ = pd.DataFrame(rows)
            grouped = df_occ.groupby("Property", as_index=False)[["Occupied_Beds", "Vacant_Beds"]].sum()
            fig = go.Figure()
            fig.add_trace(go.Bar(name="Occupied Beds", x=grouped["Property"], y=grouped["Occupied_Beds"], marker_color="#0F2942"))
            fig.add_trace(go.Bar(name="Vacant Beds", x=grouped["Property"], y=grouped["Vacant_Beds"], marker_color="#0D9488"))
            fig.update_layout(barmode="stack", height=280, margin=dict(l=16, r=16, t=20, b=20), paper_bgcolor="#FFFFFF", plot_bgcolor="#FFFFFF")
            render_plotly_chart(fig)
        _render_report_table_and_csv(
            rows,
            "pgmate_occupancy_report.csv",
            "No occupancy records",
            "Add properties and rooms to generate occupancy reports.",
        )

    # 2. Rent Collection vs Pending
    with t_rent:
        rows = get_rent_collection_report(property_id=prop_id, start_month=start_ym, end_month=end_ym)
        if rows:
            df_r = pd.DataFrame(rows)
            by_m = df_r.groupby("Billing_Month", as_index=False)[["Collected_Amount", "Pending_Amount"]].sum()
            fig = go.Figure()
            fig.add_trace(go.Bar(name="Collected", x=by_m["Billing_Month"], y=by_m["Collected_Amount"], marker_color="#10B981"))
            fig.add_trace(go.Bar(name="Pending", x=by_m["Billing_Month"], y=by_m["Pending_Amount"], marker_color="#F59E0B"))
            fig.update_layout(barmode="group", height=280, margin=dict(l=16, r=16, t=20, b=20), paper_bgcolor="#FFFFFF", plot_bgcolor="#FFFFFF")
            render_plotly_chart(fig)
        _render_report_table_and_csv(
            rows,
            "pgmate_rent_collection.csv",
            "No rent collection data in selected date range",
            "Generate monthly rent records on the Rent & Payments page to view collection reports.",
        )

    # 3. Defaulters / Outstanding Dues
    with t_def:
        rows = get_defaulters_report(property_id=prop_id, billing_month=sel_month)
        _render_report_table_and_csv(
            rows,
            "pgmate_rent_defaulters.csv",
            "No pending or overdue balances",
            "All generated rent records for this filter have been paid in full.",
        )

    # 4. Tenant Roster
    with t_ten:
        rows = get_tenant_roster_report(property_id=prop_id, start_date=start_str, end_date=end_str)
        _render_report_table_and_csv(
            rows,
            "pgmate_tenant_roster.csv",
            "No tenants in selected date range",
            "Register tenants or widen the date filter.",
        )

    # 5. Property Performance
    with t_perf:
        rows = get_property_performance_report(property_id=prop_id)
        _render_report_table_and_csv(
            rows,
            "pgmate_property_performance.csv",
            "No properties found",
            "Add properties to compare revenue, occupancy, and open ticket volumes.",
        )

    # 6. Maintenance Summary
    with t_mnt:
        rows = get_maintenance_report(property_id=prop_id, start_date=start_str, end_date=end_str)
        if rows:
            df_m = pd.DataFrame(rows)
            summary = df_m.groupby(["Category", "Status"]).size().reset_index(name="Count")
            c1, c2 = st.columns([1, 2])
            with c1:
                st.markdown("**By Category & Status**")
                render_dataframe(summary, hide_index=True)
            with c2:
                fig = go.Figure(
                    go.Bar(
                        x=df_m["Category"].value_counts().index,
                        y=df_m["Category"].value_counts().values,
                        marker_color="#0F2942",
                    )
                )
                fig.update_layout(height=250, margin=dict(l=16, r=16, t=20, b=20), paper_bgcolor="#FFFFFF", plot_bgcolor="#FFFFFF")
                render_plotly_chart(fig)
        _render_report_table_and_csv(
            rows,
            "pgmate_maintenance_report.csv",
            "No maintenance tickets in selected range",
            "Raise maintenance requests to see summaries and exports here.",
        )

    # 7. Complaints Summary
    with t_cmp:
        rows = get_complaints_report(property_id=prop_id, start_date=start_str, end_date=end_str)
        if rows:
            df_c = pd.DataFrame(rows)
            fig = go.Figure(
                go.Bar(
                    x=df_c["Category"].value_counts().index,
                    y=df_c["Category"].value_counts().values,
                    marker_color="#0D9488",
                )
            )
            fig.update_layout(height=250, margin=dict(l=16, r=16, t=20, b=20), paper_bgcolor="#FFFFFF", plot_bgcolor="#FFFFFF")
            render_plotly_chart(fig)
        _render_report_table_and_csv(
            rows,
            "pgmate_complaints_report.csv",
            "No complaints in selected range",
            "Logged tenant complaints will appear here with CSV download.",
        )

    # 8. Inquiry Conversion
    with t_inq:
        rows = get_inquiry_conversion_report(property_id=prop_id, start_date=start_str, end_date=end_str)
        if rows:
            df_i = pd.DataFrame(rows)
            fig = go.Figure(
                go.Bar(
                    x=df_i["Stage"],
                    y=df_i["Leads"],
                    marker_color="#2563EB",
                )
            )
            fig.update_layout(height=260, margin=dict(l=16, r=16, t=20, b=20), paper_bgcolor="#FFFFFF", plot_bgcolor="#FFFFFF")
            render_plotly_chart(fig)
        _render_report_table_and_csv(
            rows,
            "pgmate_inquiry_conversion.csv",
            "No rental inquiries in selected range",
            "Add leads on the Rental Inquiries page to track funnel conversion.",
        )
