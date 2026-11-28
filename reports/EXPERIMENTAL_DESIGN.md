# Experimental design and analysis plan

## Conditions and fairness

The three primary conditions share the same model identifier, inference parameters, 18 development prompts, reference layers and evaluator. Baseline and context-grounded share the same answer prompt and response schema; context treatment adds retrieved records. Spatial grounding adds a structured planner, deterministic executor and constrained formatter. Its extra calls, distinct prompts, token consumption and latency are part of the treatment cost and must remain visible. The no-LLM tool-only condition is a separate control, not a primary model arm.

## Pilot sample and analysis unit

The unit is a question paired across primary configurations. Seed `20261128` selects two distinct questions per each of nine development categories and shuffles the 18 IDs. The same IDs are used for each primary mode and the tool-only control. Thus there are 54 primary observations plus 18 control observations; the independent challenge suite is separate and qualitative. No evaluation-split item is used.

## Outcomes and denominators

Report numerator, denominator and uncertainty for end-to-end confirmed answer accuracy over all attempted observations, and scorable-only accuracy for adjudicable answers. Keep unresolved/manual-review, malformed response, infrastructure failure and retries visible. Track correct answers, incorrect factual claims, numerical errors, spatial reasoning errors, unsupported claims, ambiguity handling, appropriate/inappropriate abstentions, invalid arguments, execution failures, parse failures and infrastructure failures as distinct outcomes. Inaccuracy alone is not hallucination.

Report model-response scoring and system-level accuracy separately from tool-selection accuracy, argument/entity accuracy, deterministic execution success and final-answer faithfulness. Applicable tool metric denominators exclude observations without a tool stage; zero denominator is shown as unavailable. Unsupported-claim rate needs human annotation and should not be inferred automatically from wrong answers.

## Numerical and cost reporting

Keep primary coordinate tolerance at 25 km and distance tolerance at `max(10 km, 5% of reference)`. Supplement coordinate performance at 1/5/10/25/50 km with exact denominators. Preserve continuous coordinate and distance errors, distance relative errors, full values, mean, median and P95. Do not tune primary thresholds based on sensitivity results. Report prompt/completion/total tokens, request count, retries, and latency mean/median/P95. Provider-missing token or hardware fields are unknown, not zero.

## Statistical reporting

Use Wilson 95% intervals for accuracy; paired question bootstrap differences with fixed seed `20261128` and 10,000 replicates; and exact two-sided McNemar tests for paired binary correctness. Provide category, difficulty and region results with n. With only n=2 per category and fewer than 20 subgroup pairs, label them descriptive. Assumptions: stratified development sampling is not population-random; generated items may share template dependence; bootstrap resamples question pairs; Wilson does not adjust for category clustering; McNemar is binary and does not resolve annotation ambiguity. No multiplicity-adjusted confirmatory conclusions are intended.

## V4 descriptive result

The completed v4 run found 7/18 baseline, 12/18 context-grounded and 18/18 spatial-grounded confirmed-correct answers. Scorable-only rates were 7/16, 12/15 and 18/18; Wilson intervals for the all-attempt rates were 20.3–61.4%, 43.7–83.7% and 82.4–100%. Paired bootstrap/McNemar results and all denominators are in [PILOT_STUDY.md](PILOT_STUDY.md). The separate tool-only control also scored 18/18, so this cohort gives no observed end-to-end accuracy advantage over the deterministic control. These small-sample observations do not support general claims.
