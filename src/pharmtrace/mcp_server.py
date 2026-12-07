"""Optional MCP adapter. Install with: pip install -e '.[mcp]'.

Each tool returns the same validated :class:`~pharmtrace.contracts.ToolResult`
shape the CLI prints, warnings included. The warnings are the point: a model
reading these results needs to be told that a PubMed hit list is not a
systematic review and that a docking score is not an affinity, in the same
payload as the data.
"""

from __future__ import annotations

from typing import Any

from pharmtrace import __version__
from pharmtrace.errors import PharmTraceError
from pharmtrace.tools import pdb, pubchem, pubmed, uniprot


def _load_server_class() -> type:
    """Return the MCP server class for whichever SDK major version is installed.

    The SDK renamed ``FastMCP`` to ``MCPServer`` in 2.0. A dependency of
    ``mcp>=1.0`` therefore resolved to a 2.x release in which the import below
    failed outright, so ``pip install 'pharmtrace[mcp]'`` produced an adapter
    that could not start. Both names are accepted; the decorator and ``run``
    APIs this module uses are the same in both.
    """
    try:
        from mcp.server.mcpserver import MCPServer  # SDK >= 2.0

        return MCPServer
    except ImportError:
        pass
    try:
        # SDK 1.x. Resolved dynamically because the attribute does not exist in
        # 2.x, and a static import would fail type checking against whichever
        # version happens to be installed.
        import importlib

        module = importlib.import_module("mcp.server.fastmcp")
        server_class: type = module.FastMCP
        return server_class
    except (ImportError, AttributeError) as exc:  # pragma: no cover - env dependent
        raise SystemExit(
            "MCP support is optional and the SDK was not found. Install it with:\n"
            "    pip install 'pharmtrace[mcp]'\n"
            f"(underlying import error: {exc})"
        ) from exc


mcp = _load_server_class()("PharmTrace Scientific Tools")


def _run(func, /, *args) -> dict[str, Any]:
    """Return a result, or a structured error the model can act on.

    An exception crossing the MCP boundary becomes an opaque transport error. A
    returned error object keeps the failure legible, and keeps `error` and
    `data` distinguishable so a model cannot read a failure as an empty result.
    """
    try:
        payload: dict[str, Any] = func(*args).model_dump(mode="json")
        return payload
    except PharmTraceError as exc:
        return {
            "error": type(exc).__name__,
            "message": str(exc),
            "data": [],
            "warnings": ["This call failed. Do not treat the empty result as evidence of absence."],
        }


@mcp.tool()
def pharmtrace_version() -> dict[str, str]:
    """Report the PharmTrace version backing these tools, for provenance."""
    return {"pharmtrace_version": __version__}


@mcp.tool()
def pubchem_compound_lookup(name: str) -> dict:
    """Retrieve chemical identifiers and selected properties from PubChem."""
    return _run(pubchem.compound_lookup, name)


@mcp.tool()
def pubmed_search(query: str, limit: int = 10) -> dict:
    """Search PubMed and return traceable bibliographic records.

    Relevance-ranked discovery, not a systematic search.
    """
    return _run(pubmed.search, query, limit)


@mcp.tool()
def uniprot_search(query: str, limit: int = 10) -> dict:
    """Search UniProt protein records using UniProt query syntax."""
    return _run(uniprot.search, query, limit)


@mcp.tool()
def rcsb_pdb_search(query: str, limit: int = 10) -> dict:
    """Search RCSB PDB entry text; this is not a structure-quality assessment."""
    return _run(pdb.search, query, limit)


if __name__ == "__main__":
    mcp.run()
