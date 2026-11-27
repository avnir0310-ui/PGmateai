"""Overview Dashboard page powered entirely by live SQLite database queries."""

from __future__ import annotations

from pathlib import Path
import sys

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

# Allow running this page module directly if invoked standalone
_ROOT_DIR = str(Path(__file__).resolve().parent.parent)
if _ROOT_DIR not in sys.path:
    sys.path.insert(0, _ROOT_DIR)

from database import DatabaseError, init_db
from modules.complaint_service import list_complaints
from modules.dashboard_service import (
    get_dashboard_alerts,
    get_dashboard_metrics,
    get_occupancy_breakdown,
    get_pending_maintenance,
    get_recent_complaints,
    get_recent_inquiries,
    get_rent_collection_summary,
)
from modules.maintenance_service import list_maintenance_requests
from modules.payment_service import list_rent_records
from modules.tenant_service import get_tenant
from utils.helpers import current_month_label, format_currency, format_date_display
from utils.session import get_session_context
from utils.ui import (
    inject_custom_css,
    render_alert_item,
    render_dataframe,
    render_empty_state,
    render_kpi_card,
    render_page_header,
    render_plotly_chart,
)


def _render_occupancy_chart(occupancy_rows: list[dict]) -> None:
    st.markdown('<div class="pg-section-title">Occupancy Overview</div>', unsafe_allow_html=True)
    if not occupancy_rows:
        render_empty_state(
            "No occupancy data yet",
            "Add properties and rooms (or load sample data from Settings) to view live occupancy charts.",
        )
        return

    df = pd.DataFrame(occupancy_rows)
    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            name="Occupied Beds",
            x=df["property_name"],
            y=df["occupied_beds"],
            marker_color="#0F2942",
        )
    )
    fig.add_trace(
        go.Bar(
            name="Vacant Beds",
            x=df["property_name"],
            y=df["vacant_beds"],
            marker_color="#0D9488",
        )
    )
    fig.update_layout(
        barmode="stack",
        height=310,
        margin=dict(l=16, r=16, t=24, b=24),
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#FFFFFF",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        yaxis_title="Beds",
        xaxis_title="",
    )
    render_plotly_chart(fig)


def _render_rent_chart(rent_rows: list[dict]) -> None:
    st.markdown('<div class="pg-section-title">Rent Collection Trend</div>', unsafe_allow_html=True)
    if not rent_rows:
        render_empty_state(
            "No rent records yet",
            "Monthly rent collection vs. pending balances will appear here once rent billing starts.",
        )
        return

    df = pd.DataFrame(rent_rows)
    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            name="Collected",
            x=df["billing_month"],
            y=df["collected"],
            marker_color="#10B981",
        )
    )
    fig.add_trace(
        go.Bar(
            name="Pending",
            x=df["billing_month"],
            y=df["pending"],
            marker_color="#F59E0B",
        )
    )
    fig.update_layout(
        barmode="group",
        height=310,
        margin=dict(l=16, r=16, t=24, b=24),
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#FFFFFF",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        yaxis_title="Amount",
        xaxis_title="",
    )
    render_plotly_chart(fig)


def _render_tenant_dashboard(tenant_id: int | None) -> None:
    """Render a personal, privacy-safe dashboard when active role is Tenant."""
    if tenant_id is None:
        st.warning(
            "You are previewing the **Tenant** role. Select your tenant profile in **Settings → Roles & Users** to view your dashboard."
        )
        return
    t = get_tenant(int(tenant_id))
    if not t:
        st.error("Linked tenant profile was not found.")
        return

    rent_recs = list_rent_records(tenant_id=int(tenant_id))
    pending_total = sum(float(r["pending_balance"]) for r in rent_recs)
    my_mnt = list_maintenance_requests(tenant_id=int(tenant_id))
    open_mnt = sum(1 for m in my_mnt if m["status"] not in ("Resolved", "Closed"))
    my_cmp = list_complaints(tenant_id=int(tenant_id))
    open_cmp = sum(1 for c in my_cmp if c["status"] not in ("Resolved", "Closed"))

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        render_kpi_card("My Room", f"Room {t['room_number']}", t["property_name"], "navy")
    with c2:
        render_kpi_card("Pending Rent", format_currency(pending_total), f"Monthly rent {format_currency(t['rent_amount'])}", "amber" if pending_total > 0 else "green")
    with c3:
        render_kpi_card("My Open Maintenance", open_mnt, f"{len(my_mnt)} total ticket(s)", "blue")
    with c4:
        render_kpi_card("My Open Complaints", open_cmp, f"{len(my_cmp)} total complaint(s)", "teal")


def render() -> None:
    """Render the main Overview Dashboard."""
    ctx = get_session_context()
    role = str(ctx["role"])
    scoped_prop_id = ctx["assigned_property_id"]

    render_page_header(
        title="Overview Dashboard",
        subtitle=f"Live operational snapshot for {current_month_label()}",
        badge=f"Live SQLite · {role}",
    )

    if role == "Tenant":
        _render_tenant_dashboard(ctx["active_tenant_id"])
        return

    try:
        metrics = get_dashboard_metrics(property_id=scoped_prop_id)
        occupancy_rows = get_occupancy_breakdown(property_id=scoped_prop_id)
        rent_rows = get_rent_collection_summary(property_id=scoped_prop_id)
        recent_inquiries = get_recent_inquiries(property_id=scoped_prop_id)
        recent_complaints = get_recent_complaints(property_id=scoped_prop_id)
        pending_maintenance = get_pending_maintenance(property_id=scoped_prop_id)
    except DatabaseError as exc:
        st.error(f"Could not load dashboard data: {exc}")
        return

    # Row 1: Portfolio & Rooms
    r1c1, r1c2, r1c3, r1c4 = st.columns(4)
    with r1c1:
        render_kpi_card("Total Properties", metrics["total_properties"], "Registered properties", "navy")
    with r1c2:
        render_kpi_card("Total Rooms", metrics["total_rooms"], f"{metrics['total_beds']} total beds", "blue")
    with r1c3:
        render_kpi_card("Occupied Rooms", metrics["occupied_rooms"], f"{metrics['occupied_beds']} occupied beds", "teal")
    with r1c4:
        render_kpi_card("Vacant Rooms", metrics["vacant_rooms"], f"{metrics['vacant_beds']} available beds", "green")

    # Row 2: Tenants & Rent
    r2c1, r2c2, r2c3, r2c4 = st.columns(4)
    with r2c1:
        render_kpi_card("Active Tenants", metrics["active_tenants"], "Currently residing", "navy")
    with r2c2:
        render_kpi_card(
            "Monthly Expected Rent",
            format_currency(metrics["expected_rent"]),
            f"Billing month {metrics['billing_month']}",
            "blue",
        )
    with r2c3:
        render_kpi_card(
            "Rent Collected",
            format_currency(metrics["rent_collected"]),
            "Verified payments",
            "green",
        )
    with r2c4:
        render_kpi_card(
            "Pending Rent",
            format_currency(metrics["pending_rent"]),
            f"{metrics['overdue_rent_count']} overdue record(s)",
            "amber" if metrics["pending_rent"] > 0 else "teal",
        )

    # Row 3: Operations & Leads
    r3c1, r3c2, r3c3, r3c4 = st.columns(4)
    with r3c1:
        render_kpi_card(
            "Open Complaints",
            metrics["open_complaints"],
            f"{metrics['urgent_complaints']} high/emergency",
            "red" if metrics["urgent_complaints"] > 0 else "navy",
        )
    with r3c2:
        render_kpi_card(
            "Open Maintenance",
            metrics["open_maintenance"],
            f"{metrics['urgent_maintenance']} high/emergency",
            "amber" if metrics["open_maintenance"] > 0 else "teal",
        )
    with r3c3:
        render_kpi_card("New Inquiries", metrics["new_inquiries"], "Awaiting first contact", "blue")
    with r3c4:
        render_kpi_card(
            "Bed Occupancy Rate",
            f"{metrics['occupancy_rate']}%",
            f"{metrics['occupied_beds']} / {metrics['total_beds']} beds filled",
            "teal",
        )

    st.markdown("<div style='height:0.5rem;'></div>", unsafe_allow_html=True)

    # Charts Row
    chart_left, chart_right = st.columns(2)
    with chart_left:
        _render_occupancy_chart(occupancy_rows)
    with chart_right:
        _render_rent_chart(rent_rows)

    st.markdown("<div style='height:0.5rem;'></div>", unsafe_allow_html=True)

    # Important Alerts + Activity Feeds
    alerts = get_dashboard_alerts(metrics)
    st.markdown('<div class="pg-section-title">Important Alerts</div>', unsafe_allow_html=True)
    if alerts:
        for alert in alerts:
            render_alert_item(alert["message"], alert["level"])
    else:
        render_empty_state("All clear", "There are no urgent alerts right now.")

    st.markdown("<div style='height:0.4rem;'></div>", unsafe_allow_html=True)

    tab_inq, tab_comp, tab_maint = st.tabs(
        ["Recent Inquiries", "Recent Complaints", "Pending Maintenance"]
    )

    with tab_inq:
        if recent_inquiries:
            df_inq = pd.DataFrame(recent_inquiries)
            if "Created" in df_inq.columns:
                df_inq["Created"] = df_inq["Created"].apply(format_date_display)
            df_inq = df_inq.rename(columns={"Room_Type": "Room Type"})
            render_dataframe(df_inq, hide_index=True)
        else:
            render_empty_state(
                "No rental inquiries yet",
                "Incoming tenant leads and visit schedules will appear here once added.",
            )

    with tab_comp:
        if recent_complaints:
            render_dataframe(pd.DataFrame(recent_complaints), hide_index=True)
        else:
            render_empty_state(
                "No complaints filed",
                "Recent tenant complaints and ticket statuses will appear here.",
            )

    with tab_maint:
        if pending_maintenance:
            render_dataframe(pd.DataFrame(pending_maintenance), hide_index=True)
        else:
            render_empty_state(
                "No pending maintenance requests",
                "Open and in-progress maintenance tickets will appear here.",
            )


if __name__ == "__main__":
    st.set_page_config(page_title="PGmate AI - Dashboard", page_icon="🏢", layout="wide")
    inject_custom_css()
    init_db()
    render()
