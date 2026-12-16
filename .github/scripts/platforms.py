"""Combine independently gated native builds and validate loaded images before login."""
import json
import subprocess
from pathlib import Path

ARCHES = ("amd64", "arm64")
ROLES = ("application", "mcp")


def inspect_native(root, data, arch):
    for role in ROLES:
        record = data["images"][role]
        image = json.loads((root / role / "image-inspect.json").read_text())[0]
        labels = image["Config"]["Labels"]
        if (
            image["Os"] != "linux" or image["Architecture"] != arch
            or image["Id"] != record["image_id"]
            or labels["org.opencontainers.image.revision"] != data["revision"]
            or labels["org.opencontainers.image.version"] != data["version"]
            or not (root / record["archive"]).is_file()
            or (root / role / "RELEASE-BLOCKED").exists()
            or not (root / role / "APP-CHECKS-PASSED").is_file()
        ):
            raise ValueError(f"Invalid {arch} {role} candidate")


def load_images(root: Path, images, version, revision):
    for record in images.values():
        for arch, native in record["platforms"].items():
            subprocess.run(["docker", "load", "--input", str(root / native["archive"])], check=True)
            image = json.loads(subprocess.check_output(
                ["docker", "image", "inspect", native["image_id"]]
            ))[0]
            labels = image["Config"]["Labels"]
            if (image["Id"] != native["image_id"] or image["Os"] != "linux"
                    or image["Architecture"] != arch
                    or labels["org.opencontainers.image.revision"] != revision
                    or labels["org.opencontainers.image.version"] != version):
                raise ValueError("Loaded image differs from the native candidate")
            # Retain this image even when the next archive uses the same local tag.
            subprocess.run(["docker", "tag", image["Id"], local_tag(record, arch)], check=True)


def local_tag(record, arch):
    return record["reference"].split(":")[0] + ":candidate-" + record["platforms"][arch]["image_id"][7:]
