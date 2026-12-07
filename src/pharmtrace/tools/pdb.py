import httpx

from pharmtrace.clients.http import make_client, request_json
from pharmtrace.contracts import SearchInput, ToolResult
from pharmtrace.errors import NotFoundError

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
    not_found = False
    payload: dict = {}
    try:
        try:
            payload = request_json(
                http,
                "POST",
                SEARCH_URL,
                source="RCSB PDB Search API",
                json_body=body,
                # The RCSB search service answers 204 No Content, and in some
                # deployments 404, for a query that simply matched nothing. That
                # is an empty result set, not an error.
                not_found_statuses=(204, 404),
            )
        except NotFoundError:
            not_found = True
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
        warnings.append(
            "No PDB entries matched this query. Review search terms and biological context."
            if not_found
            else "No PDB entries returned. Review search terms and biological context."
        )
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
