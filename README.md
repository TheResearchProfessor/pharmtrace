# PharmTrace

**Traceable, LLM-independent tools for pharmaceutical and biomedical research.**

[![CI](https://github.com/TheResearchProfessor/pharmtrace/actions/workflows/ci.yml/badge.svg)](https://github.com/TheResearchProfessor/pharmtrace/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache--2.0-green.svg)](LICENSE)

Scientific operations here are ordinary, testable software. Every result carries
where it came from, when it was fetched and what it does **not** establish. AI
agents are optional clients, not a dependency: if you never attach one, nothing
is lost.

The name is the thesis. Computational pharmacology produces plenty of numbers
that look like findings — a docking score, a predicted target, a database hit —
and the usual failure is not a wrong number but a number whose provenance and
limits got lost on the way into a figure legend. Each tool returns its source,
its query, a UTC timestamp and explicit warnings, and refuses to launder a
prediction into a measurement.

## What this is not

- Not a validated drug-discovery or clinical decision system.
- Not an affinity predictor. A docking score is not a measured affinity, and
  this codebase will not let you print one as though it were.
- Not a substitute for a systematic review. PubMed search is discovery, not
  evidence appraisal.

## Install

Python 3.11 or later.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
python -m pip install -e ".[dev]"
pytest
```

The core package depends only on `httpx` and `pydantic`. Everything heavier is
an opt-in extra:

| Extra | Adds | Install |
|---|---|---|
| `dev` | pytest, ruff, mypy | `pip install -e ".[dev]"` |
| `api` | FastAPI/uvicorn REST adapter | `pip install -e ".[api]"` |
| `mcp` | MCP server adapter | `pip install -e ".[mcp]"` |
| `docking` | RDKit, Meeko, spyrmsd | `pip install -e ".[docking]"` |

Two docking dependencies are **not** pip-installable on every platform and must
be supplied separately:

- **Open Babel** with Python bindings — `conda install -c conda-forge openbabel`.
  The `openbabel-wheel` build on PyPI lacks InChI support; prefer conda-forge.
- **AutoDock Vina** ≥ 1.2.5 — a binary from
  [the Vina releases page](https://github.com/ccsb-scripps/AutoDock-Vina/releases),
  or `conda install -c conda-forge vina`. Point `--vina` or `$VINA_EXE` at it.

## Retrieval tools

```bash
pharmtrace pubchem --name icariin
pharmtrace pubmed  --query '"icariin" AND osteoarthritis' --limit 10
pharmtrace uniprot --query 'gene:SOX9 AND organism_id:10116' --limit 5
pharmtrace pdb     --query 'rat SOX9' --limit 5
```

Output is JSON carrying `source`, `source_url`, `retrieved_at`, the exact
`query` sent, and `warnings`. From Python:

```python
from pharmtrace.tools import pubchem

result = pubchem.compound_lookup("baicalein")
print(result.data[0]["inchikey"], result.source, result.retrieved_at)
for warning in result.warnings:
    print("warning:", warning)
```

Note the organism filters above. Species-correct gene mapping is not optional:
a rat study mapped onto human identifiers will produce a clean-looking
enrichment result about the wrong organism.

## Redocking validation

The reusable piece, and the one most docking write-ups skip. Before trusting any
pose, show that your receptor preparation and search box can reproduce a pose
that is already known experimentally:

```bash
pharmtrace redock --pdb 3PTB --ligand BEN \
  --smiles 'c1ccc(cc1)C(=[NH2+])N' --vina /path/to/vina
```

Exit status is 0 only when the control passes. A symmetry-corrected heavy-atom
RMSD below 2.0 Å means this preparation reproduces the crystal pose **for this
target**. It says nothing about enrichment, nothing about selectivity, and
nothing about whether some other ligand binds.

Symmetry correction is mandatory rather than cosmetic. On benzamidine a naive
atom-order RMSD reads 3.09 Å for a pose that is actually 0.36 Å from native:
the amidine nitrogens are interchangeable, so a naive comparison punishes a
correct pose for the atom ordering the file happened to use.

**Verified reference case.** 3PTB (bovine trypsin / benzamidine), AutoDock Vina
1.2.7, exhaustiveness 16, 20 Å box on the native ligand centroid, seed 42 →
**0.36 Å**. Reproduce this before trusting the pipeline on a new target, and
record whatever number you get.

Results record box size, exhaustiveness and both random seeds, because a
redocking RMSD quoted without them cannot be checked by anyone else.

## Optional adapters

```bash
uvicorn pharmtrace.api:app --reload     # REST
python -m pharmtrace.mcp_server         # MCP
```

Both expose the same underlying functions and change none of the science. MCP
client configuration varies by host.

## Layout

```text
src/pharmtrace/
  clients/       HTTP transport
  tools/         Retrieval tools (PubChem, PubMed, UniProt, RCSB PDB)
  docking/       Redocking validation harness
  contracts.py   Shared input/output models
  provenance.py  Provenance helpers
  cli.py         Command-line interface
  api.py         FastAPI adapter (optional)
  mcp_server.py  MCP adapter (optional)
skills/          Portable agent instructions
docs/            Architecture, tool contracts, validation policy
tests/           Offline unit tests
```

## Verification status

What has actually been run, as of 2026-12-07. "Verified live" means the tool was
executed against the real endpoint and its output checked against a known
answer, not that it compiled.

| Tool | Status | Evidence |
|---|---|---|
| `pubchem` | Verified live | baicalein → CID 5281605, C15H10O5, MW 270.24, InChIKey `FXNFHKRTJBSTCS-UHFFFAOYSA-N` |
| `pubmed` | Verified live | returns PMIDs, DOIs and journal names for a term query |
| `uniprot` | Verified live | `gene:SOX9` → P48436, `SOX9_HUMAN`, 509 aa, reviewed |
| `pdb` | **Not verified live** | request shape matches RCSB Search API v2 by inspection; `search.rcsb.org` was unreachable from the sandbox used to build this release. `data.rcsb.org` and `files.rcsb.org` both responded. Treat the first live call as the test. |
| `redock` | Reference case only | 3PTB → 0.36 Å on the author's machine. Parsing logic is unit-tested; the Vina invocation is not exercised in CI. |

One bug was found and fixed in the process, and it is the kind worth naming:
PubChem retired the `CanonicalSMILES` and `IsomericSMILES` property names, and
PUG REST answers a request for a retired name with HTTP 200 and the key simply
absent. The scaffold was therefore returning `null` SMILES for every compound,
with no error anywhere. The tool now requests the current names and emits a
warning listing any property that came back empty, so a missing structure can
never again read as a compound that has none.

## Known limits

Stated plainly, because a capability summary that omits them is misleading:

- **Docking validation rests on one passing case and one instructive failure.**
  There is no decoy benchmark yet, so no enrichment factor, no AUC and no
  false-positive rate can be quoted for this setup.
- **A database hit is not pharmacology.** PubChem gives compound records;
  UniProt and RCSB results must be checked for organism, isoform, construct
  boundaries, mutations, resolution and biological assembly before use. A
  kinase-domain-only construct has no allosteric site to dock into, and blind
  docking into one will cheerfully report a pose anyway.
- **Predicted and experimental targets stay in separate columns.** Mixing them
  is the single most common way a target list becomes unpublishable.
- **Upstream services change.** Schemas shift, rate limits apply, endpoints go
  down. Failures raise rather than returning empty results that read as
  negative findings.
- **Molecular dynamics, ADMET and transcriptomics are not in this repository
  yet.** See [`docs/ROADMAP.md`](docs/ROADMAP.md).

## Contributing

See [`CONTRIBUTING.md`](CONTRIBUTING.md). The one rule worth repeating here: do
not mark a tool "validated" without documented reference cases, tests, stated
limitations and verification appropriate to its intended use. A tool that has
only been run once has been demonstrated, not validated.

## Citation

No DOI yet. [`CITATION.cff`](CITATION.cff) will carry a Zenodo DOI once a
release is archived; until then cite the repository and the commit you used.

## License

[Apache License 2.0](LICENSE). Third-party code and data keep their original
licences and attribution — see [`NOTICE`](NOTICE).
