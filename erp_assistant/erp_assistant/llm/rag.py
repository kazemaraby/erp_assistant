"""
Lightweight RAG over company/HR documents.

Storage: each "ERP Assistant Document" is chunked; every chunk + its embedding
(stored as JSON) becomes an "ERP Assistant Chunk". Retrieval embeds the query and
ranks chunks by cosine similarity in Python.

This is intentionally infra-free (no external vector DB) and fine for the
hundreds–low-thousands of chunks a single company's policy set produces. For a
much larger corpus, swap `retrieve()` for pgvector / Qdrant / sqlite-vec.
"""

import json
import math

import frappe

from erp_assistant.erp_assistant.llm import client

CHUNK_CHARS = 1200
CHUNK_OVERLAP = 150


# --------------------------------------------------------------------------- #
# Chunking
# --------------------------------------------------------------------------- #
def _chunk(text):
    text = (text or "").strip()
    if not text:
        return []
    chunks, start = [], 0
    while start < len(text):
        end = start + CHUNK_CHARS
        piece = text[start:end]
        # try not to cut mid-paragraph
        nl = piece.rfind("\n")
        if nl > CHUNK_CHARS * 0.5 and end < len(text):
            end = start + nl
            piece = text[start:end]
        chunks.append(piece.strip())
        start = max(end - CHUNK_OVERLAP, end)
    return [c for c in chunks if c]


# --------------------------------------------------------------------------- #
# Indexing
# --------------------------------------------------------------------------- #
def index_document(doc_name):
    """(Re)build chunks + embeddings for one ERP Assistant Document."""
    doc = frappe.get_doc("ERP Assistant Document", doc_name)

    # clear old chunks
    frappe.db.delete("ERP Assistant Chunk", {"source_document": doc_name})

    pieces = _chunk(doc.content)
    if not pieces:
        frappe.db.set_value("ERP Assistant Document", doc_name, "chunk_count", 0)
        return 0

    vectors = client.embed(pieces)
    for text, vec in zip(pieces, vectors):
        frappe.get_doc({
            "doctype": "ERP Assistant Chunk",
            "source_document": doc_name,
            "document_title": doc.title,
            "content": text,
            "embedding": json.dumps(vec),
        }).insert(ignore_permissions=True)

    frappe.db.set_value("ERP Assistant Document", doc_name, "chunk_count", len(pieces))
    return len(pieces)


def on_document_update(doc, method=None):
    if doc.content and doc.auto_index:
        index_document(doc.name)


def on_document_trash(doc, method=None):
    frappe.db.delete("ERP Assistant Chunk", {"source_document": doc.name})


# --------------------------------------------------------------------------- #
# Retrieval
# --------------------------------------------------------------------------- #
def _cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def retrieve(query, top_k=None):
    """Return the top_k most similar chunks to `query`."""
    if not query:
        return []
    top_k = int(top_k or frappe.get_cached_value("ERP Assistant Settings", None, "top_k") or 5)

    q_vec = client.embed(query)[0]

    rows = frappe.get_all(
        "ERP Assistant Chunk",
        fields=["name", "document_title", "content", "embedding"],
        limit_page_length=0,
    )
    scored = []
    for r in rows:
        try:
            vec = json.loads(r.embedding)
        except (TypeError, ValueError):
            continue
        scored.append({
            "chunk": r.name,
            "document": r.document_title,
            "text": r.content,
            "score": _cosine(q_vec, vec),
        })
    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:top_k]
