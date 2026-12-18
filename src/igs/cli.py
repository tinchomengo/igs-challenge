import argparse


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="igs",
        description="Load customers, reconcile payment events and classify messages.",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="use the keyword classifier instead of the LLM (no API key needed)",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="delete var/app.db before running",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    build_parser().parse_args(argv)
    print("pipeline not implemented yet")
    return 0
