import httpx

from pharmtrace.clients.http import make_client, request_json
from pharmtrace.contracts import SearchInput, ToolResult

BASE = "https://rest.uniprot.org/uniprotkb/search"


def search(query: str, limit: int = 10, client: httpx.Client | None = None) -> ToolResult:
    request = SearchInput(query=query, limit=limit)
    owned = client is None
    http = client or make_client()
    try:
        payload = request_json(
            http,
            "GET",
            BASE,
            source="UniProt REST API",
            params={"query": request.query, "format": "json", "size": request.limit},
            # UniProt answers 400 with a message naming the offending field when
            # the query syntax is wrong, which is worth surfacing verbatim; it
            # is not a "not found" condition.
            not_found_statuses=(),
        )
    finally:
        if owned:
            http.close()

    records = []
    for item in payload.get("results", []):
        organism = item.get("organism", {})
        protein = item.get("proteinDescription", {})
        recommended = protein.get("recommendedName", {}).get("fullName", {}).get("value")
        if not recommended:
            submission = protein.get("submissionNames", [])
            recommended = submission[0].get("fullName", {}).get("value") if submission else None
        genes = [
            g.get("geneName", {}).get("value") for g in item.get("genes", []) if g.get("geneName")
        ]
        records.append(
            {
                "accession": item.get("primaryAccession"),
                "id": item.get("uniProtkbId"),
                "protein_name": recommended,
                "gene_names": genes,
                "organism": organism.get("scientificName"),
                "organism_id": organism.get("taxonId"),
                "reviewed": item.get("entryType") == "UniProtKB reviewed (Swiss-Prot)",
                "length": item.get("sequence", {}).get("length"),
                "sequence": item.get("sequence", {}).get("value"),
                "url": f"https://www.uniprot.org/uniprotkb/{item.get('primaryAccession')}"
                if item.get("primaryAccession")
                else None,
            }
        )
    warnings = []
    if not records:
        warnings.append("No UniProt records returned. Check query syntax and organism filters.")
    warnings.append(
        "Verify organism, isoform, sequence and reviewed status before "
        "downstream structural analysis."
    )
    return ToolResult(
        tool="uniprot.search",
        query={"query": request.query, "limit": request.limit},
        source="UniProt REST API",
        source_url="https://www.uniprot.org/",
        data=records,
        warnings=warnings,
    )
