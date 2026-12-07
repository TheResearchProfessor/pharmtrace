import httpx
import pytest

from pharmtrace.errors import UpstreamError
from pharmtrace.tools import pdb, pubchem, pubmed, uniprot


def client_for(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_pubchem_normalizes_record_offline():
    def handler(request):
        assert "icariin" in str(request.url)
        return httpx.Response(
            200,
            json={
                "PropertyTable": {
                    "Properties": [
                        {"CID": 123, "MolecularFormula": "C33H40O15", "InChIKey": "TEST-KEY"}
                    ]
                }
            },
        )

    result = pubchem.compound_lookup("icariin", client=client_for(handler))
    assert result.data[0]["cid"] == 123
    assert result.data[0]["molecular_formula"] == "C33H40O15"
    assert result.source == "PubChem PUG REST"


def test_pubchem_requests_the_current_smiles_property_names():
    """Regression: PubChem retired CanonicalSMILES/IsomericSMILES in 2025.

    Asking for a retired name returns HTTP 200 with the key absent, so the old
    request produced null SMILES and no error. Verified against live PUG REST
    on 2026-12-07: CID 2244 yields SMILES and ConnectivitySMILES only.
    """

    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        return httpx.Response(
            200,
            json={
                "PropertyTable": {
                    "Properties": [
                        {
                            "CID": 2244,
                            "IUPACName": "2-acetyloxybenzoic acid",
                            "MolecularFormula": "C9H8O4",
                            "MolecularWeight": "180.16",
                            "SMILES": "CC(=O)OC1=CC=CC=C1C(=O)O",
                            "ConnectivitySMILES": "CC(=O)OC1=CC=CC=C1C(=O)O",
                            "InChI": (
                                "InChI=1S/C9H8O4/c1-6(10)13-8-5-3-2-4-7(8)"
                                "9(11)12/h2-5H,1H3,(H,11,12)"
                            ),
                            "InChIKey": "BSYNRYMUTXBXSQ-UHFFFAOYSA-N",
                        }
                    ]
                }
            },
        )

    result = pubchem.compound_lookup("aspirin", client=client_for(handler))

    assert "ConnectivitySMILES" in seen["url"]
    assert "CanonicalSMILES" not in seen["url"], "retired property name must not be requested"
    assert "IsomericSMILES" not in seen["url"], "retired property name must not be requested"
    assert result.data[0]["smiles"] == "CC(=O)OC1=CC=CC=C1C(=O)O"
    assert result.data[0]["inchikey"] == "BSYNRYMUTXBXSQ-UHFFFAOYSA-N"
    assert result.warnings == [], "a complete record should raise no warnings"


def test_pubchem_maps_legacy_property_names():
    """A response using the retired names still populates the fields."""

    def handler(request):
        return httpx.Response(
            200,
            json={
                "PropertyTable": {
                    "Properties": [
                        {
                            "CID": 1,
                            "IUPACName": "x",
                            "MolecularFormula": "CH4",
                            "MolecularWeight": "16",
                            "IsomericSMILES": "C",
                            "CanonicalSMILES": "C",
                            "InChI": "InChI=1S/CH4/h1H4",
                            "InChIKey": "VNWKTOKETHGBQD-UHFFFAOYSA-N",
                        }
                    ]
                }
            },
        )

    result = pubchem.compound_lookup("methane", client=client_for(handler))
    assert result.data[0]["smiles"] == "C"
    assert result.data[0]["connectivity_smiles"] == "C"
    assert result.warnings == []


def test_pubchem_flags_a_silently_missing_property():
    """A dropped property must surface as a warning, not as a null field."""

    def handler(request):
        return httpx.Response(
            200, json={"PropertyTable": {"Properties": [{"CID": 99, "MolecularFormula": "C2H6"}]}}
        )

    result = pubchem.compound_lookup("ethane", client=client_for(handler))

    assert result.data[0]["smiles"] is None
    assert any("SMILES" in w for w in result.warnings)
    assert any("renamed upstream" in w for w in result.warnings)


def test_pubmed_search_offline():
    def handler(request):
        if "esearch.fcgi" in request.url.path:
            return httpx.Response(200, json={"esearchresult": {"idlist": ["111"]}})
        return httpx.Response(
            200,
            json={
                "result": {
                    "111": {
                        "title": "Example title",
                        "pubdate": "2024",
                        "source": "Example Journal",
                        "articleids": [{"idtype": "doi", "value": "10.1000/example"}],
                    }
                }
            },
        )

    result = pubmed.search("test query", client=client_for(handler))
    assert result.data[0]["pmid"] == "111"
    assert result.data[0]["doi"] == "10.1000/example"


def test_uniprot_search_offline():
    def handler(request):
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "primaryAccession": "P12345",
                        "uniProtkbId": "TEST_HUMAN",
                        "organism": {"scientificName": "Homo sapiens", "taxonId": 9606},
                        "proteinDescription": {
                            "recommendedName": {"fullName": {"value": "Test protein"}}
                        },
                        "genes": [{"geneName": {"value": "TEST"}}],
                        "sequence": {"length": 100, "value": "M" * 100},
                        "entryType": "UniProtKB reviewed (Swiss-Prot)",
                    }
                ]
            },
        )

    result = uniprot.search("gene:TEST", client=client_for(handler))
    assert result.data[0]["accession"] == "P12345"
    assert result.data[0]["reviewed"] is True


def test_pdb_search_offline():
    def handler(request):
        assert request.method == "POST"
        return httpx.Response(200, json={"result_set": [{"identifier": "1ABC", "score": 1.2}]})

    result = pdb.search("test protein", client=client_for(handler))
    assert result.data[0]["pdb_id"] == "1ABC"


def test_external_http_error_is_not_silently_hidden(no_backoff):
    """A persistent upstream failure raises, it never returns an empty result.

    The exception type is PharmTrace's own: an httpx error escaping into calling
    code forced every adapter into a blanket `except Exception`, which could not
    tell "service down" from "bad argument".
    """
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(503, text="temporarily unavailable")

    with pytest.raises(UpstreamError) as caught:
        pubchem.compound_lookup("icariin", client=client_for(handler))

    assert caught.value.status_code in (503, None)
    assert calls["n"] > 1, "a 503 must be retried before giving up"


def test_client_error_is_not_retried(no_backoff):
    """A 400 is the caller's fault; retrying it only wastes the rate limit."""
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(400, text="bad request")

    with pytest.raises(UpstreamError):
        uniprot.search("gene:(((", client=client_for(handler))

    assert calls["n"] == 1


def test_pubmed_empty_result_is_explicit():
    def handler(request):
        return httpx.Response(200, json={"esearchresult": {"idlist": []}})

    result = pubmed.search("no matching records", client=client_for(handler))
    assert result.data == []
    assert any("No PubMed records" in warning for warning in result.warnings)
