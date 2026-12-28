# Changelog

## 1.1.0

- Round 2: Added opt-in `blendreceipt verify --fail-on-review` so CI can reject `overall == "review"` with exit 1; default verify exit codes remain unchanged.

- Added `blendreceipt diff --markdown FILE` for a bounded, escaped Markdown summary of added, removed and changed checks and metadata changes, mutually exclusive with `--json` and preserving diff exit codes.
- Receipt comparison now also reports `overall` and `counts` changes in `metadata_changes` and opens receipt files atomically with non-following, non-blocking descriptor checks.
- Report output creation on POSIX uses directory file descriptors and `O_NOFOLLOW`/`O_EXCL` with rollback scoped to files created by the run.

## 1.0.0

- Added sender preparation and deterministic ZIP output, recipient verification, receipt comparison and an optional graphical chooser.
- Added v2 dependency interchange with inventory coverage, texture/HDRI/library roles, packed and optional assets, explicit UDIM/sequence members and portable-name diagnostics.
- Added bilingual offline HTML, CSV and deterministic JSON, with separate required failures and review findings.
- Extended the opt-in Blender probe and added reproducible distribution builds, native OS tests and release gates.

## 0.1.0

The first release checked package files and SHA-256 digests from v1 JSON declarations. It produced HTML and JSON and provided an optional trusted-scene Blender probe.
