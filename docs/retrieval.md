# Retrieval

Supported query features:

- Keyword search
- Exact identifiers
- Collection, source, tag, domain, and version filters
- Stable limits and offsets, including a continuation offset after character-budget filtering
- Historical versions for authorized local clients, unless `current_only` is requested
- Current approved editions only for external-model clients

The default text-search configuration is `simple`, which is a neutral fallback for mixed-language collections. Set `KNOWLEDGE_FTS_CONFIG` to a supported PostgreSQL configuration when a deployment is predominantly one language. Unicode tokenization is supported. That does not by itself guarantee high-quality stemming for every language.

Long questions use an any-term fallback when every term does not occur in the same passage. Queries that are themselves a single technical identifier do not use that loose fallback.

Literal `%` and `_` characters are escaped.

Excerpts are windowed around matching terms when the passage is longer than the excerpt budget. The first result cannot exceed the effective character budget. Truncation markers count toward that budget.

The effective budget is the stricter of the server and client limits. Client configuration cannot raise a server-imposed limit.

Source diversity is configurable with `KNOWLEDGE_SOURCE_DIVERSITY`. Ranking uses a stable tie breaker that includes passage identity.

Returned scores are ranking values, not factual confidence.

Each response is bounded by result count and character budget. Ordinary MCP retrieval is not a full-document export mechanism.

Authorization is applied before ranking and result selection. Unauthorized passage identifiers return the same not-found error as missing identifiers.

Search returns document text once. Read returns the primary passage once.
