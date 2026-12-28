# Collections

A collection is a user-defined organizational and access-control grouping.

```bash
knowledge-hub collection create personal
knowledge-hub collection list
knowledge-hub collection inspect personal
knowledge-hub collection assign personal doc-example
knowledge-hub collection remove personal --confirm
```

The core does not hardcode collection names.

Documents may belong to more than one collection without duplicating passage storage.

A client authorized for one collection cannot discover that the same document also belongs to another unauthorized collection. Returned membership arrays, filters, counts, listings, search, read, and status reports use the same authorized intersection.

An unauthorized collection filter returns no results. An empty intersection never becomes an unrestricted query.

Documents without collection membership remain inaccessible to ordinary MCP consumers.

Removing a collection removes memberships. It does not silently destroy documents that remain stored or that belong to other collections.

Collection-scoped search:

```bash
knowledge-hub search "example question" --collection personal
```

MCP clients see only collections listed in their client profile. Wildcard collection profiles are rejected.

Collection `access_policy` is an operator label. MCP isolation is enforced through the client profile.
