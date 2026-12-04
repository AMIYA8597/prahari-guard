"""PRAHARI CLI entrypoint."""

import typer

app = typer.Typer(name="prahari", help="PRAHARI operations and developer CLI.", no_args_is_help=True)


@app.callback()
def main() -> None:
    """PRAHARI CLI root command."""
