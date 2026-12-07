import os

import httpx

from pharmtrace.clients.http import make_client
from pharmtrace.contracts import SearchInput, ToolResult

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"


def search(query: str, limit: int = 10, client: httpx.Client | None = None) -> ToolResult:
    request = SearchInput(query=query, limit=limit)
    owned = client is None
    http = client or make_client()
    common = {"retmode": "json", "tool": "PharmTrace"}
    email = os.getenv("NCBI_EMAIL")
    api_key = os.getenv("NCBI_API_KEY")
    if email:
        common["email"] = email
    if api_key:
        common["api_key"] = api_key
    try:
        search_response = http.get(
            f"{EUTILS}/esearch.fcgi",
            params={
                **common,
                "db": "pubmed",
                "term": request.query,
                "retmax": request.limit,
                "sort": "relevance",
            },
        )
        search_response.raise_for_status()
        search_payload = search_response.json()
        ids = search_payload.get("esearchresult", {}).get("idlist", [])
        records = []
        if ids:
            summary_response = http.get(
                f"{EUTILS}/esummary.fcgi",
                params={**common, "db": "pubmed", "id": ",".join(ids)},
            )
            summary_response.raise_for_status()
            summary = summary_response.json().get("result", {})
            for pmid in ids:
                item = summary.get(pmid, {})
                article_ids = item.get("articleids", [])
                doi = next((x.get("value") for x in article_ids if x.get("idtype") == "doi"), None)
                records.append(
                    {
                        "pmid": pmid,
                        "title": item.get("title"),
                        "pubdate": item.get("pubdate"),
                        "source": item.get("fulljournalname") or item.get("source"),
                        "doi": doi,
                        "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                    }
                )
    finally:
        if owned:
            http.close()

    warnings = []
    if not ids:
        warnings.append(
            "No PubMed records matched this query. Review query syntax and search scope."
        )
    warnings.append(
        "Bibliographic discovery only: records have not been screened or "
        "appraised for evidence quality."
    )
    return ToolResult(
        tool="pubmed.search",
        query={"query": request.query, "limit": request.limit},
        source="NCBI PubMed E-utilities",
        source_url="https://pubmed.ncbi.nlm.nih.gov/",
        data=records,
        warnings=warnings,
    )
