import argparse
import itertools
import json
from pathlib import Path

from inventory_agent.llm_client import LLMError, build_model
from inventory_agent.workflow import build_workflow, run_workflow


def approver_for(mode):
    if mode == "yes":                  # only for the recorded demo; the default asks a human
        return lambda summary: True
    if mode == "no":
        return lambda summary: False
    return lambda summary: input(f"\nAPPROVAL NEEDED: {summary}\nApprove? [y/N] ").strip().lower() == "y"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("request")
    p.add_argument("--approve", choices=["ask", "yes", "no"], default="ask")
    p.add_argument("--name", required=True)
    a = p.parse_args()
    try:
        model = build_model()
    except LLMError as e:
        raise SystemExit(f"ERROR: {e}")
    Path("outputs").mkdir(exist_ok=True)
    Path("outputs/week-14-graph.mmd").write_text(build_workflow(model).get_graph().draw_mermaid(),
                                                 encoding="utf-8")
    res = run_workflow(model, a.request, approver_for(a.approve))
    print("REQUEST:", a.request)
    print("NODES:", " -> ".join(f"{n}x{len(list(g))}" if len(l := list(g)) > 1 else n
                                for n, g in itertools.groupby(res["nodes"])))
    for i, plan in enumerate(res["plan_history"]):
        print(f"PLAN {'(initial)' if i == 0 else f'(revision {i})'}:", " | ".join(plan))
    for t in res["trace"]:
        r = t["result"]
        print(f"  step {t['step']}: {t['tool']}({json.dumps(t['args'])}) -> "
              f"{'ERROR ' + r['error'] if 'error' in r else 'ok'}")
    print("CHECKED:", {k: sorted(v) for k, v in res["checked"].items()})
    print("\nANSWER:", res["answer"])
    print(f"stop_reason={res['stop_reason']} steps={res['steps']} tool_calls={res['tool_calls']} "
          f"replans={res['replans']} drafts={res['drafts']}" + (f" error={res['error']}" if res["error"] else ""))
    Path(f"outputs/week-14-{a.name}.json").write_text(
        json.dumps({"request": a.request, "approve_mode": a.approve, **res}, indent=2, ensure_ascii=False),
        encoding="utf-8")


if __name__ == "__main__":
    main()