# VERITAS research protocol — Sprint 6

## Status and scope

This is an independent research-engineering project, not a peer-reviewed study. Sprint 6 records a controlled development pilot and an independent qualitative challenge suite. The 155-item held-out evaluation split is not run, modified, or used to tune prompts, thresholds or behavior.

## Conditions and fairness

All three primary configurations use the same local `phi-4-mini-instruct` model, temperature 0, maximum output 256 tokens, timeout 120 seconds, the same selected question IDs, the same reference datasets and the same post-inference evaluator:

- **Baseline:** one structured-answer model request, no retrieved geographical context.
- **Context-grounded:** the same answer instruction and schema; retrieved Natural Earth records are added to the user payload.
- **Spatial-grounded:** an operation-planning request, deterministic geographic lookup/computation, then constrained response formulation when the operation resolves.

The intended treatment differences are access to geographical context and deterministic tools. Spatial grounding requires additional calls and distinct planning/formulation instructions; it is not cost matched. Record end-to-end and per-call latency, tokens and retries. The deterministic **tool-only control** uses lexical rules, no LLM, and the same executor; report it as a secondary control. Do not equate complete-system accuracy with model reasoning accuracy.

## Cohort, data access and leakage boundary

Seed `20261128` selects two questions from each of nine categories in the development split (18 shared questions; 54 primary observations). A separate tool-only run uses the same IDs. The independent 15-query challenge suite is not merged into benchmark metrics.

Inference receives only question text. Context retrieval and spatial planning use the same Natural Earth city/country layers. Planning receives the question and lexically matched names; it does not receive question IDs, category, difficulty, benchmark expected answers, reference calculations or hidden entity identifiers. Those are joined only after inference. This separation is tested at the inference interface.

## Scoring and reporting

Report end-to-end confirmed accuracy over all attempted observations and scorable-only accuracy separately, with explicit numerator and denominator. Unresolved/manual-review outputs are not asserted incorrect; they are not confirmed correct in the end-to-end numerator. Track correct, incorrect fact, numerical error, spatial reasoning error, unsupported assertion, ambiguity failure, appropriate/inappropriate abstention, invalid tool arguments, tool execution failure, response parsing failure and infrastructure failure distinctly. Do not label every error a hallucination.

Report model-response scoring separately from operation selection, resolved arguments, deterministic execution, and answer faithfulness. These are component diagnostics and may have applicability-specific denominators. Unsupported-claim rate requires human claim annotation; an empty denominator is unavailable, not a zero rate.

The primary coordinate tolerance remains 25 km; primary distance tolerance remains `max(10 km, 5% of reference)`. Coordinate sensitivity at 1, 5, 10, 25 and 50 km is supplementary and cannot retrospectively change the primary rule. Preserve raw coordinate/distance errors, relative error, mean/median/P95 and error values. Report latency mean/median/P95 and prompt/completion/total tokens when provided.

## Statistical analysis

Report Wilson 95% intervals for binary rates. Compare paired configurations using paired bootstrap intervals (10,000 resamples, seed 20261128) and exact two-sided McNemar tests on binary paired correctness. Include category-, difficulty- and region-wise counts and rates; subgroup results with fewer than 20 pairs are descriptive. The pilot has n=2 per category, so no category result is conclusive.

Assumptions and limitations: the sample is a fixed stratified development cohort, not a probability sample of user queries; shared templates/data can make items dependent; paired bootstrap treats question pairs as resampling units; Wilson intervals do not model category clustering; McNemar tests paired binary differences but not text-scoring uncertainty. Many subgroup comparisons are exploratory, without multiplicity adjustment. Do not make broad causal or generalization claims.

## Reproducibility and versioning

Each run records settings, cohort, hashes, source fingerprint, dependency/runtime metadata, start/completion times, raw prompts/responses, parsed answers, retrieval context, tool traces, latency, available token usage, errors and retries. Manifests are write-once. A changed parser, prompt, scorer or setting requires a new output directory/run; never overwrite earlier evidence. V1–v4 artifacts remain preserved; v5 captures the malformed-plan handling change.

Before any held-out run, review pilot/manual-review cases, freeze prompts, parser, evaluator, thresholds, settings and dependencies; store the frozen manifest; and make no tuning based on held-out answers.
