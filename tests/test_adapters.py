"""Tests for the CLI, FastAPI and MCP adapters.

The three adapters exist so the same validated tool functions can be driven
from a shell, a web request and a model. What matters is that all three
translate the *same* failure into something appropriate for their caller: a
non-zero exit code, an HTTP status, and a structured error object respectively.
"""

from __future__ import annotations

import json

import httpx
import pytest

from pharmtrace import __version__, cli
from pharmtrace.errors import NotFoundError, UpstreamError


def _mock(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


# --------------------------------------------------------------------------
# CLI, driven in process so the branches are measured
# --------------------------------------------------------------------------


def test_cli_prints_valid_json_on_success(capsys, monkeypatch):
    def fake_lookup(name, client=None):
        from pharmtrace.contracts import ToolResult

        return ToolResult(
            tool="pubchem.compound_lookup",
            query={"name": name},
            source="PubChem PUG REST",
            source_url="https://pubchem.ncbi.nlm.nih.gov/",
            data=[{"cid": 2244}],
            warnings=[],
        )

    monkeypatch.setattr("pharmtrace.tools.pubchem.compound_lookup", fake_lookup)
    cli.main(["pubchem", "--name", "aspirin"])
    body = json.loads(capsys.readouterr().out)
    assert body["data"][0]["cid"] == 2244
    assert body["tool"] == "pubchem.compound_lookup"
    assert "retrieved_at" in body, "provenance must survive serialisation"


def test_cli_exits_nonzero_and_writes_json_to_stderr_on_upstream_failure(capsys, monkeypatch):
    def boom(query, limit, client=None):
        raise UpstreamError("NCBI is down", source="PubMed", detail="503 from gateway")

    monkeypatch.setattr("pharmtrace.tools.pubmed.search", boom)
    with pytest.raises(SystemExit) as caught:
        cli.main(["pubmed", "--query", "x"])
    assert caught.value.code == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    body = json.loads(captured.err)
    assert body["error"] == "UpstreamError"
    assert body["upstream_detail"] == "503 from gateway"


def test_cli_reports_an_unexpected_error_without_a_traceback(capsys, monkeypatch):
    def boom(query, limit, client=None):
        raise RuntimeError("something nobody predicted")

    monkeypatch.setattr("pharmtrace.tools.uniprot.search", boom)
    with pytest.raises(SystemExit) as caught:
        cli.main(["uniprot", "--query", "x"])
    assert caught.value.code == 1
    body = json.loads(capsys.readouterr().err)
    assert body["error"] == "RuntimeError"


def test_cli_redock_exits_nonzero_when_the_control_fails(capsys, monkeypatch):
    """The whole point of the exit code: a failed control must not read as success."""
    from pharmtrace.docking.redock import RedockResult

    def fake_validate(*args, **kwargs):
        return RedockResult(
            pdb_id="4GV1",
            ligand_resname="0XZ",
            smiles="C",
            symm_rmsd_angstrom=6.4,
            passed=False,
            box_size_angstrom=20.0,
            exhaustiveness=16,
            vina_seed=42,
            embed_seed=1,
        )

    monkeypatch.setattr("pharmtrace.docking.validate", fake_validate)
    with pytest.raises(SystemExit) as caught:
        cli.main(["redock", "--pdb", "4GV1", "--ligand", "0XZ", "--smiles", "C", "--vina", "vina"])
    assert caught.value.code == 1
    # The result is still printed: a failing number must be reported, not hidden.
    body = json.loads(capsys.readouterr().out)
    assert body["passed"] is False
    assert body["symm_rmsd_angstrom"] == 6.4


def test_cli_redock_exits_zero_when_the_control_passes(capsys, monkeypatch):
    from pharmtrace.docking.redock import RedockResult

    def fake_validate(*args, **kwargs):
        return RedockResult(
            pdb_id="3PTB",
            ligand_resname="BEN",
            smiles="c1ccc(cc1)C(=[NH2+])N",
            symm_rmsd_angstrom=0.36,
            passed=True,
            box_size_angstrom=20.0,
            exhaustiveness=16,
            vina_seed=42,
            embed_seed=0xF00D,
        )

    monkeypatch.setattr("pharmtrace.docking.validate", fake_validate)
    cli.main(["redock", "--pdb", "3PTB", "--ligand", "BEN", "--smiles", "c1ccccc1"])
    assert json.loads(capsys.readouterr().out)["passed"] is True


def test_cli_vina_default_reads_the_environment(monkeypatch):
    monkeypatch.setenv("VINA_EXE", "/opt/vina/bin/vina")
    parser = cli.build_parser()
    args = parser.parse_args(["redock", "--pdb", "3PTB", "--ligand", "BEN", "--smiles", "c1ccccc1"])
    assert args.vina == "/opt/vina/bin/vina"


def test_cli_requires_a_subcommand():
    with pytest.raises(SystemExit) as caught:
        cli.main([])
    assert caught.value.code == 2, "argparse signals a usage error with 2"


# --------------------------------------------------------------------------
# FastAPI adapter
# --------------------------------------------------------------------------

fastapi_testclient = pytest.importorskip(
    "fastapi.testclient", reason="the api extra is not installed"
)


@pytest.fixture
def api_client():
    from pharmtrace.api import app

    return fastapi_testclient.TestClient(app)


def test_health_reports_the_running_version(api_client):
    response = api_client.get("/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "pharmtrace",
        "version": __version__,
    }


@pytest.mark.parametrize(
    "path,params",
    [
        ("/tools/pubmed", {"query": "x", "limit": 0}),
        ("/tools/pubmed", {"query": "x", "limit": 101}),
        ("/tools/uniprot", {"query": "", "limit": 10}),
        ("/tools/pdb", {"query": "x", "limit": -1}),
        ("/tools/pubchem", {"name": ""}),
    ],
)
def test_out_of_range_parameters_are_rejected_at_the_boundary(api_client, path, params):
    assert api_client.get(path, params=params).status_code == 422


def test_an_upstream_failure_is_502_and_does_not_leak_the_upstream_body(api_client, monkeypatch):
    """The upstream body can contain the request URL, and therefore an API key."""

    def boom(query, limit):
        raise UpstreamError(
            "failed",
            source="PubMed",
            detail="https://eutils.ncbi.nlm.nih.gov/...?api_key=SECRET123",
        )

    monkeypatch.setattr("pharmtrace.api.pubmed.search", boom)
    response = api_client.get("/tools/pubmed", params={"query": "x"})
    assert response.status_code == 502
    assert "SECRET123" not in response.text
    assert "api_key" not in response.text


def test_a_missing_record_is_404(api_client, monkeypatch):
    def missing(name):
        raise NotFoundError("nope", source="PubChem")

    monkeypatch.setattr("pharmtrace.api.pubchem.compound_lookup", missing)
    assert api_client.get("/tools/pubchem", params={"name": "xyzzy"}).status_code == 404


def test_an_unexpected_error_is_500_with_no_detail(api_client, monkeypatch):
    def boom(query, limit):
        raise RuntimeError("internal detail that must not be returned")

    monkeypatch.setattr("pharmtrace.api.uniprot.search", boom)
    response = api_client.get("/tools/uniprot", params={"query": "x"})
    assert response.status_code == 500
    assert "internal detail" not in response.text


def test_a_successful_call_returns_the_tool_result_shape(api_client, monkeypatch):
    from pharmtrace.contracts import ToolResult

    def ok(query, limit):
        return ToolResult(
            tool="pdb.search",
            query={"query": query, "limit": limit},
            source="RCSB",
            source_url="https://www.rcsb.org/",
            data=[{"pdb_id": "3PTB"}],
            warnings=["not a structure-quality assessment"],
        )

    monkeypatch.setattr("pharmtrace.api.pdb.search", ok)
    body = api_client.get("/tools/pdb", params={"query": "trypsin"}).json()
    assert body["data"][0]["pdb_id"] == "3PTB"
    assert body["warnings"], "warnings must reach the HTTP caller, not be stripped"


def test_the_api_exposes_no_write_methods(api_client):
    from pharmtrace.api import app

    methods = {method for route in app.routes for method in getattr(route, "methods", set())}
    assert methods <= {"GET", "HEAD"}, "the adapter is read-only by design"


# --------------------------------------------------------------------------
# MCP adapter
# --------------------------------------------------------------------------


def test_the_mcp_adapter_loads_on_whichever_sdk_is_installed():
    """Regression: `mcp>=1.0` resolved to 2.x, where FastMCP no longer exists.

    `pip install 'pharmtrace[mcp]'` then produced an adapter that raised
    SystemExit on import. Both SDK majors must work.
    """
    pytest.importorskip("mcp", reason="the mcp extra is not installed")
    import pharmtrace.mcp_server as server

    assert server.mcp is not None
    assert type(server.mcp).__name__ in {"FastMCP", "MCPServer"}


def test_mcp_tool_failures_return_a_structured_error_rather_than_raising(monkeypatch):
    """An exception crossing the MCP boundary becomes an opaque transport error.

    A model needs to be able to tell "the call failed" from "there is nothing
    there", because the second is evidence and the first is not.
    """
    pytest.importorskip("mcp", reason="the mcp extra is not installed")
    import pharmtrace.mcp_server as server

    def boom(name, client=None):
        raise UpstreamError("PubChem is down", source="PubChem")

    monkeypatch.setattr("pharmtrace.mcp_server.pubchem.compound_lookup", boom)
    result = server._run(server.pubchem.compound_lookup, "aspirin")

    assert result["error"] == "UpstreamError"
    assert result["data"] == []
    assert any("Do not treat the empty result" in w for w in result["warnings"])


def test_mcp_version_tool_reports_the_running_version():
    pytest.importorskip("mcp", reason="the mcp extra is not installed")
    import pharmtrace.mcp_server as server

    # SDK 1.x wraps the function in a tool object exposing `.fn`; 2.x returns
    # the function unchanged.
    tool = server.pharmtrace_version
    call = getattr(tool, "fn", tool)
    assert call()["pharmtrace_version"] == __version__
