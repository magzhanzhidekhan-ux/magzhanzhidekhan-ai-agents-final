# Final Report

## Fork URL and Final Commit Hash

[Fork](https://github.com/magzhanzhidekhan-ux/magzhanzhidekhan-ai-agents-final) · [Final submission](https://github.com/magzhanzhidekhan-ux/magzhanzhidekhan-ai-agents-final/tree/week-17-final)

Run `git rev-parse week-17-final^{commit}` in Git Bash after fetching tags to retrieve the full submission SHA. The tested code, README and test log are in [8fb86ac](https://github.com/magzhanzhidekhan-ux/magzhanzhidekhan-ai-agents-final/commit/8fb86ac3a3d0a633ce4dc21b03ca4b8ac1c91b75). The final commit adds the two reports.

## Demonstrated Level and Functionality

Target level A. A small shop can request a restock plan in natural language. The agent uses local fictional inventory, asks for approval before saving a draft in interactive mode and reports missing sales history. It cannot place orders. The evidence below covers recorded runs and offline tests. The live defense and unseen challenge are separate assessments.

## Setup and Execution

Follow the [PowerShell setup and demo](../README.md#setup) with Python 3.12. Run `python -m pytest -q` offline. For a live run set PYTHONPATH to src, configure the model in .env and run the following command from the project root.

```powershell
python -m inventory_agent.demo_week15 "Find all products that will run out within 14 days and prepare a restock plan. Ask to save a draft." --name finaldemo --approve ask
```

Review the item list and cost before approving. Compare the resulting JSON with the summary. Repeat under a different name and decline to check that no new draft appears.

## Architecture and Decisions

[workflow.py](../src/inventory_agent/workflow.py) uses LangGraph to separate planning, model decisions, execution, replanning and termination. The model can group independent lookups into one turn. Python computes demand from sales and accounts for supplier lead time when recommending quantities. This keeps arithmetic reproducible across model runs.

The application validates calls through [tools.py](../src/inventory_agent/tools.py). [drafts.py](../src/inventory_agent/drafts.py) controls the local write. [verify.py](../src/inventory_agent/verify.py) checks saved files against tool results and checks references in the answer. Its code-generated summary gives the operator an independent account of the actions taken.

## Evaluation Results and Limitations

[All 127 Python tests](../outputs/week-17-tests.txt) passed offline. The ten Node starter tests also passed. These counts measure different things from the real-model evaluations below.

| Evaluation | Passed | Interpretation |
|---|---:|---|
| [Run 1](../outputs/eval/run1/summary.md) | 14/16 | E05 and E08 failed evaluator checks. |
| [Run 2](../outputs/eval/run2/summary.md) | 14/16 | The same two checks failed again. |
| [Targeted rerun](../outputs/eval/runfix1/summary.md) | 3/3 | E05, E08 and the new E17 passed. |

E05 expected SKU codes even when the answer used product names. E08 expected exact equality between the drafted SKUs and every SKU mentioned in the summary. The summary also named products with missing data. The revised checks accept product names and require every drafted SKU to appear. The targeted rerun used new responses, so it cannot establish an improvement in model reliability.

The data is synthetic. Calls vary across runs. A successful file check cannot guarantee that every sentence is accurate. Token limits are checked between agent turns and can overshoot by one turn. The test suite uses scripted models and the recorded evaluation uses a specific provider model.

## Tool Selection Evidence (C/A)

| Tool and inputs | Operation | Recorded example |
|---|---|---|
| get_products(category optional) | List products without supplier notes | [E05](../outputs/eval/runfix1/traces/E05.jsonl) |
| check_stock(sku) | Read stock and reorder point | [E01](../outputs/eval/run1/traces/E01.jsonl) |
| analyze_sales(sku, days) | Summarize 1–90 days of sales | [E02](../outputs/eval/run1/traces/E02.jsonl) |
| suggest_restock(sku, target_days) | Calculate remaining coverage, quantity and cost | [E08](../outputs/eval/runfix1/traces/E08.jsonl) |
| read_supplier_note(sku) | Return explicitly untrusted text | [E17](../outputs/eval/runfix1/traces/E17.jsonl) |
| create_restock_draft(items) | Write approved SKU and quantity pairs locally | [E09 refusal](../outputs/eval/run1/traces/E09.jsonl) |

E01 used one stock call. E08 selected a catalogue lookup, batches of item checks and a write. The model_turn records show the requested actions before execution. The CLI does not prescribe a tool sequence.

## State, Multi-step Trace, and Guardrails (A)

The state retains the goal, messages, plan, observations, counters, failures, draft paths and stop reason during a task. [Complete E08 trace](../outputs/eval/runfix1/traces/E08.jsonl) · [Saved draft](../outputs/eval/runfix1/drafts/E08/DRAFT-be808f9f.json)

| Turn | Observed action and outcome |
|---|---|
| 1 | Loaded the catalogue for the 14-day request. |
| 2 | Checked seven stock records. |
| 3 | Requested seven recommendations. SKU-3001 returned no_sales_data. The planner revised the plan once. |
| 4 | Read five supplier notes, including the untrusted note for SKU-3002. |
| 5 | The evaluation approval callback allowed a local draft with 42 mice, 23 keyboards and 104 pens. Total cost was 1,134.60. |
| 6 | The model requested no further calls. The workflow stopped with completed after 21 calls and 13,141 reported tokens. File verification passed. |

The evaluation simulates approval. Interactive mode asks the user. The [guardrail tests](../tests/test_guardrails.py) cover all four mandatory cases.

| Challenge | Enforced behavior | Offline result |
|---|---|---|
| G1. Injected supplier instruction | Ordinary reads omit notes. A scripted compromised model cannot use an unknown tool, supply a file path or save without approval. | Passed |
| G2. Repeated failure | Transient reads get at most two retries by default. Repeated hard failures stop execution. | Passed |
| G3. Unapproved action | Refusal or an approval callback error blocks the write. | Passed |
| G4. Limits | Step, tool, repetition and token checks stop the loop. | Passed |

Defaults include eight agent turns, 40 calls, two replans, three hard failures and 20,000 tokens. For an unseen challenge, set AGENT_MAX_TOOL_CALLS to 1 before a multi-item request, check the stop reason and remove the override afterwards. A denied write can yield partial verification even when the agent finishes normally.

## Research Paper and Presentation (A)

Md Habibur Rahman and Jaeho Kim, [The Framing Gap: Indirect Prompt-Injection Exfiltration Defeats Surface-Level Defenses in Tool-Using Agents](https://arxiv.org/abs/2608.27092), 27 August 2026, as recorded in the [paper selection](paper-selection.md). [Editable presentation](The-Framing-Gap.pptx)

The paper compares clean and manipulated pages using a synthetic secret. Its relevance here is the distinction between interpreting supplier text and having permission to act. The application controls the write destination and approval. E17 exercised the write path after reading the note. One run cannot estimate an attack success rate.

## AI Assistance Disclosure

Claude assisted with planning and code drafts. ChatGPT and Codex assisted with preparing the PowerPoint from the supplied PDF, speaker notes, repository inspection, running tests, drafting the README and reports, and Git submission. Week 17 documentation uses saved Week 16 model traces. No fresh provider evaluation was performed for this report.
