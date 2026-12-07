## What this changes

<!-- One or two sentences. Link the issue if there is one. -->

## Why

## Checklist

- [ ] `ruff check . && ruff format --check .`, `mypy` and `pytest` pass locally
- [ ] New or changed tests are offline (`httpx.MockTransport`), with no real network calls
- [ ] A bug fix adds a named test in `tests/test_regressions.py`; a changed limit is covered in `tests/test_security.py`
- [ ] Failures raise a `pharmtrace.errors.*` exception rather than returning an empty result
- [ ] Results keep their provenance fields and state what they do not establish in `warnings`
- [ ] `CHANGELOG.md` updated if users will notice the change
- [ ] Nothing here is described as "validated" without documented reference cases
