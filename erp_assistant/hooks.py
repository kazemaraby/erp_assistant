app_name = "erp_assistant"
app_title = "ERP Assistant"
app_publisher = "WSM"
app_description = "Qwen3-powered read-only ERPNext assistant: cross-module data Q&A via permission-safe tool-calling + policy RAG."
app_email = "it@wsmco.sa"
app_license = "mit"

# Re-index a document's chunks whenever it is saved
doc_events = {
    "ERP Assistant Document": {
        "on_update": "erp_assistant.erp_assistant.llm.rag.on_document_update",
        "on_trash": "erp_assistant.erp_assistant.llm.rag.on_document_trash",
    }
}
