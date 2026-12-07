"""Optional FastAPI adapter. Install with: pip install -e '.[api]'."""

from fastapi import FastAPI, HTTPException
from pydantic import ValidationError

from pharmtrace.tools import pdb, pubchem, pubmed, uniprot

app = FastAPI(title="PharmTrace API", version="0.1.0")


@app.get("/health")
def health():
    return {"status": "ok", "service": "pharmtrace", "version": "0.1.0"}


@app.get("/tools/pubchem")
def pubchem_lookup(name: str):
    try:
        return pubchem.compound_lookup(name).model_dump(mode="json")
    except (ValidationError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"PubChem request failed: {exc}") from exc


@app.get("/tools/pubmed")
def pubmed_search(query: str, limit: int = 10):
    try:
        return pubmed.search(query, limit).model_dump(mode="json")
    except (ValidationError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"PubMed request failed: {exc}") from exc


@app.get("/tools/uniprot")
def uniprot_search(query: str, limit: int = 10):
    try:
        return uniprot.search(query, limit).model_dump(mode="json")
    except (ValidationError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"UniProt request failed: {exc}") from exc


@app.get("/tools/pdb")
def pdb_search(query: str, limit: int = 10):
    try:
        return pdb.search(query, limit).model_dump(mode="json")
    except (ValidationError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"RCSB PDB request failed: {exc}") from exc
