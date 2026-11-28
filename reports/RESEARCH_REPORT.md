# VERITAS research report

## Status

VERITAS is an independent GeoAI research implementation, not a peer-reviewed publication.

## Abstract

VERITAS investigates whether deterministic spatial grounding reduces geospatial hallucinations in local language-model responses.

## Dataset

Natural Earth 1:10 million populated-place and Admin-0 data are stored as pinned, verified GeoPackages. The processed snapshot contains 7,342 populated places and 258 boundary features.

## Benchmark

The benchmark contains 200 questions across nine categories. Development and held-out sets contain 45 and 155 questions respectively.

## System

The system combines an OpenAI-compatible local inference client with deterministic gazetteer, geodesic, bearing, nearest-location, containment and ambiguity operations.

## Experimental status

The development-only Sprint 6 pilot completed in v4: 18 paired questions, 54 primary observations, plus a separate 18-question tool-only control. Confirmed-correct counts were 7/18 baseline, 12/18 context-grounded, 18/18 spatial-grounded; the tool-only control was also 18/18. The small pilot has wide uncertainty and exploratory paired comparisons; it is not evidence of general performance or causal superiority. Full details and denominators are in [PILOT_STUDY.md](PILOT_STUDY.md). A v5 versioned rerun follows a parser-recovery change. The held-out 155-question split has not been run.

## Limitations

Natural Earth uses generalized, de facto boundary conventions and is also the source of benchmark references, so agreement is not independent validation. Settlement coverage is selective and inland sampling is biased. The benchmark is synthetic/template-generated, has heuristic difficulty labels, and is small in each category. Context distance prose exposed an evaluator parsing gap; unsupported assertions lack human annotations. The configurations have unequal inference calls and token budgets. The challenge suite is qualitative only. Population estimates, model-specific findings and the deterministic router's narrow coverage limit interpretation. These results do not replace independent reference validation or held-out evaluation.
