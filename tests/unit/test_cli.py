from igs.cli import build_parser


def test_parser_accepts_offline_and_reset() -> None:
    args = build_parser().parse_args(["--offline", "--reset"])

    assert args.offline is True
    assert args.reset is True
