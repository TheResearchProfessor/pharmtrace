import httpx

from pharmtrace.clients.http import make_client
from pharmtrace.contracts import SearchInput, ToolResult

SEARCH_URL = "https://search.rcsb.org/rcsbsearch/v2/query"


def search(query: str, limit: int = 10, client: httpx.Client | None = None) -> ToolResult:
    request = SearchInput(query=query, limit=limit)
    owned = client is None
    http = client or make_client()
    body = {
        "query": {
            "type": "terminal",
            "service": "full_text",
            "parameters": {"value": request.query},
        },
        "return_type": "entry",
        "request_options": {
            "paginate": {"start": 0, "rows": request.limit},
            "sort": [{"sort_by": "score", "direction": "desc"}],
        },
    }
    try:
        response = http.post(SEARCH_URL, json=body)
        response.raise_for_status()
        payload = response.json()
    finally:
        if owned:
            http.close()

    records = []
    for item in payload.get("result_set", []):
        pdb_id = item.get("identifier")
        records.append(
            {
                "pdb_id": pdb_id,
                "score": item.get("score"),
                "url": f"https://www.rcsb.org/structure/{pdb_id}" if pdb_id else None,
            }
        )
    warnings = []
    if not records:
        warnings.append("No PDB entries returned. Review search terms and biological context.")
    warnings.append(
        "Search results are not structure-quality assessments. Inspect species, "
        "construct, mutations, resolution, ligands and biological assembly."
    )
    return ToolResult(
        tool="rcsb_pdb.search",
        query={"query": request.query, "limit": request.limit},
        source="RCSB Protein Data Bank Search API",
        source_url="https://www.rcsb.org/",
        data=records,
        warnings=warnings,
    )
