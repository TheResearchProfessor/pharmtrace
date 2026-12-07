# Architecture

## Separation of concerns

1. `tools/` contains scientific operations and must not depend on an LLM.
2. `contracts.py` defines validated inputs and machine-readable outputs, and
   owns the identifier and path-containment validators that other modules call
   before anything reaches a URL or a filename.
3. `errors.py` defines the exception types. No transport library's exception
   type crosses a module boundary, so a caller can tell "the service is down"
   from "your argument is wrong" without string matching.
4. `clients/` handles HTTP transport, retries, response size limits and
   external-service interaction.
5. `cli.py`, `api.py` and `mcp_server.py` are adapters over the same tool
   functions. An adapter translates errors and shapes output; it holds no
   scientific logic, so the three cannot drift apart scientifically.
6. `skills/` contains portable agent instructions. Skills explain how to use tools; they do not replace the executable implementation.
7. `tests/` checks software behaviour. Scientific benchmark validation is a separate requirement.

## Data flow

Researcher or agent -> CLI/API/MCP -> validated tool function -> external scientific database -> normalized result + provenance -> JSON output / project store.

## Key architectural constraints

- No model-specific business logic in scientific tools.
- No API keys in source code.
- Network calls have explicit timeouts, bounded redirects, a response size
  ceiling and a descriptive user agent.
- Any value that reaches a filesystem path or a URL is validated against an
  allow-list pattern first, and the resulting path is re-checked to be inside
  the working directory. The second check is redundant while the first holds,
  and exists so that a future caller who skips the first does not reintroduce a
  traversal.
- Heavy optional dependencies are imported lazily inside functions, so the core
  package imports with only `httpx` and `pydantic` present. A test asserts this.
- Every optional dependency carries an upper version bound, loose enough not to
  block a security patch.
- External errors must be visible. A failure never returns an empty result.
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
