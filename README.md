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
- Not medical advice. Nothing it returns is guidance on diagnosing, treating or
  dosing any person; it is for research use only.
- Not an affinity predictor. A docking score is not a measured affinity, and
  this codebase will not let you print one as though it were.
- Not a substitute for a systematic review. PubMed search is discovery, not
  evidence appraisal.

## Install

Python 3.11 or later. The core package depends only on `httpx` and `pydantic`,
installs in a few seconds, and needs no account, no API key and no
configuration.

### Just use the retrieval tools

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
python -m pip install git+https://github.com/TheResearchProfessor/pharmtrace.git

pharmtrace pubchem --name aspirin
```

That is the whole setup. If it printed JSON with a `retrieved_at` timestamp,
you are done.

### Work on the code

```bash
git clone https://github.com/TheResearchProfessor/pharmtrace.git
cd pharmtrace
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
pytest                             # ~125 tests, all offline, a few seconds
ruff check . && mypy               # lint and type check
```

The test suite never touches the network: every external service is replaced
with a mock transport. A red run means this code broke, not that NCBI was slow.

### Optional extras

Everything heavier is opt-in, so nothing you do not use can break your install:

| Extra | Adds | Install |
|---|---|---|
| `dev` | pytest, ruff, mypy, pip-audit | `pip install -e ".[dev]"` |
| `api` | FastAPI/uvicorn REST adapter | `pip install -e ".[api]"` |
| `mcp` | MCP server adapter (SDK 1.x or 2.x) | `pip install -e ".[mcp]"` |
| `docking` | RDKit, Meeko, spyrmsd, numpy | `pip install -e ".[docking]"` |

### Configuration

All optional. PharmTrace works with none of it set.

| Variable | Effect |
|---|---|
| `NCBI_EMAIL` | Identifies you to NCBI E-utilities, as NCBI asks. If unset, PubMed searches log a one-time reminder |
| `NCBI_API_KEY` | Raises the NCBI rate limit from 3 to 10 requests/second |
| `PHARMTRACE_USER_AGENT` | Overrides the client identification string |
| `VINA_EXE` | Default path to the AutoDock Vina binary |

PharmTrace paces its own requests to stay under NCBI's limit (3 a second, or
10 with `NCBI_API_KEY`) and PubChem's (5 a second). The pacing is per process:
if you run several in parallel, keeping their total under the limit is up to you.

Copy `.env.example` to `.env` and fill in what you want; `.env` is git-ignored.
Nothing is read from `.env` automatically — export the variables, or use your
own loader. See [`SECURITY.md`](SECURITY.md) for how these values are handled.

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
client configuration varies by host; the MCP adapter works with SDK 1.x and 2.x.

The REST adapter is read-only, binds to localhost by default under the command
above, and has no authentication or rate limiting of its own — see
[`SECURITY.md`](SECURITY.md) before exposing it.

## Layout

```text
src/pharmtrace/
  clients/       HTTP transport and request pacing
  tools/         Retrieval tools (PubChem, PubMed, UniProt, RCSB PDB)
  docking/       Redocking validation harness
  contracts.py   Shared input/output models and input validation
  errors.py      Exception types (InputError, UpstreamError, NotFoundError)
  provenance.py  Provenance helpers
  cli.py         Command-line interface
  api.py         FastAPI adapter (optional)
  mcp_server.py  MCP adapter (optional)
skills/          Portable agent instructions
docs/            Architecture, tool contracts, validation policy
tests/           Offline unit tests
  test_security.py     Input-validation and resource-limit boundaries
  test_regressions.py  One test per defect found auditing 0.1.0
```

## Verification status

What has actually been run, as of 2026-12-07. "Verified live" means the tool was
executed against the real endpoint and its output checked against a known
answer, not that it compiled. This table is deliberately pessimistic: a tool
whose live behaviour nobody has checked is listed as unchecked.

| Tool | Status | Evidence |
|---|---|---|
| `pubchem` | **Verified live on 0.2.0** | aspirin → CID 2244, C9H8O4, `molecular_weight: 180.16` as a float with `molecular_weight_raw: "180.16"`, both SMILES fields populated, InChIKey `BSYNRYMUTXBXSQ-UHFFFAOYSA-N`, no warnings. CI run of 2026-12-07. |
| `pubmed` | **Verified live on 0.2.0** | returns PMIDs, DOIs and journal names for a term query. CI run of 2026-12-07. |
| `pdb` | **Verified live on 0.2.0** | `trypsin` → 2BDI (score 1.0), 1EPT (0.999), with the structure-quality warning attached. This was unverified in 0.1.0 because `search.rcsb.org` was unreachable from that build environment; the request shape was correct. CI run of 2026-12-07. |
| `uniprot` | Verified live on 0.1.0; **unreachable from GitHub runners** | `gene:SOX9` → P48436, `SOX9_HUMAN`, 509 aa, reviewed, from a non-CI network. From GitHub Actions, `rest.uniprot.org` returns `ConnectTimeout` reproducibly — two runs, eight connection attempts — while the other three services answer from the same runner. See *A note on the UniProt smoke failure* below. |
| `redock` | Reference case only | 3PTB → 0.36 Å on the author's machine. Parsing, validation, box placement and Vina argument construction are unit-tested; the Vina binary itself is not exercised in CI. |

The 0.2.0 code paths exercised live by the CI smoke job include the numeric
coercion of `MolecularWeight`, the current PubChem SMILES property names, and
the error-translation path — the UniProt failure surfaced as a clean
`UpstreamError` with a readable message after four attempts, rather than an
`httpx` traceback, which is exactly the designed behaviour.

Not covered by any live run: the response size ceiling, the redirect cap and
`Retry-After` handling. Those are tested against mock transports, which is the
correct way to test them, since provoking them against a real service means
either a hostile server or waiting for an outage.

### A note on the UniProt smoke failure

**The smoke job is expected to be red on `uniprot` and green on the other
three.** This is documented rather than hidden, because a job that is quietly
allowed to fail trains everyone to ignore it.

What is known: `rest.uniprot.org` times out at the TCP connect stage from
GitHub Actions runners, reproducibly, while PubChem, NCBI and RCSB all answer
from the same runner in the same job. The tool itself returned correct data from
a different network during the 0.1.0 verification. So this is a network path
between GitHub's runners and UniProt — plausibly IPv6 egress on the runner, or
UniProt not answering those IP ranges — and not a defect in this code.

What is *not* known: which of those it is. Diagnosing it would mean adding
network probes to CI, which has not been done. If you run `pharmtrace uniprot`
from your own machine and it works, that confirms the reading above. If it does
not, that is a real bug and worth an issue.

### Bugs found by auditing, and worth naming

- **PubChem retired `CanonicalSMILES` and `IsomericSMILES`**, and PUG REST
  answers a request for a retired name with HTTP 200 and the key simply absent.
  The 0.1.0 scaffold therefore returned `null` SMILES for every compound with no
  error anywhere. Fixed in 0.1.0: current names are requested and any property
  that came back empty is listed in a warning.
- **A PDB entry ID went straight into a filesystem path.** `--pdb
  ../../../../tmp/pwned` wrote the downloaded file outside the working
  directory. Fixed in 0.2.0 with pattern validation and a path-containment
  check.
- **Several copies of the same ligand were pooled.** Most multi-chain entries
  hold one ligand copy per chain; averaging their coordinates centres the search
  box on solvent between the sites, and the native-pose file then holds two
  copies' worth of atoms, so the RMSD step fails with a heavy-atom count
  mismatch that gives no hint of the real cause. Fixed in 0.2.0: one copy is
  chosen deterministically and the choice is reported in `warnings`.
- **`MolecularWeight` arrives from PUG REST as a string.** Sorting a result set
  by mass ordered it lexically, putting 9 g/mol above 180 g/mol. Fixed in 0.2.0.
- **A rejected PubMed query looked like zero hits.** E-utilities reports a bad
  field tag inside a 200 response, which 0.1.0 never read, so a typo in a query
  silently understated the literature. Fixed in 0.2.0.
- **`mcp>=1.0` resolved to the 2.x SDK**, in which `FastMCP` no longer exists,
  so `pip install 'pharmtrace[mcp]'` produced an adapter that could not start.
  Fixed in 0.2.0: both SDK majors work and every optional dependency now has an
  upper bound.
- **`PHARMTRACE_USER_AGENT` was documented but never read.** Fixed in 0.2.0.

## Security

See [`SECURITY.md`](SECURITY.md) for the threat model, what is and is not
defended against, and how to report a vulnerability.

Two points deserve repeating here:

- **The REST adapter does not authenticate or rate-limit.** Every request to it
  becomes a request to NCBI, UniProt or RCSB from your IP and under your API
  key. It is for localhost and private networks; put an authenticating reverse
  proxy in front of anything else.
- **Queries are disclosures.** A compound name, sequence or target sent to a
  public database is recorded in that service's logs. For unpublished chemistry
  or a confidential target, that is a disclosure event, and no setting here
  changes it.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `InputError: Invalid PDB entry ID` | IDs are four characters, a digit then three alphanumerics (`3PTB`). Extended IDs (`pdb_00003ptb`) also work. |
| `InputError: AutoDock Vina was not found` | Vina is not a pip package. Install it, then pass `--vina /path/to/vina` or set `VINA_EXE`. |
| `DockingDependencyError` | `pip install -e ".[docking]"`, and install Open Babel from conda-forge separately. |
| `UpstreamError: ... was unreachable after 4 attempts` | Network, proxy or DNS. Transient failures are already retried with backoff, so this means it stayed down. |
| `UpstreamError: ... returned a body that is not valid JSON` | Usually a captive portal or corporate proxy answering with an HTML page. |
| `ResponseTooLargeError` | A response exceeded 32 MB. Lower `--limit`; if a legitimate response is genuinely larger, raise `clients.http.MAX_RESPONSE_BYTES`. |
| Warning about several ligand copies | Expected on multi-chain entries. One copy was used; run one control per copy if they differ. |
| HTTP 429 from NCBI | Set `NCBI_API_KEY` to raise the limit from 3 to 10 requests/second. |
| `pip install 'pharmtrace[mcp]'` then an import error | Fixed in 0.2.0. Upgrade, or pin `mcp<2`. |
| The CI smoke job is red on `uniprot` | Known and expected from GitHub runners — see *A note on the UniProt smoke failure*. The other three services pass. |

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
