# Tool contracts, v0.1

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

Input: `name` (non-empty string).

Output fields when available: `cid`, `iupac_name`, `molecular_formula`, `molecular_weight`, `canonical_smiles`, `isomeric_smiles`, `inchikey`.

A missing property remains null or absent; it must not be guessed. A name may resolve to multiple records. The initial implementation requests PubChem's name resolution and returns the records supplied by that endpoint; users must confirm chemical identity before downstream analysis.

## pubmed.search

Input: `query` (non-empty string), `limit` (1-100).

Output fields: `pmid`, `title`, `pubdate`, `source`, `doi` when available, and `url`.

This is a bibliographic discovery tool, not a systematic review. It does not assess study quality, extract outcomes or establish causality.

## uniprot.search

Input: `query` (non-empty UniProt query syntax), `limit` (1-100).

Output fields: `accession`, `id`, `protein_name`, `gene_names`, `organism`, `organism_id`, `reviewed`, `length`, `sequence`, `url`.

The caller must check species, isoform, sequence and annotation status.

## pdb.search

Input: `query` (non-empty text), `limit` (1-100).

Output fields: `pdb_id`, `score`, `url`.

This initial tool searches PDB entry text. It does not perform structure suitability assessment. Resolution, construct, species, mutations, ligand occupancy, biological assembly and missing residues must be evaluated separately.

## Error contract

HTTP errors, timeouts, invalid responses and schema changes raise explicit exceptions. They must not be silently returned as scientifically meaningful empty results.
