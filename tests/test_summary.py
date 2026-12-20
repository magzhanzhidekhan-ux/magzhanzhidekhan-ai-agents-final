from fakes import ScriptedModel, call, say
from inventory_agent.tools import Env
from inventory_agent.workflow import run_workflow
from test_guardrails import never, results, wrap


def test_summary_lists_the_saved_draft_even_when_the_answer_omits_it(tmp_path):
    items = [{"sku": "SKU-1001", "quantity": 42}, {"sku": "SKU-1003", "quantity": 23}]
    agent = lambda m: say("Saved.") if results(m) else call("create_restock_draft", {"items": items})
    res = run_workflow(ScriptedModel(wrap(agent)), "plan", lambda s: True, env=Env(out_dir=tmp_path))
    assert "SKU-1001 x42" in res["summary"] and "SKU-1003 x23" in res["summary"]
    assert "1093.0" in res["summary"]                         # 42*8.5 + 23*32


def test_summary_reports_denial_and_data_gaps(tmp_path):
    def agent(m):
        n = len(results(m))
        if n == 0:
            return call("analyze_sales", {"sku": "SKU-3001", "days": 30})
        if n == 1:
            return call("create_restock_draft", {"items": [{"sku": "SKU-1001", "quantity": 5}]})
        return say("done")
    res = run_workflow(ScriptedModel(wrap(agent)), "plan", lambda s: False, env=Env(out_dir=tmp_path))
    assert "not approve" in res["summary"] and "SKU-3001 (no_sales_data)" in res["summary"]


def test_summary_when_nothing_happened():
    res = run_workflow(ScriptedModel(wrap(lambda m: say("hi"))), "q", never)
    assert res["summary"] == "No draft was saved and no tool failed."