# Sprint 6 report — scientific validation and research engineering

## Scope and status

Completed a code/data/evaluation/API/frontend audit, preserved the Ciudad Guzmán smoke-test case, ran a controlled development-only pilot and a separate qualitative challenge suite, and expanded software tests. This is an intermediate research sprint, not held-out validation or a publication. The 155-question held-out split was not run or modified.

## Audit and implementation

The architecture, confirmed issues and remaining weaknesses are documented in [IMPLEMENTATION_AUDIT.md](IMPLEMENTATION_AUDIT.md). Changes included stricter spatial plan normalization and routing, tool-only fixes, denominator-explicit metrics and paired statistics, reproducibility manifests/checkpoints, held-out reference protection, API GeoJSON/pagination, and frontend removal of placeholder metrics. The latest v5 patch repairs malformed `verify_country` plans with country-as-place operands and surfaces a clear spelling/clarification message while retaining the parser-failure status and error trace.

The smoke-test baseline prediction `-8.3333, -87.6667` was present in the raw model JSON response; it was not created by parsing. Its WGS84 geodesic error from `19.7104106, -103.4600004` is **3,552.316015619 km**. Context and spatial answers matched the reference in that isolated case. See [CASE_STUDIES.md](../reports/CASE_STUDIES.md).

## V4 development pilot

Run IDs: primary `961129967f1f48b584e79db49f1381dd` and tool-only `65b9d807af8646e6afed174209f8f6b4`, under `results/sprint6_pilot_v4/`. The same 18 seed-20261128 development questions were used across all three primary configurations and a separate deterministic control (54 primary + 18 control observations). `phi-4-mini-instruct`, temperature 0, max output 256, timeout 120 seconds; one inference process. The primary job completed in about 382.84 seconds.

Confirmed correct over all attempts: baseline 7/18 (38.9%; Wilson 95% CI 20.3–61.4%), context-grounded 12/18 (66.7%; 43.7–83.7%), spatial-grounded 18/18 (100%; 82.4–100%). Scorable-only counts were 7/16, 12/15 and 18/18. Manual-review outputs are unresolved, not automatically incorrect facts. The separate tool-only control also scored 18/18 and used no model tokens. Small-sample paired uncertainty, category counts, component metrics, numerical errors, token use and latency are in [PILOT_STUDY.md](../reports/PILOT_STUDY.md).

The v4 challenge suite completed 15 qualitative cases. C-02 misspelling and C-15 false-country planning both failed schema validation; they are preserved, not reclassified as correct. V5 exists as a new version because those failures prompted code changes. Challenge outputs never enter primary accuracy.

## Validation and limitations

Focused Sprint 6 tests passed (15 tests at the latest targeted run). Full Python tests and frontend lint/typecheck/build had passed before the final v5 parser-recovery patch; rerun them after v5 validation. The LM Studio endpoint is live and reports `phi-4-mini-instruct`. Further validate v5 completion and API-backed frontend behavior before declaring this sprint closed.

This pilot is preliminary. It uses a single model, n=18, two questions per category, template-generated questions, one Natural Earth reference family and unequal model-call/token budgets. V4's context distance prose was not numerically parsed. Unsupported-claim scoring has no human annotation denominator. Natural Earth is generalized 1:10m, settlement coverage is selective and the benchmark is inland biased. No held-out claim is justified.

## Next steps

Review v5 raw failures and cost; improve distance-prose parsing in a separate versioned re-analysis if warranted; manually annotate unsupported claims; freeze a protocol before any held-out experiment; and conduct broader external validation with independent geographic references.
