"""CLI script for the ai_privacy_analyzer package."""

import json

import click

from ai_privacy_analyzer import CleaningConfig, clean_private_csv


@click.command()
@click.option(
    "--input",
    "input_path",
    required=True,
    type=click.Path(exists=True, dir_okay=False),
    help="Path to the CSV file to clean without exposing raw rows.",
)
@click.option(
    "--drop-duplicates/--no-drop-duplicates",
    default=True,
    show_default=True,
    help="Remove exact duplicate rows.",
)
@click.option(
    "--max-missing-ratio",
    default=0.5,
    show_default=True,
    type=float,
    help="Maximum fraction of missing columns allowed per row (0.0 to 1.0).",
)
@click.option(
    "--iqr-multiplier",
    default=1.5,
    show_default=True,
    type=float,
    help="IQR multiplier used to filter extreme values on the target column.",
)
@click.option(
    "--min-value",
    default=None,
    type=float,
    help="Optional lower bound on the target column.",
)
@click.option(
    "--max-value",
    default=None,
    type=float,
    help="Optional upper bound on the target column.",
)
@click.option(
    "--target",
    default=None,
    help="Optional numeric target column name (defaults to last numeric column).",
)
@click.option(
    "--pipeline",
    "pipeline_json",
    default=None,
    help="Optional JSON array of composable cleaning step objects.",
)
@click.version_option()
def ai_privacy_analyzer_cli(input_path, pipeline_json, **kwargs):
    """Run deterministic CSV cleaning and print privacy-safe JSON."""
    try:
        parsed_pipeline = (
            json.loads(pipeline_json) if pipeline_json is not None else None
        )
        if parsed_pipeline is not None and not isinstance(parsed_pipeline, list):
            raise ValueError("--pipeline must be a JSON array.")
        result = clean_private_csv(
            input_path,
            config=CleaningConfig(**kwargs),
            pipeline=parsed_pipeline,
        )
    except (ValueError, json.JSONDecodeError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(json.dumps(result, indent=2, sort_keys=True))
