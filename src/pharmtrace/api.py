"""Optional FastAPI adapter. Install with: pip install -e '.[api]'.

This adapter is a thin, read-only façade over the same tool functions the CLI
uses. Two things it deliberately does not do:

* **It does not authenticate.** Anything deployed beyond localhost needs an
  authenticating reverse proxy in front of it.
* **It does not rate-limit.** Every request here becomes a request to NCBI,
  UniProt or RCSB under *your* IP and API key, so an unprotected public
  deployment will get you throttled by them, not by this process. Put a rate
  limiter in front of it. See SECURITY.md.

Upstream error text is returned only for client-side problems. An upstream
failure yields a fixed message, because the upstream's body can contain the
request URL -- and therefore any API key in it -- and must not be echoed to an
unauthenticated caller.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, HTTPException, Query
from pydantic import ValidationError

from pharmtrace import __version__
from pharmtrace.errors import InputError, NotFoundError, UpstreamError
from pharmtrace.tools import pdb, pubchem, pubmed, uniprot

logger = logging.getLogger("pharmtrace.api")

app = FastAPI(
    title="PharmTrace API",
    version=__version__,
    description="Traceable retrieval tools for pharmaceutical research. Read-only.",
)

MAX_LIMIT = 100


def _handle(source: str, func, /, *args, **kwargs):
    """Run a tool call and translate its failures into HTTP status codes."""
    try:
        return func(*args, **kwargs).model_dump(mode="json")
    except (ValidationError, InputError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"{source} has no matching record.") from exc
    except UpstreamError as exc:
        # Logged with detail for the operator; not returned to the caller.
        logger.warning("%s upstream failure: %s (detail=%r)", source, exc, exc.detail)
        raise HTTPException(
            status_code=502, detail=f"{source} request failed. See server logs."
        ) from exc
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("%s unexpected failure", source)
        raise HTTPException(status_code=500, detail="Internal error.") from exc


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "pharmtrace", "version": __version__}


@app.get("/tools/pubchem")
def pubchem_lookup(name: str = Query(min_length=1, max_length=300)):
    return _handle("PubChem", pubchem.compound_lookup, name)


@app.get("/tools/pubmed")
def pubmed_search(
    query: str = Query(min_length=1, max_length=2000),
    limit: int = Query(default=10, ge=1, le=MAX_LIMIT),
):
    return _handle("PubMed", pubmed.search, query, limit)


@app.get("/tools/uniprot")
def uniprot_search(
    query: str = Query(min_length=1, max_length=2000),
    limit: int = Query(default=10, ge=1, le=MAX_LIMIT),
):
    return _handle("UniProt", uniprot.search, query, limit)


@app.get("/tools/pdb")
def pdb_search(
    query: str = Query(min_length=1, max_length=2000),
    limit: int = Query(default=10, ge=1, le=MAX_LIMIT),
):
    return _handle("RCSB PDB", pdb.search, query, limit)
