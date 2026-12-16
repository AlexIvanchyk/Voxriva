"""One-way 0.4.0 migration. Never select originals from user input or a mutable tag."""
import json
import os
import sys
from pathlib import Path

import platforms
import publish
import release_metadata
from source_release import require_remote_revision

REVISION = "66476d76bc41e82f6ce56e466cc92928121cb883"
ORIGINALS = {
    # (immutable published AMD64 manifest, exact configuration ID)
    "application": (
        "sha256:dfb8b87483ba5cd9e84cdcf8f101c31b0d236fb6d43165e52463cf27d390a518",
        "sha256:387ef0a847054df5d6ab70a1c7737e177e418a2fb2835c02c9e4796613f6d816",
    ),
    "mcp": (
        "sha256:5015be1c637892c6d958e46a26878f3273ded32325f5c726db928ab63a2246ab",
        "sha256:b36ebc4d8739012b2e21da3adeb1d682b5a83f20156266322ace9f11bd01ae54",
    ),
}


def main(mode):
    repository = "AlexIvanchyk/Voxriva"
    if (os.environ["GITHUB_REPOSITORY"] != repository
            or os.environ["GITHUB_REF"] != "refs/tags/v0.4.0-multiarch"
            or os.environ["GITHUB_EVENT_NAME"] != "workflow_dispatch"
            or os.environ["GITHUB_ACTOR"] != "AlexIvanchyk"
            or os.environ["DOCKER_DEFAULT_PLATFORM"] != "linux/arm64"):
        raise ValueError("Only the dedicated 0.4.0 maintenance tag may promote this pair")
    require_remote_revision(repository, "v0.4.0", REVISION)
    require_remote_revision(repository, "v0.4.0-multiarch", os.environ["GITHUB_SHA"])
    root = Path(os.environ["RUNNER_TEMP"]) / "arm64"
    release_metadata.verify_bundle(
        root, "0.4.0", REVISION, "alexivanchyk/voxriva", "alexivanchyk/voxriva-mcp",
        origin=(".github/workflows/arm64.yml", "workflow_dispatch"),
    )
    data = json.loads((root / "release.json").read_text())
    platforms.inspect_native(root, data, "arm64")
    data["images"] = {
        role: {"reference": image["reference"], "platforms": {"arm64": image}}
        for role, image in data["images"].items()
    }
    if mode == "load":
        platforms.load_images(root, data["images"], "0.4.0", REVISION)
    elif mode == "publish":
        publish.publish(data, ORIGINALS)
    else:
        raise ValueError("Expected load or publish")


if __name__ == "__main__":
    main(sys.argv[1])
