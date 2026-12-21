"""Smoke tests for the M0 scaffold."""

from tpres import __version__
from tpres.cli import build_parser


def test_version() -> None:
    assert __version__


def test_cli_parser_builds() -> None:
    parser = build_parser()
    assert parser is not None


def test_cli_version_exits_zero(capsys) -> None:
    import pytest

    from tpres.cli import main

    with pytest.raises(SystemExit) as excinfo:
        main(["--version"])
    assert excinfo.value.code == 0
    assert __version__ in capsys.readouterr().out
