# Source registry

Manual registration and catalog import are optional.

```bash
knowledge-hub source register '{"source_id":"example-note","title":"Example note"}'
knowledge-hub source load-catalog --path /private/path/catalog.json
knowledge-hub source inspect example-note
knowledge-hub source disclose example-note --permit --confirm
```

A public installation ships an empty catalog template. Private catalogs belong outside Git.

Catalog path matching uses the exact normalized relative path. Ambiguous matches are rejected.

Catalog loading does not reactivate retired documents. Partial updates preserve omitted permissions.

Registration and catalog import never grant external disclosure. Approval requires `knowledge-hub source disclose`.
