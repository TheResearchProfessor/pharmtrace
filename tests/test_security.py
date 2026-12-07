"""Tests for the input-validation and resource-limit boundaries.

Each test here corresponds to a specific way the 0.1.0 release could be made to
do something it should not. They are grouped separately from the functional
tests so that a change which loosens a boundary shows up as a security
regression rather than as a general test failure.
"""

from __future__ import annotations

import httpx
import pytest
from pydantic import ValidationError as PydanticValidationError

from pharmtrace.clients import http as http_client
from pharmtrace.contracts import (
    RedockInput,
    normalize_component_id,
    normalize_pdb_id,
    resolve_within,
    validate_smiles_syntax,
)
from pharmtrace.docking import redock
from pharmtrace.errors import InputError, ResponseTooLargeError, UpstreamError

# --------------------------------------------------------------------------
# Path traversal
# --------------------------------------------------------------------------

TRAVERSAL_IDS = [
    "../../../../tmp/pwned",
    "..%2f..%2fetc%2fpasswd",
    "/etc/cron.d/evil",
    "3PTB/../../../../tmp/x",
    "3PTB\x00.pdb",
    r"..\..\windows\system32\x",
    "~/.ssh/authorized_keys",
]


@pytest.mark.parametrize("hostile", TRAVERSAL_IDS)
def test_pdb_id_validation_rejects_path_traversal(hostile):
    """In 0.1.0 the PDB ID went straight into `workdir / f"{pdb_id}.pdb"`.

    `fetch_pdb("../../../../tmp/pwned", "wd")` therefore wrote the downloaded
    file to /tmp/pwned.pdb. Reachable from the CLI's --pdb argument.
    """
    with pytest.raises(InputError):
        normalize_pdb_id(hostile)


@pytest.mark.parametrize("hostile", TRAVERSAL_IDS)
def test_fetch_pdb_refuses_a_traversing_id_before_any_network_call(hostile, tmp_path):
    """The rejection must happen before the request, not after the write."""

    def exploding_client(*_args, **_kwargs):
        raise AssertionError("fetch_pdb made a network call for an invalid ID")

    original = redock.make_client
    redock.make_client = exploding_client
    try:
        with pytest.raises(InputError):
            redock.fetch_pdb(hostile, tmp_path)
    finally:
        redock.make_client = original


@pytest.mark.parametrize(
    "valid,expected",
    [("3ptb", "3PTB"), ("3PTB", "3PTB"), (" 1abc ", "1ABC"), ("pdb_00003ptb", "pdb_00003ptb")],
)
def test_pdb_id_validation_accepts_real_identifiers(valid, expected):
    assert normalize_pdb_id(valid) == expected


def test_resolve_within_blocks_escape_and_allows_children(tmp_path):
    assert resolve_within(tmp_path, "rec.pdb") == (tmp_path / "rec.pdb").resolve()
    with pytest.raises(InputError):
        resolve_within(tmp_path, "../escaped.pdb")
    with pytest.raises(InputError):
        resolve_within(tmp_path, "/etc/passwd")


def test_component_id_validation():
    assert normalize_component_id("ben") == "BEN"
    for hostile in ["../BEN", "BE N", "TOOLONGID", "", "B;N"]:
        with pytest.raises(InputError):
            normalize_component_id(hostile)


# --------------------------------------------------------------------------
# SMILES input validation
# --------------------------------------------------------------------------


def test_smiles_validation_accepts_real_smiles():
    for good in [
        "c1ccc(cc1)C(=[NH2+])N",
        "CC(=O)OC1=CC=CC=C1C(=O)O",
        "C[C@H](N)C(=O)O",
        "[Na+].[Cl-]",
    ]:
        assert validate_smiles_syntax(good) == good


# `$` and parentheses are legitimate SMILES characters ($ is the quadruple-bond
# symbol), so they are not rejected and must not be. SMILES never reaches a
# shell: subprocess is called with a fixed argv and no shell=True, and the
# string is written to a file rather than interpolated into a command. The
# character class exists to stop a newline or a NUL reaching a file that is
# later parsed line by line, not to sanitise for a shell that is never invoked.
@pytest.mark.parametrize(
    "hostile",
    [
        "CCO\nHETATM  9999  C   XXX",  # a newline forges a record in a line-parsed file
        "CCO; rm -rf /",
        'CCO"',
        "CCO\x00",
        "CCO`id`",
        "   ",
    ],
)
def test_smiles_validation_rejects_characters_that_cannot_be_smiles(hostile):
    with pytest.raises(InputError):
        validate_smiles_syntax(hostile)


def test_smiles_length_is_bounded():
    with pytest.raises(InputError):
        validate_smiles_syntax("C" * 5000)


def test_redock_input_validates_every_parameter():
    ok = RedockInput(pdb_id="3ptb", ligand_resname="ben", smiles="c1ccccc1")
    assert ok.pdb_id == "3PTB"
    assert ok.ligand_resname == "BEN"

    for kwargs in [
        {"box": 0.0},
        {"box": -5.0},
        {"box": 10_000.0},
        {"exhaustiveness": 0},
        {"exhaustiveness": 10**6},
    ]:
        with pytest.raises(PydanticValidationError):
            RedockInput(pdb_id="3PTB", ligand_resname="BEN", smiles="c1ccccc1", **kwargs)


# --------------------------------------------------------------------------
# Response size limits
# --------------------------------------------------------------------------


def test_oversized_response_is_refused_not_buffered():
    """A 32 MB ceiling stops an endpoint from exhausting memory.

    0.1.0 called `response.json()`, which buffers the whole body first.
    """

    def handler(request):
        return httpx.Response(200, content=b"x" * 5000)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(ResponseTooLargeError):
        http_client.request_bytes(
            client, "GET", "https://example.invalid/x", source="test", max_bytes=1024
        )


def test_oversized_content_length_is_refused_without_reading_the_body():
    def handler(request):
        return httpx.Response(200, content=b"x" * 10, headers={"Content-Length": str(10**9)})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(ResponseTooLargeError):
        http_client.request_bytes(
            client, "GET", "https://example.invalid/x", source="test", max_bytes=1024
        )


def test_a_body_within_the_limit_is_returned_intact():
    def handler(request):
        return httpx.Response(200, content=b"y" * 900)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    body = http_client.request_bytes(
        client, "GET", "https://example.invalid/x", source="test", max_bytes=1024
    )
    assert body == b"y" * 900


# --------------------------------------------------------------------------
# Redirects
# --------------------------------------------------------------------------


def test_redirects_are_bounded():
    """httpx's default of 20 hops will walk a chain to an arbitrary host."""
    assert http_client.MAX_REDIRECTS <= 5

    def handler(request):
        return httpx.Response(302, headers={"Location": "https://example.invalid/next"})

    client = httpx.Client(
        transport=httpx.MockTransport(handler),
        follow_redirects=True,
        max_redirects=http_client.MAX_REDIRECTS,
    )
    with pytest.raises(UpstreamError):
        http_client.request_bytes(client, "GET", "https://example.invalid/a", source="test")


# --------------------------------------------------------------------------
# Header injection
# --------------------------------------------------------------------------


def test_user_agent_override_cannot_inject_a_header(monkeypatch):
    monkeypatch.setenv("PHARMTRACE_USER_AGENT", "Evil/1.0\r\nX-Injected: yes")
    agent = http_client.default_user_agent()
    assert "\r" not in agent and "\n" not in agent
    assert "X-Injected" in agent  # flattened to inert text, not a second header


def test_user_agent_falls_back_when_override_is_blank(monkeypatch):
    monkeypatch.setenv("PHARMTRACE_USER_AGENT", "   ")
    assert http_client.default_user_agent().startswith("PharmTrace/")


def test_user_agent_is_honoured(monkeypatch):
    """The variable was documented in .env.example from 0.1.0 but never read."""
    monkeypatch.setenv("PHARMTRACE_USER_AGENT", "MyLab/2.0 (lab@example.org)")
    assert http_client.default_user_agent() == "MyLab/2.0 (lab@example.org)"


# --------------------------------------------------------------------------
# Subprocess target resolution
# --------------------------------------------------------------------------


def test_missing_vina_fails_with_an_actionable_message():
    with pytest.raises(InputError) as caught:
        redock.resolve_vina("definitely-not-on-this-path-12345")
    message = str(caught.value)
    assert "VINA_EXE" in message and "not a pip package" in message


def test_blank_vina_path_is_rejected():
    with pytest.raises(InputError):
        redock.resolve_vina("   ")


def test_resolve_vina_accepts_an_executable_file(tmp_path):
    fake = tmp_path / "vina"
    fake.write_text("#!/bin/sh\necho 'AutoDock Vina v1.2.7'\n")
    fake.chmod(0o755)
    assert redock.resolve_vina(str(fake)) == str(fake.resolve())
