"""Optional MCP adapter. Install with: pip install -e '.[mcp]'."""

from pharmtrace.tools import pdb, pubchem, pubmed, uniprot

try:
    from mcp.server.fastmcp import FastMCP
except ImportError as exc:  # pragma: no cover - depends on optional extra
    raise SystemExit("MCP support is optional. Install with: pip install -e '.[mcp]'") from exc

mcp = FastMCP("PharmTrace Scientific Tools")


@mcp.tool()
def pubchem_compound_lookup(name: str) -> dict:
    """Retrieve chemical identifiers and selected properties from PubChem."""
    return pubchem.compound_lookup(name).model_dump(mode="json")


@mcp.tool()
def pubmed_search(query: str, limit: int = 10) -> dict:
    """Search PubMed and return traceable bibliographic records."""
    return pubmed.search(query, limit).model_dump(mode="json")


@mcp.tool()
def uniprot_search(query: str, limit: int = 10) -> dict:
    """Search UniProt protein records using UniProt query syntax."""
    return uniprot.search(query, limit).model_dump(mode="json")


@mcp.tool()
def rcsb_pdb_search(query: str, limit: int = 10) -> dict:
    """Search RCSB PDB entry text; this is not a structure-quality assessment."""
    return pdb.search(query, limit).model_dump(mode="json")


if __name__ == "__main__":
    mcp.run()
