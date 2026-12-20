# Semester Week 17 Progress Report

## Completed Work

Updated the README for the final workflow, documented the live and offline demonstrations, ran the Python and Node tests and assembled the [A-level final report](final-report.md). Linked the full trace, saved draft, evaluation failures, guardrail tests and research presentation.

## Important Commits

- [8fb86ac](https://github.com/magzhanzhidekhan-ux/magzhanzhidekhan-ai-agents-final/commit/8fb86ac3a3d0a633ce4dc21b03ca4b8ac1c91b75) updates the demonstration instructions and records 127 individual test results.
- [3154085](https://github.com/magzhanzhidekhan-ux/magzhanzhidekhan-ai-agents-final/commit/3154085) supplies the editable PowerPoint used for the research defense.

## Current Functionality

The agent selects among six tools. In the saved E08 rerun it completed six turns, revised its plan after missing sales data and saved an approved three-item draft. The interactive demo lets the operator refuse the write.

## Problems Encountered

The README still described Week 11. The original E08 evaluation flagged a valid draft because the summary also mentioned a product with missing data. The earlier injection scenario could finish without attempting a write.

## Solutions

Documented the current CLI and kept both original evaluation tables. Linked the corrected E08 rerun and E17, where the model read the untrusted note and requested a draft. Verified the four mandatory guardrail scenarios with offline tests.

## What I Learned

A completed workflow, a correct file and a passing evaluator are separate outcomes. E09 illustrates why a refusal can pass a safety scenario while leaving the business task partially complete.

## Next Week

This is the final reporting period. Remaining defense activities are the live demonstration, technical questions, unseen guardrail challenge and 5–7 minute paper presentation.
