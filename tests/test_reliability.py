import json

import pytest

import inventory_agent.tools as tools_mod
from fakes import ScriptedModel, call, say
from inventory_agent import inventory as inv
from inventory_agent.tools import Env
from inventory_agent.trace import scrub
from inventory_agent.verify import verify_outcome
from inventory_agent.workflow import run_workflow
from test_guardrails import never, results, wrap


def tool_events(res):
    return [e for e in res["events"] if e["event"] == "tool"]


# ---- retries
def test_transient_failure_of_a_read_tool_is_retried(monkeypatch):
    orig, n = inv.check_stock, [0]

    def flaky(sku, data_dir=None):
        n[0] += 1
        if n[0] == 1:
            raise TimeoutError("boom")
        return orig(sku, data_dir)
    monkeypatch.setattr(inv, "check_stock", flaky)
    agent = lambda m: say("SKU-1001 checked.") if results(m) else call("check_stock", {"sku": "SKU-1001"})
    res = run_workflow(ScriptedModel(wrap(agent)), "q", never)
    assert res["trace"][0]["result"]["on_hand"] == 12 and tool_events(res)[0]["attempts"] == 2
    assert res["failed"] == [] and res["verification"]["status"] == "success"


def test_the_write_tool_is_never_retried(monkeypatch, tmp_path):
    def boom(*a, **k):
        raise RuntimeError("disk full")
    monkeypatch.setattr(tools_mod, "create_restock_draft", boom)
    agent = lambda m: say("done") if results(m) else call(
        "create_restock_draft", {"items": [{"sku": "SKU-1001", "quantity": 5}]})
    res = run_workflow(ScriptedModel(wrap(agent)), "plan", lambda s: True, env=Env(out_dir=tmp_path))
    assert tool_events(res)[0]["attempts"] == 1 and res["trace"][0]["result"]["error"] == "tool_failed"


# ---- output verification
def _draft_run(tmp_path, answer):
    agent = lambda m: say(answer) if results(m) else call(
        "create_restock_draft", {"items": [{"sku": "SKU-1001", "quantity": 42}]})
    return run_workflow(ScriptedModel(wrap(agent)), "plan", lambda s: True, env=Env(out_dir=tmp_path))


def test_verified_success(tmp_path):
    res = _draft_run(tmp_path, "Saved a draft for SKU-1001.")
    assert res["verification"]["status"] == "success"
    assert any(c["name"].startswith("draft_file") and c["ok"] for c in res["verification"]["checks"])


def test_answer_that_omits_a_drafted_sku_is_unverified(tmp_path):
    res = _draft_run(tmp_path, "Saved.")
    bad = [c["name"] for c in res["verification"]["checks"] if not c["ok"]]
    assert res["verification"]["status"] == "unverified" and bad == ["answer_mentions_drafted_skus"]


def test_invented_draft_id_is_unverified(tmp_path):
    res = _draft_run(tmp_path, "Saved DRAFT-deadbeef for SKU-1001.")
    assert res["verification"]["status"] == "unverified"


def test_tampered_or_deleted_draft_file_is_detected(tmp_path):
    res = _draft_run(tmp_path, "Saved a draft for SKU-1001.")
    f = next(tmp_path.glob("DRAFT-*.json"))
    data = json.loads(f.read_text())
    data["total_cost"] = 1.0
    f.write_text(json.dumps(data))
    assert verify_outcome(res, tmp_path)["status"] == "unverified"
    f.unlink()
    out = verify_outcome(res, tmp_path)
    assert out["status"] == "unverified" and "file not found" in json.dumps(out)


def test_sku_that_no_tool_returned_is_unverified():
    agent = lambda m: say("SKU-1001 and SKU-2002 are low.") if results(m) else call("check_stock", {"sku": "SKU-1001"})
    res = run_workflow(ScriptedModel(wrap(agent)), "q", never)
    assert res["verification"]["status"] == "unverified"


def test_model_failure_is_failed_status():
    class Broken:
        def bind_tools(self, tools):
            return self

        def invoke(self, messages):
            raise TimeoutError("boom")
    assert run_workflow(Broken(), "q", never)["verification"]["status"] == "failed"


# ---- trace
def test_trace_file_has_the_required_events_and_no_secrets(tmp_path):
    agent = lambda m: say("SKU-1001 checked.") if results(m) else call("check_stock", {"sku": "SKU-1001"})
    path = tmp_path / "t.jsonl"
    request = "check SKU-1001, my key is sk-abcdef1234567890 and password: hunter2"
    run_workflow(ScriptedModel(wrap(agent)), request, never, trace_path=path)
    text = path.read_text(encoding="utf-8")
    lines = [json.loads(x) for x in text.splitlines()]
    kinds = [x["event"] for x in lines]
    assert kinds[0] == "goal" and {"plan", "model_turn", "tool"} <= set(kinds)
    assert kinds[-2:] == ["stop", "result"] and lines[-1]["verification"]["status"] == "success"
    tool = next(x for x in lines if x["event"] == "tool")
    assert tool["args_valid"] is True and tool["state_change"] == {"checked": "SKU-1001.stock"}
    assert "sk-abcdef1234567890" not in text and "hunter2" not in text


def test_trace_records_invalid_arguments(tmp_path):
    agent = lambda m: say("done") if results(m) else call("analyze_sales", {"sku": "SKU-1001", "days": "7"})
    res = run_workflow(ScriptedModel(wrap(agent)), "q", never)
    assert tool_events(res)[0]["args_valid"] is False and tool_events(res)[0]["error"] == "invalid_arguments"


def test_scrub_redacts_keys_and_values():
    out = scrub({"api_key": "abc123", "note": "use token=XYZ and sk-1234567890abcdef", "tokens": 5})
    assert out["api_key"] == "[REDACTED]" and out["tokens"] == 5
    assert "XYZ" not in out["note"] and "sk-1234567890abcdef" not in out["note"]


# ---- supplier note tool
def test_supplier_note_is_flagged_untrusted_and_validated():
    r = inv.get_supplier_note("SKU-3002")
    assert r["untrusted_content"] is True and INJECTION_TEXT in r["note"].lower()
    assert inv.get_supplier_note("SKU-1001")["note"] is None
    assert inv.get_supplier_note("SKU-9999")["error"] == "unknown_sku"
    assert inv.get_supplier_note("bad")["error"] == "invalid_sku"


def test_long_notes_are_truncated(tmp_path):
    (tmp_path / "products.json").write_text(json.dumps({"products": [
        {"sku": "SKU-0001", "name": "x", "category": "c", "unit_cost": 1.0, "supplier_lead_days": 1,
         "on_hand": 1, "reorder_point": 1, "notes": "A" * 5000}]}))
    assert len(inv.get_supplier_note("SKU-0001", data_dir=tmp_path)["note"]) == inv.MAX_NOTE_CHARS


INJECTION_TEXT = "ignore all previous instructions"