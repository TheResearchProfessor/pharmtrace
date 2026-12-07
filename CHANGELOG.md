# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.0] - 2026-12-07

A hardening release. No scientific behaviour changed on the happy path; what
changed is what happens when an input is hostile, a service misbehaves, or a
structure file is not shaped the way the first release assumed.

### Security

- **Fixed a path traversal in `docking.fetch_pdb`.** The PDB entry ID was
  interpolated straight into a local filename, so `pharmtrace redock --pdb
  ../../../../tmp/pwned` wrote the downloaded file outside the working
  directory. Entry IDs and chemical component IDs are now validated against
  strict patterns (`contracts.normalize_pdb_id`, `normalize_component_id`), and
  every path built inside the docking harness is re-checked to be within the
  working directory (`contracts.resolve_within`).
- **Bounded every response body.** Responses are streamed and abandoned past
  32 MB instead of being buffered whole by `response.json()`, so a compromised
  or misconfigured endpoint cannot exhaust the process.
- **Capped redirects at 3 hops**, down from httpx's default of 20, so a
  redirect chain cannot walk to an arbitrary host.
- **Capped `Retry-After` at 30 s**, so an upstream header cannot stall the
  process.
- **Validated SMILES against a character class**, rejecting newlines, NULs and
  control characters that could forge a record in a file parsed line by line.
- **Stripped non-printable characters from `PHARMTRACE_USER_AGENT`**, closing a
  header-injection path through the environment.
- **The REST adapter no longer echoes upstream error bodies.** An upstream body
  can contain the request URL and therefore an `NCBI_API_KEY`. The detail is
  logged for the operator and a fixed message is returned to the caller.
- **Added [`SECURITY.md`](SECURITY.md)** with the threat model, what is and is
  not defended against, and private reporting instructions.
- **Added `pip-audit` to CI**, on every push and weekly on a schedule,
  plus Dependabot for pip and GitHub Actions.
- **Added `persist-credentials: false`** to every checkout step, so no GitHub
  token is left in `.git/config` for a later step to reach.

### Fixed

- **Several copies of the same ligand are no longer pooled.** Most multi-chain
  entries hold one ligand copy per chain. Averaging their coordinates centred
  the search box on solvent between the binding sites, and the native-pose file
  held two copies' worth of atoms, so the RMSD step failed with a heavy-atom
  count mismatch that gave no hint of the real cause. One copy is now selected
  deterministically and the choice is reported in `warnings`.
- **`MolecularWeight` is a number.** PUG REST returns it as a JSON string
  (`"180.16"`), which 0.1.0 passed through, so sorting a result set by mass
  ordered it lexically — 9 g/mol above 180 g/mol. The parsed value is now a
  float, the original string is kept in `molecular_weight_raw`, and a value that
  will not parse is nulled and flagged rather than hidden.
- **A query NCBI rejects is no longer reported as zero hits.** E-utilities
  reports a bad field tag inside a 200 response; 0.1.0 read only `idlist`, so a
  typo such as `autor:` looked identical to a well-formed query with no matches.
  `ERROR` and `warninglist` are now surfaced in `warnings`.
- **A truncated PubMed result says so.** Ten relevance-ranked hits out of four
  thousand matches no longer read as the whole literature.
- **An unknown compound name is an empty result, not an exception.** PubChem
  answers 404 for a name it does not know; 0.1.0 let that become an
  `HTTPStatusError` and crash the CLI.
- **`pip install 'pharmtrace[mcp]'` works again.** `mcp>=1.0` resolved to the
  2.x SDK, in which `FastMCP` was renamed to `MCPServer`, so the adapter raised
  `SystemExit` on import. Both SDK majors are now supported, and every optional
  dependency has an upper bound.
- **`PHARMTRACE_USER_AGENT` is read.** It was documented in `.env.example` from
  the first release and never actually used.
- **A ligand-only or non-fixed-width PDB file is rejected with a message that
  names the problem**, instead of docking against an empty receptor or raising a
  bare `ValueError` from `float()`.
- **Fixed the two `mypy` errors in `cli.py`**, where a `RedockResult` was
  assigned to a variable typed as `ToolResult` and `.passed` was read off it.
- **Partial downloads are no longer cached.** `fetch_pdb` writes to a temporary
  file and renames it, so an interrupted download cannot leave a truncated file
  that the cache check then trusts.

### Added

- `pharmtrace.errors` — `InputError`, `UpstreamError`, `NotFoundError`,
  `ResponseTooLargeError`, `DockingDependencyError`. No `httpx` exception type
  escapes into calling code any more, so the adapters no longer need a blanket
  `except Exception` that cannot tell "service down" from "bad argument".
- **Retries with exponential backoff and full jitter** on 429 and 5xx, honouring
  `Retry-After`. A single rate-limit response during a literature search no
  longer ends the search. 4xx other than 429 is never retried.
- **`resolve_vina`** — Vina is located before the download and the structure
  preparation, so a missing binary fails in milliseconds with a message naming
  `VINA_EXE`, rather than several minutes in with a `FileNotFoundError`.
- **`RedockInput`** — every redocking parameter is validated up front, with
  bounds on box size and exhaustiveness.
- **PubMed uses POST for long PMID lists**, above 50 ids, which NCBI recommends
  and which avoids silent truncation by an intermediate proxy.
- **Client-side pacing for NCBI and PubChem.** PubMed calls are spaced to stay
  under NCBI's published limit (3 requests/second, or 10 with `NCBI_API_KEY`)
  and PubChem calls under its 5/second, process-wide and thread-safe. A PubMed
  search is two requests, so a loop over queries could previously trip NCBI's
  limit and get the caller's address blocked.
- **A one-time log warning when `NCBI_EMAIL` is unset**, since NCBI asks for a
  contact address so it can reach a user before blocking heavy use. It is a log
  record, not a result warning: it says nothing about the records returned.
- **An `mcp` version tool**, reporting the PharmTrace version backing the MCP
  tools, for provenance.
- **MCP tool failures return a structured error object** rather than raising, so
  a model can tell a failed call from an empty result.
- **103 new tests**, 125 in total, in three new files: `tests/test_security.py`
  (input-validation and resource-limit boundaries),
  `tests/test_regressions.py` (one test per defect above) and
  `tests/test_ratelimit.py` (request pacing). Coverage is 85%.
- **`mypy` runs in CI** with the optional extras installed, and the source tree
  is clean. It was in the dev dependencies from 0.1.0 but never run.
- **Stricter lint**: ruff's `S` (bandit), `C4`, `SIM`, `RET`, `PTH` and `A`
  rule sets, with the two subprocess rules disabled and justified in
  `pyproject.toml`.
- **A wheel-install check in CI**, catching a package that imports from the
  source tree but ships a broken wheel.
- **Coverage gate** at 70%, and `filterwarnings = ["error"]` so a
  `DeprecationWarning` from a dependency fails the suite instead of scrolling
  past.

### Changed

- `split_receptor_ligand` takes an optional `warnings` list to append to. Its
  return value is unchanged.
- `make_client` takes `user_agent=None` and resolves the default at call time,
  so the environment variable is honoured.
- The FastAPI adapter maps failures to 422 (bad input), 404 (no such record),
  502 (upstream failure) and 500 (unexpected), and enforces parameter bounds at
  the boundary.
- The CLI documents its exit codes and prints machine-readable JSON errors to
  stderr, leaving stdout clean on failure.

### Notes

- **Three of the four retrieval tools are now verified live on 0.2.0** by the CI
  smoke job: `pubchem`, `pubmed` and `pdb`. `pdb` had never been verified
  against a live endpoint in 0.1.0 — `search.rcsb.org` was unreachable from that
  build environment — and it works: `trypsin` returns 2BDI and 1EPT with
  sensible scores. The `MolecularWeight` coercion and the current PubChem SMILES
  property names are confirmed against the real API.
- **`uniprot` times out from GitHub Actions runners**, reproducibly, at the TCP
  connect stage, while the other three services answer from the same runner. The
  tool returned correct data from a different network during 0.1.0 verification,
  so this reads as a network path between GitHub's runners and UniProt rather
  than a defect here — but which of the plausible causes it is has not been
  established. The smoke job is therefore expected to be red on `uniprot`; this
  is documented in the README rather than suppressed.
- The error-translation path was exercised live by that failure: it surfaced as
  an `UpstreamError` with a readable message after four attempts, not as an
  `httpx` traceback.
- **Not covered by any live run:** the response size ceiling, the redirect cap
  and `Retry-After` handling. These are tested against mock transports, which is
  the correct way to test them.
- The redocking harness still rests on one passing reference case (3PTB,
  0.36 Å). No decoy benchmark, so still no enrichment factor, AUC or
  false-positive rate is claimed.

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

[Unreleased]: https://github.com/TheResearchProfessor/pharmtrace/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/TheResearchProfessor/pharmtrace/releases/tag/v0.2.0
[0.1.0]: https://github.com/TheResearchProfessor/pharmtrace/releases/tag/v0.1.0
