# Semester Week 14 Progress Report

## Completed Work

- Moved the agent loop to a LangGraph workflow (`workflow.py`) with the nodes `plan`, `agent`, `tools`, `replan` and `finish`. The model plans and requests tools; my code validates, executes, counts and decides when to stop.
- Added explicit execution state: the plan and its revisions, which products were checked (stock, sales and restock results or errors), failed tool calls, saved drafts, the trace, and counters for steps, tool calls and replans.
- Added planning and conditional decisions: the `plan` node writes a short plan that is shown to the agent; when a tool fails (unknown SKU, no sales history), a conditional edge routes to `replan`, where the plan is rewritten. A user's refusal to approve a draft is not treated as a failure.
- Defined stopping conditions: `completed`, `step_limit` (8 model turns), `tool_call_limit` (40 executed calls), `repeated_call` (the same tool with the same arguments more than 3 times), `model_error`; replans are limited to 2.
- Selected the research paper (`reports/paper-selection.md`): "Defense Against Indirect Prompt Injection via Tool Result Parsing", arXiv:2601.04795 (January 2026).
- Added [N] tests for the workflow (total [N]); all use a clearly labelled fake model.

## Important Commits

- Commit hash: b0e1fe0
- Description: Research paper selection.
- Link: https://github.com/magzhanzhidekhan-ux/magzhanzhidekhan-ai-agents-final/commit/b0e1fe0

- Commit hash: cdc199b
- Description: LangGraph workflow with state, planning, replanning and stop conditions, tests.
- Link: https://github.com/magzhanzhidekhan-ux/magzhanzhidekhan-ai-agents-final/commit/cdc199b

- Commit hash: 6147543
- Description: End-to-end demo runs with the real model.
- Link: https://github.com/magzhanzhidekhan-ux/magzhanzhidekhan-ai-agents-final/commit/6147543

## Current Functionality

Real runs with `gpt-5.6-luna` (`outputs/week-14-*.json`, graph: `outputs/week-14-graph.mmd`):
- Multi-step plan, approval granted: [node path; initial plan; whether `replan` happened and the revised plan; checked products; draft file and cost; stop reason; steps and tool calls].
- Same request, approval denied: [what was saved (nothing); replans; stop reason].
- Unknown SKU: [tools called and the answer].
`python -m pytest -q`: [N passed]. Guardrail tests (prompt injection, path escape through the whole workflow, token and budget limits) and execution tracing are planned for Week 15.

Differences from the proposal: the nodes `validate`, `request_approval` and `update_state` are merged into the `tools` node (validation and approval happen inside `execute_tool`, and the state is updated in the node); the stopping node is called `finish`.

## Problems Encountered

- [Real problems, for example: a LangGraph API or `stream_mode` error; the model did not call the failing tool so no replan happened; the final text disagrees with the trace.]
- Deciding which events should trigger a replan: a refusal by the user is a decision, not a failure, so it must not cause the agent to try again.
- Counting limits when one model turn contains several tool calls: the remaining calls still need an answer when a limit stops the run.
- The paper search showed many papers on indirect prompt injection; I had to pick one that matches the risk in my own project, and I have only read the abstract and introduction so far.

## Solutions

- Failures and approval denials are recorded separately in the state, and only real failures lead to `replan`; this is covered by tests.
- When a limit is hit inside a turn, the remaining calls are answered with an error and the run stops with a named reason.
- Each limit has its own test, including a looping fake model that repeats the same call.
- I chose the tool-result-parsing paper because supplier notes are free text inside tool data, and my `get_products` already returns only structured fields.

## What I Learned

- A graph makes the workflow explicit: the state shows what the agent knows, and conditional edges show every decision, so behaviour can be tested node by node.
- Planning in an LLM agent is advice, not control: the real control is in code (limits, validation, approval).
- Stopping conditions need names so that a run always ends with a reason I can inspect.
- Tool results are an attack surface: minimizing and validating tool output, as the selected paper argues, is a defence I can apply in my own tools.

## Next Week

- Implement the four guardrail tests: path outside `outputs/drafts/` through the full workflow, no write without approval, token and budget limits, and the injected note in SKU-3002 treated as data.
- Add execution tracing to a file and recovery tests (failed intermediate tool call, stopping behaviour).
- Check final answers against the trace (every SKU and number must appear in tool results).
- Write `reports/week-15.md`.