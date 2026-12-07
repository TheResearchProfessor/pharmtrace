"""Regression tests for defects found auditing 0.1.0.

Each test names the behaviour that was wrong and why it mattered, so a future
change that reintroduces the defect fails with an explanation rather than a
bare assertion.
"""

from __future__ import annotations

import json
import subprocess
import sys

import httpx
import pytest

from pharmtrace.docking import redock
from pharmtrace.errors import InputError
from pharmtrace.tools import pubchem, pubmed
from tests.test_docking import pdb_line


def client_for(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def het(name, chain, resseq, coord, same=True):
    """A BEN HETATM record at (coord, coord, coord), or (coord, 0, 0)."""
    y = coord if same else 0.0
    z = coord if same else 0.0
    return pdb_line("HETATM", 2, name, resname="BEN", chain=chain, resseq=resseq, x=coord, y=y, z=z)


# --------------------------------------------------------------------------
# Several copies of the same ligand in one entry
# --------------------------------------------------------------------------


def test_multiple_ligand_copies_do_not_average_the_search_box(tmp_path):
    """A multi-chain entry has one ligand copy per chain.

    0.1.0 pooled every copy's atoms. The centroid landed between the binding
    sites, so the box was centred on solvent, and lig_native.pdb held two
    copies' worth of atoms, making the RMSD step fail with a heavy-atom count
    mismatch that gave no hint of the real cause. Chain A sits at the origin and
    chain B 40 A away: pooling gives (20, 20, 20), which is in neither site.
    """
    entry = tmp_path / "TWOCHAIN.pdb"
    entry.write_text(
        "\n".join(
            [
                pdb_line("ATOM", 1, "CA", resname="GLY", x=1.0, y=1.0, z=1.0, element="C"),
                pdb_line(
                    "HETATM", 2, "C1", resname="BEN", chain="A", resseq=300, x=0.0, y=0.0, z=0.0
                ),
                pdb_line(
                    "HETATM", 3, "C2", resname="BEN", chain="A", resseq=300, x=2.0, y=2.0, z=2.0
                ),
                pdb_line(
                    "HETATM", 4, "C1", resname="BEN", chain="B", resseq=300, x=40.0, y=40.0, z=40.0
                ),
                pdb_line(
                    "HETATM", 5, "C2", resname="BEN", chain="B", resseq=300, x=42.0, y=42.0, z=42.0
                ),
            ]
        )
        + "\n"
    )

    warnings: list[str] = []
    center = redock.split_receptor_ligand(entry, "BEN", tmp_path, warnings=warnings)

    assert center == pytest.approx((1.0, 1.0, 1.0)), "one copy only; chain A is chosen"
    assert center != pytest.approx((21.0, 21.0, 21.0)), "the copies must not be averaged"

    ligand = (tmp_path / "lig_native.pdb").read_text()
    assert ligand.count("HETATM") == 2, "only one copy's atoms belong in the native pose"

    assert warnings, "silently discarding a ligand copy would be worse than the bug"
    assert "2 copies" in warnings[0]
    assert "chain A" in warnings[0]


def test_ligand_copy_selection_is_deterministic(tmp_path):
    """The same entry must always yield the same copy, or the RMSD is unreproducible."""
    lines = [pdb_line("ATOM", 1, "CA", resname="GLY", x=0.0, y=0.0, z=0.0, element="C")]
    for chain, offset in (("C", 30.0), ("A", 0.0), ("B", 15.0)):
        lines.append(
            pdb_line(
                "HETATM", 2, "C1", resname="BEN", chain=chain, resseq=1, x=offset, y=0.0, z=0.0
            )
        )
    entry = tmp_path / "THREE.pdb"
    entry.write_text("\n".join(lines) + "\n")

    centers = {
        redock.split_receptor_ligand(entry, "BEN", tmp_path / f"run{i}", warnings=[])
        for i in range(5)
    }
    assert centers == {(0.0, 0.0, 0.0)}, "chain A must win every time"


def test_a_single_ligand_copy_produces_no_warning(tmp_path):
    entry = tmp_path / "ONE.pdb"
    entry.write_text(
        "\n".join(
            [
                pdb_line("ATOM", 1, "CA", resname="GLY", x=0.0, y=0.0, z=0.0, element="C"),
                pdb_line(
                    "HETATM", 2, "C1", resname="BEN", chain="A", resseq=1, x=1.0, y=2.0, z=3.0
                ),
            ]
        )
        + "\n"
    )
    warnings: list[str] = []
    redock.split_receptor_ligand(entry, "BEN", tmp_path, warnings=warnings)
    assert warnings == []


def test_a_ligand_only_file_is_rejected_rather_than_docked_against_nothing(tmp_path):
    entry = tmp_path / "LIGONLY.pdb"
    entry.write_text(pdb_line("HETATM", 1, "C1", resname="BEN", x=0.0, y=0.0, z=0.0) + "\n")
    with pytest.raises(InputError, match="no ATOM records"):
        redock.split_receptor_ligand(entry, "BEN", tmp_path)


def test_unreadable_coordinate_columns_are_reported_not_crashed(tmp_path):
    """A non-fixed-width file used to raise a bare ValueError from float()."""
    entry = tmp_path / "BAD.pdb"
    entry.write_text(
        pdb_line("ATOM", 1, "CA", resname="GLY", element="C")
        + "\n"
        + "HETATM    2  C1  BEN A   1       not-a-number-here      1.00  0.00           C"
        + "\n"
    )
    with pytest.raises(InputError, match="coordinate columns"):
        redock.split_receptor_ligand(entry, "BEN", tmp_path)


def test_lowercase_ligand_id_matches_an_uppercase_record(tmp_path):
    """Component IDs are upper-case in the PDB; a user typing 'ben' should work."""
    entry = tmp_path / "CASE.pdb"
    entry.write_text(
        "\n".join(
            [
                pdb_line("ATOM", 1, "CA", resname="GLY", x=0.0, y=0.0, z=0.0, element="C"),
                pdb_line("HETATM", 2, "C1", resname="BEN", x=1.0, y=1.0, z=1.0),
            ]
        )
        + "\n"
    )
    assert redock.split_receptor_ligand(entry, "ben", tmp_path) == pytest.approx((1.0, 1.0, 1.0))


# --------------------------------------------------------------------------
# Numeric properties arriving as strings
# --------------------------------------------------------------------------


def test_molecular_weight_is_a_number_not_a_string():
    """PUG REST returns MolecularWeight as "180.16".

    0.1.0 passed the string through. Sorting a result set by mass then ordered
    lexically, putting 9 g/mol above 180 g/mol, and any arithmetic raised
    TypeError far from the cause.
    """

    def handler(request):
        return httpx.Response(
            200,
            json={"PropertyTable": {"Properties": [{"CID": 2244, "MolecularWeight": "180.16"}]}},
        )

    result = pubchem.compound_lookup("aspirin", client=client_for(handler))
    assert result.data[0]["molecular_weight"] == pytest.approx(180.16)
    assert isinstance(result.data[0]["molecular_weight"], float)
    assert result.data[0]["molecular_weight_raw"] == "180.16"


def test_a_non_numeric_molecular_weight_is_flagged_and_nulled():
    def handler(request):
        return httpx.Response(
            200,
            json={"PropertyTable": {"Properties": [{"CID": 1, "MolecularWeight": "n/a"}]}},
        )

    result = pubchem.compound_lookup("x", client=client_for(handler))
    assert result.data[0]["molecular_weight"] is None
    assert result.data[0]["molecular_weight_raw"] == "n/a"
    assert any("non-numeric" in w for w in result.warnings)


def test_an_unknown_compound_name_is_an_empty_result_not_an_exception(no_backoff):
    """PubChem answers 404 for a name it does not know.

    0.1.0 let raise_for_status turn that into an HTTPStatusError, so "no such
    compound" -- a perfectly good answer to a lookup -- crashed the CLI.
    """

    def handler(request):
        return httpx.Response(404, json={"Fault": {"Code": "PUGREST.NotFound"}})

    result = pubchem.compound_lookup("not-a-real-compound-xyzzy", client=client_for(handler))
    assert result.data == []
    assert any("no compound matching" in w for w in result.warnings)


# --------------------------------------------------------------------------
# PubMed reporting its own errors inside a 200
# --------------------------------------------------------------------------


def test_a_rejected_pubmed_query_is_not_reported_as_zero_hits():
    """E-utilities reports a bad query inside a 200 response.

    0.1.0 read only `idlist`, so a malformed field tag looked identical to a
    well-formed query with no matches -- which would quietly understate the
    literature in a review.
    """

    def handler(request):
        return httpx.Response(
            200,
            json={
                "esearchresult": {
                    "idlist": [],
                    "ERROR": "Field 'autor' is not a valid search field",
                }
            },
        )

    result = pubmed.search("autor:smith", client=client_for(handler))
    assert result.data == []
    assert any("NCBI reported a problem" in w for w in result.warnings)
    assert any("not a valid search field" in w for w in result.warnings)


def test_pubmed_warninglist_is_surfaced():
    def handler(request):
        if "esearch" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "esearchresult": {
                        "idlist": ["1"],
                        "count": "1",
                        "warninglist": {"phrasesnotfound": ["zzzyx"]},
                    }
                },
            )
        return httpx.Response(200, json={"result": {"1": {"title": "t"}}})

    result = pubmed.search("zzzyx", client=client_for(handler))
    assert any("phrasesnotfound" in w for w in result.warnings)


def test_a_truncated_pubmed_result_says_so():
    """Ten relevance-ranked hits out of 4000 must not read as the whole literature."""

    def handler(request):
        if "esearch" in request.url.path:
            return httpx.Response(
                200, json={"esearchresult": {"idlist": ["1", "2"], "count": "4210"}}
            )
        return httpx.Response(200, json={"result": {"1": {"title": "a"}, "2": {"title": "b"}}})

    result = pubmed.search("cancer", limit=2, client=client_for(handler))
    assert any("4210" in w and "not an exhaustive search" in w for w in result.warnings)


def test_a_complete_pubmed_result_is_not_labelled_truncated():
    def handler(request):
        if "esearch" in request.url.path:
            return httpx.Response(200, json={"esearchresult": {"idlist": ["1"], "count": "1"}})
        return httpx.Response(200, json={"result": {"1": {"title": "only hit"}}})

    result = pubmed.search("very specific", client=client_for(handler))
    assert not any("exhaustive" in w for w in result.warnings)


def test_a_long_id_list_goes_in_a_post_body():
    """A 200-PMID GET can be truncated by an intermediate proxy."""
    seen = {}

    def handler(request):
        if "esearch" in request.url.path:
            ids = [str(i) for i in range(60)]
            return httpx.Response(200, json={"esearchresult": {"idlist": ids, "count": "60"}})
        seen["method"] = request.method
        seen["has_body"] = bool(request.content)
        return httpx.Response(200, json={"result": {}})

    pubmed.search("broad query", limit=60, client=client_for(handler))
    assert seen["method"] == "POST"
    assert seen["has_body"]


def test_a_short_id_list_still_uses_get():
    seen = {}

    def handler(request):
        if "esearch" in request.url.path:
            return httpx.Response(200, json={"esearchresult": {"idlist": ["1"], "count": "1"}})
        seen["method"] = request.method
        return httpx.Response(200, json={"result": {"1": {"title": "t"}}})

    pubmed.search("narrow", client=client_for(handler))
    assert seen["method"] == "GET"


def test_api_credentials_are_sent_only_when_configured(monkeypatch):
    seen = {}

    def handler(request):
        seen.setdefault("urls", []).append(str(request.url))
        return httpx.Response(200, json={"esearchresult": {"idlist": []}})

    pubmed.search("x", client=client_for(handler))
    assert "api_key" not in seen["urls"][0]

    seen.clear()
    monkeypatch.setenv("NCBI_API_KEY", "secret-key-value")
    monkeypatch.setenv("NCBI_EMAIL", "lab@example.org")
    pubmed.search("x", client=client_for(handler))
    assert "api_key=secret-key-value" in seen["urls"][0]
    assert "lab%40example.org" in seen["urls"][0] or "lab@example.org" in seen["urls"][0]


# --------------------------------------------------------------------------
# Retry behaviour
# --------------------------------------------------------------------------


def test_a_transient_failure_is_retried_and_then_succeeds(no_backoff):
    """A single 429 during a literature search should not end the search."""
    attempts = {"n": 0}

    def handler(request):
        attempts["n"] += 1
        if attempts["n"] < 3:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200, json={"PropertyTable": {"Properties": [{"CID": 7}]}})

    result = pubchem.compound_lookup("caffeine", client=client_for(handler))
    assert result.data[0]["cid"] == 7
    assert attempts["n"] == 3


def test_a_retry_after_header_is_capped(no_backoff):
    """A hostile Retry-After must not be able to park the process."""
    from pharmtrace.clients import http as http_client

    response = httpx.Response(429, headers={"Retry-After": "99999"})
    assert http_client._retry_after_seconds(response) == http_client.MAX_RETRY_AFTER_S


def test_html_in_place_of_json_is_an_upstream_error_not_a_parse_bug(no_backoff):
    """A captive portal or proxy error page answers 200 with HTML."""
    from pharmtrace.errors import UpstreamError

    def handler(request):
        return httpx.Response(200, text="<html><body>Service Unavailable</body></html>")

    with pytest.raises(UpstreamError, match="not valid JSON"):
        pubchem.compound_lookup("aspirin", client=client_for(handler))


# --------------------------------------------------------------------------
# CLI contract
# --------------------------------------------------------------------------


def _run_cli(*args):
    return subprocess.run(
        [sys.executable, "-m", "pharmtrace.cli", *args],
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_cli_rejects_a_bad_pdb_id_without_touching_the_network():
    proc = _run_cli(
        "redock", "--pdb", "../../etc/passwd", "--ligand", "BEN", "--smiles", "c1ccccc1"
    )
    assert proc.returncode == 1
    body = json.loads(proc.stderr)
    assert body["error"] == "InputError"
    assert "Invalid PDB entry ID" in body["message"]


def test_cli_rejects_a_bad_ligand_id():
    proc = _run_cli("redock", "--pdb", "3PTB", "--ligand", "../x", "--smiles", "c1ccccc1")
    assert proc.returncode == 1
    assert json.loads(proc.stderr)["error"] == "InputError"


def test_cli_rejects_a_smiles_with_a_newline():
    proc = _run_cli("redock", "--pdb", "3PTB", "--ligand", "BEN", "--smiles", "CCO\nHETATM")
    assert proc.returncode == 1
    assert json.loads(proc.stderr)["error"] == "InputError"


def test_cli_errors_are_machine_readable_on_stderr_and_stdout_stays_clean():
    proc = _run_cli("pubchem", "--name", "   ")
    assert proc.returncode == 1
    assert proc.stdout == "", "a failure must not put anything on stdout"
    json.loads(proc.stderr)  # must parse


def test_cli_rejects_an_out_of_range_limit():
    proc = _run_cli("pubmed", "--query", "x", "--limit", "9999")
    assert proc.returncode == 1


def test_cli_help_lists_every_command():
    proc = _run_cli("--help")
    assert proc.returncode == 0
    for command in ("pubchem", "pubmed", "uniprot", "pdb", "redock"):
        assert command in proc.stdout
