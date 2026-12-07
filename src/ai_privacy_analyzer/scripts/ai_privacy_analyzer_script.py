"""CLI script for the ai_privacy_analyzer package."""

import json

import click

from ai_privacy_analyzer import clean_private_csv


# CLI 入口：讀 --input 的 CSV，清理後把摘要 JSON 印出來；輸入錯誤時印出訊息並結束。
@click.command()
@click.option(
    "--input",
    "input_path",
    required=True,
    type=click.Path(exists=True, dir_okay=False),
    help="Path to a hospital billing CSV (see README for the expected columns).",
)
@click.version_option()
def ai_privacy_analyzer_cli(input_path):
    """Clean a hospital billing CSV and print the summary as JSON."""
    try:
        result = clean_private_csv(input_path)
    except ValueError as error:
        raise click.ClickException(str(error)) from error
    click.echo(json.dumps(result, indent=2, sort_keys=True))
