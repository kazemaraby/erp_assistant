"""
Thin client for a self-hosted Qwen3 exposed through an OpenAI-compatible API.

Works with both:
  - Ollama   ->  http://localhost:11434/v1   (model e.g. "qwen3:8b")
  - vLLM     ->  http://localhost:8000/v1    (model e.g. "Qwen/Qwen3-8B")

We deliberately use `requests` (already shipped with Frappe) instead of the
openai SDK, so the app has no extra runtime dependency and we keep full control
over the request body (tools, chat_template_kwargs, etc.).
"""

import json
import re

import frappe
import requests

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)


def _settings():
    return frappe.get_cached_doc("ERP Assistant Settings")


def _headers(api_key):
    h = {"Content-Type": "application/json"}
    if api_key:
        h["Authorization"] = f"Bearer {api_key}"
    return h


def strip_thinking(text):
    """Remove Qwen3 <think>...</think> blocks from a content string."""
    if not text:
        return text
    return _THINK_RE.sub("", text).strip()


def chat(messages, tools=None, tool_choice="auto", temperature=None):
    """
    Call the chat/completions endpoint once and return the raw `message` object
    from choices[0] (a dict that may contain `content` and/or `tool_calls`).

    Caller is responsible for the tool-execution loop (see agent.run).
    """
    s = _settings()
    base_url = (s.base_url or "http://localhost:11434/v1").rstrip("/")
    api_key = s.get_password("api_key") if s.get("api_key") else None

    body = {
        "model": s.model or "qwen3:8b",
        "messages": messages,
        "temperature": temperature if temperature is not None else (s.temperature or 0.3),
        "stream": False,
    }
    if tools:
        body["tools"] = tools
        body["tool_choice"] = tool_choice

    # Qwen3 thinking control.
    # vLLM honours chat_template_kwargs.enable_thinking; Ollama honours "think".
    if not s.enable_thinking:
        body["chat_template_kwargs"] = {"enable_thinking": False}
        body["think"] = False

    try:
        resp = requests.post(
            f"{base_url}/chat/completions",
            headers=_headers(api_key),
            data=json.dumps(body),
            timeout=s.request_timeout or 120,
        )
        resp.raise_for_status()
    except requests.RequestException as e:
        frappe.log_error(frappe.get_traceback(), "ERP Assistant: LLM request failed")
        raise frappe.ValidationError(
            f"Could not reach the Qwen3 endpoint at {base_url}. {e}"
        )

    data = resp.json()
    message = data["choices"][0]["message"]

    # Normalise: some servers wrap reasoning separately; we only keep clean content.
    if message.get("content"):
        message["content"] = strip_thinking(message["content"])
    return message


def embed(texts):
    """
    Return a list of embedding vectors for a list of input strings, using the
    configured self-hosted embedding model (default: bge-m3, good for AR/EN).
    """
    s = _settings()
    base_url = (s.embedding_base_url or s.base_url or "http://localhost:11434/v1").rstrip("/")
    api_key = s.get_password("api_key") if s.get("api_key") else None
    model = s.embedding_model or "bge-m3"

    if isinstance(texts, str):
        texts = [texts]

    try:
        resp = requests.post(
            f"{base_url}/embeddings",
            headers=_headers(api_key),
            data=json.dumps({"model": model, "input": texts}),
            timeout=s.request_timeout or 120,
        )
        resp.raise_for_status()
    except requests.RequestException as e:
        frappe.log_error(frappe.get_traceback(), "ERP Assistant: embedding request failed")
        raise frappe.ValidationError(f"Embedding endpoint unreachable at {base_url}. {e}")

    data = resp.json()
    # OpenAI-compatible: data["data"] is ordered to match the input list.
    return [row["embedding"] for row in data["data"]]
