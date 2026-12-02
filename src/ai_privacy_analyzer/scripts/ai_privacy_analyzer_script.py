"""CLI script for the ai_privacy_analyzer package. This will be called on the command line"""

import click

from ai_privacy_analyzer.ai_privacy_analyzer import hello_world


@click.command()
@click.option("--message", prompt="message", help="Type a message to say")
@click.version_option()
def ai_privacy_analyzer_cli(message):
    """Example script. This function is referenced in setup.cfg"""
    click.echo(hello_world(message))
