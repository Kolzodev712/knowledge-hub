# Fresh public source snapshot

Use this procedure when publishing a reviewed source tree. It does not rewrite Git history and does not change repository visibility.

## Prepare a clean export

1. Start from a reviewed working tree of the intended release
2. Create a new empty directory outside the current repository
3. Export the reviewed Git tree with `git archive`, or copy only reviewed source files
4. Do not copy `.git`, previous branches, tags, hosted automation logs, `.env`, private catalogs, dumps, or local libraries
5. Initialize a new Git repository in the export directory if a VCS history is required
6. Review author and committer identity before the first commit
7. Run `python scripts/verify_release.py --export` in the export. Directory secret scanning does not require the private development history. GitHub source archives can run the documented tests without a `.git` directory.
8. Publish only after local verification has passed and the owner authorizes visibility, remotes, and package publication

## Exclude

- Existing Git history
- Previous branches and old tags
- Private release artifacts
- Existing hosted automation logs
- Private development files
- Untracked local configuration
- Personal document metadata

A clean current checkout does not prove that a hosting provider has removed older objects from unrelated historical references.
