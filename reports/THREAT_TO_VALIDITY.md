# Threats to validity

## Construct validity

Exact-answer matching and regex-based parsing do not capture all semantically correct explanations. Ambiguity and false-premise responses require careful interpretation. Unsupported assertions cannot be reliably classified automatically from the present rubric. End-to-end answer accuracy, model response quality, tool selection, argument resolution, deterministic computation and output faithfulness are distinct constructs and should not be collapsed.

The v4 context-grounded distance prose was not parsed into a numeric answer, leaving its distance-error denominator zero. This is a parsing/measurement limitation, not evidence of zero error or necessarily a wrong answer. The smoke baseline coordinates were present verbatim in the model's structured response; their 3,552.316 km WGS84 error was not introduced by the parser.

## Internal validity

The configurations differ in call count and prompt structure: spatial grounding requires plan extraction and response formatting, while the other conditions use one answer call. Context retrieval changes available information, as intended, but may also change prompt length and attention. Temperature zero does not establish bitwise determinism. LM Studio may return incomplete metadata about quantization, context length or effective sampler settings.

## Reference dependence

Natural Earth is a generalized 1:10 million source using de facto boundary conventions and selective populated-place representation. Spatial tool results and benchmark references share Natural Earth layers, so agreement is not independent corroboration. Some cities' source coordinate attributes differ from output geometry; the processed geometry is the implemented coordinate reference. Boundary classification near generalized lines is uncertain.

## Sampling and external validity

The geographic screen intentionally favors inland locations with clearance from borders/dispute masks and therefore underrepresents coastal, island and boundary-adjacent settlements. The benchmark includes 377 places from 122 country labels, but coverage is not population-representative. Common places may be present in model pretraining. The pilot uses one small local model and a fixed development subset. Results do not generalize to other models, languages, datasets or live geographic conditions.

V4's 18-question stratified development pilot is descriptive; n=2 in every category gives very wide uncertainty. The independent 15-case qualitative challenge suite is not a representative sample and is not included in benchmark accuracy. Tool-only matching spatial-grounded at 18/18 on the pilot shows the cohort is also within the narrow rule router's coverage; it does not establish that LLM planning adds no value for broader queries.

## Benchmark construction

Questions are algorithmically/template generated. They may cue operations and differ from natural user questions. Difficulty labels are heuristic estimates based on prominence, geometry or structure, not calibrated human/model difficulty. Two questions per category in the pilot yield very imprecise subgroup rates. Category and region comparisons are descriptive.

## Statistical conclusion validity

Small n produces wide intervals and low power. The selected stratified development sample is not a simple random sample of all user questions. Bootstrap/Wilson/McNemar assumptions do not eliminate shared-template dependence, annotation uncertainty or model stochasticity. Numerous subgroup comparisons are exploratory and no adjusted significance claims are made.

## Implementation and infrastructure

The deterministic control's rule-based operation routing is narrow. Lexical retrieval can miss misspellings, aliases and unrecognized records. A model may create invalid plan arguments or combine multiple operations. Token accounting depends on provider reporting. P95 from a small sample is unstable. API and frontend are local-development services without authentication. GPU/quantization/context-length metadata are not currently available from model discovery.

The v4 challenge run had two malformed spatial plans: a misspelled city query and a false-country claim. V5 adds explicit validation guidance after malformed planner responses and normalizes a country accidentally emitted as an extra place operand; it must be evaluated as a new version, not retroactively applied to v4 outputs. The challenge set remains a software stress test, not a prevalence estimate.
