import argparse
import json
from pathlib import Path

from inventory_agent.demo_week14 import approver_for
from inventory_agent.llm_client import LLMError, build_model
from inventory_agent.workflow import Limits, run_workflow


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
    limits = Limits.from_env()
    res = run_workflow(model, a.request, approver_for(a.approve), limits=limits,
                       trace_path=Path(f"outputs/traces/week-15-{a.name}.jsonl"))
    print("REQUEST:", a.request)
    print("LIMITS:", limits)
    print("NODES:", " -> ".join(res["nodes"]))
    for t in res["trace"]:
        r = t["result"]
        print(f"  step {t['step']}: {t['tool']}({json.dumps(t['args'])}) -> "
              f"{'ERROR ' + r['error'] if 'error' in r else 'ok'}")
    print("\nANSWER:", res["answer"])
    v = res["verification"]
    print(f"stop_reason={res['stop_reason']} steps={res['steps']} tool_calls={res['tool_calls']} "
          f"replans={res['replans']} tokens={res['tokens']} drafts={res['drafts']}")
    print("VERIFICATION:", v["status"], "| unresolved:", v["unresolved_failures"])
    for c in v["checks"]:
        print(f"  [{'ok' if c['ok'] else 'FAIL'}] {c['name']}: {c['detail']}")
    Path("outputs").mkdir(exist_ok=True)
    Path(f"outputs/week-15-{a.name}.json").write_text(
        json.dumps({"request": a.request, "approve_mode": a.approve, **res}, indent=2, ensure_ascii=False,
                   default=str), encoding="utf-8")


if __name__ == "__main__":
    main()