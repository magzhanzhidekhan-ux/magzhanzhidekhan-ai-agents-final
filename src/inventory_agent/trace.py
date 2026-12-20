"""Execution trace: one JSON object per line. Only observable actions and short summaries; secrets removed."""
import json
import re
from pathlib import Path

_KEYS = re.compile(r"(?i)^(api[_-]?key|openai_api_key|password|passwd|secret|authorization|access_token|auth_token)$")
_SK = re.compile(r"sk-[A-Za-z0-9_\-]{8,}")
_ASSIGN = re.compile(r"(?i)\b(api[_-]?key|password|secret|token)\s*[:=]\s*\S+")


def scrub(obj):
    if isinstance(obj, str):
        return _ASSIGN.sub(lambda m: m.group(1) + "=[REDACTED]", _SK.sub("[REDACTED]", obj))
    if isinstance(obj, dict):
        return {k: "[REDACTED]" if _KEYS.match(str(k)) else scrub(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [scrub(v) for v in obj]
    return obj


def write_trace(path, request, res):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    final = {"event": "result", "stop_reason": res.get("stop_reason"), "steps": res.get("steps"),
             "tool_calls": res.get("tool_calls"), "replans": res.get("replans"), "tokens": res.get("tokens"),
             "drafts": res.get("drafts"), "verification": res.get("verification"), "summary": res.get("summary"),
             "answer": (res.get("answer") or "")[:500] or None}
    lines = [{"event": "goal", "text": request}] + list(res.get("events", [])) + [final]
    with path.open("w", encoding="utf-8") as f:
        for line in lines:
            f.write(json.dumps(scrub(line), ensure_ascii=False, default=str) + "\n")