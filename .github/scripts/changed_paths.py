#!/usr/bin/env python3
"""Skip runtime work only when every changed path is clearly documentation."""

import json
import os
import subprocess
from pathlib import Path


def runtime_required(paths: list[str]) -> bool:
    docs_config = {
        "mkdocs.yml",
        "mkdocs.yaml",
        "requirements-docs.txt",
        "requirements-docs.in",
        "requirements-docs.lock",
        ".github/workflows/pages.yml",
        "LICENSE",
    }
    return any(
        not (
            path.endswith(".md")
            or path in docs_config
            or path.startswith("docs/")
        )
        for path in paths
    )


def main() -> None:
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    kind = os.environ["GITHUB_EVENT_NAME"]
    base = None
    if kind == "pull_request" and os.environ.get("CI_FORCE_RUNTIME") != "true":
        base = event.get("pull_request", {}).get("base", {}).get("sha")
    required = True  # Main, manual/release runs and missing PR history run all checks.
    if base and base != "0" * 40:
        result = subprocess.run(
            [
                "git",
                "diff",
                "--no-renames",
                "--name-only",
                "-z",
                base,
                os.environ["GITHUB_SHA"],
                "--",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        if result.returncode == 0:
            paths = [os.fsdecode(path) for path in result.stdout.split(b"\0") if path]
            required = runtime_required(paths)
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as stream:
        stream.write(f"runtime={str(required).lower()}\n")


if __name__ == "__main__":
    main()
