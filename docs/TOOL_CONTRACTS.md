# Tool contracts, v0.2

All tools return a JSON-serializable `ToolResult`.

## Shared output

```json
{
  "tool": "pubchem.compound_lookup",
  "query": {"name": "icariin"},
  "retrieved_at": "2026-11-21T00:00:00Z",
  "source": "PubChem PUG REST",
  "source_url": "https://pubchem.ncbi.nlm.nih.gov/",
  "data": [],
  "warnings": []
}
```

`retrieved_at` is generated at execution time. `data` contains normalized records but must retain source identifiers.

## pubchem.compound_lookup

Input: `name` (non-empty string, at most 300 characters).

Output fields when available: `cid`, `iupac_name`, `molecular_formula`,
`molecular_weight`, `molecular_weight_raw`, `smiles`, `connectivity_smiles`,
`inchi`, `inchikey`, `url`.

`molecular_weight` is a float. PUG REST returns it as a JSON string
(`"180.16"`); the original string is preserved in `molecular_weight_raw`, and a
value that will not parse as a number is `null` in `molecular_weight` with a
warning naming the property. A numeric field that silently holds a string
orders lexically when sorted, which is why the coercion is part of the contract
rather than left to the caller.

`smiles` carries stereochemistry; `connectivity_smiles` does not. These are
PubChem's current property names. The previous names, `IsomericSMILES` and
`CanonicalSMILES`, were retired in 2025, and PUG REST answers a request for a
retired name with HTTP 200 and the key absent rather than with an error — so a
response using either old name is still mapped onto the right field, and any
property that came back empty is listed in `warnings`.

A missing property remains null; it must not be guessed. A name may resolve to
multiple records, which raises a warning. A name PubChem does not know yields
`data: []` with a warning, not an exception: "no such compound" is a valid
answer to a lookup.

## pubmed.search

Input: `query` (non-empty string, at most 2000 characters), `limit` (1-100).

Output fields: `pmid`, `title`, `pubdate`, `source`, `doi` when available, and `url`.

This is a bibliographic discovery tool, not a systematic review. It does not
assess study quality, extract outcomes or establish causality.

Two conditions must appear in `warnings` rather than being inferred by the
caller:

- **A query E-utilities rejected.** NCBI reports a bad field tag inside a 200
  response, so a malformed query returns zero hits and is otherwise
  indistinguishable from a well-formed query with no matches. `ERROR` and
  `warninglist` from the upstream payload are surfaced.
- **A truncated result set.** When PubMed matched more records than `limit`
  returned, the warning states both numbers. Ten relevance-ranked hits out of
  four thousand must not read as the whole literature.

## uniprot.search

Input: `query` (non-empty UniProt query syntax), `limit` (1-100).

Output fields: `accession`, `id`, `protein_name`, `gene_names`, `organism`, `organism_id`, `reviewed`, `length`, `sequence`, `url`.

The caller must check species, isoform, sequence and annotation status.

## pdb.search

Input: `query` (non-empty text), `limit` (1-100).

Output fields: `pdb_id`, `score`, `url`.

This tool searches PDB entry text. It does not perform structure suitability
assessment. Resolution, construct, species, mutations, ligand occupancy,
biological assembly and missing residues must be evaluated separately.

A query matching nothing yields `data: []` with a warning. The RCSB search
service answers 204, and in some deployments 404, for an empty result set;
both are treated as "no matches", not as a failure.

## docking.redock_validate

Input, validated by `contracts.RedockInput` before any network or filesystem
access:

| Field | Constraint |
|---|---|
| `pdb_id` | four characters, a digit then three alphanumerics (`3PTB`), or an extended ID (`pdb_00003ptb`); normalised to upper case |
| `ligand_resname` | one to five alphanumerics; normalised to upper case |
| `smiles` | restricted SMILES character class, at most 4000 characters |
| `box` | greater than 0, at most 200 Å |
| `exhaustiveness` | 1 to 1024 |
| `seed`, `embed_seed` | any integer, both recorded in the result |

The identifier patterns are a security boundary, not a convenience: `pdb_id`
reaches both a URL and a local filename, so an unconstrained value is a path
traversal. See `SECURITY.md`.

Output is a `RedockResult`, not a `ToolResult`. It carries
`symm_rmsd_angstrom`, `passed`, `threshold_angstrom`,
`vina_score_kcal_per_mol`, `box_size_angstrom`, `exhaustiveness`, `vina_seed`,
`embed_seed`, `vina_version`, `retrieved_at` and `warnings`.

Every parameter that changes the answer is recorded, because a redocking RMSD
quoted without its box size, exhaustiveness and seeds cannot be checked by
anyone else. `vina_score_kcal_per_mol` is a score, not a measured affinity, and
the contract says so in the field description.

When an entry holds several copies of the ligand, one is selected
deterministically and the choice appears in `warnings`. Pooling the copies
would centre the search box between binding sites.

## Error contract

**A failure never returns an empty result.** An empty `data` list means the
service answered and had nothing; a failure raises. Conflating the two turns a
network problem into an apparent negative finding, which is the single most
consequential way a retrieval tool can mislead.

No `httpx` exception type escapes into calling code. Every failure is one of
these, from `pharmtrace.errors`:

| Exception | Meaning | Retrying helps? |
|---|---|---|
| `InputError` | The request was rejected before any network call. Subclasses `ValueError`. | No |
| `UpstreamError` | An external service failed, was unreachable, or answered unusably. Carries `source`, `status_code` and `detail`. | Maybe |
| `NotFoundError` | The service answered and the record does not exist. Subclasses `UpstreamError`. | No |
| `ResponseTooLargeError` | A response exceeded the 32 MB ceiling and was abandoned. | No |
| `DockingDependencyError` | An optional docking dependency is absent. Subclasses `ImportError`. | No |

All subclass `PharmTraceError`, so a caller can catch everything deliberate
with one clause and still distinguish the cases.

**Transient failures are retried before they are raised.** HTTP 429 and 5xx are
retried up to three times with exponential backoff and full jitter, honouring
`Retry-After` up to 30 seconds. Any other 4xx is the caller's fault and is never
retried, because retrying it only consumes the rate limit.

### Adapter mapping

| Condition | CLI | FastAPI | MCP |
|---|---|---|---|
| Success | exit 0, JSON on stdout | 200 | result object |
| `InputError` / validation | exit 1, JSON on stderr | 422 | error object |
| `NotFoundError` | exit 1 | 404 | error object |
| `UpstreamError` | exit 1 | 502, detail logged not returned | error object |
| Unexpected | exit 1 | 500, no detail | raises |
| `redock` control failed | **exit 1**, result still printed | n/a | n/a |

A failed redocking control exits non-zero deliberately. A shell script that
treats "the pipeline ran" as "the pipeline is valid" would otherwise report
poses from a setup that cannot reproduce a known one. The failing number is
still printed: pass or fail, report the number.

The FastAPI adapter does not return upstream error bodies. An upstream body can
contain the request URL and therefore an `NCBI_API_KEY`.
