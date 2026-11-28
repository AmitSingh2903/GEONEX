# VERITAS benchmark v1

Seed 42 produced 200 questions from 377 distinct places in 122 country labels. 10 of the places are national capitals.

| Category | Development | Held-out evaluation | Total |
| --- | ---: | ---: | ---: |
| administrative boundaries | 5 | 15 | 20 |
| coordinate accuracy | 5 | 20 | 25 |
| directional reasoning | 5 | 20 | 25 |
| false premises | 5 | 15 | 20 |
| geodesic distance | 5 | 20 | 25 |
| geographical ambiguity | 5 | 15 | 20 |
| nearest location | 5 | 20 | 25 |
| spatial comparison | 5 | 15 | 20 |
| spatial containment | 5 | 15 | 20 |
| **Total** | **45** | **155** | **200** |

## Coverage and validation

Difficulty counts are 24 easy, 77 hard, 99 medium.
Distinct city counts by Natural Earth country continent are Africa (60), Asia (76), Europe (77), North America (60), Oceania (36), South America (68).

The geographic screen admitted 3897 places. First exclusion reason per source row follows.

| Reason | Places |
| --- | ---: |
| insufficient country or coast clearance | 2605 |
| near dispute geometry, pole or longitude seam | 105 |
| source coordinate disagreement above 5 km | 146 |
| uncertain country class or label/geometry disagreement | 457 |
| uncertain place class or source note | 132 |

Generation checked category quotas, split counts, unique IDs, unique wording and cross-split city and unordered entity-pair overlap. Only the opaque question ID and text are exported to model_questions.jsonl.

## Reference policy and limitations

Each ordinary place has a unique global source name. Its clearance box contains a 25 km radius, lies strictly within one country polygon, and avoids mapped dispute polygons and lines. Complete same-name groups supply the ambiguity items. The source coordinate attributes must agree with the mapped point within 5 km. Country and place classifications are screened against source attributes.

Bearings use the initial WGS84 azimuth, with at least 5° of clearance from sector edges. Direction pairs span 100–17,000 km. Nearest candidates must differ by at least 50 km and 2% of the winning distance. Latitude comparisons require at least 1° of separation. Point-in-polygon answers use the displayed coordinates.

Difficulty is a design heuristic based on settlement prominence, separation, operation or ambiguity structure. It has not been calibrated against human or model performance. Geographic coverage counts distinct referenced cities. Country continent labels can obscure transcontinental and overseas locations. Inland screening limits coverage of coastal and island settlements.

Natural Earth is a generalized 1:10 million reference with selective settlement coverage and de facto boundaries. Its dispute inventory is release-specific and incomplete. [Natural Earth boundary policy](https://www.naturalearthdata.com/about/disputed-boundaries-policy/)

The evaluation configuration is fixed for v1. Use development records for prompt or threshold work. Keep evaluation references private during model runs. The files contain reference calculations and no model measurements.

[Machine-readable provenance, checksums and coverage](../data/benchmark/benchmark_metadata.json)
