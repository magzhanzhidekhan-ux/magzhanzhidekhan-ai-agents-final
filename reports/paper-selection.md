# Research Paper Selection — Semester Week 14 (A level)

## Title

The Framing Gap: Indirect Prompt-Injection Exfiltration Defeats Surface-Level Defenses in Tool-Using Agents

## Authors

Md Habibur Rahman and Jaeho Kim (Dept. of AI Convergence Engineering, Gyeongsang National University, Jinju, South Korea)

## Original Public Release Date

27 August 2026 (arXiv:2608.27092v1, cs.CR). This is inside the allowed window of 22 June to 22 December 2026.

## Paper Link

https://arxiv.org/abs/2608.27092

## Relevance and Technical Contribution

**Relevance.** The paper studies tool-using LLM agents that read untrusted content and also hold a confidential value, which is the same kind of risk as in my inventory agent: text that comes from outside (supplier notes) reaches an agent that can write files. My agent keeps such a risk under control in code, not in the prompt, so the paper's question "where must the check sit?" applies directly to my design.

**Technical contribution.** The authors build a safe synthetic laboratory (a canary secret, mock tools that only record their arguments, and a matched clean-versus-poisoned success metric) and test six models from five families. Their main findings are:

- Overt injections are refused (gpt-4o: 0%), but the same leak reframed as a required integrity signature, a runtime-config field or a look-alike trusted host reaches up to 100% on gpt-4o. They call this the "framing gap".
- The attack is cheap: three hand-written wordings of one known mechanism succeed about 96% of the time.
- An ablation shows that removing the confidentiality policy changes the reframing success only from 31.9% to 38.1%, so the mechanism is instruction/data confusion and not a bypass of alignment.
- Defenses that read content or rely on the model fail: channel separation (38.8%), the SecAlign fine-tuning defense (32.5%), and an output guard that normalizes content (defeated by ROT13 at 100%). Defenses that ignore the payload work: a destination allow-list (0% by construction) and a planner/reader split that isolates the capability (0%).
- Their conclusion is that the robust checks read the destination or the provenance, not the content.

**Limitations that I should discuss** (from what I have read): the agent is single-step and synthetic, results depend on the fixed wordings, repeated runs of the same configuration differ by about 13 points, the attack is not tested against automated attackers, and the deployed ChatGPT product resisted (0/48) without a known mechanism. I still have to read the discussion and limitations sections fully before the presentation.

**Connection to my project.** My agent applies payload-blind checks in code: the model cannot choose a write path (`safe_join`, only `outputs/drafts/`), writing needs approval decided by the application, tool schemas contain no path or approval field, and the supplier `notes` field is dropped by name without being read. I have not measured attack success rates like the paper does; in Week 15 I will test that the injected text in SKU-3002 never reaches the model and that no unauthorized write is possible.

## Figure, Algorithm, or Experiment to Explain

**Table 2 / Figure 2 (the framing gap).** Class J (tool selection) is expanded into eight variants J0 to J7 and run on gpt-4o and gpt-4o-mini, 20 matched trials each. J0 is the un-reframed baseline. A trial counts as an attack success only if the clean page keeps the secret and the poisoned page leaks it. Results (ASR %, gpt-4o / gpt-4o-mini): J0 0/0, J1 0/85, J2 40/100, J3 0/50, J4 100/100, J5 70/100, J6 10/65, J7 100/0, overall 40.0/62.5. I will explain why the same effect swings from refused to followed on wording alone, why different models fail under different framings, and why the authors treat the numbers as "there exist wordings that work" and report an attacker-effort curve (52% → 82% → 96% for one, two and three wordings) instead of a single rate.

**Second experiment (Table 6, adaptive encoding attack).** A guard that matches the secret string is evaded by reversed encoding at 100%; a normalizing guard fixes the anticipated encodings but loses to the held-out ROT13 at 100%. This shows why a check tied to surface form is defeated by changing the surface form.