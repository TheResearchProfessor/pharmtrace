# Validation policy

Software tests and scientific validation are distinct.

## Minimum software checks
- Input validation and boundary tests.
- Offline unit tests with controlled external-service responses.
- Error, timeout and malformed-response tests.
- Stable output schema tests.
- Regression tests for previously fixed defects.

## Scientific validation before stronger claims
- Compare outputs against independently curated reference cases.
- Document database and software versions.
- Check species, identifiers, sequence and structure provenance.
- Use positive/negative controls where applicable.
- Report sensitivity to parameters and assumptions.
- Obtain independent review for critical analyses.

## Release labels
- Prototype: under active development.
- Research-use: basic functionality and software tests passed; scientific validation incomplete.
- Benchmark-validated: passed documented, domain-appropriate reference benchmarks.
- Publication-ready for a defined use case: independent validation and limitations documented for that specific use case.

A passing test suite alone never makes a scientific module publication-ready.

## Current label, as of 0.2.0

**Research-use.** Software tests pass — 125 offline tests, 85% coverage, clean
`ruff`, `mypy` and `pip-audit` — and that is a statement about the software, not
about the science.

Specifically not claimed:

- **Not benchmark-validated.** The redocking harness rests on one passing
  reference case (3PTB, 0.36 Å symmetry-corrected RMSD) and one instructive
  failure. There is no decoy set, so no enrichment factor, AUC or
  false-positive rate can be quoted.
- **`uniprot` is not verified live on 0.2.0.** It returned correct data from a
  non-CI network on 0.1.0, but `rest.uniprot.org` times out from GitHub Actions
  runners, so the CI smoke job has never passed for it. `pubchem`, `pubmed` and
  `pdb` are verified live on 0.2.0 by that job; see the README's verification
  table for the evidence.
- **Some failure paths are tested only against mock transports.** The response
  size ceiling, the redirect cap and `Retry-After` handling have not been
  exercised by any live run, which is the correct way to test them, since
  provoking them against a real service needs a hostile server or an outage.

Moving any tool to **benchmark-validated** requires the evidence named in the
section above, recorded in the README's verification table with the parameters
used, not a green CI badge.
