"""Validated request and result shapes shared by every tool.

Validation here is not ceremony. Two of these identifiers are interpolated into
URLs *and* into local filesystem paths by the docking harness, so an
unconstrained string is a path traversal. See :class:`PdbEntryId`.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from pharmtrace.errors import InputError

#: A PDB entry ID is four characters: a digit then three alphanumerics. The
#: extended PDB ID format (``pdb_0000xxxx``) is also accepted.
PDB_ID_RE = re.compile(r"^(?:[0-9][A-Za-z0-9]{3}|pdb_[0-9]{4}[A-Za-z0-9]{4})$")

#: A PDB chemical component ID is one to five alphanumerics (three for legacy
#: entries, up to five under the extended CCD).
COMPONENT_ID_RE = re.compile(r"^[A-Za-z0-9]{1,5}$")

#: SMILES uses a restricted ASCII set. This rejects whitespace, control
#: characters, quotes, backslashes and shell metacharacters -- none of which
#: appear in valid SMILES -- so a SMILES string cannot carry a newline into a
#: file that is later parsed line by line.
SMILES_RE = re.compile(r"^[A-Za-z0-9@+\-\[\]()=#$:/.,%*]+$")

MAX_SMILES_LENGTH = 4000


def normalize_pdb_id(value: str) -> str:
    """Validate a PDB entry ID and return it upper-cased.

    This is the single gate in front of every place a PDB ID reaches a URL or a
    filename. Rejecting ``..``, ``/`` and every other path character here is
    what stops ``fetch_pdb`` writing outside its working directory.
    """
    candidate = str(value).strip()
    if not PDB_ID_RE.match(candidate):
        raise InputError(
            f"Invalid PDB entry ID {value!r}. Expected four characters such as '3PTB' "
            "(a digit followed by three alphanumerics), or an extended ID such as "
            "'pdb_00003ptb'."
        )
    return candidate.upper() if not candidate.startswith("pdb_") else candidate.lower()


def normalize_component_id(value: str) -> str:
    """Validate a PDB chemical component (ligand) ID and upper-case it."""
    candidate = str(value).strip()
    if not COMPONENT_ID_RE.match(candidate):
        raise InputError(
            f"Invalid chemical component ID {value!r}. Expected one to five "
            "alphanumeric characters, such as 'BEN'."
        )
    return candidate.upper()


def validate_smiles_syntax(value: str) -> str:
    """Reject SMILES that cannot be valid before handing it to RDKit.

    This is a character-class check, not a chemistry check: RDKit still has to
    parse it. The point is that no quoting, whitespace or control character
    survives to reach a file or a subprocess argument.
    """
    candidate = str(value).strip()
    if not candidate:
        raise InputError("SMILES must not be blank.")
    if len(candidate) > MAX_SMILES_LENGTH:
        raise InputError(
            f"SMILES is {len(candidate)} characters, over the {MAX_SMILES_LENGTH} limit."
        )
    if not SMILES_RE.match(candidate):
        bad = sorted({c for c in candidate if not SMILES_RE.match(c)})
        raise InputError(
            f"SMILES contains characters that cannot appear in a SMILES string: {bad!r}."
        )
    return candidate


def resolve_within(base: str | Path, *parts: str) -> Path:
    """Join ``parts`` onto ``base`` and refuse to escape it.

    A defence in depth behind :func:`normalize_pdb_id`: even if a future caller
    builds a filename from somewhere unvalidated, the resulting path is checked
    against the working directory before anything is written.
    """
    root = Path(base).resolve()
    target = (root / Path(*parts)).resolve()
    if target != root and root not in target.parents:
        raise InputError(
            f"Refusing to use path {target} because it is outside the working directory {root}."
        )
    return target


class ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class NameLookupInput(ToolInput):
    name: str = Field(min_length=1, max_length=300)

    @field_validator("name")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("name must not be blank")
        return value


class SearchInput(ToolInput):
    query: str = Field(min_length=1, max_length=2000)
    limit: int = Field(default=10, ge=1, le=100)

    @field_validator("query")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("query must not be blank")
        return value


# The bounds here are generous on purpose. A tight max_length fires before the
# regex validator does, so a hostile value such as "../../etc/passwd" would be
# rejected with "String should have at most 12 characters" instead of naming the
# real problem. The regex is the real gate; these only stop an absurd payload
# reaching it.
PdbEntryId = Annotated[str, Field(min_length=1, max_length=64)]
ComponentId = Annotated[str, Field(min_length=1, max_length=64)]


class RedockInput(ToolInput):
    """Validated parameters for one redocking control."""

    pdb_id: PdbEntryId
    ligand_resname: ComponentId
    smiles: str = Field(min_length=1, max_length=MAX_SMILES_LENGTH)
    box: float = Field(default=20.0, gt=0.0, le=200.0)
    exhaustiveness: int = Field(default=16, ge=1, le=1024)
    seed: int = Field(default=42)
    embed_seed: int = Field(default=0xF00D)

    @field_validator("pdb_id")
    @classmethod
    def _pdb(cls, value: str) -> str:
        return normalize_pdb_id(value)

    @field_validator("ligand_resname")
    @classmethod
    def _component(cls, value: str) -> str:
        return normalize_component_id(value)

    @field_validator("smiles")
    @classmethod
    def _smiles(cls, value: str) -> str:
        return validate_smiles_syntax(value)


def build_redock_input(**kwargs: Any) -> RedockInput:
    """Construct a :class:`RedockInput`, raising :class:`InputError` on failure.

    Pydantic wraps anything a field validator raises in its own
    ``ValidationError``, which is not a :class:`PharmTraceError`. Without this
    shim a caller who validated a PDB ID got ``InputError`` from
    :func:`normalize_pdb_id` directly but ``pydantic.ValidationError`` from the
    model -- two different types for one condition, and the CLI reported the
    second as an unexpected failure.
    """
    from pydantic import ValidationError as _PydanticValidationError

    try:
        return RedockInput(**kwargs)
    except _PydanticValidationError as exc:
        problems = []
        for error in exc.errors():
            field = ".".join(str(part) for part in error.get("loc", ())) or "input"
            problems.append(f"{field}: {error.get('msg', 'invalid')}")
        raise InputError("; ".join(problems)) from exc


class ToolResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool: str
    query: dict[str, Any]
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    source: str
    source_url: str
    data: list[dict[str, Any]]
    warnings: list[str] = Field(default_factory=list)
