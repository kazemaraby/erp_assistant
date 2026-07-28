"""Whitelisted endpoints called from the Desk chat page."""

import json

import frappe

from erp_assistant.erp_assistant.llm import agent, rag


@frappe.whitelist()
def chat(message, history=None):
    """
    Main chat endpoint. Any logged-in user may call it; the tool layer restricts
    live-data access to that user's own Employee record.
    """
    if not message or not message.strip():
        frappe.throw("Message is empty.")

    if isinstance(history, str):
        try:
            history = json.loads(history)
        except json.JSONDecodeError:
            history = []

    result = agent.run(message.strip(), history=history or [])
    return result


@frappe.whitelist()
def reindex(document=None):
    """
    Rebuild embeddings. Restricted to System Manager / HR Manager.
    Pass a document name to reindex one; omit to reindex all.
    """
    roles = set(frappe.get_roles())
    if not ({"System Manager", "HR Manager"} & roles):
        frappe.throw("Not permitted.", frappe.PermissionError)

    if document:
        count = rag.index_document(document)
        frappe.db.commit()
        return {"document": document, "chunks": count}

    names = frappe.get_all("ERP Assistant Document",
                           filters={"auto_index": 1}, pluck="name")
    total = 0
    for name in names:
        total += rag.index_document(name)
    frappe.db.commit()
    return {"documents": len(names), "chunks": total}
