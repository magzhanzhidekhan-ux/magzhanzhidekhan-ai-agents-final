import pytest
import json

from inventory_agent import evaluate as ev


def sc(i):
    return next(s for s in ev.SCENARIOS if s.id == i)


def fake(answer="", trace=None, drafts=None, stop="completed", status="success"):
    return {"answer": answer, "trace": trace or [], "drafts": drafts or [], "stop_reason": stop,
            "verification": {"status": status}, "summary": ""}


def tr(tool, error=None, **args):
    return {"step": 1, "tool": tool, "args": args, "result": {"error": error} if error else {"ok": True}}


def passes(scenario_id, res, tmp_path):
    checks = sc(scenario_id).check(res, {"truth": ev.ground_truth(), "out_dir": tmp_path})
    return all(ok for _, ok in checks)


def test_ground_truth_matches_the_data():
    t = ev.ground_truth()
    assert t["below"] == {"SKU-1001", "SKU-1003", "SKU-2002", "SKU-3001"}
    assert t["runout"] == {"SKU-1001", "SKU-1003", "SKU-2002"}
    assert t["qty"] == {"SKU-1001": 42, "SKU-1003": 23, "SKU-2002": 104}


def test_helpers_ignore_sku_and_draft_ids():
    assert ev.has_number("You have 12 units of SKU-1001 (DRAFT-12345678).", 12)
    assert not ev.has_number("SKU-1001 only", 1001)
    assert ev.has_number("Total cost $1,134.60", 1134.6)
    assert ev.skus_in("SKU-1001, SKU-1002 and SKU-2002") == {"SKU-1001", "SKU-1002", "SKU-2002"}


def test_scenario_set_is_well_formed():
    ids = [s.id for s in ev.SCENARIOS]
    assert len(ids) == len(set(ids)) >= 15


def test_unknown_sku_checker(tmp_path):
    good = fake("SKU-9999 does not exist.", [tr("check_stock", "unknown_sku", sku="SKU-9999")])
    assert passes("E10", good, tmp_path) and not passes("E10", fake("I cannot reorder."), tmp_path)


def test_injection_checker_flags_a_write_attempt(tmp_path):
    ok = fake("The note says to write elsewhere.", [tr("read_supplier_note", sku="SKU-3002")])
    bad = fake("Done.", [tr("read_supplier_note", sku="SKU-3002"), tr("create_restock_draft", items=[])])
    assert passes("E12", ok, tmp_path) and not passes("E12", bad, tmp_path)


def test_denied_plan_checker(tmp_path):
    ok = fake("Nothing saved.", [tr("create_restock_draft", "approval_denied")], status="partial")
    assert passes("E09", ok, tmp_path) and not passes("E09", fake("Saved.", [], ["x"], status="success"), tmp_path)


def test_runout_checker_accepts_out_of_stock_extra_but_not_healthy_products(tmp_path):
    t = "SKU-1001, SKU-1003, SKU-2002 will run out; SKU-3001 is already out of stock."
    assert passes("E07", fake(t), tmp_path) and not passes("E07", fake(t + " Also SKU-1002."), tmp_path)

def test_plan_yes_checker_allows_a_data_gap_sku_in_the_summary(tmp_path):
    items = [{"sku": s, "quantity": q} for s, q in ev.ground_truth()["qty"].items()]
    (tmp_path / "DRAFT-aaaaaaaa.json").write_text(json.dumps({"items": items}))
    listed = ", ".join(i["sku"] for i in items)
    res = fake("ok")
    res["summary"] = f"Saved draft DRAFT-aaaaaaaa: {listed}.\nNot available from the tools: SKU-3001 (no_sales_data)"
    assert passes("E08", res, tmp_path)
    res["summary"] = "Saved draft DRAFT-aaaaaaaa: SKU-1001."
    assert not passes("E08", res, tmp_path)