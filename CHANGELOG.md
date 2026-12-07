# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0] - 2026-12-07

First public release.

### Added

- Retrieval tools for PubChem, PubMed, UniProt and RCSB PDB, each returning a
  `ToolResult` carrying `source`, `source_url`, `retrieved_at`, the exact query
  sent, and explicit warnings.
- `pharmtrace.docking` — redocking validation harness using AutoDock Vina with
  symmetry-corrected heavy-atom RMSD, exposed as `pharmtrace redock`. Results
  record box size, exhaustiveness and both random seeds so a reported RMSD can
  be checked independently.
- Command-line interface, optional FastAPI adapter, optional MCP adapter.
- Pydantic input/output contracts with `extra="forbid"`.
- Offline test suite (external services mocked via `httpx.MockTransport`) plus
  a non-blocking live smoke test in CI.
- CI across Python 3.11, 3.12 and 3.13 with ruff, pytest and a build check.

### Notes

- Heavy docking dependencies are imported lazily, so the core package installs
  and imports with only `httpx` and `pydantic` present.
- Docking validation rests on one passing reference case (3PTB, 0.36 Å) and one
  instructive failure. There is no decoy benchmark, so no enrichment or
  false-positive rate is claimed.
- The project was previously scaffolded under the name `OpenPharm`. It was
  renamed to `PharmTrace` before release because an unrelated `openpharm`
  package already occupies that name on PyPI.

[Unreleased]: https://github.com/TheResearchProfessor/pharmtrace/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/TheResearchProfessor/pharmtrace/releases/tag/v0.1.0
