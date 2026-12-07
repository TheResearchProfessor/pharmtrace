"""Tests for the redocking harness's parsing logic.

These run offline and without RDKit, Meeko, Open Babel or a Vina binary. They
cover the column-aligned PDB/PDBQT handling, which is where silent errors live:
a misread coordinate column shifts the search box, and a misread element column
changes which atoms enter the RMSD.
"""

import pytest

from pharmtrace.docking import redock


def pdb_line(
    record="HETATM",
    serial=1,
    name="C1",
    altloc=" ",
    resname="BEN",
    chain="A",
    resseq=1,
    x=0.0,
    y=0.0,
    z=0.0,
    element="C",
):
    """Build a column-correct PDB record (PDB v3.3 fixed-width layout)."""
    return (
        f"{record:<6}"
        f"{serial:>5}"
        f" "
        f"{name:^4}"
        f"{altloc:1}"
        f"{resname:>3}"
        f" "
        f"{chain:1}"
        f"{resseq:>4}"
        f"    "
        f"{x:>8.3f}{y:>8.3f}{z:>8.3f}"
        f"{1.00:>6.2f}{0.00:>6.2f}"
        f"          "
        f"{element:>2}"
    )


def pdbqt_line(
    serial=1, name="C1", resname="UNL", x=0.0, y=0.0, z=0.0, charge=0.0, autodock_type="C"
):
    """Build a column-correct PDBQT record as AutoDock Vina writes them.

    PDBQT differs from PDB in the tail: columns 71-76 hold the partial charge
    and columns 78-79 hold the AutoDock atom type, where plain PDB puts the
    element in columns 77-78. Reading the wrong window yields a one-character
    shift that silently mangles element perception, so the offsets are pinned
    by a test rather than trusted.
    """
    return (
        f"{'ATOM':<6}{serial:>5} {name:^4} {resname:>3} A{1:>4}    "
        f"{x:>8.3f}{y:>8.3f}{z:>8.3f}"
        f"{1.00:>6.2f}{0.00:>6.2f}"
        f"{charge:>10.3f}"
        f" {autodock_type:<2}"
    )


def test_pdb_line_fixture_is_column_correct():
    line = pdb_line(resname="BEN", x=1.5, y=-2.5, z=3.0, element="N")
    assert line[0:6] == "HETATM"
    assert line[17:20] == "BEN"
    assert float(line[30:38]) == 1.5
    assert float(line[38:46]) == -2.5
    assert float(line[46:54]) == 3.0
    assert line[76:78] == " N", "plain PDB carries the element in columns 77-78"


def test_pdbqt_fixture_puts_the_autodock_type_where_vina_does():
    line = pdbqt_line(x=1.5, autodock_type="NA")
    assert float(line[30:38]) == 1.5, "coordinate columns match plain PDB"
    assert line[77:79] == "NA", "PDBQT carries the atom type in columns 78-79"


def test_split_receptor_ligand_centroid_and_files(tmp_path):
    entry = tmp_path / "TEST.pdb"
    entry.write_text(
        "\n".join(
            [
                pdb_line("ATOM", 1, "CA", resname="GLY", x=10.0, y=10.0, z=10.0, element="C"),
                pdb_line("ATOM", 2, "CB", resname="GLY", x=11.0, y=11.0, z=11.0, element="C"),
                pdb_line("HETATM", 3, "C1", resname="BEN", x=0.0, y=0.0, z=0.0),
                pdb_line("HETATM", 4, "C2", resname="BEN", x=2.0, y=4.0, z=6.0),
                pdb_line("HETATM", 5, "O", resname="HOH", x=99.0, y=99.0, z=99.0, element="O"),
            ]
        )
        + "\n"
    )

    center = redock.split_receptor_ligand(entry, "BEN", tmp_path)

    # Centroid of the two BEN atoms only; waters must not drag it.
    assert center == pytest.approx((1.0, 2.0, 3.0))

    receptor = (tmp_path / "rec.pdb").read_text()
    ligand = (tmp_path / "lig_native.pdb").read_text()
    assert receptor.count("ATOM") == 2
    assert "BEN" not in receptor
    assert "HOH" not in receptor  # HETATM waters are excluded from the receptor
    assert ligand.count("HETATM") == 2
    assert "HOH" not in ligand


def test_split_receptor_ligand_keeps_one_altloc(tmp_path):
    entry = tmp_path / "ALT.pdb"
    entry.write_text(
        "\n".join(
            [
                pdb_line("HETATM", 1, "C1", altloc="A", resname="BEN", x=0.0, y=0.0, z=0.0),
                pdb_line("HETATM", 2, "C1", altloc="B", resname="BEN", x=10.0, y=10.0, z=10.0),
            ]
        )
        + "\n"
    )

    center = redock.split_receptor_ligand(entry, "BEN", tmp_path)

    # Averaging both conformations would give (5, 5, 5) and a box centred on
    # empty space. Only conformer A is kept.
    assert center == pytest.approx((0.0, 0.0, 0.0))
    assert (tmp_path / "lig_native.pdb").read_text().count("HETATM") == 1


def test_missing_ligand_raises_with_the_residue_name(tmp_path):
    entry = tmp_path / "NOLIG.pdb"
    entry.write_text(pdb_line("ATOM", 1, "CA", resname="GLY", element="C") + "\n")

    with pytest.raises(ValueError, match="XXX"):
        redock.split_receptor_ligand(entry, "XXX", tmp_path)


def test_model1_to_pdb_takes_first_pose_and_drops_hydrogens(tmp_path):
    out = tmp_path / "out.pdbqt"
    out.write_text(
        "\n".join(
            [
                "MODEL 1",
                pdbqt_line(1, "C1", x=1.0, y=1.0, z=1.0, autodock_type="A"),  # aromatic C
                pdbqt_line(2, "N1", x=2.0, y=2.0, z=2.0, autodock_type="NA"),  # H-accepting N
                pdbqt_line(3, "H1", x=3.0, y=3.0, z=3.0, autodock_type="HD"),  # polar H
                "ENDMDL",
                "MODEL 2",
                pdbqt_line(1, "C1", x=9.0, y=9.0, z=9.0, autodock_type="A"),
                "ENDMDL",
            ]
        )
        + "\n"
    )

    block = redock._model1_to_pdb(out)
    lines = [ln for ln in block.splitlines() if ln.startswith(("ATOM", "HETATM"))]

    assert len(lines) == 2, "hydrogens must be dropped for heavy-atom RMSD"
    assert float(lines[0][30:38]) == 1.0, "pose 2 must not leak in"
    # AutoDock types are mapped back to real elements or RDKit misreads the molecule.
    assert lines[0][76:78] == " C"
    assert lines[1][76:78] == " N"


def test_model1_to_pdb_rejects_empty_output(tmp_path):
    out = tmp_path / "empty.pdbqt"
    out.write_text("MODEL 1\nENDMDL\n")
    with pytest.raises(ValueError, match="No pose"):
        redock._model1_to_pdb(out)


def test_every_autodock_type_maps_to_a_real_element():
    allowed = {"C", "N", "O", "S", "H", "F", "Cl", "Br", "I", "P"}
    assert set(redock.AUTODOCK_TYPE_TO_ELEMENT.values()) <= allowed


def test_result_records_what_is_needed_to_reproduce_it():
    result = redock.RedockResult(
        pdb_id="3PTB",
        ligand_resname="BEN",
        smiles="c1ccc(cc1)C(=[NH2+])N",
        symm_rmsd_angstrom=0.36,
        passed=True,
        vina_score_kcal_per_mol=-5.9,
        box_size_angstrom=20.0,
        exhaustiveness=16,
        vina_seed=42,
        embed_seed=0xF00D,
    )
    assert result.passed is True
    assert result.threshold_angstrom == redock.RMSD_PASS_THRESHOLD_A
    for field in ("box_size_angstrom", "exhaustiveness", "vina_seed", "embed_seed"):
        assert getattr(result, field) is not None


def test_failing_rmsd_is_not_recorded_as_a_pass():
    result = redock.RedockResult(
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
    assert result.passed is False
    assert result.symm_rmsd_angstrom > result.threshold_angstrom


def test_importing_pharmtrace_does_not_need_the_docking_stack():
    """The core package must import with only httpx and pydantic present."""
    import pharmtrace.docking  # noqa: F401  (import must not raise)

    assert "rdkit" not in str(redock.prepare.__code__.co_names), (
        "RDKit must be imported lazily inside functions, not at module scope"
    )
