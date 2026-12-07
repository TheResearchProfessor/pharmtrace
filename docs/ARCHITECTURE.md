# Architecture

## Separation of concerns

1. `tools/` contains scientific operations and must not depend on an LLM.
2. `contracts.py` defines validated inputs and machine-readable outputs.
3. `clients/` handles HTTP transport and external-service interaction.
4. `cli.py`, `api.py` and `mcp_server.py` are adapters over the same tool functions.
5. `skills/` contains portable agent instructions. Skills explain how to use tools; they do not replace the executable implementation.
6. `tests/` checks software behaviour. Scientific benchmark validation is a separate requirement.

## Data flow

Researcher or agent -> CLI/API/MCP -> validated tool function -> external scientific database -> normalized result + provenance -> JSON output / project store.

## Key architectural constraints

- No model-specific business logic in scientific tools.
- No API keys in source code.
- Network calls have explicit timeouts and a descriptive user agent.
- External errors must be visible.
- Preserve source accession identifiers and source URLs.
- Store raw responses when a workflow requires an auditable snapshot; do not silently rewrite them.
- Tool outputs must include retrieval timestamps and warnings.
- Never infer experimental activity from a database record alone.

## Future extensions

- Project registry and SQLite/PostgreSQL persistence.
- Snakemake workflow execution.
- Local data cache with expiry and source version metadata.
- Docking and MD adapters with validated benchmark systems.
- R/Bioconductor workflows for transcriptomics and enrichment.
- Domain-specific skill packs for cartilage, bone, wound healing and formulation science.
