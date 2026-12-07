import argparse
import json
import os
import sys

from pharmtrace.tools import pdb, pubchem, pubmed, uniprot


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
    p.add_argument("--box", type=float, default=20.0)
    p.add_argument("--exhaustiveness", type=int, default=16)
    p.add_argument("--seed", type=int, default=42)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    try:
        if args.command == "pubchem":
            result = pubchem.compound_lookup(args.name)
        elif args.command == "pubmed":
            result = pubmed.search(args.query, args.limit)
        elif args.command == "uniprot":
            result = uniprot.search(args.query, args.limit)
        elif args.command == "pdb":
            result = pdb.search(args.query, args.limit)
        elif args.command == "redock":
            from pharmtrace.docking import validate

            result = validate(
                args.pdb,
                args.ligand,
                args.smiles,
                args.vina,
                args.workdir,
                box=args.box,
                exhaustiveness=args.exhaustiveness,
                seed=args.seed,
            )
        else:
            raise ValueError(f"Unsupported command: {args.command}")
        print(json.dumps(result.model_dump(mode="json"), indent=2, ensure_ascii=False))
        # A failed redocking control must not look like success to a shell script.
        if args.command == "redock" and not result.passed:
            raise SystemExit(1)
    except Exception as exc:
        print(
            json.dumps({"error": type(exc).__name__, "message": str(exc)}, indent=2),
            file=sys.stderr,
        )
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
