"""Role-based access control and write-confirmation guardrails for PGmate AI."""

from __future__ import annotations

from typing import Any

WRITE_TOOLS: set[str] = {
    "create_rental_inquiry",
    "update_inquiry_status",
    "create_maintenance_request",
    "create_complaint",
    "record_payment",
}

TENANT_ALLOWED_TOOLS: set[str] = {
    "search_properties",
    "get_room_availability",
    "get_tenant_rent_status",
    "get_complaint_status",
    "get_maintenance_status",
    "create_maintenance_request",
    "create_complaint",
    "create_rental_inquiry",
}


def is_write_tool(tool_name: str) -> bool:
    return tool_name in WRITE_TOOLS


def check_tool_permission(tool_name: str, ctx: dict[str, Any]) -> str | None:
    """Return an error string if the active session role cannot execute `tool_name`, else None."""
    role = str(ctx.get("role", "Admin"))
    if role == "Admin":
        return None

    if role == "Property Manager":
        if ctx.get("assigned_property_id") is None:
            return (
                "No assigned property is configured for your Property Manager session. "
                "Please select an assigned property in Settings."
            )
        return None

    if role == "Tenant":
        if tool_name not in TENANT_ALLOWED_TOOLS:
            return (
                f"Access denied: the Tenant role is not authorized to use '{tool_name}'. "
                "Tenants can only check room availability, their own rent status, and their own tickets/complaints."
            )
        if tool_name in {"get_tenant_rent_status", "get_complaint_status", "get_maintenance_status", "create_maintenance_request", "create_complaint"}:
            if ctx.get("active_tenant_id") is None:
                return (
                    "No tenant profile is linked to your session. Please select your tenant profile in Settings."
                )
        return None

    return f"Unknown role '{role}'."


def format_action_preview(tool_name: str, args: dict[str, Any]) -> str:
    """Build a clear human-readable confirmation summary for a pending write action."""
    labels = {
        "create_rental_inquiry": "Add New Rental Inquiry",
        "update_inquiry_status": "Update Inquiry Status",
        "create_maintenance_request": "Raise Maintenance Ticket",
        "create_complaint": "Log Tenant Complaint",
        "record_payment": "Record Verified Rent Payment",
    }
    title = labels.get(tool_name, tool_name)
    details = [f"- **{k.replace('_', ' ').title()}:** {v}" for k, v in args.items() if v not in (None, "")]
    body = "\n".join(details) if details else "- *(no additional parameters)*"
    return f"**Action:** {title}\n{body}"
