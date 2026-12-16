"""GHCR manifest operations. Only the publisher can promote a prepared index."""
import hashlib
import json
import re
import urllib.parse
import urllib.request

ACCEPT = ", ".join((
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
))


def digest(raw):
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def request(package, reference, auth, payload=None):
    query = urllib.parse.urlencode({"service": "ghcr.io", "scope": f"repository:{package}:pull,push"})
    token = urllib.request.Request("https://ghcr.io/token?" + query, headers={"Authorization": "Basic " + auth})
    with urllib.request.urlopen(token, timeout=30) as response:
        bearer = json.load(response)["token"]
    headers = {"Authorization": "Bearer " + bearer, "Accept": ACCEPT}
    if payload is not None:
        headers["Content-Type"] = json.loads(payload)["mediaType"]
    req = urllib.request.Request(
        f"https://ghcr.io/v2/{package}/manifests/{reference}",
        method="PUT" if payload else "GET", data=payload, headers=headers,
    )
    with urllib.request.urlopen(req, timeout=60) as response:
        body = response.read()
        if response.headers.get("Docker-Content-Digest") != digest(payload or body):
            raise ValueError("GHCR manifest digest mismatch")
        return body


def child(package, reference, auth, arch, image_id):
    raw = request(package, reference, auth)
    manifest = json.loads(raw)
    if (manifest["schemaVersion"] != 2 or manifest["config"]["digest"] != image_id
            or not re.fullmatch("sha256:[0-9a-f]{64}", image_id)):
        raise ValueError("GHCR child does not match the tested image configuration")
    return {"mediaType": manifest["mediaType"], "size": len(raw), "digest": digest(raw),
            "platform": {"os": "linux", "architecture": arch}}


def index(children):
    if (len(children) != 2 or len({c["digest"] for c in children}) != 2
            or [c["platform"] for c in children] != [
                {"os": "linux", "architecture": arch} for arch in ("amd64", "arm64")
            ]):
        raise ValueError("Expected distinct linux/amd64 and linux/arm64 children")
    return json.dumps({"schemaVersion": 2, "mediaType": "application/vnd.oci.image.index.v1+json",
                       "manifests": children}, separators=(",", ":")).encode()
