"""CLI script for the ai_privacy_analyzer package."""

import json

import click

from ai_privacy_analyzer.ai_privacy_analyzer import analyze_private_csv


@click.command()
@click.option(
    "--input",
    "input_path",
    required=True,
    type=click.Path(exists=True, dir_okay=False),
    help="Path to the CSV file to analyze without exposing raw rows.",
)
@click.option(
    "--target",
    default=None,
    help="Optional numeric target column name (defaults to last numeric column).",
)
@click.option(
    "--group-by",
    "group_by",
    default=None,
    help="Optional categorical column name for grouped summary.",
)
@click.version_option()
def ai_privacy_analyzer_cli(input_path, target, group_by):
    """Run privacy-preserving CSV analysis and print deterministic JSON."""
    try:
        result = analyze_private_csv(input_path, target=target, group_by=group_by)
    except ValueError as error:
        raise click.ClickException(str(error)) from error
    click.echo(json.dumps(result, indent=2, sort_keys=True))
