"""PubMed bibliographic search via NCBI E-utilities.

Two requests are needed per search -- ``esearch`` for the PMIDs, ``esummary``
for the records -- and both count against NCBI's rate limit: three requests a
second without an API key, ten with one. Supplying ``NCBI_EMAIL`` and
``NCBI_API_KEY`` is optional but NCBI asks for the former and will throttle or
block anonymous heavy use.

Calls are paced client-side to stay under that limit (see
:mod:`pharmtrace.clients.ratelimit`), and a missing ``NCBI_EMAIL`` is logged once
per process, because without it NCBI has no way to contact the user before
blocking an address.
"""

from __future__ import annotations

import logging
import os
import threading
from typing import Any

import httpx

from pharmtrace.clients.http import make_client, request_json
from pharmtrace.clients.ratelimit import MinIntervalLimiter
from pharmtrace.contracts import SearchInput, ToolResult

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

#: Above this many PMIDs the id list goes in a POST body. NCBI documents a
#: limit of roughly 200 ids for a GET and recommends POST beyond it; a long
#: query string can also be silently truncated by an intermediate proxy.
POST_ID_THRESHOLD = 50

logger = logging.getLogger(__name__)

#: Seconds between E-utilities requests. NCBI allows 3/s without an API key and
#: 10/s with one; the small margin keeps clock jitter from tipping a burst over.
NCBI_INTERVAL_NO_KEY_S = 0.34
NCBI_INTERVAL_WITH_KEY_S = 0.11


def _ncbi_interval() -> float:
    if os.getenv("NCBI_API_KEY"):
        return NCBI_INTERVAL_WITH_KEY_S
    return NCBI_INTERVAL_NO_KEY_S


#: Shared by every PubMed call in this process.
NCBI_LIMITER = MinIntervalLimiter(_ncbi_interval)

_email_notice_lock = threading.Lock()
_email_notice_given = False


def _notice_missing_email() -> None:
    """Log once per process that NCBI_EMAIL is unset.

    A log record rather than a ``ToolResult`` warning: result warnings state what
    the data does not establish, and a missing contact address says nothing
    about the records returned.
    """
    global _email_notice_given
    if os.getenv("NCBI_EMAIL"):
        return
    with _email_notice_lock:
        if _email_notice_given:
            return
        _email_notice_given = True
    logger.warning(
        "NCBI_EMAIL is not set. NCBI asks E-utilities users to supply a contact "
        "email so it can reach them before blocking heavy use; set NCBI_EMAIL "
        "(and NCBI_API_KEY for sustained use)."
    )


def _common_params() -> dict[str, Any]:
    """Identification parameters NCBI asks every client to send."""
    params: dict[str, Any] = {"retmode": "json", "tool": "PharmTrace"}
    email = os.getenv("NCBI_EMAIL")
    api_key = os.getenv("NCBI_API_KEY")
    if email:
        params["email"] = email
    if api_key:
        params["api_key"] = api_key
    return params


def _doi_for(item: dict[str, Any]) -> str | None:
    for entry in item.get("articleids", []) or []:
        if isinstance(entry, dict) and entry.get("idtype") == "doi":
            value = entry.get("value")
            return str(value) if value else None
    return None


def search(query: str, limit: int = 10, client: httpx.Client | None = None) -> ToolResult:
    request = SearchInput(query=query, limit=limit)
    owned = client is None
    http = client or make_client()
    common = _common_params()
    source = "NCBI PubMed E-utilities"
    _notice_missing_email()

    upstream_errors: list[str] = []
    ids: list[str] = []
    records: list[dict[str, Any]] = []
    total_available: Any = None

    try:
        NCBI_LIMITER.wait()
        search_payload = request_json(
            http,
            "GET",
            f"{EUTILS}/esearch.fcgi",
            source=source,
            params={
                **common,
                "db": "pubmed",
                "term": request.query,
                "retmax": request.limit,
                "sort": "relevance",
            },
        )
        result = search_payload.get("esearchresult", {}) or {}

        # E-utilities reports a rejected query inside a 200 response. Without
        # this, a malformed field tag returns zero hits and looks exactly like a
        # well-formed query with no matches -- which would quietly understate
        # the literature.
        for key in ("ERROR", "error"):
            if result.get(key):
                upstream_errors.append(str(result[key]))
        warning_block = result.get("warninglist") or {}
        for field in ("phrasesnotfound", "fieldsnotfound", "quotedphrasesnotfound"):
            items = warning_block.get(field) or []
            if items:
                upstream_errors.append(f"{field}: {', '.join(str(i) for i in items)}")

        ids = [str(i) for i in (result.get("idlist") or [])]
        total_available = result.get("count")

        if ids:
            id_param = ",".join(ids)
            NCBI_LIMITER.wait()
            if len(ids) > POST_ID_THRESHOLD:
                summary_payload = request_json(
                    http,
                    "POST",
                    f"{EUTILS}/esummary.fcgi",
                    source=source,
                    data={**common, "db": "pubmed", "id": id_param},
                )
            else:
                summary_payload = request_json(
                    http,
                    "GET",
                    f"{EUTILS}/esummary.fcgi",
                    source=source,
                    params={**common, "db": "pubmed", "id": id_param},
                )
            summary = summary_payload.get("result", {}) or {}
            for pmid in ids:
                item = summary.get(pmid) or {}
                if item.get("error"):
                    upstream_errors.append(f"PMID {pmid}: {item['error']}")
                records.append(
                    {
                        "pmid": pmid,
                        "title": item.get("title"),
                        "pubdate": item.get("pubdate"),
                        "source": item.get("fulljournalname") or item.get("source"),
                        "doi": _doi_for(item),
                        "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                    }
                )
    finally:
        if owned:
            http.close()

    warnings: list[str] = []
    if upstream_errors:
        warnings.append(
            "NCBI reported a problem with this query, so the result set may be "
            "incomplete or empty for the wrong reason: " + "; ".join(upstream_errors)
        )
    if not ids:
        warnings.append(
            "No PubMed records matched this query. Review query syntax and search scope."
        )
    else:
        try:
            available = int(total_available)
        except (TypeError, ValueError):
            available = None
        if available is not None and available > len(ids):
            # A truncated result set presented without saying so invites a
            # reader to treat ten relevance-ranked hits as the whole literature.
            warnings.append(
                f"PubMed matched {available} records and this result contains the "
                f"first {len(ids)} by relevance. It is not an exhaustive search "
                "and must not be described as a systematic one."
            )
    warnings.append(
        "Bibliographic discovery only: records have not been screened or "
        "appraised for evidence quality."
    )
    return ToolResult(
        tool="pubmed.search",
        query={"query": request.query, "limit": request.limit},
        source=source,
        source_url="https://pubmed.ncbi.nlm.nih.gov/",
        data=records,
        warnings=warnings,
    )
