"""
Generic, cross-module ERP tools.

DESIGN & SAFETY
---------------
These tools work against ANY DocType, so they cannot hard-scope to one person.
Instead they lean entirely on ERPNext's own permission engine:

  * Reads go through `frappe.get_list` (NOT `get_all`) which applies the user's
    role permissions AND permission-query-conditions. A user sees only rows they
    are already allowed to see in the Desk.
  * `get_record` calls `frappe.has_permission(..., doc=name)` before returning.
  * Fields with permlevel > 0 (e.g. salary components) are stripped unless the
    user actually has that permission level.
  * An optional allowlist in ERP Assistant Settings further restricts which
    DocTypes are reachable (defence in depth / hide sensitive doctypes).
  * Everything here is READ-ONLY. There is deliberately no create/update/delete
    tool — the assistant can answer and report, never mutate.
"""

import re

import frappe
from frappe.utils import cint

MAX_ROWS = 50
COUNT_CAP = 10000
_SKIP_FIELDTYPES = {"Section Break", "Column Break", "Tab Break", "HTML",
                    "Button", "Image", "Fold", "Heading"}


# --------------------------------------------------------------------------- #
# Guards
# --------------------------------------------------------------------------- #
def _allowed_doctypes():
    txt = frappe.get_cached_value("ERP Assistant Settings", None, "allowed_doctypes")
    if not txt:
        return None  # None => rely purely on Frappe read permissions
    return {d.strip() for d in re.split(r"[,\n]", txt) if d.strip()}


def _guard(doctype):
    """Return None if OK, else an {'error': ...} dict."""
    if not doctype or not frappe.db.exists("DocType", doctype):
        return {"error": f"Unknown DocType '{doctype}'."}
    allowed = _allowed_doctypes()
    if allowed is not None and doctype not in allowed:
        return {"error": f"'{doctype}' is not enabled for the assistant."}
    if not frappe.has_permission(doctype, "read"):
        return {"error": f"You do not have permission to read '{doctype}'."}
    return None


def _readable_fields(doctype):
    """Fieldnames the user may read (permlevel 0, or a level they hold)."""
    meta = frappe.get_meta(doctype)
    allowed_levels = {p.permlevel for p in meta.permissions
                      if p.read and p.role in frappe.get_roles()}
    fields = ["name"]
    for df in meta.fields:
        if df.fieldtype in _SKIP_FIELDTYPES:
            continue
        if (df.permlevel or 0) in allowed_levels or (df.permlevel or 0) == 0:
            fields.append(df.fieldname)
    return meta, fields


# --------------------------------------------------------------------------- #
# Tools
# --------------------------------------------------------------------------- #
def list_doctypes(keyword=None, module=None, limit=40):
    """Find DocTypes the user can read, optionally filtered by keyword/module."""
    filters = {"istable": 0, "issingle": 0}
    if module:
        filters["module"] = module
    or_filters = None
    if keyword:
        or_filters = [["name", "like", f"%{keyword}%"]]

    rows = frappe.get_all("DocType", filters=filters, or_filters=or_filters,
                          fields=["name", "module"], limit_page_length=0,
                          order_by="name asc")
    allowed = _allowed_doctypes()
    out = []
    for r in rows:
        if allowed is not None and r.name not in allowed:
            continue
        if frappe.has_permission(r.name, "read"):
            out.append({"doctype": r.name, "module": r.module})
        if len(out) >= cint(limit or 40):
            break
    return {"doctypes": out}


def describe_doctype(doctype):
    """List the queryable fields of a DocType (name, label, type, link target)."""
    err = _guard(doctype)
    if err:
        return err
    meta, allowed = _readable_fields(doctype)
    fields = []
    for df in meta.fields:
        if df.fieldname not in allowed or df.fieldtype in _SKIP_FIELDTYPES:
            continue
        f = {"fieldname": df.fieldname, "label": df.label, "type": df.fieldtype}
        if df.fieldtype in ("Link", "Table", "Table MultiSelect") and df.options:
            f["links_to"] = df.options
        if df.fieldtype == "Select" and df.options:
            f["options"] = [o for o in (df.options or "").split("\n") if o]
        fields.append(f)
    return {
        "doctype": doctype,
        "is_submittable": bool(meta.is_submittable),
        "title_field": meta.title_field or "name",
        "fields": fields,
    }


def search_records(doctype, filters=None, or_filters=None, fields=None,
                   order_by=None, limit=20):
    """
    Query records with structured filters. Permission-respecting (frappe.get_list).
    filters: dict like {"status": "Overdue"} or list like [["grand_total", ">", 1000]].
    """
    err = _guard(doctype)
    if err:
        return err

    meta, readable = _readable_fields(doctype)
    readable_set = set(readable)

    if fields:
        req = [f for f in fields if f in readable_set]
    else:
        req = ["name"]
        if meta.title_field and meta.title_field in readable_set:
            req.append(meta.title_field)
        for guess in ("status", "posting_date", "transaction_date", "grand_total",
                      "creation", "modified"):
            if guess in readable_set and guess not in req:
                req.append(guess)
    if "name" not in req:
        req.insert(0, "name")

    try:
        rows = frappe.get_list(
            doctype,
            filters=filters or None,
            or_filters=or_filters or None,
            fields=req,
            order_by=order_by or "modified desc",
            limit_page_length=min(cint(limit or 20), MAX_ROWS),
            ignore_permissions=False,
        )
    except Exception as e:
        return {"error": f"Query failed: {e}"}
    return {"doctype": doctype, "count": len(rows), "records": rows}


def get_record(doctype, name):
    """Fetch one record's readable fields (permlevel-filtered)."""
    err = _guard(doctype)
    if err:
        return err
    if not frappe.has_permission(doctype, "read", doc=name):
        return {"error": f"You cannot read {doctype} '{name}'."}
    try:
        doc = frappe.get_doc(doctype, name)
    except frappe.DoesNotExistError:
        return {"error": f"{doctype} '{name}' not found."}

    _, readable = _readable_fields(doctype)
    readable_set = set(readable)
    data = {k: v for k, v in doc.as_dict().items()
            if k in readable_set and not isinstance(v, list)}
    child_tables = [df.fieldname for df in doc.meta.fields
                    if df.fieldtype in ("Table", "Table MultiSelect")]
    return {"doctype": doctype, "name": name, "data": data,
            "child_tables_available": child_tables}


def count_records(doctype, filters=None):
    """Count records the user can see for a DocType (capped)."""
    err = _guard(doctype)
    if err:
        return err
    try:
        names = frappe.get_list(doctype, filters=filters or None,
                                fields=["name"], limit_page_length=COUNT_CAP,
                                ignore_permissions=False)
    except Exception as e:
        return {"error": f"Count failed: {e}"}
    n = len(names)
    return {"doctype": doctype, "count": n,
            "capped": n >= COUNT_CAP}


def run_report(report_name, filters=None):
    """
    Run a saved Query/Script Report the user is allowed to access.
    Permissions are enforced by frappe.desk.query_report.run itself.
    """
    if not frappe.get_cached_value("ERP Assistant Settings", None, "enable_reports"):
        return {"error": "Report execution is disabled in ERP Assistant Settings."}
    if not frappe.db.exists("Report", report_name):
        return {"error": f"Report '{report_name}' not found."}
    try:
        from frappe.desk.query_report import run as run_query_report
        result = run_query_report(report_name, filters=filters or None)
    except Exception as e:
        return {"error": f"Report failed: {e}"}

    columns = []
    for c in (result.get("columns") or []):
        columns.append(c.get("label") or c.get("fieldname") if isinstance(c, dict) else str(c))
    rows = result.get("result") or []
    return {"report": report_name, "columns": columns,
            "rows": rows[:MAX_ROWS], "truncated": len(rows) > MAX_ROWS}


# --------------------------------------------------------------------------- #
# Registry (merged into tools.TOOLS)
# --------------------------------------------------------------------------- #
GENERIC_TOOLS = {
    "list_doctypes": {
        "fn": list_doctypes,
        "schema": {"type": "function", "function": {
            "name": "list_doctypes",
            "description": "Discover which ERPNext DocTypes (record types like Sales Invoice, "
                           "Purchase Order, Item, Customer, Journal Entry) the user can read. "
                           "Use this first when you're unsure of the exact DocType name.",
            "parameters": {"type": "object", "properties": {
                "keyword": {"type": "string", "description": "Filter by name, e.g. 'invoice'."},
                "module": {"type": "string", "description": "Optional module, e.g. 'Accounts'."},
            }},
        }},
    },
    "describe_doctype": {
        "fn": describe_doctype,
        "schema": {"type": "function", "function": {
            "name": "describe_doctype",
            "description": "List the fields of a DocType so you know what to filter on or request. "
                           "Call before search_records if unsure of field names.",
            "parameters": {"type": "object", "properties": {
                "doctype": {"type": "string"},
            }, "required": ["doctype"]},
        }},
    },
    "search_records": {
        "fn": search_records,
        "schema": {"type": "function", "function": {
            "name": "search_records",
            "description": "Query records of any DocType with structured filters. "
                           "Respects the user's permissions. Example: doctype='Sales Invoice', "
                           "filters={'status':'Overdue'}, fields=['name','customer','grand_total'].",
            "parameters": {"type": "object", "properties": {
                "doctype": {"type": "string"},
                "filters": {"type": "object", "description": "e.g. {\"status\":\"Overdue\"}. "
                            "For operators use a list of lists: [[\"grand_total\",\">\",1000]]."},
                "fields": {"type": "array", "items": {"type": "string"}},
                "order_by": {"type": "string", "description": "e.g. 'posting_date desc'."},
                "limit": {"type": "integer", "description": "Max rows (<=50)."},
            }, "required": ["doctype"]},
        }},
    },
    "get_record": {
        "fn": get_record,
        "schema": {"type": "function", "function": {
            "name": "get_record",
            "description": "Fetch the full detail of one record by its name/ID.",
            "parameters": {"type": "object", "properties": {
                "doctype": {"type": "string"},
                "name": {"type": "string", "description": "The record ID, e.g. 'ACC-SINV-2026-00001'."},
            }, "required": ["doctype", "name"]},
        }},
    },
    "count_records": {
        "fn": count_records,
        "schema": {"type": "function", "function": {
            "name": "count_records",
            "description": "Count how many records match a filter (respects permissions).",
            "parameters": {"type": "object", "properties": {
                "doctype": {"type": "string"},
                "filters": {"type": "object"},
            }, "required": ["doctype"]},
        }},
    },
    "run_report": {
        "fn": run_report,
        "schema": {"type": "function", "function": {
            "name": "run_report",
            "description": "Run a saved ERPNext Report (Query or Script Report) the user can access, "
                           "e.g. 'Accounts Receivable', 'General Ledger'. Pass filters as needed.",
            "parameters": {"type": "object", "properties": {
                "report_name": {"type": "string"},
                "filters": {"type": "object", "description": "Report filters, e.g. {\"company\":\"WSM\"}."},
            }, "required": ["report_name"]},
        }},
    },
}
