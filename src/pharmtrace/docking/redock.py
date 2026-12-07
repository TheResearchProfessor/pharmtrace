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

import os
import subprocess
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from pharmtrace.clients.http import make_client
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
    retrieved_at: Any = Field(default_factory=utc_now)
    source: str = "RCSB PDB"
    source_url: str = "https://www.rcsb.org/"
    warnings: list[str] = Field(default_factory=list)


def _require(module: str, name: str) -> Any:
    try:
        return __import__(module, fromlist=["*"])
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise ImportError(_MISSING.format(name=name)) from exc


def fetch_pdb(pdb_id: str, workdir: str | Path) -> Path:
    """Download a PDB entry, caching it in ``workdir``."""
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    path = workdir / f"{pdb_id}.pdb"
    if path.exists():
        return path
    with make_client() as http:
        response = http.get(f"{RCSB_DOWNLOAD}/{pdb_id}.pdb", headers={"Accept": "text/plain"})
        response.raise_for_status()
        path.write_text(response.text)
    return path


def split_receptor_ligand(
    pdb_path: str | Path, lig_resname: str, workdir: str | Path
) -> tuple[float, float, float]:
    """Split a PDB into receptor and native ligand; return the ligand centroid.

    Only ATOM records go to the receptor, so crystallographic waters, ions and
    cofactors recorded as HETATM are dropped. That is the right default for a
    redocking control but the wrong default when a cofactor or a structural
    metal forms part of the site: handle those explicitly rather than relying on
    this function.
    """
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    receptor: list[str] = []
    ligand: list[str] = []
    for line in Path(pdb_path).read_text().splitlines():
        if line.startswith("ATOM"):
            receptor.append(line)
        elif line.startswith("HETATM") and line[17:20].strip() == lig_resname:
            ligand.append(line)

    if not ligand:
        raise ValueError(
            f"Ligand residue {lig_resname!r} was not found in {pdb_path}. "
            "Check the three-letter chemical component ID in the entry."
        )

    altlocs = {line[16] for line in ligand} - {" "}
    if altlocs:
        # Mixing alternate conformations would place one ligand's atoms at two
        # positions and inflate both the centroid error and the RMSD.
        keep = sorted(altlocs)[0]
        ligand = [line for line in ligand if line[16] in (" ", keep)]

    (workdir / "rec.pdb").write_text("\n".join(receptor) + "\nEND\n")
    (workdir / "lig_native.pdb").write_text("\n".join(ligand) + "\nEND\n")

    xs = [float(line[30:38]) for line in ligand]
    ys = [float(line[38:46]) for line in ligand]
    zs = [float(line[46:54]) for line in ligand]
    n = len(ligand)
    return (sum(xs) / n, sum(ys) / n, sum(zs) / n)


def prepare(smiles: str, workdir: str | Path, embed_seed: int = 0xF00D) -> None:
    """Write receptor and ligand PDBQT files.

    The SMILES must already carry the protonation state expected at the assay
    pH. Vina does not assign one, and docking a neutral form of a ligand that is
    charged at physiological pH is a common and silent source of wrong poses.
    """
    workdir = Path(workdir)
    chem = _require("rdkit.Chem", "RDKit")
    allchem = _require("rdkit.Chem.AllChem", "RDKit")
    meeko = _require("meeko", "Meeko")
    pybel = _require("openbabel.pybel", "Open Babel")

    receptor = next(pybel.readfile("pdb", str(workdir / "rec.pdb")))
    receptor.OBMol.AddPolarHydrogens()
    receptor.write("pdbqt", str(workdir / "rec.pdbqt"), overwrite=True, opt={"r": None, "c": None})

    mol = chem.MolFromSmiles(smiles)
    if mol is None:
        raise ValueError(f"RDKit could not parse SMILES: {smiles!r}")
    mol = chem.AddHs(mol)
    if allchem.EmbedMolecule(mol, randomSeed=embed_seed) != 0:
        raise RuntimeError("RDKit failed to generate a 3D conformer for the ligand.")
    allchem.MMFFOptimizeMolecule(mol)

    pdbqt, ok, err = meeko.PDBQTWriterLegacy.write_string(
        meeko.MoleculePreparation().prepare(mol)[0]
    )
    if not ok:
        raise RuntimeError(f"Meeko failed to write ligand PDBQT: {err}")
    (workdir / "lig.pdbqt").write_text(pdbqt)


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
    out = workdir / "out.pdbqt"
    cmd = [
        vina_exe,
        "--receptor",
        str(workdir / "rec.pdbqt"),
        "--ligand",
        str(workdir / "lig.pdbqt"),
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
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    if proc.returncode:
        raise RuntimeError(f"Vina exited {proc.returncode}: {proc.stderr[:500]}")

    score = None
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] == "1":
            try:
                score = float(parts[1])
            except ValueError:
                pass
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
        raise ValueError(f"No pose found in {docked_pdbqt}")
    return "\n".join(lines) + "\nEND\n"


def pose_rmsd(docked_pdbqt: str | Path, native_pdb: str | Path) -> float:
    """Symmetry-corrected heavy-atom RMSD between the top pose and the native one."""
    chem = _require("rdkit.Chem", "RDKit")
    srms = _require("spyrmsd.rmsd", "spyrmsd")
    smol = _require("spyrmsd.molecule", "spyrmsd")

    docked = chem.MolFromPDBBlock(_model1_to_pdb(docked_pdbqt), removeHs=True, sanitize=False)
    native = chem.MolFromPDBFile(str(native_pdb), removeHs=True, sanitize=False)
    if docked is None or native is None:
        raise ValueError("RDKit could not read the docked or native ligand.")

    a = smol.Molecule.from_rdkit(docked)
    b = smol.Molecule.from_rdkit(native)
    a.strip()
    b.strip()
    if a.coordinates.shape != b.coordinates.shape:
        raise ValueError(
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

    Example
    -------
    >>> validate("3PTB", "BEN", "c1ccc(cc1)C(=[NH2+])N", "vina")  # doctest: +SKIP
    """
    workdir = Path(workdir)
    pdb_path = fetch_pdb(pdb_id, workdir)
    center = split_receptor_ligand(pdb_path, lig_resname, workdir)
    prepare(smiles, workdir, embed_seed=embed_seed)
    out, score = dock(vina_exe, workdir, center, box=box, exhaustiveness=exhaustiveness, seed=seed)
    rmsd = pose_rmsd(out, workdir / "lig_native.pdb")

    warnings: list[str] = [
        "A redocking RMSD validates this receptor preparation for this target only. "
        "It is not evidence that any other ligand binds, and the Vina score is not "
        "a measured affinity.",
    ]
    if rmsd >= RMSD_PASS_THRESHOLD_A:
        warnings.append(
            f"FAILED at {rmsd:.2f} A. Do not report poses from this setup. Check the "
            "ligand protonation state, ring conformation, box placement, and whether "
            "a cofactor or metal was dropped from the receptor."
        )

    return RedockResult(
        pdb_id=pdb_id,
        ligand_resname=lig_resname,
        smiles=smiles,
        symm_rmsd_angstrom=round(rmsd, 3),
        passed=rmsd < RMSD_PASS_THRESHOLD_A,
        vina_score_kcal_per_mol=score,
        box_size_angstrom=box,
        exhaustiveness=exhaustiveness,
        vina_seed=seed,
        embed_seed=embed_seed,
        vina_version=vina_version(vina_exe),
        source_url=f"https://www.rcsb.org/structure/{pdb_id}",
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
