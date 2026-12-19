"""Terminal output helpers shared by the commands."""

import sys

import click

# Carriage return plus "erase to end of line": wipes a progress bar mid-draw so
# a warning starts on a clean line; the bar redraws itself beneath it.
_CLEAR_LINE = "\r\x1b[K"


def _stderr_is_tty() -> bool:
    return sys.stderr.isatty()


def warn(message: str) -> None:
    """Print a warning to stderr, on a clean line even while a progress bar runs.

    Piped output gets no control codes, so logs stay plain.
    """
    tty = _stderr_is_tty()
    prefix = _CLEAR_LINE if tty else ""
    click.echo(prefix + click.style(message, fg="yellow"), err=True, color=tty)
