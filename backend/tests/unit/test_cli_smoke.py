"""CLI entrypoint smoke tests."""

from typer.testing import CliRunner

from prahari.cli.app import app


def test_cli_help() -> None:
    runner = CliRunner()
    result = runner.invoke(app, ["--help"])

    assert result.exit_code == 0
    assert "PRAHARI" in result.output
