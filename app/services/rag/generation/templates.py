"""UTF-8 prompt files are read at service startup."""

from pathlib import Path


def prompt(name):
    body = (
        Path(__file__)
        .with_name("prompts")
        .joinpath(name + ".md")
        .read_text(encoding="utf-8")
        .strip()
    )
    if not body:
        raise ValueError(f"Empty prompt: {name}")
    return body
