"""Command-line entry point.

Exit codes are part of the contract, because these commands are meant to be
driven from Makefiles and CI:

* ``0`` -- the command succeeded. For ``redock``, the control also passed.
* ``1`` -- the command failed, or a ``redock`` control ran and did not pass.
* ``2`` -- the arguments were rejected (argparse's own convention).

A failed redocking control exiting non-zero is deliberate: a shell script that
treats "the pipeline ran" as "the pipeline is valid" would otherwise report
poses from a setup that cannot reproduce a known one.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

from pydantic import ValidationError

from pharmtrace.errors import InputError, PharmTraceError
from pharmtrace.tools import pdb, pubchem, pubmed, uniprot

EXIT_OK = 0
EXIT_FAILURE = 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pharmtrace", description="LLM-independent scientific retrieval tools"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("pubchem", help="Look up a compound in PubChem")
    p.add_argument("--name", required=True)

    p = sub.add_parser("pubmed", help="Search PubMed")
    p.add_argument("--query", required=True)
    p.add_argument("--limit", type=int, default=10)

    p = sub.add_parser("uniprot", help="Search UniProt")
    p.add_argument("--query", required=True)
    p.add_argument("--limit", type=int, default=10)

    p = sub.add_parser("pdb", help="Search RCSB PDB entries")
    p.add_argument("--query", required=True)
    p.add_argument("--limit", type=int, default=10)

    p = sub.add_parser(
        "redock",
        help="Validate a docking setup by redocking a ligand with a known pose",
    )
    p.add_argument("--pdb", required=True, help="PDB entry ID, e.g. 3PTB")
    p.add_argument("--ligand", required=True, help="three-letter component ID, e.g. BEN")
    p.add_argument("--smiles", required=True, help="ligand SMILES at the assay pH")
    p.add_argument("--vina", default=os.environ.get("VINA_EXE", "vina"))
    p.add_argument("--workdir", default="redock_validation")
    p.add_argument("--box", type=float, default=20.0, help="search box edge in angstroms")
    p.add_argument("--exhaustiveness", type=int, default=16)
    p.add_argument("--seed", type=int, default=42)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        payload: dict[str, Any]
        failed_control = False

        if args.command == "pubchem":
            payload = pubchem.compound_lookup(args.name).model_dump(mode="json")
        elif args.command == "pubmed":
            payload = pubmed.search(args.query, args.limit).model_dump(mode="json")
        elif args.command == "uniprot":
            payload = uniprot.search(args.query, args.limit).model_dump(mode="json")
        elif args.command == "pdb":
            payload = pdb.search(args.query, args.limit).model_dump(mode="json")
        elif args.command == "redock":
            from pharmtrace.docking import validate

            redock_result = validate(
                args.pdb,
                args.ligand,
                args.smiles,
                args.vina,
                args.workdir,
                box=args.box,
                exhaustiveness=args.exhaustiveness,
                seed=args.seed,
            )
            payload = redock_result.model_dump(mode="json")
            failed_control = not redock_result.passed
        else:  # pragma: no cover - argparse enforces the choices
            raise InputError(f"Unsupported command: {args.command}")

        print(json.dumps(payload, indent=2, ensure_ascii=False))

        # A failed redocking control must not look like success to a shell script.
        if failed_control:
            raise SystemExit(EXIT_FAILURE)

    except (PharmTraceError, ValidationError) as exc:
        _die(exc, hint=getattr(exc, "detail", None))
    except KeyboardInterrupt:  # pragma: no cover - interactive
        print(json.dumps({"error": "Interrupted", "message": "cancelled by user"}), file=sys.stderr)
        raise SystemExit(130) from None
    except Exception as exc:
        # Anything unexpected still leaves the shell with a non-zero status and
        # a machine-readable line on stderr rather than a traceback on stdout.
        _die(exc)


def _die(exc: BaseException, hint: str | None = None) -> None:
    body: dict[str, Any] = {"error": type(exc).__name__, "message": str(exc)}
    if hint:
        body["upstream_detail"] = hint
    print(json.dumps(body, indent=2, ensure_ascii=False), file=sys.stderr)
    raise SystemExit(EXIT_FAILURE) from exc


if __name__ == "__main__":
    main()
