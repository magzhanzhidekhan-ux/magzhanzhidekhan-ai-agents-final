"""Output verification: check important outcomes before claiming success."""
import json
import re
from pathlib import Path

from inventory_agent.drafts import OUT_DIR

SKU = re.compile(r"SKU-\d{4}")
DRAFT = re.compile(r"DRAFT-[0-9a-f]{8}")


def _check(name, ok, detail=""):
    return {"name": name, "ok": bool(ok), "detail": detail}


def verify_outcome(res, out_dir=None):
    """status: success | partial | failed | unverified. Checks grounding, not completeness of the work."""
    base = Path(out_dir or OUT_DIR)
    trace, answer = res.get("trace", []), res.get("answer")
    checks, saved_ids, drafted = [], set(), set()
    for p in res.get("drafts", []):
        f = base / Path(p).name
        ok, detail = f.is_file(), "file not found"
        if ok:
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                want = next((t["result"] for t in trace if t["result"].get("path") == p), {})
                ok = (data.get("status") == "draft" and data.get("draft_id") == f.stem
                      and data.get("total_cost") == want.get("total_cost"))
                detail = "file matches the tool result" if ok else "file differs from the tool result"
                if ok:
                    saved_ids.add(f.stem)
                    drafted |= {i["sku"] for i in data.get("items", [])}
            except (OSError, ValueError, KeyError, TypeError):
                ok, detail = False, "file could not be read"
        checks.append(_check(f"draft_file:{f.name}", ok, detail))
    if answer:
        seen = set(SKU.findall(json.dumps([[t["args"], t["result"]] for t in trace], default=str)))
        extra = sorted(set(SKU.findall(answer)) - seen)
        checks.append(_check("answer_skus_in_trace", not extra,
                             f"not in any tool call or result: {extra}" if extra else "all SKUs come from tools"))
        fake = sorted(set(DRAFT.findall(answer)) - saved_ids)
        checks.append(_check("answer_draft_ids_exist", not fake,
                             f"no such saved draft: {fake}" if fake else "ok"))
        if drafted:
            missing = sorted(drafted - set(SKU.findall(answer)))
            checks.append(_check("answer_mentions_drafted_skus", not missing,
                                 f"saved in the draft but not named in the answer: {missing}" if missing else "ok"))
    reason = res.get("stop_reason")
    denied = any(t["result"].get("error") == "approval_denied" for t in trace)
    if reason == "model_error":
        status = "failed"
    elif reason != "completed":
        status = "partial"
    elif any(not c["ok"] for c in checks):
        status = "unverified"
    elif denied:
        status = "partial"
    else:
        status = "success"
    unresolved = [f"{f['tool']}:{f['error']}" for f in res.get("failed", []) if f["error"] != "approval_denied"]
    return {"status": status, "checks": checks, "unresolved_failures": unresolved}
def grounded_summary(res):
    """Plain facts taken from the trace and the state, not from the model's text."""
    lines = []
    for t in res.get("trace", []):
        r = t["result"]
        if t["tool"] != "create_restock_draft" or not isinstance(r, dict):
            continue
        if "draft_id" in r:
            items = ", ".join(f"{i['sku']} x{i['quantity']}" for i in t["args"].get("items", []))
            lines.append(f"Saved draft {r['draft_id']} (total cost {r['total_cost']}): {items}. File: {r['path']}")
        elif r.get("error") == "approval_denied":
            lines.append("Draft not saved: the user did not approve it.")
        elif "error" in r:
            lines.append(f"Draft not saved: {r['error']}.")
    gaps = sorted({f"{f['args'].get('sku', '?')} ({f['error']})" for f in res.get("failed", [])
                   if f["error"] != "approval_denied" and isinstance(f.get("args"), dict)})
    if gaps:
        lines.append("Not available from the tools: " + "; ".join(gaps))
    reason = res.get("stop_reason")
    if reason and reason != "completed":
        lines.append(f"The run stopped early: {reason}.")
    return "\n".join(lines) or "No draft was saved and no tool failed."