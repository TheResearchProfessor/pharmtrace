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

**Research-use.** Software tests pass — 115 offline tests, 84% coverage, clean
`ruff`, `mypy` and `pip-audit` — and that is a statement about the software, not
about the science.

Specifically not claimed:

- **Not benchmark-validated.** The redocking harness rests on one passing
  reference case (3PTB, 0.36 Å symmetry-corrected RMSD) and one instructive
  failure. There is no decoy set, so no enrichment factor, AUC or
  false-positive rate can be quoted.
- **`pdb` is not verified live.** `search.rcsb.org` was unreachable from the
  environments that built 0.1.0 and 0.2.0. The request shape matches the RCSB
  Search API v2 by inspection only.
- **The 0.2.0 changes are not verified live.** The environment that produced
  them reached none of the four services. The retry, size-limit and
  error-translation paths are tested against mock transports, which is the
  correct way to test them, but no real response has passed through the new
  code.

Moving any tool to **benchmark-validated** requires the evidence named in the
section above, recorded in the README's verification table with the parameters
used, not a green CI badge.
