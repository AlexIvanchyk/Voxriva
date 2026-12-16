#!/usr/bin/env python3
"""Publish verified local images; never rebuild or replace an existing version."""

import json
import os
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


def registry_head(package: str, version: str, auth: str) -> tuple[int, str | None]:
    query = urllib.parse.urlencode(
        {"service": "ghcr.io", "scope": f"repository:{package}:pull,push"}
    )
    token_request = urllib.request.Request(
        "https://ghcr.io/token?" + query, headers={"Authorization": "Basic " + auth}
    )
    try:
        with urllib.request.urlopen(token_request, timeout=30) as response:
            token = json.load(response)["token"]
        request = urllib.request.Request(
            f"https://ghcr.io/v2/{package}/manifests/{version}",
            method="HEAD",
            headers={
                "Authorization": "Bearer " + token,
                "Accept": "application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json",
            },
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.headers.get("Docker-Content-Digest")
    except urllib.error.HTTPError as error:
        if error.url.startswith("https://ghcr.io/v2/") and error.code == 404:
            return 404, None
        raise RuntimeError(
            f"Registry authentication or manifest check failed (HTTP {error.code})"
        ) from None
    except (urllib.error.URLError, TimeoutError):
        raise RuntimeError(
            "Registry request failed; absence has not been established"
        ) from None


def prepare(package, record, auth, original=None):
    from platforms import local_tag
    from registry import child, index

    children = []
    for arch in ("amd64", "arm64"):
        if arch == "amd64" and original:
            manifest, image_id = original
            descriptor = child(package, manifest, auth, arch, image_id)
            if descriptor["digest"] != manifest:
                raise ValueError("Original AMD64 digest changed")
        else:
            image_id = record["platforms"][arch]["image_id"]
            stage = local_tag(record, arch)
            subprocess.run(["docker", "push", "--platform", f"linux/{arch}", stage], check=True)
            descriptor = child(package, stage.split(":")[1], auth, arch, image_id)
        children.append(descriptor)
    return index(children)


def publish(data, originals=None):
    from registry import digest, request

    config = json.loads((Path(os.environ["DOCKER_CONFIG"]) / "config.json").read_text())
    auth = config["auths"]["ghcr.io"]["auth"]
    packages = {"application": os.environ["APPLICATION_PACKAGE"], "mcp": os.environ["MCP_PACKAGE"]}
    version = data["version"]

    def check_target(role, package):
        if data["images"][role]["reference"] != f"ghcr.io/{package}:{version}":
            raise RuntimeError("Publication target differs from the verified candidate")
        expected = (200, originals[role][0]) if originals else (404, None)
        if registry_head(package, version, auth) != expected:
            raise RuntimeError("Unexpected existing tag or changed original manifest")

    for role, package in packages.items():
        check_target(role, package)
    # Prepare and verify all child descriptors before changing either version tag.
    indexes = {
        role: prepare(package, data["images"][role], auth, originals[role] if originals else None)
        for role, package in packages.items()
    }
    digests = {}
    for role, package in packages.items():
        check_target(role, package)
        index = indexes[role]
        request(package, version, auth, index)
        if request(package, version, auth) != index:
            raise RuntimeError("Published index differs from its verified descriptors")
        record = data["images"][role]
        platforms = {}
        for descriptor in json.loads(index)["manifests"]:
            arch = descriptor["platform"]["architecture"]
            manifest = descriptor["digest"]
            image_id = (originals[role][1] if originals and arch == "amd64"
                        else record["platforms"][arch]["image_id"])
            if digest(request(package, manifest, auth)) != manifest:
                raise ValueError("Published child is unavailable or changed")
            platforms[arch] = {"image_id": image_id, "manifest_digest": manifest}
        digests[role] = {"reference": record["reference"], "manifest_digest": digest(index),
                         "platforms": platforms}
        (Path(os.environ["RUNNER_TEMP"]) / "published-digests.json").write_text(
            json.dumps(
                {
                    "version": data["version"],
                    "revision": data["revision"],
                    "candidate": {
                        "source": data["source"],
                        "run_id": data["run_id"],
                        "run_attempt": data["run_attempt"],
                    },
                    "publisher": {
                        "run_id": os.environ["GITHUB_RUN_ID"],
                        "run_attempt": os.environ["GITHUB_RUN_ATTEMPT"],
                    },
                    "complete": len(digests) == len(packages),
                    "images": digests,
                },
                indent=2,
            )
            + "\n"
        )


def main():
    data = json.loads((Path(os.environ["RELEASE_OUTPUT"]) / "release.json").read_text())
    if (os.environ.get("PUBLISH_REQUESTED") != "true"
            or os.environ.get("GITHUB_REF") != "refs/tags/v" + data["version"]
            or data["revision"] != os.environ["GITHUB_SHA"]):
        raise ValueError("Expected an explicit publication from the tested tag")
    publish(data)


if __name__ == "__main__":
    main()
