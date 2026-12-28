# Provenance

Consumer citations are built from an allowlist:

- source identifier
- safe source title
- source version
- edition or revision
- section
- physical PDF page range
- printed page label when available
- extraction quality
- recorded limitations

Consumer responses do not include absolute paths, relative library paths, original filenames, catalog notes, storage locators, content hashes, or administrative metadata.

If a title was inferred from a filename, that title is the operator-visible label. The original filename and directory path are still omitted.

Previously stored raw provenance strings are not returned. Existing documents do not need to be reindexed solely to hide an old provenance representation.

PDF passages keep the page that actually contains the text, including section continuations onto a later page.

Unknown bibliographic fields remain unknown.
