"""
Tool-calling layer.

SECURITY MODEL (important):
  The LLM never chooses *whose* data to read. Every data tool resolves the
  Employee from `frappe.session.user`. Any `employee` argument the model might
  hallucinate is ignored. This means an employee can only ever see their own
  leave balance, payslips, claims and attendance.

Each tool returns a plain JSON-serialisable structure. Errors are returned as
{"error": "..."} rather than raised, so the model can explain them to the user.
"""

import json
from datetime import datetime

import frappe
from frappe.utils import getdate, flt

from erp_assistant.erp_assistant.llm import rag
from erp_assistant.erp_assistant.llm import erp_tools


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _current_employee():
    """Employee doc linked to the logged-in user, or None."""
    name = frappe.db.get_value("Employee", {"user_id": frappe.session.user}, "name")
    return frappe.get_doc("Employee", name) if name else None


def _no_employee():
    return {"error": "No Employee record is linked to your user account. "
                     "Please ask HR to set the User ID on your Employee record."}


# --------------------------------------------------------------------------- #
# Tool implementations
# --------------------------------------------------------------------------- #
def search_company_policies(query, top_k=None):
    """RAG retrieval over indexed HR/company documents."""
    hits = rag.retrieve(query, top_k=top_k)
    if not hits:
        return {"results": [], "note": "No matching policy content was found."}
    return {
        "results": [
            {"source": h["document"], "text": h["text"], "score": round(h["score"], 3)}
            for h in hits
        ]
    }


def get_leave_balance():
    """Leave balance per leave type for the current employee (as of today)."""
    emp = _current_employee()
    if not emp:
        return _no_employee()

    today = frappe.utils.today()
    # Preferred: HRMS helper (ERPNext v14+/v15/v16).
    try:
        from hrms.hr.doctype.leave_application.leave_application import get_leave_details
        details = get_leave_details(emp.name, today)
        out = []
        for leave_type, info in (details.get("leave_allocation") or {}).items():
            out.append({
                "leave_type": leave_type,
                "allocated": flt(info.get("total_leaves")),
                "taken": flt(info.get("leaves_taken")),
                "pending": flt(info.get("leaves_pending_approval")),
                "remaining": flt(info.get("remaining_leaves")),
            })
        return {"employee": emp.employee_name, "as_of": today, "balances": out}
    except Exception:
        # Fallback: sum the Leave Ledger directly (version-tolerant).
        rows = frappe.db.sql(
            """
            SELECT leave_type, SUM(leaves) AS balance
            FROM `tabLeave Ledger Entry`
            WHERE employee = %s AND docstatus = 1
            GROUP BY leave_type
            """,
            emp.name, as_dict=True,
        )
        return {
            "employee": emp.employee_name,
            "as_of": today,
            "balances": [{"leave_type": r.leave_type, "remaining": flt(r.balance)} for r in rows],
        }


def get_salary_slips(limit=6):
    """Most recent submitted salary slips for the current employee."""
    emp = _current_employee()
    if not emp:
        return _no_employee()
    limit = min(int(limit or 6), 24)
    rows = frappe.get_all(
        "Salary Slip",
        filters={"employee": emp.name, "docstatus": 1},
        fields=["name", "start_date", "end_date", "posting_date",
                "gross_pay", "total_deduction", "net_pay", "currency", "status"],
        order_by="posting_date desc",
        limit=limit,
    )
    return {"employee": emp.employee_name, "salary_slips": rows}


def get_expense_claims(limit=10):
    """Recent expense claims and their approval status for the current employee."""
    emp = _current_employee()
    if not emp:
        return _no_employee()
    limit = min(int(limit or 10), 30)
    rows = frappe.get_all(
        "Expense Claim",
        filters={"employee": emp.name},
        fields=["name", "posting_date", "total_claimed_amount", "total_sanctioned_amount",
                "status", "approval_status", "docstatus"],
        order_by="posting_date desc",
        limit=limit,
    )
    return {"employee": emp.employee_name, "expense_claims": rows}


def get_attendance_summary(month=None, year=None):
    """Attendance counts (present/absent/on-leave/half-day) for a given month."""
    emp = _current_employee()
    if not emp:
        return _no_employee()
    now = datetime.now()
    month = int(month or now.month)
    year = int(year or now.year)

    rows = frappe.db.sql(
        """
        SELECT status, COUNT(*) AS days
        FROM `tabAttendance`
        WHERE employee = %s AND docstatus = 1
          AND MONTH(attendance_date) = %s AND YEAR(attendance_date) = %s
        GROUP BY status
        """,
        (emp.name, month, year), as_dict=True,
    )
    summary = {r.status: r.days for r in rows}
    return {
        "employee": emp.employee_name,
        "month": month,
        "year": year,
        "summary": summary or {"note": "No attendance records for this period."},
    }


# --------------------------------------------------------------------------- #
# Registry: OpenAI-style schema + Python callable
# --------------------------------------------------------------------------- #
TOOLS = {
    "search_company_policies": {
        "fn": search_company_policies,
        "schema": {
            "type": "function",
            "function": {
                "name": "search_company_policies",
                "description": "Search indexed company/HR policy documents to answer "
                               "questions about rules, procedures, benefits, or entitlements.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "The policy question."},
                    },
                    "required": ["query"],
                },
            },
        },
    },
    "get_leave_balance": {
        "fn": get_leave_balance,
        "schema": {
            "type": "function",
            "function": {
                "name": "get_leave_balance",
                "description": "Get the current employee's remaining leave balance per leave type.",
                "parameters": {"type": "object", "properties": {}},
            },
        },
    },
    "get_salary_slips": {
        "fn": get_salary_slips,
        "schema": {
            "type": "function",
            "function": {
                "name": "get_salary_slips",
                "description": "List the current employee's recent salary slips (net pay, period, status).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "limit": {"type": "integer", "description": "How many recent slips (default 6)."},
                    },
                },
            },
        },
    },
    "get_expense_claims": {
        "fn": get_expense_claims,
        "schema": {
            "type": "function",
            "function": {
                "name": "get_expense_claims",
                "description": "List the current employee's recent expense claims and their approval status.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "limit": {"type": "integer", "description": "How many recent claims (default 10)."},
                    },
                },
            },
        },
    },
    "get_attendance_summary": {
        "fn": get_attendance_summary,
        "schema": {
            "type": "function",
            "function": {
                "name": "get_attendance_summary",
                "description": "Summarise the current employee's attendance for a given month/year.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "month": {"type": "integer", "description": "1-12. Defaults to current month."},
                        "year": {"type": "integer", "description": "e.g. 2026. Defaults to current year."},
                    },
                },
            },
        },
    },
}


# Merge in the generic cross-module ERP tools (list/describe/search/get/count/report).
TOOLS.update(erp_tools.GENERIC_TOOLS)


def tool_schemas():
    """List of OpenAI-style tool schemas to send to the model."""
    return [t["schema"] for t in TOOLS.values()]


def dispatch(name, arguments):
    """
    Execute a tool by name. `arguments` may be a JSON string (OpenAI/vLLM) or a
    dict (Ollama). Any 'employee' key is stripped for safety.
    """
    if name not in TOOLS:
        return {"error": f"Unknown tool '{name}'."}

    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments) if arguments.strip() else {}
        except json.JSONDecodeError:
            arguments = {}
    arguments = dict(arguments or {})
    arguments.pop("employee", None)      # never let the model target another employee
    arguments.pop("user", None)

    try:
        return TOOLS[name]["fn"](**arguments)
    except TypeError:
        # Model passed unexpected args; retry with none it can't misuse.
        try:
            return TOOLS[name]["fn"]()
        except Exception as e:
            return {"error": str(e)}
    except Exception as e:
        frappe.log_error(frappe.get_traceback(), f"ERP Assistant tool '{name}' failed")
        return {"error": str(e)}
