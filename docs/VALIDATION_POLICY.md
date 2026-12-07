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
