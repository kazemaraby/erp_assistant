"""
Agent loop: send the conversation to Qwen3 with tools available; if the model
requests tool calls, execute them (session-scoped), feed results back, and repeat
until it returns a normal answer or we hit the iteration cap.
"""

import json

import frappe

from erp_assistant.erp_assistant.llm import client, tools, prompts


def run(user_message, history=None):
    """
    user_message : str
    history      : optional list of prior {role, content} dicts (user/assistant)
    Returns      : {"reply": str, "tool_trace": [ {name, arguments} ... ]}
    """
    max_iter = frappe.get_cached_value("ERP Assistant Settings", None, "max_tool_iterations") or 5

    messages = [prompts.system_message()]
    for turn in (history or []):
        if turn.get("role") in ("user", "assistant") and turn.get("content"):
            messages.append({"role": turn["role"], "content": turn["content"]})
    messages.append({"role": "user", "content": user_message})

    tool_trace = []

    for _ in range(int(max_iter)):
        message = client.chat(messages, tools=tools.tool_schemas())
        tool_calls = message.get("tool_calls") or []

        if not tool_calls:
            return {"reply": message.get("content") or "", "tool_trace": tool_trace}

        # Record the assistant turn that requested the tools.
        messages.append({
            "role": "assistant",
            "content": message.get("content") or "",
            "tool_calls": tool_calls,
        })

        # Execute each requested tool and append its result.
        for call in tool_calls:
            fn = call.get("function", {})
            name = fn.get("name")
            args = fn.get("arguments")
            result = tools.dispatch(name, args)
            tool_trace.append({"name": name, "arguments": args})
            messages.append({
                "role": "tool",
                "tool_call_id": call.get("id"),
                "name": name,
                "content": json.dumps(result, default=str),
            })

    # Cap reached: ask for a final answer without more tools.
    final = client.chat(messages, tools=None)
    return {"reply": final.get("content") or "", "tool_trace": tool_trace}
