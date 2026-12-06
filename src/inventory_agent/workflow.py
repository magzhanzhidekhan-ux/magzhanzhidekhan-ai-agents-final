"""LangGraph workflow: plan -> agent <-> tools (-> replan after failures) -> finish.

The model only plans and requests tools. This code validates, runs, counts, and decides when to stop.
"""
import json
import operator
import re
from collections import Counter
from typing import Annotated, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from inventory_agent.agent import SYSTEM, _text
from inventory_agent.tools import Env, build_tools, execute_tool

MAX_STEPS = 8          # model turns in the agent node
MAX_TOOL_CALLS = 40    # executed tool calls
MAX_REPLANS = 2
REPEAT_LIMIT = 3       # the same tool with the same arguments may run at most this many times

PLAN_SYSTEM = ("PLANNER: You plan how an inventory agent will answer a request. Available tools: "
               "get_products, check_stock, analyze_sales, suggest_restock, create_restock_draft "
               "(the user must approve it). Write a numbered plan of at most 6 short steps. "
               "Plain text only. Do not call tools, do not invent data, do not include file paths.")
REPLAN_NOTE = (" You are REVISING the plan after tool failures. Do not repeat a failing call and never "
               "guess missing data: skip the affected product or report it.")
SHORT = {"check_stock": "stock", "analyze_sales": "sales", "suggest_restock": "restock"}


class WorkflowState(TypedDict, total=False):
    messages: Annotated[list, add_messages]
    plan: list
    plan_history: Annotated[list, operator.add]
    checked: dict                                   # sku -> {"stock": ..., "sales": ..., "restock": ...}
    failed: Annotated[list, operator.add]
    drafts: Annotated[list, operator.add]
    trace: Annotated[list, operator.add]
    steps: int
    tool_calls: int
    replans: int
    new_failures: int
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


def build_workflow(model, max_steps=MAX_STEPS, max_tool_calls=MAX_TOOL_CALLS,
                   max_replans=MAX_REPLANS, repeat_limit=REPEAT_LIMIT):
    bound = model.bind_tools(build_tools())

    def plan_node(state, config):
        request = state["messages"][0].content
        try:
            reply = model.invoke([SystemMessage(PLAN_SYSTEM), HumanMessage(request)])
        except Exception as e:
            return {"stop_reason": "model_error", "error": _err(e)}
        plan = parse_plan(_text(reply))
        return {"plan": plan, "plan_history": [plan]}

    def agent_node(state, config):
        if state.get("steps", 0) >= max_steps:
            return {"stop_reason": "step_limit"}
        plan = "\n".join(f"{i}. {s}" for i, s in enumerate(state.get("plan", []), 1))
        try:
            reply = bound.invoke([SystemMessage(SYSTEM + "\n\nCurrent plan (advice, may change):\n" + plan)]
                                 + state["messages"])
        except Exception as e:
            return {"stop_reason": "model_error", "error": _err(e)}
        return {"messages": [reply], "steps": state.get("steps", 0) + 1}

    def tools_node(state, config):
        cfg = config["configurable"]
        approver, env = cfg["approver"], cfg["env"]
        calls = state.get("tool_calls", 0)
        seen = Counter(_key(t["tool"], t["args"]) for t in state.get("trace", [])
                       if t["result"].get("error") not in ("repeated_call", "tool_call_limit"))
        checked = {k: dict(v) for k, v in state.get("checked", {}).items()}
        out_msgs, trace, failed, drafts = [], [], [], []
        stop, new_failures = None, 0
        for tc in state["messages"][-1].tool_calls:
            name, args = tc["name"], tc["args"]
            key = _key(name, args)
            if stop is None and calls >= max_tool_calls:
                stop = "tool_call_limit"
            if stop is None and seen[key] >= repeat_limit:
                stop = "repeated_call"
            if stop:                                        # every call still gets an answer
                result = {"error": stop, "message": "The run is stopping; this call was not executed."}
            else:
                calls += 1
                seen[key] += 1
                result = execute_tool(name, args, approver, env)
                sku = args.get("sku") if isinstance(args, dict) else None
                if "error" in result:
                    failed.append({"tool": name, "args": args, "error": result["error"],
                                   "message": str(result.get("message", ""))[:150]})
                    if result["error"] != "approval_denied":     # a user decision is not a failure
                        new_failures += 1
                    if name in SHORT and isinstance(sku, str):
                        checked.setdefault(sku, {})[SHORT[name]] = {"error": result["error"]}
                else:
                    if name in SHORT and isinstance(result.get("sku"), str):
                        checked.setdefault(result["sku"], {})[SHORT[name]] = result
                    if "draft_id" in result:
                        drafts.append(result["path"])
            trace.append({"step": state.get("steps", 0), "tool": name, "args": args, "result": result})
            out_msgs.append(ToolMessage(content=json.dumps(result, ensure_ascii=False),
                                        tool_call_id=tc["id"], name=name))
        update = {"messages": out_msgs, "trace": trace, "failed": failed, "drafts": drafts,
                  "checked": checked, "tool_calls": calls, "new_failures": new_failures}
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
            return {"stop_reason": "model_error", "error": _err(e)}
        new = parse_plan(_text(reply))
        return {"plan": new, "plan_history": [new], "replans": state.get("replans", 0) + 1}

    def finish_node(state, config):
        reason = state.get("stop_reason") or "completed"
        answer = _text(state["messages"][-1]) if reason == "completed" else None
        return {"stop_reason": reason, "answer": answer}

    def route_after_plan(state):
        return "finish" if state.get("stop_reason") else "agent"

    def route_after_agent(state):
        if state.get("stop_reason"):
            return "finish"
        return "tools" if getattr(state["messages"][-1], "tool_calls", None) else "finish"

    def route_after_tools(state):
        if state.get("stop_reason"):
            return "finish"
        if state.get("new_failures", 0) > 0 and state.get("replans", 0) < max_replans:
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


def run_workflow(model, request, approver, env=None, **limits):
    graph = build_workflow(model, **limits)
    state = {"messages": [HumanMessage(request)], "plan": [], "plan_history": [], "checked": {},
             "failed": [], "drafts": [], "trace": [], "steps": 0, "tool_calls": 0, "replans": 0,
             "new_failures": 0}
    config = {"recursion_limit": limits.get("max_steps", MAX_STEPS) * 4 + 12,
              "configurable": {"approver": approver, "env": env or Env()}}
    order, final = [], state
    for mode, chunk in graph.stream(state, config, stream_mode=["updates", "values"]):
        if mode == "updates":
            order.extend(chunk.keys())
        else:
            final = chunk
    return {"answer": final.get("answer"), "stop_reason": final.get("stop_reason"),
            "error": final.get("error"), "steps": final.get("steps", 0),
            "tool_calls": final.get("tool_calls", 0), "replans": final.get("replans", 0),
            "plan_history": final.get("plan_history", []), "checked": final.get("checked", {}),
            "failed": final.get("failed", []), "drafts": final.get("drafts", []),
            "trace": final.get("trace", []), "nodes": order}