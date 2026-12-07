from urllib.parse import quote

import httpx

from pharmtrace.clients.http import make_client, request_json
from pharmtrace.clients.ratelimit import MinIntervalLimiter
from pharmtrace.contracts import NameLookupInput, ToolResult
from pharmtrace.errors import NotFoundError

BASE = "https://pubchem.ncbi.nlm.nih.gov/rest/pug"

# PubChem renamed its SMILES properties in 2025: the old `CanonicalSMILES`
# (connectivity only, no stereochemistry) is now `ConnectivitySMILES`, and the
# old `IsomericSMILES` (with stereochemistry) is now plain `SMILES`.
#
# This matters more than a rename usually would, because PUG REST does not
# reject an unknown property name. It returns 200 with that key simply absent,
# so asking for a retired name yields a null field and no error at all -- a
# compound record that looks complete while quietly missing its structure. The
# fix is to request the current names and to check that what came back is what
# was asked for; see `missing` below.
REQUESTED_PROPERTIES = (
    "IUPACName",
    "MolecularFormula",
    "MolecularWeight",
    "SMILES",
    "ConnectivitySMILES",
    "InChI",
    "InChIKey",
)

# Retired name -> current name, so a record from an older PubChem deployment or
# a cached response still populates the right field instead of being dropped.
LEGACY_ALIASES = {
    "IsomericSMILES": "SMILES",
    "CanonicalSMILES": "ConnectivitySMILES",
}


#: Properties PUG REST returns as JSON strings even though they are numbers.
#: `MolecularWeight` arrives as "180.16". Left as a string it silently poisons
#: any arithmetic downstream -- sorting by mass orders lexically, so 9 g/mol
#: sorts above 180 g/mol -- so it is coerced here and the failure to coerce is
#: reported rather than hidden.
NUMERIC_PROPERTIES = ("MolecularWeight",)


#: PubChem PUG REST asks for no more than 5 requests a second per user.
PUBCHEM_INTERVAL_S = 0.21

#: Shared by every PubChem call in this process.
PUBCHEM_LIMITER = MinIntervalLimiter(PUBCHEM_INTERVAL_S)


def _coerce_float(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _value(item: dict, key: str):
    """Read a property, falling back to any retired name that maps to it."""
    if key in item:
        return item[key]
    for legacy, current in LEGACY_ALIASES.items():
        if current == key and legacy in item:
            return item[legacy]
    return None


def compound_lookup(name: str, client: httpx.Client | None = None) -> ToolResult:
    request = NameLookupInput(name=name)
    owned = client is None
    http = client or make_client()
    properties = ",".join(REQUESTED_PROPERTIES)
    url = f"{BASE}/compound/name/{quote(request.name, safe='')}/property/{properties}/JSON"
    not_found = False
    payload: dict = {}
    try:
        try:
            PUBCHEM_LIMITER.wait()
            payload = request_json(http, "GET", url, source="PubChem PUG REST")
        except NotFoundError:
            # PUG REST answers 404 for a name it does not know. "No such
            # compound" is a valid answer to a lookup, not a malfunction, so it
            # becomes an empty result with a warning instead of an exception.
            not_found = True
    finally:
        if owned:
            http.close()

    records = payload.get("PropertyTable", {}).get("Properties", [])
    normalized = []
    missing: set[str] = set()
    uncoercible: set[str] = set()
    for item in records:
        for prop in REQUESTED_PROPERTIES:
            if _value(item, prop) is None:
                missing.add(prop)
        for prop in NUMERIC_PROPERTIES:
            raw = _value(item, prop)
            if raw is not None and _coerce_float(raw) is None:
                uncoercible.add(prop)
        cid = item.get("CID")
        normalized.append(
            {
                "cid": cid,
                "iupac_name": _value(item, "IUPACName"),
                "molecular_formula": _value(item, "MolecularFormula"),
                "molecular_weight": _coerce_float(_value(item, "MolecularWeight")),
                "molecular_weight_raw": _value(item, "MolecularWeight"),
                "smiles": _value(item, "SMILES"),
                "connectivity_smiles": _value(item, "ConnectivitySMILES"),
                "inchi": _value(item, "InChI"),
                "inchikey": _value(item, "InChIKey"),
                "url": f"https://pubchem.ncbi.nlm.nih.gov/compound/{cid}" if cid else None,
            }
        )

    warnings = []
    if not_found:
        warnings.append(
            f"PubChem has no compound matching the name {request.name!r}. "
            "Check the spelling, try a synonym, or search by CID or InChIKey."
        )
    elif not normalized:
        warnings.append(
            "No compound properties were returned; verify the name, synonym and chemical identity."
        )
    if len(normalized) > 1:
        warnings.append(
            "Multiple records were returned. Confirm the intended chemical entity before analysis."
        )
    if missing:
        # Surfaced rather than swallowed: a null structure field must never be
        # mistaken for a compound that genuinely has no structure.
        warnings.append(
            "PubChem returned no value for: "
            + ", ".join(sorted(missing))
            + ". PUG REST omits unrecognised property names instead of failing, so this "
            "may mean the property was renamed upstream. Do not treat these as absent data."
        )
    if uncoercible:
        warnings.append(
            "PubChem returned a non-numeric value for: "
            + ", ".join(sorted(uncoercible))
            + ". The parsed field is null and the original string is kept in the "
            "matching `_raw` field."
        )
    return ToolResult(
        tool="pubchem.compound_lookup",
        query={"name": request.name},
        source="PubChem PUG REST",
        source_url="https://pubchem.ncbi.nlm.nih.gov/",
        data=normalized,
        warnings=warnings,
    )
