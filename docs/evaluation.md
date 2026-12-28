# Evaluation

Evaluate retrieval against collections the operator actually imported. Do not fabricate scores for unavailable private libraries.

## Command

Copy the demonstration documents into a temporary library outside Git, ingest them into collection `demo`, then run:

```bash
knowledge-hub evaluate
```

`evaluations/scenarios.json` lists the queries, expected source titles, and evidence markers.

The pytest suite runs the same evaluation against a disposable database.

## Interpretation

- `source_hit_rate`: fraction of scenarios whose expected source appeared in the top K results
- `source_precision`: fraction of returned results that came from the expected source
- `passage_evidence_hit_rate`: fraction of scenarios whose expected evidence marker appeared in a successfully read passage
- `evidence_precision`: fraction of returned results whose read passage contained the expected marker
- `citation_correctness`: fraction of returned results with a complete citation
- `version_correctness`: fraction of returned results with the expected version status
- `authorization_checks`: number of restricted-client authorization checks executed
- `unauthorized_retrieval_failures`: authorization checks that failed
- `authorization_status`: `passed`, `failed`, or `unavailable`
- `evaluation_status`: `passed` only when retrieval evidence and authorization checks both succeed
- `failed_passage_reads`: passage reads that failed and were not treated as evidence hits

If no authorization checks run, the evaluator reports `authorization_status=unavailable` and does not treat zero failures as a successful evaluation.
- `mrr`: mean reciprocal rank of the first matching evidence result
- `duplicate_result_rate`: repeated passage identifiers in a result list
- `returned_chars`: total excerpt characters returned
- `mean_latency_ms`: average search time for the synthetic run

Scores apply only to the synthetic demonstration corpus used for that run. They are not a private-library evaluation.

Semantic retrieval is not part of this evaluation.
