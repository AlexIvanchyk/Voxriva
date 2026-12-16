import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import platforms
import publish
import registry
import release_metadata as metadata


class PairTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        env = patch.dict(os.environ, {
            "GITHUB_REPOSITORY": "example/source", "GITHUB_RUN_ID": "10",
            "GITHUB_RUN_ATTEMPT": "1", "PUBLISH_REQUESTED": "false",
        })
        env.start()
        self.addCleanup(env.stop)
        self.args = ("1.2.3", "a" * 40, "example/app", "example/mcp")
        self.origin = (metadata.CI_WORKFLOW, "push")
        for arch in platforms.ARCHES:
            root = self.root / arch
            root.mkdir()
            (root / "source-checks.json").write_text("{}")
            (root / "Voxriva-1.2.3-operator.tar.gz").write_bytes(b"operator")
            for role, archive in (("application", "voxriva-image.tar"), ("mcp", "voxriva-mcp-image.tar")):
                folder = root / role
                folder.mkdir()
                for file in ("SHA256SUMS", "APP-CHECKS-PASSED", archive):
                    (folder / file).write_text(file)
                metadata.write_json(folder / "image-inspect.json", [{
                    "Id": registry.digest((arch + role).encode()), "Os": "linux", "Architecture": arch,
                    "Config": {"Labels": {"org.opencontainers.image.revision": self.args[1],
                                         "org.opencontainers.image.version": self.args[0]}},
                }])
            with patch.dict(os.environ, DOCKER_DEFAULT_PLATFORM="linux/" + arch):
                metadata.index_bundle(root, *self.args, self.origin)

    def pair(self, assemble=True):
        return metadata.pair(self.root, *self.args, None, self.origin, assemble=assemble)

    def test_complete_pair_and_modified_archive(self):
        data = self.pair()
        self.assertEqual(self.pair(False), data)
        for record in data["images"].values():
            self.assertEqual(set(record["platforms"]), {"amd64", "arm64"})
        (self.root / "arm64/mcp/voxriva-mcp-image.tar").write_bytes(b"modified")
        with self.assertRaises(ValueError):
            self.pair(False)

    def test_reuse_checks_identity_of_both_native_runs(self):
        self.pair()
        approved = {
            "source": "example/source", "revision": self.args[1],
            "workflow": self.origin[0], "event": self.origin[1],
            "run_id": "10", "run_attempt": "1",
            "validated_for_run_id": "11", "validated_for_run_attempt": "1",
        }
        with patch.dict(os.environ, GITHUB_RUN_ID="11"):
            self.assertEqual(metadata.pair(self.root, *self.args, approved, None)["run_id"], "10")
            with self.assertRaisesRegex(ValueError, "workflow provenance"):
                metadata.pair(self.root, *self.args, dict(approved, run_attempt="2"), None)

    def test_wrong_loaded_architecture_fails_before_tagging(self):
        data = self.pair()
        record = data["images"]["application"]["platforms"]["amd64"]
        image = {"Id": record["image_id"], "Architecture": "arm64", "Os": "linux",
                 "Config": {"Labels": {}}}
        with patch.object(platforms.subprocess, "run") as docker, patch.object(
            platforms.subprocess, "check_output", return_value=json.dumps([image])
        ), self.assertRaisesRegex(ValueError, "Loaded image"):
            platforms.load_images(self.root, data["images"], *self.args[:2])
        docker.assert_called_once()
        self.assertEqual(docker.call_args.args[0][:2], ["docker", "load"])

    def test_reindexed_wrong_platform_is_rejected(self):
        root = self.root / "arm64"
        path = root / "application/image-inspect.json"
        path.write_text(path.read_text().replace("arm64", "amd64"))
        (root / "SHA256SUMS").unlink()
        metadata.write_checksums(root)
        with self.assertRaisesRegex(ValueError, "Invalid arm64"):
            self.pair()

    def test_different_operator_bundle_is_rejected(self):
        root = self.root / "arm64"
        (root / "Voxriva-1.2.3-operator.tar.gz").write_bytes(b"different")
        (root / "SHA256SUMS").unlink()
        metadata.write_checksums(root)
        with self.assertRaisesRegex(ValueError, "disagree"):
            self.pair()


class RegistryTests(unittest.TestCase):
    def test_child_requires_exact_config(self):
        body = json.dumps({"schemaVersion": 2, "mediaType": "fixture",
                           "config": {"digest": registry.digest(b"other")}}).encode()
        with patch.object(registry, "request", return_value=body), self.assertRaises(ValueError):
            registry.child("example/app", "test", "auth", "arm64", registry.digest(b"tested"))

    def test_two_distinct_native_descriptors_required(self):
        rows = [{"platform": {"os": "linux", "architecture": arch}, "digest": registry.digest(arch.encode())}
                for arch in platforms.ARCHES]
        self.assertEqual(json.loads(registry.index(rows))["manifests"], rows)
        for children in (rows[:1], rows * 2, [rows[0], rows[0]], [rows[0], dict(rows[1], digest=rows[0]["digest"])]):
            with self.assertRaises(ValueError):
                registry.index(children)

    def test_existing_version_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as work:
            metadata.write_json(Path(work) / "config.json", {"auths": {"ghcr.io": {"auth": "fixture"}}})
            data = {"images": {"application": {"reference": "ghcr.io/example/app:1.0.0"}}, "version": "1.0.0"}
            with patch.dict(os.environ, DOCKER_CONFIG=work, APPLICATION_PACKAGE="example/app", MCP_PACKAGE="example/mcp"), \
                    patch.object(publish, "registry_head", return_value=(200, "other")), \
                    patch.object(publish, "prepare") as stage, self.assertRaises(RuntimeError):
                publish.publish(data)
            stage.assert_not_called()

    def test_backfill_reuses_only_original_amd64_and_pushes_arm64(self):
        manifest, config = registry.digest(b"old"), registry.digest(b"config")
        record = {"reference": "ghcr.io/example/app:0.4.0", "platforms": {
            "arm64": {"image_id": registry.digest(b"new-config")},
        }}
        children = [
            {"platform": {"os": "linux", "architecture": arch}, "digest": dig}
            for arch, dig in zip(platforms.ARCHES, (manifest, registry.digest(b"new")), strict=True)
        ]
        with patch.object(registry, "child", side_effect=children) as fetch, patch.object(publish.subprocess, "run") as push:
            self.assertEqual(publish.prepare("example/app", record, "auth", (manifest, config)),
                             registry.index(children))
            self.assertEqual(fetch.call_args_list[0].args, ("example/app", manifest, "auth", "amd64", config))
            push.assert_called_once()
            self.assertIn("linux/arm64", push.call_args.args[0])
            self.assertNotIn(record["reference"], push.call_args.args[0])
        with patch.object(registry, "child", return_value=children[1]), self.assertRaises(ValueError):
            publish.prepare("example/app", record, "auth", (manifest, config))
