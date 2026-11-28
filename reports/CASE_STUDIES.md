# Case studies

## Ciudad Guzmán coordinate smoke test

### Question and reference

The user-facing question was: “What are the WGS84 latitude and longitude of Ciudad Guzman (Mexico), in decimal degrees?” The Natural Earth processed city point is latitude `19.7104106`, longitude `-103.4600004`.

### Baseline result

The persisted raw response in `results/smoke.jsonl` is `-8.3333, -87.6667`. It was parsed from the model's structured JSON `answer` field with status `answered`; no coordinate parser transformed the value in inference. The evaluator's coordinate parser only scores after inference. Therefore the wrong coordinates came from the model response, not response parsing.

Using `pyproj.Geod(ellps="WGS84")`, the shortest ellipsoidal geodesic error from `(-8.3333, -87.6667)` to `(19.7104106, -103.4600004)` is **3,552.316015619 km**. This exceeds the primary 25 km coordinate tolerance by a wide margin.

### Context-grounded result

The persisted prompt contained retrieved city information: Ciudad Guzman, Mexico, Jalisco; latitude `19.7104106`, longitude `-103.4600004`, population `92161`, plus the Mexico country record and its bounding box. The raw structured model answer was `19.7104106 latitude and -103.4600004 longitude`. The model answer matched the provided city coordinates, but the system did not independently verify the free-text response at inference time (`verification_status: unverified`).

The baseline and context configurations use the same answer instruction and JSON response schema in the Sprint 6 code. The baseline request user payload is the original question. The context request user payload is JSON containing the same question and the retrieved records. New runs preserve exact system/user request messages.

### Spatial-grounded result and artifact discrepancy

The original persisted smoke artifact records the spatial planner returning two place operands (`Ciudad Guzmán` and `Mexico`) for a coordinate query, which failed strict plan validation as `malformed_response`. This is a planner/schema failure, not a spatial computation error. The initial failed output and raw planner response are preserved in `results/smoke.jsonl`.

A later live API comparison returned `19.7104106, -103.4600004` with `verification_status: verified`; its response JSON was observed in the session but not checkpointed as a standalone experiment. The live response therefore demonstrates a successful tool path but lacks the full raw prompt/call trace needed to treat it as equivalent evidence. The v4 controlled pilot subsequently persisted its own 54 primary observations, including spatial-grounded coordinate cases, with full request messages and traces; this pilot result does not retroactively complete the missing smoke artifact.

### Interpretation

This is one item and one model run, not an estimate of model accuracy or evidence of general mitigation. It shows a concrete baseline error, successful use of retrieved context in one call, and a prior spatial planner failure followed by a later successful but incompletely persisted response.

## V4 challenge failures and parser recovery

The separate v4 challenge run (`dff00b4aa4d647f1913a3146b9b8e083`) completed all 15 qualitative cases. C-02 asks about misspelled “Londn”; the planner repeatedly proposed `verify_country` with no claimed country, which failed strict schema validation. C-15 states the false premise that Tokyo (Japan) is in China; the planner emitted the country as an extra place operand, also failing validation. Both raw model outputs and validation errors are preserved in the challenge JSONL. These are planner/response-structure failures, not tool execution failures or benchmark accuracy cases.

V5 changes retain the malformed-response classification and raw trace while giving the user explicit spelling/clarification guidance. A narrow schema repair promotes the extra country operand for `verify_country`; canonicalization distinguishes an adjacent city-country locator from a country claim expressed after “in” or “to”. The C-15 regression test verifies a deterministic correction (“No. Tokyo is in Japan.”). V5's real challenge result, once completed, is the evidence for whether the LLM follows this repair path; the unit test is software validation only.
