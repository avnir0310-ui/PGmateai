"""Database-backed backend tools exposed to the PGmate AI Gemini agent."""

from __future__ import annotations

from datetime import date
from typing import Any

from google.genai import types

from database import DatabaseError, fetch_all
from modules import (
    complaint_service,
    dashboard_service,
    inquiry_service,
    maintenance_service,
    payment_service,
    property_service,
    tenant_service,
)
from utils.helpers import current_billing_month


def _resolve_property_id(property_name: str | None, ctx: dict[str, Any]) -> tuple[int | None, str | None]:
    """Resolve property_name to property_id while enforcing manager scope."""
    scoped_id = ctx.get("assigned_property_id") if ctx.get("role") == "Property Manager" else None
    if scoped_id is not None:
        return int(scoped_id), None

    if not property_name or not str(property_name).strip():
        return None, None

    matches = property_service.list_properties(search=str(property_name).strip())
    if not matches:
        return None, f"No property found matching '{property_name}'."
    if len(matches) > 1:
        exact = [m for m in matches if m["name"].lower() == str(property_name).strip().lower()]
        if len(exact) == 1:
            return int(exact[0]["id"]), None
        names = ", ".join(m["name"] for m in matches)
        return None, f"Multiple properties match '{property_name}': {names}. Please specify the exact property name."
    return int(matches[0]["id"]), None


def _resolve_room(
    room_number: str | None,
    property_id: int | None,
    ctx: dict[str, Any],
) -> tuple[dict[str, Any] | None, str | None]:
    """Resolve a room by number across the allowed property scope."""
    if not room_number or not str(room_number).strip():
        return None, None

    scoped_pid = property_id
    if ctx.get("role") == "Property Manager" and ctx.get("assigned_property_id") is not None:
        scoped_pid = int(ctx["assigned_property_id"])

    rooms = property_service.list_rooms(property_id=scoped_pid)
    target = str(room_number).strip().lower()
    matches = [r for r in rooms if r["room_number"].lower() == target]
    if not matches:
        return None, f"Room '{room_number}' was not found."
    if len(matches) > 1:
        choices = ", ".join(f"{r['property_name']} Room {r['room_number']}" for r in matches)
        return None, f"Room '{room_number}' exists in multiple properties ({choices}). Please specify the property name."
    return matches[0], None


def execute_tool(tool_name: str, args: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    """Execute a validated, role-scoped database tool and return structured JSON-safe data."""
    role = str(ctx.get("role", "Admin"))
    scoped_prop_id = ctx.get("assigned_property_id") if role == "Property Manager" else None
    active_tenant_id = ctx.get("active_tenant_id") if role == "Tenant" else None

    try:
        # 1. Dashboard summary
        if tool_name == "get_dashboard_summary":
            month = str(args.get("billing_month") or "").strip() or current_billing_month()
            metrics = dashboard_service.get_dashboard_metrics(billing_month=month, property_id=scoped_prop_id)
            return {"ok": True, "summary": metrics}

        # 2. Search properties
        if tool_name == "search_properties":
            props = property_service.list_properties(
                property_id=scoped_prop_id,
                search=str(args.get("query") or ""),
                city=str(args.get("city") or ""),
            )
            return {
                "ok": True,
                "count": len(props),
                "properties": [
                    {
                        "id": p["id"],
                        "name": p["name"],
                        "city": p["city"],
                        "type": p["property_type"],
                        "address": p["address"],
                        "total_rooms": p["total_rooms"],
                        "occupied_beds": p["occupied_beds"],
                        "total_beds": p["total_beds"],
                        "facilities": p["facilities"],
                    }
                    for p in props
                ],
            }

        # 3. Room availability
        if tool_name == "get_room_availability":
            pid, err = _resolve_property_id(args.get("property_name"), ctx)
            if err:
                return {"ok": False, "error": err}
            only_avail = bool(args.get("only_vacant", True))
            rooms = property_service.list_rooms(
                property_id=pid if pid is not None else scoped_prop_id,
                room_type=str(args.get("room_type") or ""),
                only_available=only_avail,
            )
            return {
                "ok": True,
                "count": len(rooms),
                "rooms": [
                    {
                        "property": r["property_name"],
                        "room_number": r["room_number"],
                        "room_type": r["room_type"],
                        "capacity": r["capacity"],
                        "occupied_beds": r["occupied_beds"],
                        "vacant_beds": 0 if r["status"] == "Maintenance" else r["vacant_beds"],
                        "monthly_rent": r["rent_amount"],
                        "status": r["status"],
                        "amenities": r["amenities"],
                    }
                    for r in rooms
                ],
            }

        # 4. Search tenants
        if tool_name == "search_tenants":
            pid, err = _resolve_property_id(args.get("property_name"), ctx)
            if err:
                return {"ok": False, "error": err}
            tenants = tenant_service.list_tenants(
                property_id=pid if pid is not None else scoped_prop_id,
                status=str(args.get("status") or ""),
                search=str(args.get("query") or ""),
            )
            return {
                "ok": True,
                "count": len(tenants),
                "tenants": [
                    {
                        "tenant_code": t["tenant_code"],
                        "name": t["full_name"],
                        "phone": t["phone"],
                        "property": t["property_name"],
                        "room": t["room_number"],
                        "rent": t["rent_amount"],
                        "status": t["status"],
                        "move_in_date": t["move_in_date"],
                    }
                    for t in tenants[:25]
                ],
            }

        # 5. Tenant rent status
        if tool_name == "get_tenant_rent_status":
            month = str(args.get("billing_month") or "").strip() or "All Months"
            if role == "Tenant":
                records = payment_service.list_rent_records(
                    billing_month=month, tenant_id=int(active_tenant_id)
                )
            else:
                q = str(args.get("tenant_name") or "").strip()
                if not q:
                    return {"ok": False, "error": "Please provide a tenant name to check rent status."}
                matches = tenant_service.list_tenants(property_id=scoped_prop_id, search=q)
                if not matches:
                    return {"ok": True, "count": 0, "records": [], "message": f"No tenant found matching '{q}'."}
                records = payment_service.list_rent_records(
                    billing_month=month, tenant_id=int(matches[0]["id"])
                )
            return {
                "ok": True,
                "count": len(records),
                "records": [
                    {
                        "tenant": r["tenant_name"],
                        "tenant_code": r["tenant_code"],
                        "property": r["property_name"],
                        "room": r["room_number"],
                        "billing_month": r["billing_month"],
                        "due_date": r["due_date"],
                        "rent_amount": r["rent_amount"],
                        "late_fee": r["late_fee"],
                        "paid": r["total_paid"],
                        "pending_balance": r["pending_balance"],
                        "status": r["status"],
                    }
                    for r in records
                ],
            }

        # 6. Pending / unpaid rent summary
        if tool_name == "get_pending_rent_summary":
            month = str(args.get("billing_month") or "").strip() or current_billing_month()
            records = payment_service.list_rent_records(
                billing_month=month, property_id=scoped_prop_id
            )
            unpaid = [r for r in records if float(r["pending_balance"]) > 0]
            return {
                "ok": True,
                "billing_month": month,
                "unpaid_count": len(unpaid),
                "total_pending_amount": round(sum(float(r["pending_balance"]) for r in unpaid), 2),
                "unpaid_tenants": [
                    {
                        "tenant": r["tenant_name"],
                        "tenant_code": r["tenant_code"],
                        "phone": r["tenant_phone"],
                        "property": r["property_name"],
                        "room": r["room_number"],
                        "due_date": r["due_date"],
                        "total_due": r["total_due"],
                        "paid": r["total_paid"],
                        "pending_balance": r["pending_balance"],
                        "status": r["status"],
                    }
                    for r in unpaid
                ],
            }

        # 7. Recent inquiries
        if tool_name == "get_recent_inquiries":
            limit = int(args.get("limit") or 10)
            rows = inquiry_service.list_inquiries(
                property_id=scoped_prop_id,
                status=str(args.get("status") or ""),
            )[:limit]
            return {
                "ok": True,
                "count": len(rows),
                "inquiries": [
                    {
                        "id": i["id"],
                        "name": i["name"],
                        "phone": i["phone"],
                        "preferred_property": i["preferred_property_name"],
                        "budget": i["budget"],
                        "visit_date": i["visit_date"],
                        "status": i["status"],
                        "source": i["source"],
                    }
                    for i in rows
                ],
            }

        # 8. Open complaints / complaint status
        if tool_name in ("get_open_complaints", "get_complaint_status"):
            pid, err = _resolve_property_id(args.get("property_name"), ctx)
            if err:
                return {"ok": False, "error": err}
            rows = complaint_service.list_complaints(
                property_id=pid if pid is not None else scoped_prop_id,
                tenant_id=int(active_tenant_id) if role == "Tenant" else None,
            )
            code = str(args.get("complaint_code") or "").strip().lower()
            if code:
                rows = [c for c in rows if c["complaint_code"].lower() == code]
            elif tool_name == "get_open_complaints":
                rows = [c for c in rows if c["status"] not in ("Resolved", "Closed")]
            return {
                "ok": True,
                "count": len(rows),
                "complaints": [
                    {
                        "complaint_code": c["complaint_code"],
                        "property": c["property_name"],
                        "tenant": c["tenant_name"],
                        "category": c["category"],
                        "priority": c["priority"],
                        "status": c["status"],
                        "description": c["description"],
                        "admin_response": c["admin_response"],
                    }
                    for c in rows[:20]
                ],
            }

        # 9. Maintenance status
        if tool_name == "get_maintenance_status":
            pid, err = _resolve_property_id(args.get("property_name"), ctx)
            if err:
                return {"ok": False, "error": err}
            rows = maintenance_service.list_maintenance_requests(
                property_id=pid if pid is not None else scoped_prop_id,
                status=str(args.get("status") or ""),
                tenant_id=int(active_tenant_id) if role == "Tenant" else None,
            )
            code = str(args.get("ticket_code") or "").strip().lower()
            if code:
                rows = [m for m in rows if m["ticket_code"].lower() == code]
            return {
                "ok": True,
                "count": len(rows),
                "tickets": [
                    {
                        "ticket_code": m["ticket_code"],
                        "property": m["property_name"],
                        "room": m["room_number"],
                        "category": m["category"],
                        "priority": m["priority"],
                        "status": m["status"],
                        "assigned_to": m["assigned_to"],
                        "description": m["description"],
                        "completion_date": m["completion_date"],
                    }
                    for m in rows[:20]
                ],
            }

        # 10. Property summary
        if tool_name == "get_property_summary":
            pid, err = _resolve_property_id(args.get("property_name"), ctx)
            if err:
                return {"ok": False, "error": err}
            if pid is None:
                return {"ok": False, "error": "Please specify a property name."}
            prop = property_service.get_property(pid)
            metrics = dashboard_service.get_dashboard_metrics(property_id=pid)
            return {"ok": True, "property": prop, "metrics": metrics}

        # ------------------------------------------------------------------
        # WRITE TOOLS (Executed ONLY after explicit user confirmation)
        # ------------------------------------------------------------------
        if tool_name == "create_rental_inquiry":
            pid, err = _resolve_property_id(args.get("preferred_property"), ctx)
            if err:
                return {"ok": False, "error": err}
            inq_id = inquiry_service.create_inquiry(
                name=str(args.get("name") or ""),
                phone=str(args.get("phone") or ""),
                budget=float(args.get("budget") or 0),
                preferred_property_id=pid,
                preferred_room_type=str(args.get("preferred_room_type") or ""),
                move_in_date=str(args.get("move_in_date") or ""),
                visit_date=str(args.get("visit_date") or ""),
                source=str(args.get("source") or "AI Assistant"),
                notes=str(args.get("notes") or ""),
                user_role=role,
            )
            return {
                "ok": True,
                "inquiry_id": f"INQ-{inq_id:03d}",
                "message": f"Rental inquiry INQ-{inq_id:03d} created for {args.get('name')}.",
            }

        if tool_name == "update_inquiry_status":
            inquiry_service.update_inquiry(
                inquiry_id=int(args["inquiry_id"]),
                status=str(args["status"]),
                visit_date=str(args.get("visit_date") or ""),
                notes=str(args.get("notes") or ""),
                user_role=role,
            )
            return {"ok": True, "message": f"Inquiry INQ-{int(args['inquiry_id']):03d} updated to {args['status']}."}

        if tool_name == "create_maintenance_request":
            if role == "Tenant":
                t_rec = tenant_service.get_tenant(int(active_tenant_id))
                if not t_rec:
                    return {"ok": False, "error": "Tenant profile not found."}
                pid = int(t_rec["property_id"])
                rid = t_rec["room_id"]
                tid = int(t_rec["id"])
            else:
                pid, err = _resolve_property_id(args.get("property_name"), ctx)
                if err:
                    return {"ok": False, "error": err}
                room_rec, r_err = _resolve_room(args.get("room_number"), pid, ctx)
                if r_err:
                    return {"ok": False, "error": r_err}
                if room_rec:
                    pid = int(room_rec["property_id"])
                    rid = int(room_rec["id"])
                else:
                    rid = None
                if pid is None:
                    all_props = property_service.list_properties(property_id=scoped_prop_id)
                    if len(all_props) == 1:
                        pid = int(all_props[0]["id"])
                    else:
                        return {"ok": False, "error": "Please specify the property name or an existing room number."}
                tid = None

            cat = str(args.get("category") or "Other")
            if cat not in maintenance_service.MAINTENANCE_CATEGORIES:
                cat = "Other"
            prio = str(args.get("priority") or "Medium")
            if prio not in maintenance_service.MAINTENANCE_PRIORITIES:
                prio = "Medium"

            _, code = maintenance_service.create_maintenance_request(
                property_id=pid,
                room_id=rid,
                tenant_id=tid,
                category=cat,
                priority=prio,
                description=str(args.get("description") or ""),
                assigned_to=str(args.get("assigned_to") or ""),
                user_role=role,
            )
            return {"ok": True, "ticket_code": code, "message": f"Maintenance ticket {code} raised successfully."}

        if tool_name == "create_complaint":
            if role == "Tenant":
                t_rec = tenant_service.get_tenant(int(active_tenant_id))
                if not t_rec:
                    return {"ok": False, "error": "Tenant profile not found."}
                pid = int(t_rec["property_id"])
                tid = int(t_rec["id"])
            else:
                pid, err = _resolve_property_id(args.get("property_name"), ctx)
                if err:
                    return {"ok": False, "error": err}
                if pid is None:
                    all_props = property_service.list_properties(property_id=scoped_prop_id)
                    if len(all_props) == 1:
                        pid = int(all_props[0]["id"])
                    else:
                        return {"ok": False, "error": "Please specify the property name for this complaint."}
                tid = None
                if args.get("tenant_name"):
                    tm = tenant_service.list_tenants(property_id=pid, search=str(args["tenant_name"]))
                    if tm:
                        tid = int(tm[0]["id"])

            cat = str(args.get("category") or "Other")
            if cat not in complaint_service.COMPLAINT_CATEGORIES:
                cat = "Other"
            prio = str(args.get("priority") or "Medium")
            if prio not in complaint_service.COMPLAINT_PRIORITIES:
                prio = "Medium"

            _, code = complaint_service.create_complaint(
                property_id=pid,
                tenant_id=tid,
                category=cat,
                priority=prio,
                description=str(args.get("description") or ""),
                user_role=role,
            )
            return {"ok": True, "complaint_code": code, "message": f"Complaint {code} logged successfully."}

        if tool_name == "record_payment":
            t_name = str(args.get("tenant_name") or "").strip()
            month = str(args.get("billing_month") or "").strip() or current_billing_month()
            matches = tenant_service.list_tenants(property_id=scoped_prop_id, search=t_name)
            if not matches:
                return {"ok": False, "error": f"No tenant found matching '{t_name}'."}
            if len(matches) > 1:
                names = ", ".join(f"{m['full_name']} ({m['tenant_code']})" for m in matches)
                return {"ok": False, "error": f"Multiple tenants matched '{t_name}': {names}. Please specify full name or ID."}
            records = payment_service.list_rent_records(billing_month=month, tenant_id=int(matches[0]["id"]))
            if not records:
                return {"ok": False, "error": f"No rent record found for {matches[0]['full_name']} in {month}. Generate monthly rent first."}
            pid = payment_service.record_payment(
                rent_record_id=int(records[0]["id"]),
                amount=float(args["amount"]),
                payment_date=str(args.get("payment_date") or date.today().isoformat()),
                payment_method=str(args.get("payment_method") or "UPI"),
                reference_number=str(args.get("reference_number") or ""),
                verified_by=role,
                notes=str(args.get("notes") or "Recorded via PGmate AI"),
                user_role=role,
            )
            return {
                "ok": True,
                "receipt": f"RCP-{pid:05d}",
                "message": f"Recorded payment (Receipt RCP-{pid:05d}) for {matches[0]['full_name']}.",
            }

        return {"ok": False, "error": f"Unknown tool '{tool_name}'."}
    except (ValueError, DatabaseError, KeyError, TypeError) as exc:
        return {"ok": False, "error": str(exc)}


def _schema_obj(props: dict[str, types.Schema], required: list[str] | None = None) -> types.Schema:
    return types.Schema(
        type=types.Type.OBJECT,
        properties=props,
        required=required or [],
    )


GEMINI_TOOL_DECLARATIONS: list[types.FunctionDeclaration] = [
    types.FunctionDeclaration(
        name="get_dashboard_summary",
        description="Get live KPI metrics (properties, rooms, vacant/occupied counts, active tenants, monthly rent expected/collected/pending, open complaints, open maintenance, new inquiries).",
        parameters=_schema_obj(
            {"billing_month": types.Schema(type=types.Type.STRING, description="Optional billing month in YYYY-MM format.")}
        ),
    ),
    types.FunctionDeclaration(
        name="search_properties",
        description="List or search PG properties by name, city, or keyword.",
        parameters=_schema_obj(
            {
                "query": types.Schema(type=types.Type.STRING, description="Search keyword for property name or address."),
                "city": types.Schema(type=types.Type.STRING, description="Filter by city name."),
            }
        ),
    ),
    types.FunctionDeclaration(
        name="get_room_availability",
        description="Check room availability, vacant beds, room types, and monthly rent.",
        parameters=_schema_obj(
            {
                "property_name": types.Schema(type=types.Type.STRING, description="Optional property name."),
                "room_type": types.Schema(type=types.Type.STRING, description="Optional room type (Single, Double Sharing, Triple Sharing, etc.)."),
                "only_vacant": types.Schema(type=types.Type.BOOLEAN, description="If true (default), return only rooms with vacant beds."),
            }
        ),
    ),
    types.FunctionDeclaration(
        name="search_tenants",
        description="Search tenants by name, phone, Tenant ID, room number, property, or status.",
        parameters=_schema_obj(
            {
                "query": types.Schema(type=types.Type.STRING, description="Name, phone, room number, or Tenant ID."),
                "property_name": types.Schema(type=types.Type.STRING, description="Optional property name."),
                "status": types.Schema(type=types.Type.STRING, description="Optional status: Active, Notice Period, Moved Out."),
            }
        ),
    ),
    types.FunctionDeclaration(
        name="get_tenant_rent_status",
        description="Get rent billing and payment status for a specific tenant (or the logged-in tenant).",
        parameters=_schema_obj(
            {
                "tenant_name": types.Schema(type=types.Type.STRING, description="Tenant name or code."),
                "billing_month": types.Schema(type=types.Type.STRING, description="Optional YYYY-MM month."),
            }
        ),
    ),
    types.FunctionDeclaration(
        name="get_pending_rent_summary",
        description="List tenants who have not paid rent in full (Pending, Partially Paid, or Overdue) for a billing month.",
        parameters=_schema_obj(
            {"billing_month": types.Schema(type=types.Type.STRING, description="Optional billing month in YYYY-MM format (defaults to current month).")}
        ),
    ),
    types.FunctionDeclaration(
        name="get_recent_inquiries",
        description="List recent rental inquiries / leads, optionally filtered by status.",
        parameters=_schema_obj(
            {
                "status": types.Schema(type=types.Type.STRING, description="Optional status: New, Contacted, Visit Scheduled, Converted, Lost."),
                "limit": types.Schema(type=types.Type.INTEGER, description="Maximum number of leads to return."),
            }
        ),
    ),
    types.FunctionDeclaration(
        name="get_open_complaints",
        description="List open tenant complaints.",
        parameters=_schema_obj(
            {"property_name": types.Schema(type=types.Type.STRING, description="Optional property name.")}
        ),
    ),
    types.FunctionDeclaration(
        name="get_complaint_status",
        description="Check status of a specific complaint ticket code or all complaints visible to the user.",
        parameters=_schema_obj(
            {
                "complaint_code": types.Schema(type=types.Type.STRING, description="Optional complaint ID such as CMP-001."),
                "property_name": types.Schema(type=types.Type.STRING, description="Optional property name."),
            }
        ),
    ),
    types.FunctionDeclaration(
        name="get_maintenance_status",
        description="Check maintenance tickets by ticket code, property, or status.",
        parameters=_schema_obj(
            {
                "ticket_code": types.Schema(type=types.Type.STRING, description="Optional ticket ID such as MNT-001."),
                "property_name": types.Schema(type=types.Type.STRING, description="Optional property name."),
                "status": types.Schema(type=types.Type.STRING, description="Optional status: Open, Assigned, In Progress, Resolved, Closed."),
            }
        ),
    ),
    types.FunctionDeclaration(
        name="get_property_summary",
        description="Get detailed KPI summary for a specific property.",
        parameters=_schema_obj(
            {"property_name": types.Schema(type=types.Type.STRING, description="Property name.")},
            required=["property_name"],
        ),
    ),
    types.FunctionDeclaration(
        name="create_rental_inquiry",
        description="Create a new rental inquiry/lead (requires user confirmation). Must include prospect name and phone number.",
        parameters=_schema_obj(
            {
                "name": types.Schema(type=types.Type.STRING, description="Prospect full name."),
                "phone": types.Schema(type=types.Type.STRING, description="Prospect phone number."),
                "budget": types.Schema(type=types.Type.NUMBER, description="Monthly budget amount."),
                "preferred_property": types.Schema(type=types.Type.STRING, description="Optional preferred property name."),
                "preferred_room_type": types.Schema(type=types.Type.STRING, description="Optional preferred room type."),
                "visit_date": types.Schema(type=types.Type.STRING, description="Optional visit date in YYYY-MM-DD format."),
                "source": types.Schema(type=types.Type.STRING, description="Lead source (default AI Assistant)."),
                "notes": types.Schema(type=types.Type.STRING, description="Optional lead notes."),
            },
            required=["name", "phone"],
        ),
    ),
    types.FunctionDeclaration(
        name="update_inquiry_status",
        description="Update the pipeline status of an existing rental inquiry (requires user confirmation).",
        parameters=_schema_obj(
            {
                "inquiry_id": types.Schema(type=types.Type.INTEGER, description="Numeric inquiry ID."),
                "status": types.Schema(type=types.Type.STRING, description="New status: New, Contacted, Visit Scheduled, Interested, Converted, Lost, Closed."),
                "visit_date": types.Schema(type=types.Type.STRING, description="Optional visit date YYYY-MM-DD."),
                "notes": types.Schema(type=types.Type.STRING, description="Optional notes."),
            },
            required=["inquiry_id", "status"],
        ),
    ),
    types.FunctionDeclaration(
        name="create_maintenance_request",
        description="Raise a maintenance ticket for a room or property (requires user confirmation).",
        parameters=_schema_obj(
            {
                "property_name": types.Schema(type=types.Type.STRING, description="Property name (optional if room_number is unique or user is a Tenant)."),
                "room_number": types.Schema(type=types.Type.STRING, description="Room number, e.g., 204."),
                "category": types.Schema(type=types.Type.STRING, description="One of: Plumbing, Electrical, Wi-Fi/Internet, Cleaning, Furniture, Appliance, Security, Other."),
                "description": types.Schema(type=types.Type.STRING, description="Clear description of the repair issue."),
                "priority": types.Schema(type=types.Type.STRING, description="One of: Low, Medium, High, Emergency."),
                "assigned_to": types.Schema(type=types.Type.STRING, description="Optional vendor or technician name."),
            },
            required=["category", "description"],
        ),
    ),
    types.FunctionDeclaration(
        name="create_complaint",
        description="Log a tenant complaint ticket (requires user confirmation).",
        parameters=_schema_obj(
            {
                "property_name": types.Schema(type=types.Type.STRING, description="Property name (optional if user is a Tenant or only one property exists)."),
                "tenant_name": types.Schema(type=types.Type.STRING, description="Optional tenant name."),
                "category": types.Schema(type=types.Type.STRING, description="One of: Noise, Cleanliness, Water issues, Food issues, Security, Room issues, Staff issues, Other."),
                "description": types.Schema(type=types.Type.STRING, description="Complaint details."),
                "priority": types.Schema(type=types.Type.STRING, description="One of: Low, Medium, High, Emergency."),
            },
            required=["category", "description"],
        ),
    ),
    types.FunctionDeclaration(
        name="record_payment",
        description="Record a verified rent payment for a tenant (Admin/Manager only, requires user confirmation).",
        parameters=_schema_obj(
            {
                "tenant_name": types.Schema(type=types.Type.STRING, description="Tenant name or code."),
                "amount": types.Schema(type=types.Type.NUMBER, description="Payment amount received."),
                "billing_month": types.Schema(type=types.Type.STRING, description="Billing month YYYY-MM (defaults to current month)."),
                "payment_method": types.Schema(type=types.Type.STRING, description="Payment mode: UPI, Cash, Bank Transfer, Card, Cheque, Other."),
                "reference_number": types.Schema(type=types.Type.STRING, description="Optional transaction reference."),
            },
            required=["tenant_name", "amount"],
        ),
    ),
]
