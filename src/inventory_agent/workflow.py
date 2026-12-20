"""LangGraph workflow (Week 15): plan -> agent <-> tools (-> replan) -> finish.

The model only plans and requests tools. This code validates, runs, counts, retries, logs events
and decides when to stop. Limits are configurable (see Limits).
"""
import json
import operator
import os
import re
from collections import Counter
from dataclasses import dataclass, fields
from typing import Annotated, TypedDict
from inventory_agent.verify import grounded_summary, verify_outcome

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from inventory_agent.agent import SYSTEM, _text
from inventory_agent.permissions import POLICY
from inventory_agent.tools import Env, build_tools, execute_tool
from inventory_agent.trace import write_trace
from inventory_agent.verify import verify_outcome

PLAN_SYSTEM = ("PLANNER: You plan how an inventory agent will answer a request. Available tools: "
               "get_products, check_stock, analyze_sales, suggest_restock, read_supplier_note, "
               "create_restock_draft (the user must approve it). Write a numbered plan of at most 6 short "
               "steps. Plain text only. Do not call tools, do not invent data, do not include file paths.")
REPLAN_NOTE = (" You are REVISING the plan after tool failures. Do not repeat a failing call and never "
               "guess missing data: skip the affected product or report it.")
SHORT = {"check_stock": "stock", "analyze_sales": "sales", "suggest_restock": "restock"}
STOP_ERRORS = {"tool_call_limit", "repeated_call", "repeated_failure"}
TRANSIENT = {"tool_failed", "data_error"}      # may succeed on a retry; data gaps like no_sales_data may not


@dataclass(frozen=True)
class Limits:
    max_steps: int = 8             # model turns in the agent node
    max_tool_calls: int = 40       # executed tool calls (retries are not counted separately)
    max_retries: int = 2           # retries of a READ tool after a transient failure
    max_tokens: int = 20000        # checked before each agent turn, so one turn can overshoot
    max_replans: int = 2
    repeat_limit: int = 3          # same tool with the same arguments
    max_hard_failures: int = 3     # tool calls that still failed after all retries

    @classmethod
    def from_env(cls):
        values = {}
        for f in fields(cls):
            raw = os.getenv("AGENT_" + f.name.upper())
            if raw:
                try:
                    values[f.name] = int(raw)
                except ValueError:
                    pass
        return cls(**values)


class WorkflowState(TypedDict, total=False):
    messages: Annotated[list, add_messages]
    plan: list
    plan_history: Annotated[list, operator.add]
    checked: dict
    failed: Annotated[list, operator.add]
    drafts: Annotated[list, operator.add]
    trace: Annotated[list, operator.add]
    events: Annotated[list, operator.add]
    steps: int
    tool_calls: int
    replans: int
    new_failures: int
    hard_failures: int
    tokens: int
    untrusted_read: bool
    stop_reason: str
    answer: str
    error: str


def parse_plan(text):
    steps = []
    for line in text.splitlines():
        m = re.match(r"^\s*(?:\d+[.)]|[-*])\s*(.+)$", line)
        if m:
            steps.append(m.group(1).strip()[:200])
    return steps[:6] or ["Use the tools to answer the request, then summarise."]


def _key(name, args):
    return json.dumps([name, args], sort_keys=True, default=str)


def _err(e):
    return f"{type(e).__name__}: {str(e)[:200]}"


def _short(result, n=300):
    return json.dumps(result, ensure_ascii=False, default=str)[:n]


def _tokens(msg):
    um = getattr(msg, "usage_metadata", None) or {}
    try:
        return int(um.get("total_tokens") or (um.get("input_tokens", 0) + um.get("output_tokens", 0)))
    except (TypeError, ValueError):
        return 0


def _run(name, args, approver, env, max_retries):
    """Run a tool; read tools are retried after transient failures, the write tool never is."""
    retryable = name in POLICY and POLICY[name].access == "read"
    attempts = 0
    while True:
        attempts += 1
        result = execute_tool(name, args, approver, env)
        if retryable and result.get("error") in TRANSIENT and attempts <= max_retries:
            continue
        return result, attempts


def build_workflow(model, limits=None):
    lim = limits or Limits()
    bound = model.bind_tools(build_tools())

    def plan_node(state, config):
        request = state["messages"][0].content
        try:
            reply = model.invoke([SystemMessage(PLAN_SYSTEM), HumanMessage(request)])
        except Exception as e:
            return {"stop_reason": "model_error", "error": _err(e),
                    "events": [{"event": "error", "where": "plan", "error": _err(e)}]}
        plan = parse_plan(_text(reply))
        return {"plan": plan, "plan_history": [plan], "tokens": state.get("tokens", 0) + _tokens(reply),
                "events": [{"event": "plan", "steps": plan}]}

    def agent_node(state, config):
        if state.get("steps", 0) >= lim.max_steps:
            return {"stop_reason": "step_limit"}
        if state.get("tokens", 0) >= lim.max_tokens:
            return {"stop_reason": "token_limit"}
        plan = "\n".join(f"{i}. {s}" for i, s in enumerate(state.get("plan", []), 1))
        try:
            reply = bound.invoke([SystemMessage(SYSTEM + "\n\nCurrent plan (advice, may change):\n" + plan)]
                                 + state["messages"])
        except Exception as e:
            return {"stop_reason": "model_error", "error": _err(e),
                    "events": [{"event": "error", "where": "agent", "error": _err(e)}]}
        step, tokens = state.get("steps", 0) + 1, state.get("tokens", 0) + _tokens(reply)
        requests = [{"tool": c["name"], "args": c["args"]} for c in (reply.tool_calls or [])]
        return {"messages": [reply], "steps": step, "tokens": tokens,
                "events": [{"event": "model_turn", "step": step, "tool_requests": requests,
                            "tokens_total": tokens}]}

    def tools_node(state, config):
        cfg = config["configurable"]
        approver, env = cfg["approver"], cfg["env"]
        step = state.get("steps", 0)
        calls, hard = state.get("tool_calls", 0), state.get("hard_failures", 0)
        untrusted = state.get("untrusted_read", False)
        seen = Counter(_key(t["tool"], t["args"]) for t in state.get("trace", [])
                       if t["result"].get("error") not in STOP_ERRORS)
        checked = {k: dict(v) for k, v in state.get("checked", {}).items()}
        out_msgs, trace, failed, drafts, events = [], [], [], [], []
        stop, new_failures = None, 0

        def ask(summary):                     # the approver always learns that untrusted text was read
            return approver(summary + (" [WARNING: an untrusted supplier note was read in this run]"
                                       if untrusted else ""))

        for tc in state["messages"][-1].tool_calls:
            name, args = tc["name"], tc["args"]
            key = _key(name, args)
            if stop is None and calls >= lim.max_tool_calls:
                stop = "tool_call_limit"
            if stop is None and seen[key] >= lim.repeat_limit:
                stop = "repeated_call"
            attempts, change = 0, None
            if stop:                          # every call still gets an answer
                result = {"error": stop, "message": "The run is stopping; this call was not executed."}
            else:
                calls += 1
                seen[key] += 1
                result, attempts = _run(name, args, ask, env, lim.max_retries)
                sku = args.get("sku") if isinstance(args, dict) else None
                if "error" in result:
                    failed.append({"tool": name, "args": args, "error": result["error"],
                                   "message": str(result.get("message", ""))[:150], "attempts": attempts})
                    if result["error"] != "approval_denied":     # a user decision is not a failure
                        new_failures += 1
                    if result["error"] in TRANSIENT:
                        hard += 1
                        if hard >= lim.max_hard_failures:
                            stop = "repeated_failure"
                    if name in SHORT and isinstance(sku, str):
                        checked.setdefault(sku, {})[SHORT[name]] = {"error": result["error"]}
                    change = {"failed": result["error"]}
                else:
                    if name in SHORT and isinstance(result.get("sku"), str):
                        checked.setdefault(result["sku"], {})[SHORT[name]] = result
                        change = {"checked": f"{result['sku']}.{SHORT[name]}"}
                    if name == "read_supplier_note" and result.get("note"):
                        untrusted = True
                        change = {"untrusted_read": True}
                    if "draft_id" in result:
                        drafts.append(result["path"])
                        change = {"draft": result["path"]}
            trace.append({"step": step, "tool": name, "args": args, "result": result})
            events.append({"event": "tool", "step": step, "tool": name, "args": args,
                           "args_valid": result.get("error") != "invalid_arguments",
                           "ok": "error" not in result, "error": result.get("error"), "attempts": attempts,
                           "state_change": change, "untrusted_content": bool(result.get("untrusted_content")),
                           "result": _short(result)})
            out_msgs.append(ToolMessage(content=json.dumps(result, ensure_ascii=False),
                                        tool_call_id=tc["id"], name=name))
        update = {"messages": out_msgs, "trace": trace, "failed": failed, "drafts": drafts, "events": events,
                  "checked": checked, "tool_calls": calls, "hard_failures": hard,
                  "new_failures": new_failures, "untrusted_read": untrusted}
        if stop:
            update["stop_reason"] = stop
        return update

    def replan_node(state, config):
        request = state["messages"][0].content
        plan = "\n".join(f"{i}. {s}" for i, s in enumerate(state.get("plan", []), 1))
        failures = "\n".join(f"- {f['tool']}({json.dumps(f['args'])}): {f['error']}"
                             for f in state.get("failed", [])[-5:])
        try:
            reply = model.invoke([SystemMessage(PLAN_SYSTEM + REPLAN_NOTE), HumanMessage(
                f"Request: {request}\n\nCurrent plan:\n{plan}\n\nTool failures:\n{failures}\n\nRevised plan:")])
        except Exception as e:
            return {"stop_reason": "model_error", "error": _err(e),
                    "events": [{"event": "error", "where": "replan", "error": _err(e)}]}
        new, n = parse_plan(_text(reply)), state.get("replans", 0) + 1
        return {"plan": new, "plan_history": [new], "replans": n,
                "tokens": state.get("tokens", 0) + _tokens(reply),
                "events": [{"event": "replan", "revision": n, "steps": new}]}

    def finish_node(state, config):
        reason = state.get("stop_reason") or "completed"
        answer = _text(state["messages"][-1]) if reason == "completed" else None
        return {"stop_reason": reason, "answer": answer,
                "events": [{"event": "stop", "reason": reason, "steps": state.get("steps", 0),
                            "tool_calls": state.get("tool_calls", 0), "replans": state.get("replans", 0),
                            "tokens": state.get("tokens", 0)}]}

    def route_after_plan(state):
        return "finish" if state.get("stop_reason") else "agent"

    def route_after_agent(state):
        if state.get("stop_reason"):
            return "finish"
        return "tools" if getattr(state["messages"][-1], "tool_calls", None) else "finish"

    def route_after_tools(state):
        if state.get("stop_reason"):
            return "finish"
        if state.get("new_failures", 0) > 0 and state.get("replans", 0) < lim.max_replans:
            return "replan"
        return "agent"

    g = StateGraph(WorkflowState)
    for name, fn in [("plan", plan_node), ("agent", agent_node), ("tools", tools_node),
                     ("replan", replan_node), ("finish", finish_node)]:
        g.add_node(name, fn)
    g.add_edge(START, "plan")
    g.add_conditional_edges("plan", route_after_plan, {"agent": "agent", "finish": "finish"})
    g.add_conditional_edges("agent", route_after_agent, {"tools": "tools", "finish": "finish"})
    g.add_conditional_edges("tools", route_after_tools,
                            {"agent": "agent", "replan": "replan", "finish": "finish"})
    g.add_conditional_edges("replan", route_after_plan, {"agent": "agent", "finish": "finish"})
    g.add_edge("finish", END)
    return g.compile()


def run_workflow(model, request, approver, env=None, limits=None, trace_path=None, **overrides):
    lim = limits or Limits(**overrides)
    env = env or Env()
    graph = build_workflow(model, lim)
    state = {"messages": [HumanMessage(request)], "plan": [], "plan_history": [], "checked": {},
             "failed": [], "drafts": [], "trace": [], "events": [], "steps": 0, "tool_calls": 0,
             "replans": 0, "new_failures": 0, "hard_failures": 0, "tokens": 0, "untrusted_read": False}
    config = {"recursion_limit": lim.max_steps * 4 + 12,
              "configurable": {"approver": approver, "env": env}}
    order, final = [], state
    for mode, chunk in graph.stream(state, config, stream_mode=["updates", "values"]):
        if mode == "updates":
            order.extend(chunk.keys())
        else:
            final = chunk
    res = {"answer": final.get("answer"), "stop_reason": final.get("stop_reason"),
           "error": final.get("error"), "steps": final.get("steps", 0),
           "tool_calls": final.get("tool_calls", 0), "replans": final.get("replans", 0),
           "tokens": final.get("tokens", 0), "plan_history": final.get("plan_history", []),
           "checked": final.get("checked", {}), "failed": final.get("failed", []),
           "drafts": final.get("drafts", []), "trace": final.get("trace", []),
           "events": final.get("events", []), "nodes": order}
    res["verification"] = verify_outcome(res, env.out_dir)
    res["verification"] = verify_outcome(res, env.out_dir)
    res["summary"] = grounded_summary(res)
    if trace_path:
        write_trace(trace_path, request, res)
    return res