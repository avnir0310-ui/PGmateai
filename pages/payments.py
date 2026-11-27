"""Rent & Payments page: monthly billing, verified payment recording, late fees, and receipts."""

from __future__ import annotations

from datetime import date
import pandas as pd
import streamlit as st

from database import DatabaseError
from modules.payment_service import (
    PAYMENT_METHODS,
    PAYMENT_STATUSES,
    build_receipt_text,
    generate_monthly_rent,
    get_available_billing_months,
    list_payments,
    list_rent_records,
    record_payment,
)
from modules.property_service import list_properties
from utils.helpers import current_billing_month, format_currency, format_date_display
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
        title="Rent & Payments",
        subtitle="Generate monthly rent dues, record verified payments, track late fees, and download receipts",
        badge=f"Role: {role}",
    )

    if role == "Tenant" and active_tenant_id is None:
        st.warning("Select a tenant profile in **Settings** to view your rent statements and receipts.")
        return

    try:
        properties = list_properties(property_id=scoped_prop_id)
        months = get_available_billing_months()
    except DatabaseError as exc:
        st.error(f"Could not load rent data: {exc}")
        return

    # Global month & property filters
    prop_filter_map = {"All Properties": scoped_prop_id}
    for p in properties:
        prop_filter_map[p["name"]] = p["id"]

    f1, f2, f3 = st.columns([1.2, 1.4, 1.1])
    with f1:
        sel_month = st.selectbox("Billing Month", ["All Months"] + months, index=1, key="pay_month_filter")
    with f2:
        sel_prop_lbl = st.selectbox("Property", list(prop_filter_map.keys()), key="pay_prop_filter")
    with f3:
        sel_status = st.selectbox("Payment Status", ["All Statuses"] + PAYMENT_STATUSES, key="pay_status_filter")

    filtered_prop_id = prop_filter_map[sel_prop_lbl]
    records = list_rent_records(
        billing_month=sel_month,
        property_id=filtered_prop_id,
        status=sel_status,
        tenant_id=active_tenant_id if role == "Tenant" else None,
    )

    expected_total = sum(float(r["total_due"]) for r in records)
    collected_total = sum(float(r["total_paid"]) for r in records)
    pending_total = sum(float(r["pending_balance"]) for r in records)
    overdue_cnt = sum(1 for r in records if r["status"] == "Overdue")

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_kpi_card("Expected (Incl. Late Fee)", format_currency(expected_total), f"{len(records)} rent record(s)", "navy")
    with k2:
        render_kpi_card("Rent Collected", format_currency(collected_total), "Verified payments", "green")
    with k3:
        render_kpi_card("Pending Balance", format_currency(pending_total), "Outstanding dues", "amber" if pending_total > 0 else "teal")
    with k4:
        render_kpi_card("Overdue Records", overdue_cnt, "Past due + grace days", "red" if overdue_cnt > 0 else "blue")

    tab_names = ["Monthly Rent Ledger"]
    if is_manager_or_admin():
        tab_names.append("Record Payment")
    tab_names.append("Payment History & Receipts")
    tabs = st.tabs(tab_names)

    # ------------------------------------------------------------------
    # Tab 1: Rent Ledger + Monthly Generation
    # ------------------------------------------------------------------
    with tabs[0]:
        if is_manager_or_admin():
            with st.expander("Generate Monthly Rent Records", expanded=len(records) == 0):
                g1, g2, g3 = st.columns([1.2, 1.4, 1])
                with g1:
                    gen_month = st.text_input(
                        "Billing Month (YYYY-MM)",
                        value=current_billing_month(),
                        key="gen_rent_month",
                    )
                with g2:
                    gen_prop_lbl = st.selectbox("Scope", list(prop_filter_map.keys()), key="gen_rent_prop")
                with g3:
                    st.markdown("<div style='height:1.75rem;'></div>", unsafe_allow_html=True)
                    if st.button("Generate Rent Dues", type="primary", key="btn_gen_rent"):
                        try:
                            res = generate_monthly_rent(
                                billing_month=gen_month,
                                property_id=prop_filter_map[gen_prop_lbl],
                                user_role=role,
                            )
                            if res["created"] == 0 and res["skipped"] == 0:
                                st.warning("No active tenants found to generate rent for.")
                            else:
                                st.success(
                                    f"Generated {res['created']} rent record(s) for {gen_month} "
                                    f"({res['skipped']} existing record(s) skipped)."
                                )
                                st.rerun()
                        except (ValueError, DatabaseError) as exc:
                            st.error(str(exc))

        if not records:
            render_empty_state(
                "No rent records for this selection",
                "Use 'Generate Monthly Rent Records' above once active tenants are registered.",
            )
        else:
            df = pd.DataFrame(
                [
                    {
                        "Month": r["billing_month"],
                        "Tenant ID": r["tenant_code"],
                        "Tenant": r["tenant_name"],
                        "Property": r["property_name"],
                        "Room": r["room_number"],
                        "Due Date": format_date_display(r["due_date"]),
                        "Base Rent": format_currency(r["rent_amount"]),
                        "Late Fee": format_currency(r["late_fee"]),
                        "Paid": format_currency(r["total_paid"]),
                        "Pending": format_currency(r["pending_balance"]),
                        "Status": r["status"],
                    }
                    for r in records
                ]
            )
            render_dataframe(df, hide_index=True)

    # ------------------------------------------------------------------
    # Tab 2: Record Verified Payment (Admin / Manager)
    # ------------------------------------------------------------------
    if is_manager_or_admin():
        with tabs[1]:
            all_open_records = list_rent_records(
                property_id=scoped_prop_id,
                billing_month=sel_month,
            )
            payable = [r for r in all_open_records if float(r["pending_balance"]) > 0]
            if not payable:
                render_empty_state(
                    "No pending rent dues to collect",
                    "All generated rent records for this filter are settled, or no rent records exist yet.",
                )
            else:
                st.markdown('<div class="pg-section-title">Record Verified Rent Payment</div>', unsafe_allow_html=True)
                rec_map = {
                    f"{r['billing_month']} · {r['tenant_name']} ({r['property_name']} Rm {r['room_number']}) — Pending {format_currency(r['pending_balance'])} [{r['status']}]": r
                    for r in payable
                }
                sel_rec_lbl = st.selectbox("Select Rent Record *", list(rec_map.keys()), key="rec_pay_sel")
                rec = rec_map[sel_rec_lbl]

                with st.form(f"record_payment_form_{rec['id']}"):
                    c1, c2 = st.columns(2)
                    with c1:
                        pay_amount = st.number_input(
                            "Payment Amount *",
                            min_value=1.0,
                            value=float(rec["pending_balance"]),
                            step=500.0,
                        )
                        pay_mode = st.selectbox("Payment Mode *", PAYMENT_METHODS)
                        pay_date = st.date_input("Payment Date *", value=date.today())
                    with c2:
                        ref_no = st.text_input("Transaction / Reference Number", placeholder="e.g., UPI Ref / Bank UTR")
                        verified_by = st.text_input("Verified By", value=role)
                        is_adv = st.checkbox("Mark as advance payment (allows exceeding current balance)", value=False)
                    pay_notes = st.text_input("Payment Notes", placeholder="e.g., Received via GPay")
                    submit_pay = st.form_submit_button("Verify & Record Payment", type="primary")

                if submit_pay:
                    try:
                        pid = record_payment(
                            rent_record_id=rec["id"],
                            amount=float(pay_amount),
                            payment_date=pay_date.isoformat(),
                            payment_method=pay_mode,
                            reference_number=ref_no,
                            verified_by=verified_by,
                            is_advance=is_adv,
                            notes=pay_notes,
                            user_role=role,
                        )
                        st.success(f"Payment recorded (Receipt RCP-{pid:05d}) for {rec['tenant_name']}.")
                        st.rerun()
                    except (ValueError, DatabaseError) as exc:
                        st.error(str(exc))

    # ------------------------------------------------------------------
    # Tab 3: Payment History & Printable Receipts
    # ------------------------------------------------------------------
    history_tab = tabs[-1]
    with history_tab:
        payments = list_payments(
            property_id=filtered_prop_id,
            billing_month=sel_month,
            tenant_id=active_tenant_id if role == "Tenant" else None,
        )
        if not payments:
            render_empty_state(
                "No payments recorded yet",
                "Verified rent payments and downloadable receipts will appear here.",
            )
        else:
            df_pay = pd.DataFrame(
                [
                    {
                        "Receipt #": f"RCP-{int(p['id']):05d}",
                        "Date": format_date_display(p["payment_date"]),
                        "Month": p["billing_month"],
                        "Tenant": p["tenant_name"],
                        "Property": p["property_name"],
                        "Room": p["room_number"],
                        "Amount": format_currency(p["amount"]),
                        "Mode": p["payment_method"],
                        "Reference": p["reference_number"] or "—",
                        "Verified By": p["verified_by"] or "Admin",
                    }
                    for p in payments
                ]
            )
            render_dataframe(df_pay, hide_index=True)

            st.divider()
            st.markdown('<div class="pg-section-title">View & Download Receipt</div>', unsafe_allow_html=True)
            p_map = {
                f"RCP-{int(p['id']):05d} — {p['tenant_name']} ({format_currency(p['amount'])} on {format_date_display(p['payment_date'])})": p
                for p in payments
            }
            sel_rcp_lbl = st.selectbox("Select Payment Receipt", list(p_map.keys()), key="rcp_sel")
            chosen_payment = p_map[sel_rcp_lbl]
            receipt_text = build_receipt_text(chosen_payment)
            st.code(receipt_text, language="text")
            st.download_button(
                label=f"Download Receipt (RCP-{int(chosen_payment['id']):05d}.txt)",
                data=receipt_text,
                file_name=f"RCP-{int(chosen_payment['id']):05d}.txt",
                mime="text/plain",
            )
