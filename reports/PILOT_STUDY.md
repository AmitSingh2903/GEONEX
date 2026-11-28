# Sprint 6 development pilot

## Status and scope

This is a development-only pilot, not a held-out evaluation or confirmatory study. The 155-question evaluation split was neither run nor modified. The independent challenge suite is qualitative and excluded from benchmark metrics. All earlier run directories are retained; v4 is the completed analysis baseline and v5 is a separately versioned parser-recovery rerun.

## Design and cohort

Seed `20261128` selected two questions in each of the nine categories from the development split. The shared cohort is:

`V1-135, V1-024, V1-040, V1-067, V1-176, V1-151, V1-098, V1-007, V1-200, V1-123, V1-183, V1-065, V1-101, V1-034, V1-127, V1-001, V1-152, V1-170`.

The three primary conditions each attempted all 18 questions (54 observations). The separate no-LLM deterministic control attempted the same 18. Model: `phi-4-mini-instruct`, temperature 0, maximum output 256 tokens, timeout 120 seconds, one inference process. The primary v4 job is `961129967f1f48b584e79db49f1381dd`; tool-only control is `65b9d807af8646e6afed174209f8f6b4`. Their immutable manifests and raw JSONL observations are under `results/sprint6_pilot_v4/`. Primary elapsed wall time was about 382.84 seconds. Quantization, effective context length and GPU were unavailable and are recorded as unknown/not detected.

## V4 primary outcomes

The table gives confirmed correct answers over **all attempted observations**, followed by automatically scorable accuracy. Unresolved/manual-review outputs are not asserted to be factually wrong.

| Configuration | Confirmed correct / attempted (95% Wilson CI) | Scorable correct / scorable | Manual review | Mean / median / P95 latency |
|---|---:|---:|---:|---:|
| Baseline | 7/18 (38.9%; 20.3–61.4%) | 7/16 | 2 | 4.20 / 4.02 / 5.56 s |
| Context-grounded | 12/18 (66.7%; 43.7–83.7%) | 12/15 | 3 | 4.89 / 4.86 / 6.02 s |
| Spatial-grounded | 18/18 (100%; 82.4–100%) | 18/18 | 0 | 11.02 / 10.54 / 17.62 s |

End-to-end accuracy treats unresolved outputs as not confirmed correct; the separate scorable-only figures expose uncertainty rather than silently excluding failures. These rates are descriptive, based on only 18 paired questions.

Spatial components: tool selection 16/18; arguments 16/16 among applicable resolved plans; tool execution 16/16; final-answer faithfulness 18/18. The two selection misses did not produce wrong final benchmark answers in this run. Each category cell is n=2; spatial-grounded scored 2/2 in all nine, which is not conclusive subgroup evidence.

Paired accuracy differences (left minus right; n=18; 10,000 paired bootstrap resamples, seed 20261128): baseline–context −0.278 (95% interval −0.500 to −0.111; exact McNemar p=0.0625); baseline–spatial −0.611 (−0.833 to −0.389; p=0.00098); context–spatial −0.333 (−0.556 to −0.111; p=0.03125). Treat these exploratory pilot statistics as uncertain; item-template dependence and small n limit interpretation.

### Cost and numeric outcomes

Reported total model tokens: baseline 3,040 (2,024 prompt; 1,016 completion), context 6,241 (5,073; 1,168), spatial 16,779 (14,228; 2,551). Spatial grounding used planner and formatter calls, so its higher latency/token cost is expected and it is not a cost-matched comparison.

Coordinate errors (n=2 each): baseline 99.371 km and 3,552.316 km; context and spatial were 0 km for both automatically parsed values. Baseline coordinate sensitivity was 0/2 at each 1, 5, 10, 25 and 50 km threshold; context and spatial were 2/2 at each. These thresholds are supplementary; the primary coordinate tolerance remains 25 km.

Distance absolute errors: baseline 54.966 and 193.776 km (mean 124.371 km); spatial approximately 2.21e-7 and 2.79e-7 km. Context prose answers were not parsed as numeric values, so its numerical-error denominator is zero. This parser limitation makes its distance results unavailable, not zero-error or necessarily incorrect; improve the parser and re-score only as a versioned analysis.

## Tool-only control

The deterministic no-LLM control was 18/18 confirmed correct, with 18/18 tool selection, argument, execution and faithful-output checks; its Wilson 95% interval is 82.4–100%. Mean/median/P95 local execution latency was 0.0175 / 0.00348 / 0.1967 seconds; no model tokens were consumed. It ties spatial-grounded end-to-end accuracy on this selected cohort. This is evidence that the benchmark's selected questions are often routable by the current lexical rules—not evidence that the LLM contributes no value generally. Tool-only is a secondary control, not a fourth primary model condition.

## Independent qualitative challenges

Challenge run `dff00b4aa4d647f1913a3146b9b8e083` completed all 15 cases separately. It handled antimeridian distance (124.640901 km), Nukuʻalofa coordinates, Tokyo–Anchorage initial bearing (36.356394°), and several explicit ambiguity/unsupported cases. C-03 (multiple operations) and C-04 (out-of-range coordinates) were rejected. C-02 (misspelled “Londn”) and C-15 (false Tokyo/China assertion) ended as `malformed_response`, with raw planner output and validation errors preserved; the v5 inference change specifically addresses malformed-plan recovery and multi-operand country verification. These qualitative cases are not included in accuracy denominators. Challenge v5 outcome is recorded separately after completion.

## Version history, interpretation and limitations

V1–v3 pilot artifacts remain preserved and document a deterministic-control crash, planner/schema failures, and an overbroad multi-operation guard. V4 is the first complete, failure-free 54-observation primary run plus 18-observation control; v5 uses a new directory because parser behavior changed. No earlier evidence is overwritten.

The smoke test, pilot and challenge suite are small observations. The smoke-test baseline error originated in the model's structured answer, not the parser, but one case cannot establish a general failure rate. The reference corpus is Natural Earth 1:10m; benchmark/reference dependence, inland sampling bias, selective settlement coverage, heuristic difficulty labels, model pretraining, template-generated questions, unresolved free text and unequal call/token budgets constrain validity. See [Threats to validity](THREAT_TO_VALIDITY.md).
