# ERP Assistant for ERPNext (Qwen3, self-hosted)

A read-only, in-Desk chat assistant powered by a self-hosted **Qwen3** model. It
works across **all ERPNext modules** — Accounts, Selling, Buying, Stock, HR,
Projects, Assets, and more — plus company-policy Q&A.

- **Cross-module data Q&A** via generic, permission-safe tool-calling.
- **Company/HR policy Q&A** via RAG over documents you paste into ERPNext.
- **HR convenience tools** (leave balance, payslips, claims, attendance) scoped
  to the logged-in employee.

Nothing leaves your server: the LLM and embedding model both run on your own
infrastructure behind an OpenAI-compatible endpoint (Ollama or vLLM).

---

## Safety model (read this)

- **Read-only by design.** There are no create/update/delete/submit tools. The
  assistant can answer and report, never mutate data.
- **The user's ERPNext permissions are the boundary.** Every generic read goes
  through `frappe.get_list` / `frappe.has_permission`, which apply role
  permissions *and* permission-query-conditions. A sales user won't see payroll;
  an employee won't see other people's salary slips — exactly as in the Desk.
- **Field-level protection.** Fields with `permlevel > 0` are stripped unless the
  user holds that level.
- **Optional allowlist.** In *ERP Assistant Settings → Allowed DocTypes* you can
  restrict which record types are reachable at all (defence in depth). Blank =
  every DocType the user can already read.
- **HR helper tools** additionally hard-scope to `frappe.session.user`'s Employee.

---

## 1. Serve Qwen3 + an embedding model

### Ollama (simplest)
```bash
ollama pull qwen3:8b        # or qwen3:14b / qwen3:32b for stronger tool-use
ollama pull bge-m3          # multilingual embeddings (Arabic + English)
# OpenAI-compatible API at http://localhost:11434/v1
```

### vLLM (higher throughput)
```bash
pip install vllm
vllm serve Qwen/Qwen3-8B --enable-auto-tool-choice --tool-call-parser hermes
# OpenAI-compatible API at http://localhost:8000/v1
```
> Tool-calling needs a tool-capable path: on vLLM pass
> `--enable-auto-tool-choice --tool-call-parser hermes`; Ollama handles Qwen3
> tools natively. Bigger models (14B/32B) choose DocTypes and filters noticeably
> better for the generic tools.

---

## 2. Install the app

```bash
cd ~/frappe-bench
bench get-app erp_assistant /path/to/erp_assistant
bench --site your-site.local install-app erp_assistant
bench --site your-site.local migrate
bench build --app erp_assistant
bench restart
```

---

## 3. Configure

Open **ERP Assistant Settings** and set:

| Field | Ollama | vLLM |
|---|---|---|
| Base URL | `http://localhost:11434/v1` | `http://localhost:8000/v1` |
| Model | `qwen3:8b` | `Qwen/Qwen3-8B` |
| Embedding Model | `bge-m3` | `bge-m3` |
| Enable Thinking | off (recommended) | off |
| Allowed DocTypes | *(blank = all readable)* | … |
| Enable Report Execution | off unless you want `run_report` | … |

---

## 4. Load policy content (optional)

Create **ERP Assistant Document** records and paste handbooks / policies / FAQs
(Arabic or English). With *Auto Index* on, they're chunked and embedded on save.
Reindex everything:
```bash
bench --site your-site.local execute erp_assistant.erp_assistant.api.reindex
```

---

## 5. Use it

Open **ERP Assistant** from the Desk. Examples (each user only sees their own
permitted data):

- "How many overdue sales invoices do we have and their total?"
- "Show my last 5 purchase orders over 10,000 SAR."
- "What's the stock balance of item AB-100 in the main warehouse?"
- "Open the General Ledger report for this month."   *(needs Enable Reports)*
- "How many annual leave days do I have left?"        *(HR helper)*
- "How much notice do I give to resign?"              *(policy RAG)*

Typical flow the model follows for a new area: `list_doctypes` → `describe_doctype`
→ `search_records` / `get_record` / `count_records`.

---

## Tools reference

| Tool | Purpose |
|---|---|
| `list_doctypes` | discover readable DocTypes |
| `describe_doctype` | list a DocType's fields |
| `search_records` | filtered query (permission-safe) |
| `get_record` | one record's detail |
| `count_records` | count matching records |
| `run_report` | run a saved report (if enabled) |
| `get_leave_balance` / `get_salary_slips` / `get_expense_claims` / `get_attendance_summary` | HR, self-scoped |
| `search_company_policies` | policy RAG |

## Scaling the RAG

Retrieval scores chunks in Python — fine for a company's policy set. For a large
corpus, replace `llm/rag.retrieve()` with pgvector / Qdrant / sqlite-vec behind
the same `search_company_policies` interface.
