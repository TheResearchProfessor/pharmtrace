# Contributing

Contributions are welcome from anyone, at any scale — a one-line fix to a
warning message is as useful here as a new tool.

## The scientific bar

1. Open an issue describing the scientific use case and expected inputs/outputs.
2. Identify the external data source, its terms, API policy and citation requirements.
3. Implement the scientific operation independently of any LLM adapter.
4. Add input validation, typed output contracts and provenance fields.
5. Add offline unit tests using mocked HTTP responses.
6. Add reference/benchmark tests where scientific correctness can be independently assessed.
7. Document limitations, failure modes and interpretation boundaries.

Do not label a tool publication-ready solely because its unit tests pass.
Do not mark a tool "validated" without documented reference cases, tests,
stated limitations and verification appropriate to its intended use. A tool that
has only been run once has been demonstrated, not validated.

## Before opening a pull request

```bash
python -m pip install -e ".[dev]"
ruff check . && ruff format --check .
mypy
pytest
```

CI runs the same four on Python 3.11, 3.12 and 3.13, plus `pip-audit`, a build
check and a wheel-install check.

## House rules for tests

- **The suite is offline.** Every external service is replaced with an
  `httpx.MockTransport`. A test that makes a real network call will be asked to
  change, because a suite that fails when NCBI is slow stops being run.
- **A test for a bug names the bug.** `tests/test_regressions.py` has one test
  per defect, each with a docstring explaining what was wrong and why it
  mattered. A future change that reintroduces it then fails with an
  explanation rather than a bare assertion.
- **A test for a boundary goes in `tests/test_security.py`**, so that loosening
  a limit shows up as a security regression rather than a general failure.

## Security

Report vulnerabilities privately — see [`SECURITY.md`](SECURITY.md). Do not open
a public issue for anything exploitable.

Do not commit credentials, API keys, patient data, unpublished confidential data
or large raw datasets. `.env` is git-ignored; verify with
`git check-ignore -v .env`.
