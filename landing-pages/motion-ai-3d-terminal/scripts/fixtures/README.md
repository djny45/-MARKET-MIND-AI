# Schema parity fixture

`imported-schema.ts` is a byte-for-byte copy of the imported snapshot's
`landing-pages/motion-ai-3d-terminal-import/src/db/schema.ts` at extraction
time (2026-12-12, sha256
`649937d70a18c647d6662fe976482071234304d137e9d878963fb06f8951ae32`, identical
to the active app's `src/db/schema.ts` at that commit).

`scripts/verify-terminal.mjs` section 0 compares the active schema against
this fixture instead of reading the import tree. Any intentional schema
change must update the fixture in the same change; an unexplained diff
fails verification.

This fixture is step 1 of retiring the imported snapshot (see
`docs/REPOSITORY_REMEDIATION_REPORT.md`): step 2 removes the CI audit of the
import tree, step 3 deletes `motion-ai-3d-terminal-import/` in its own PR.
