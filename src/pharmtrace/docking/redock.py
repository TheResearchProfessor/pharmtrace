"""Redocking validation harness (AutoDock Vina + symmetry-corrected RMSD).

Why this exists
---------------
A docking campaign is only as trustworthy as the receptor preparation and search
box behind it, and neither is self-validating. Redocking takes a ligand whose
bound pose was determined experimentally, strips it out, docks it back, and
measures how far the predicted pose sits from the deposited one. If the setup
cannot reproduce a pose that is already known, no pose it predicts for a novel
ligand is worth reporting.

What a passing result does and does not mean
--------------------------------------------
A symmetry-corrected heavy-atom RMSD below 2.0 A means: this receptor
preparation and this box can reproduce the crystallographic pose *for this
target*. It does not mean the scoring function ranks actives above decoys, that
any other ligand binds, or that a reported score is a binding affinity. Pass or
fail, report the number.

Symmetry correction is mandatory, not cosmetic. On benzamidine in 3PTB a naive
atom-order RMSD reads 3.09 A for a pose that is in fact 0.36 A from native: the
ring and the amidine nitrogens are interchangeable, and a naive comparison
penalises a correct pose for the atom ordering the writer happened to emit.

Verified reference case
-----------------------
3PTB (bovine trypsin / benzamidine), AutoDock Vina 1.2.7, exhaustiveness 16,
20 A box centred on the native ligand centroid, seed 42: 0.36 A
symmetry-corrected RMSD. Reproduce this before trusting the pipeline on a new
target, and record the number you get.

Dependencies
------------
Needs the ``docking`` extra (``pip install 'pharmtrace[docking]'``) plus an
AutoDock Vina executable and Open Babel, neither of which is a pip package on
every platform. Imports are deferred so the rest of PharmTrace works without
them.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from pharmtrace.clients.http import make_client, request_bytes
from pharmtrace.contracts import (
    build_redock_input,
    normalize_component_id,
    normalize_pdb_id,
    resolve_within,
    validate_smiles_syntax,
)
from pharmtrace.errors import DockingDependencyError, InputError, UpstreamError
from pharmtrace.provenance import utc_now

RCSB_DOWNLOAD = "https://files.rcsb.org/download"

#: Pass threshold in angstroms. 2.0 A is the long-standing convention in the
#: docking literature; it is a convention, not a law of nature.
RMSD_PASS_THRESHOLD_A = 2.0

#: AutoDock atom type -> element. Vina writes its own atom types in the element
#: columns of its output PDBQT, so they must be mapped back before RDKit will
#: perceive the molecule correctly.
AUTODOCK_TYPE_TO_ELEMENT = {
    "A": "C",
    "C": "C",
    "N": "N",
    "NA": "N",
    "OA": "O",
    "O": "O",
    "SA": "S",
    "S": "S",
    "HD": "H",
    "H": "H",
    "F": "F",
    "Cl": "Cl",
    "Br": "Br",
    "I": "I",
    "P": "P",
}

_MISSING = (
    "{name} is required for redocking but is not installed. "
    "Install the docking extra with: pip install 'pharmtrace[docking]'"
)


class RedockResult(BaseModel):
    """A redocking control with the parameters needed to reproduce it.

    Every field that changes the answer is recorded, because a redocking RMSD
    quoted without its box size, exhaustiveness and seed cannot be checked by
    anyone else.
    """

    model_config = ConfigDict(extra="forbid")

    tool: str = "docking.redock_validate"
    pdb_id: str
    ligand_resname: str
    smiles: str
    symm_rmsd_angstrom: float
    passed: bool = Field(description=f"True when RMSD < {RMSD_PASS_THRESHOLD_A} A")
    threshold_angstrom: float = RMSD_PASS_THRESHOLD_A
    vina_score_kcal_per_mol: float | None = Field(
        default=None,
        description="Vina's score for the top pose. A score, not a measured affinity.",
    )
    box_size_angstrom: float
    exhaustiveness: int
    vina_seed: int
    embed_seed: int
    vina_version: str | None = None
    retrieved_at: datetime = Field(default_factory=utc_now)
    source: str = "RCSB PDB"
    source_url: str = "https://www.rcsb.org/"
    warnings: list[str] = Field(default_factory=list)


def _require(module: str, name: str) -> Any:
    try:
        return __import__(module, fromlist=["*"])
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise DockingDependencyError(_MISSING.format(name=name)) from exc


#: Ceiling on a downloaded PDB entry. The largest entries in the PDB are a few
#: tens of megabytes; this is generous and still bounds disk use.
MAX_PDB_BYTES = 64 * 1024 * 1024


def fetch_pdb(pdb_id: str, workdir: str | Path) -> Path:
    """Download a PDB entry, caching it in ``workdir``.

    ``pdb_id`` reaches both a URL and a filename, so it is validated against
    :func:`normalize_pdb_id` first and the resulting path is then checked to be
    inside ``workdir``. Without the first check, an id of ``../../etc/cron.d/x``
    writes a downloaded file outside the working directory; without the second,
    a future caller who skips the first reintroduces it.
    """
    entry_id = normalize_pdb_id(pdb_id)
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    path = resolve_within(workdir, f"{entry_id}.pdb")
    if path.exists():
        return path
    with make_client() as http:
        body = request_bytes(
            http,
            "GET",
            f"{RCSB_DOWNLOAD}/{entry_id}.pdb",
            source="RCSB PDB file download",
            headers={"Accept": "text/plain"},
            max_bytes=MAX_PDB_BYTES,
        )
    text = body.decode("utf-8", errors="replace")
    if "ATOM" not in text and "HETATM" not in text:
        raise UpstreamError(
            f"The file downloaded for {entry_id} contains no ATOM or HETATM records. "
            "Check that the entry ID exists and is distributed in PDB format "
            "(very large entries are mmCIF only).",
            source="RCSB PDB file download",
        )
    # Written atomically: an interrupted download must not leave a truncated
    # file that the `path.exists()` cache check above would then trust.
    tmp = path.with_suffix(".pdb.partial")
    tmp.write_text(text)
    tmp.replace(path)
    return path


def _copy_key(line: str) -> tuple[str, str, str]:
    """Identify which physical copy of a ligand a PDB record belongs to.

    Chain ID (column 22), residue sequence number (23-26) and insertion code
    (27) together name one copy.
    """
    return (line[21:22], line[22:26].strip(), line[26:27].strip())


def split_receptor_ligand(
    pdb_path: str | Path,
    lig_resname: str,
    workdir: str | Path,
    warnings: list[str] | None = None,
) -> tuple[float, float, float]:
    """Split a PDB into receptor and native ligand; return the ligand centroid.

    Two kinds of duplication will quietly ruin a redocking control, and both are
    handled here rather than left to the caller.

    **Several copies of the ligand.** Most crystal structures with more than one
    chain contain one copy of the ligand per chain. Averaging their coordinates
    puts the search box in the empty space between two binding sites, and the
    native ligand file then holds two copies' worth of atoms, so the RMSD step
    fails with a heavy-atom count mismatch that gives no hint of the real cause.
    One copy is selected deterministically (first by chain, then residue number)
    and the choice is reported.

    **Alternate conformations.** The same atom deposited at two positions has
    the same effect on a smaller scale. One altloc is kept.

    Only ATOM records go to the receptor, so crystallographic waters, ions and
    cofactors recorded as HETATM are dropped. That is the right default for a
    redocking control but the wrong default when a cofactor or a structural
    metal forms part of the site: handle those explicitly rather than relying on
    this function.
    """
    notes = warnings if warnings is not None else []
    resname = normalize_component_id(lig_resname)
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    receptor: list[str] = []
    ligand: list[str] = []
    for line in Path(pdb_path).read_text().splitlines():
        if line.startswith("ATOM"):
            receptor.append(line)
        elif line.startswith("HETATM") and line[17:20].strip().upper() == resname:
            ligand.append(line)

    if not ligand:
        raise InputError(
            f"Ligand residue {resname!r} was not found in {pdb_path}. "
            "Check the three-letter chemical component ID in the entry."
        )

    copies: dict[tuple[str, str, str], list[str]] = {}
    for line in ligand:
        copies.setdefault(_copy_key(line), []).append(line)

    if len(copies) > 1:
        chosen_key = sorted(
            copies,
            key=lambda k: (k[0], int(k[1]) if k[1].lstrip("-").isdigit() else 0, k[2]),
        )[0]
        labels = ", ".join(
            f"chain {k[0] or '?'} residue {k[1] or '?'}{k[2]}" for k in sorted(copies)
        )
        notes.append(
            f"The entry contains {len(copies)} copies of ligand {resname} ({labels}). "
            f"Copy 'chain {chosen_key[0] or '?'} residue {chosen_key[1]}' was used and the "
            "others were ignored. Averaging them would have centred the search box "
            "between binding sites. If the copies differ in conformation or site, "
            "run one control per copy."
        )
        ligand = copies[chosen_key]

    altlocs = {line[16] for line in ligand} - {" "}
    if altlocs:
        # Mixing alternate conformations would place one ligand's atoms at two
        # positions and inflate both the centroid error and the RMSD.
        keep = sorted(altlocs)[0]
        if len(altlocs) > 1:
            notes.append(
                f"Ligand {resname} has alternate conformations {sorted(altlocs)}; "
                f"altloc {keep!r} was used."
            )
        ligand = [line for line in ligand if line[16] in (" ", keep)]

    if not receptor:
        raise InputError(
            f"{pdb_path} contains no ATOM records, so there is no receptor to dock "
            "against. The file may be a ligand-only or mmCIF-converted extract."
        )

    rec_path = resolve_within(workdir, "rec.pdb")
    lig_path = resolve_within(workdir, "lig_native.pdb")
    rec_path.write_text("\n".join(receptor) + "\nEND\n")
    lig_path.write_text("\n".join(ligand) + "\nEND\n")

    try:
        xs = [float(line[30:38]) for line in ligand]
        ys = [float(line[38:46]) for line in ligand]
        zs = [float(line[46:54]) for line in ligand]
    except ValueError as exc:
        raise InputError(
            f"A {resname} record in {pdb_path} has unreadable coordinate columns; "
            "the file may not use the fixed-width PDB v3.3 layout."
        ) from exc
    n = len(ligand)
    return (sum(xs) / n, sum(ys) / n, sum(zs) / n)


def prepare(smiles: str, workdir: str | Path, embed_seed: int = 0xF00D) -> None:
    """Write receptor and ligand PDBQT files.

    The SMILES must already carry the protonation state expected at the assay
    pH. Vina does not assign one, and docking a neutral form of a ligand that is
    charged at physiological pH is a common and silent source of wrong poses.
    """
    workdir = Path(workdir)
    smiles = validate_smiles_syntax(smiles)
    chem = _require("rdkit.Chem", "RDKit")
    allchem = _require("rdkit.Chem.AllChem", "RDKit")
    meeko = _require("meeko", "Meeko")
    pybel = _require("openbabel.pybel", "Open Babel")

    rec_pdb = resolve_within(workdir, "rec.pdb")
    if not rec_pdb.exists():
        raise InputError(f"{rec_pdb} does not exist. Call split_receptor_ligand before prepare.")
    receptor = next(pybel.readfile("pdb", str(rec_pdb)))
    receptor.OBMol.AddPolarHydrogens()
    receptor.write(
        "pdbqt",
        str(resolve_within(workdir, "rec.pdbqt")),
        overwrite=True,
        opt={"r": None, "c": None},
    )

    mol = chem.MolFromSmiles(smiles)
    if mol is None:
        raise InputError(f"RDKit could not parse SMILES: {smiles!r}")
    mol = chem.AddHs(mol)
    if allchem.EmbedMolecule(mol, randomSeed=embed_seed) != 0:
        raise RuntimeError("RDKit failed to generate a 3D conformer for the ligand.")
    allchem.MMFFOptimizeMolecule(mol)

    pdbqt, ok, err = meeko.PDBQTWriterLegacy.write_string(
        meeko.MoleculePreparation().prepare(mol)[0]
    )
    if not ok:
        raise RuntimeError(f"Meeko failed to write ligand PDBQT: {err}")
    resolve_within(workdir, "lig.pdbqt").write_text(pdbqt)


def resolve_vina(vina_exe: str) -> str:
    """Locate the Vina executable and fail with a usable message if it is absent.

    Vina is not a pip package, so "command not found" is the single most common
    first-run failure. ``subprocess`` is called without a shell, so this does
    not guard against injection -- it guards against a confusing ``FileNotFound``
    traceback several minutes into a run.
    """
    candidate = str(vina_exe).strip()
    if not candidate:
        raise InputError("No AutoDock Vina executable was given.")
    found = shutil.which(candidate)
    if found is None:
        path = Path(candidate)
        if path.is_file() and os.access(path, os.X_OK):
            return str(path.resolve())
        raise InputError(
            f"AutoDock Vina was not found at {candidate!r}. Install Vina and either put "
            "it on PATH, pass --vina /path/to/vina, or set the VINA_EXE environment "
            "variable. Vina is not a pip package; see the README."
        )
    return found


def vina_version(vina_exe: str) -> str | None:
    """Report the Vina build, so a result can be tied to the binary that made it."""
    try:
        proc = subprocess.run([vina_exe, "--version"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return (
        (proc.stdout or proc.stderr).strip().splitlines()[0] if proc.stdout or proc.stderr else None
    )


def dock(
    vina_exe: str,
    workdir: str | Path,
    center: tuple[float, float, float],
    box: float = 20.0,
    exhaustiveness: int = 16,
    seed: int = 42,
    timeout_s: int = 3600,
) -> tuple[Path, float | None]:
    """Run Vina and return the output path and the top pose's score."""
    workdir = Path(workdir)
    out = resolve_within(workdir, "out.pdbqt")
    cmd = [
        resolve_vina(vina_exe),
        "--receptor",
        str(resolve_within(workdir, "rec.pdbqt")),
        "--ligand",
        str(resolve_within(workdir, "lig.pdbqt")),
        "--center_x",
        str(center[0]),
        "--center_y",
        str(center[1]),
        "--center_z",
        str(center[2]),
        "--size_x",
        str(box),
        "--size_y",
        str(box),
        "--size_z",
        str(box),
        "--exhaustiveness",
        str(exhaustiveness),
        "--seed",
        str(seed),
        "--out",
        str(out),
    ]
    try:
        proc = subprocess.run(  # noqa: S603 - fixed argv, no shell
            cmd, capture_output=True, text=True, timeout=timeout_s, check=False
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"Vina did not finish within {timeout_s} s. Lower --exhaustiveness, "
            "shrink the box, or raise the timeout."
        ) from exc
    except OSError as exc:
        raise RuntimeError(f"Vina could not be executed: {exc}") from exc
    if proc.returncode:
        raise RuntimeError(f"Vina exited {proc.returncode}: {(proc.stderr or '')[:500]}")

    score = None
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] == "1":
            with contextlib.suppress(ValueError):
                score = float(parts[1])
            break
    return out, score


def _model1_to_pdb(docked_pdbqt: str | Path) -> str:
    """Extract pose 1 from a Vina PDBQT as PDB, mapping atom types to elements."""
    lines: list[str] = []
    started = False
    for line in Path(docked_pdbqt).read_text().splitlines():
        if line.startswith("MODEL"):
            if started:
                break
            started = True
            continue
        if line.startswith("ENDMDL"):
            break
        if line.startswith(("ATOM", "HETATM")):
            raw = line[77:79].strip()
            element = AUTODOCK_TYPE_TO_ELEMENT.get(raw, raw.capitalize())
            if element == "H":
                continue  # heavy-atom RMSD only
            lines.append(line[:76] + f"{element:>2}")
    if not lines:
        raise InputError(f"No pose found in {docked_pdbqt}")
    return "\n".join(lines) + "\nEND\n"


def pose_rmsd(docked_pdbqt: str | Path, native_pdb: str | Path) -> float:
    """Symmetry-corrected heavy-atom RMSD between the top pose and the native one."""
    chem = _require("rdkit.Chem", "RDKit")
    srms = _require("spyrmsd.rmsd", "spyrmsd")
    smol = _require("spyrmsd.molecule", "spyrmsd")

    docked = chem.MolFromPDBBlock(_model1_to_pdb(docked_pdbqt), removeHs=True, sanitize=False)
    native = chem.MolFromPDBFile(str(native_pdb), removeHs=True, sanitize=False)
    if docked is None or native is None:
        raise InputError("RDKit could not read the docked or native ligand.")

    a = smol.Molecule.from_rdkit(docked)
    b = smol.Molecule.from_rdkit(native)
    a.strip()
    b.strip()
    if a.coordinates.shape != b.coordinates.shape:
        raise InputError(
            f"Heavy-atom count differs: docked {a.coordinates.shape[0]} vs "
            f"native {b.coordinates.shape[0]}. The SMILES probably does not match "
            "the deposited ligand."
        )
    return float(
        srms.symmrmsd(
            a.coordinates,
            b.coordinates,
            a.atomicnums,
            b.atomicnums,
            a.adjacency_matrix,
            b.adjacency_matrix,
        )
    )


def validate(
    pdb_id: str,
    lig_resname: str,
    smiles: str,
    vina_exe: str,
    workdir: str | Path = "redock_validation",
    box: float = 20.0,
    exhaustiveness: int = 16,
    seed: int = 42,
    embed_seed: int = 0xF00D,
) -> RedockResult:
    """Run one redocking control end to end.

    Every parameter is validated up front, so a typo in a PDB ID or a bad box
    size fails in milliseconds rather than after a download and a dock.

    Example
    -------
    >>> validate("3PTB", "BEN", "c1ccc(cc1)C(=[NH2+])N", "vina")  # doctest: +SKIP
    """
    request = build_redock_input(
        pdb_id=pdb_id,
        ligand_resname=lig_resname,
        smiles=smiles,
        box=box,
        exhaustiveness=exhaustiveness,
        seed=seed,
        embed_seed=embed_seed,
    )
    # Checked before the download, so a missing Vina is reported immediately
    # instead of after several minutes of network and file preparation.
    vina_path = resolve_vina(vina_exe)

    workdir = Path(workdir)
    warnings: list[str] = [
        "A redocking RMSD validates this receptor preparation for this target only. "
        "It is not evidence that any other ligand binds, and the Vina score is not "
        "a measured affinity.",
    ]

    pdb_path = fetch_pdb(request.pdb_id, workdir)
    center = split_receptor_ligand(pdb_path, request.ligand_resname, workdir, warnings=warnings)
    prepare(request.smiles, workdir, embed_seed=request.embed_seed)
    out, score = dock(
        vina_path,
        workdir,
        center,
        box=request.box,
        exhaustiveness=request.exhaustiveness,
        seed=request.seed,
    )
    rmsd = pose_rmsd(out, resolve_within(workdir, "lig_native.pdb"))

    if rmsd >= RMSD_PASS_THRESHOLD_A:
        warnings.append(
            f"FAILED at {rmsd:.2f} A. Do not report poses from this setup. Check the "
            "ligand protonation state, ring conformation, box placement, and whether "
            "a cofactor or metal was dropped from the receptor."
        )

    return RedockResult(
        pdb_id=request.pdb_id,
        ligand_resname=request.ligand_resname,
        smiles=request.smiles,
        symm_rmsd_angstrom=round(rmsd, 3),
        passed=rmsd < RMSD_PASS_THRESHOLD_A,
        vina_score_kcal_per_mol=score,
        box_size_angstrom=request.box,
        exhaustiveness=request.exhaustiveness,
        vina_seed=request.seed,
        embed_seed=request.embed_seed,
        vina_version=vina_version(vina_path),
        source_url=f"https://www.rcsb.org/structure/{request.pdb_id}",
        warnings=warnings,
    )


if __name__ == "__main__":  # pragma: no cover
    import argparse
    import json

    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--pdb", default="3PTB")
    parser.add_argument("--ligand", default="BEN", help="three-letter component ID")
    parser.add_argument("--smiles", default="c1ccc(cc1)C(=[NH2+])N")
    parser.add_argument("--vina", default=os.environ.get("VINA_EXE", "vina"))
    parser.add_argument("--workdir", default="redock_validation")
    args = parser.parse_args()

    result = validate(args.pdb, args.ligand, args.smiles, args.vina, args.workdir)
    print(json.dumps(result.model_dump(mode="json"), indent=2))
    raise SystemExit(0 if result.passed else 1)
