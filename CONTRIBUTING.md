# Contributing

1. Open an issue describing the scientific use case and expected inputs/outputs.
2. Identify the external data source, its terms, API policy and citation requirements.
3. Implement the scientific operation independently of any LLM adapter.
4. Add input validation, typed output contracts and provenance fields.
5. Add offline unit tests using mocked HTTP responses.
6. Add reference/benchmark tests where scientific correctness can be independently assessed.
7. Document limitations, failure modes and interpretation boundaries.
8. Run `pytest` and `ruff check .` before submitting a pull request.

Do not commit credentials, API keys, patient data, unpublished confidential data or large raw datasets.
Do not label a tool publication-ready solely because its unit tests pass.
