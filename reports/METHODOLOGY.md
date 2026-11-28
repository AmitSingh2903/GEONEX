# VERITAS methodology

VERITAS evaluates three configurations against the development and held-out benchmark splits:

1. Standalone LLM inference.
2. Context-grounded retrieval of relevant geographical records.
3. Spatial grounding through validated operation plans and deterministic WGS84 tools.

The development split contains 45 questions and is used for prompt and threshold work. The evaluation split contains 155 held-out questions. Evaluation configuration is frozen before held-out execution.

No experimental accuracy should be inferred from smoke output. Numerical results retain parsed values and continuous errors where applicable. Ambiguous and malformed outputs are not forced into simple correctness labels.
