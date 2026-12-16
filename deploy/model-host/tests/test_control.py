from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

MODEL_HOST_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MODEL_HOST_DIR))

import control  # noqa: E402

CONFIG = MODEL_HOST_DIR / "deployment.json"
SPACE_REPO = "issdandavis/scbe-private-model-host"
SPACE_URL = "https://issdandavis-scbe-private-model-host.hf.space"
ENV = {
    "HF_TOKEN": "hf_test_token",
    "SCBE_GATEWAY_TOKEN": "test-gateway-token-that-is-at-least-32-characters",
}


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


class FakeProvider:
    def __init__(self, *, hardware: str = "cpu-basic", private: bool = True) -> None:
        self.commit = "1" * 40
        self.hardware = hardware
        self.private = private
        self.uploads = 0
        self.remote_files: dict[str, bytes] = {}

    def inspect(self, repo_id: str, _token: str) -> dict[str, object]:
        return {
            "repo_id": repo_id,
            "commit": self.commit,
            "private": self.private,
            "sdk": "docker",
            "disabled": False,
            "hardware": self.hardware,
            "requested_hardware": self.hardware,
            "storage": None,
            "stage": "RUNNING",
        }

    def upload(
        self,
        _repo_id: str,
        bundle_dir: Path,
        _token: str,
        parent_commit: str,
        _message: str,
    ) -> str:
        assert parent_commit == self.commit
        self.remote_files = {
            path.name: path.read_bytes()
            for path in bundle_dir.iterdir()
            if path.is_file()
        }
        assert set(self.remote_files) == {
            "app.py",
            "Dockerfile",
            "MODEL_PROVENANCE.json",
            "NOTICE.md",
            "README.md",
            "requirements.txt",
            "DEPLOYMENT.json",
        }
        self.uploads += 1
        self.commit = f"{self.uploads + 1}" * 40
        return self.commit

    def read_file(
        self, _repo_id: str, revision: str, filename: str, _token: str
    ) -> bytes:
        assert revision == self.commit
        return self.remote_files[filename]


def successful_probe(
    _url: str, _config: object, _hf_token: str, _gateway_token: str, _timeout: float
) -> str:
    return "a" * 64


def provider_with_current_remote(**provider_options: object) -> FakeProvider:
    config, _config_sha, source, _manifest, _bundle = control.validate_config(CONFIG)
    plan = control.create_plan(CONFIG, environ=ENV, created_at="2026-12-15T00:00:00Z")
    _marker, marker_raw, _marker_sha = control.deployment_marker(plan)
    provider = FakeProvider(**provider_options)
    provider.remote_files = {
        name: (source / name).read_bytes() for name in config["required_files"]
    }
    provider.remote_files["DEPLOYMENT.json"] = marker_raw
    return provider


class ValidationTests(unittest.TestCase):
    def test_exact_single_model_bundle_is_valid(self) -> None:
        config, _digest, _source, manifest, bundle = control.validate_config(CONFIG)
        self.assertEqual(
            "scbe-coding-agent-vtc-qwen15-v1-q4", config["model_pin"]["model_id"]
        )
        self.assertEqual(6, len(manifest))
        self.assertEqual(64, len(bundle))
        self.assertEqual("cpu-basic", config["space"]["hardware"])
        self.assertEqual(
            {"max_hourly": "0.00", "max_monthly": "0.00"}, config["cost_limits_usd"]
        )
        plan = control.create_plan(
            CONFIG, environ=ENV, created_at="2026-12-15T00:00:00Z"
        )
        _marker, _raw, marker_sha = control.deployment_marker(plan)
        self.assertEqual(
            "cd4d67291d51d305ed6fd7e215c4548a580995e132a2dd94aea8782c57e1b177",
            plan["source_manifest_sha256"],
        )
        self.assertEqual(
            "4b99b1609abcdf4d5c5047ebc199ca9c932e27145409ba6601964e59033c8ea9",
            plan["bundle_sha256"],
        )
        self.assertEqual(
            "f739000e03602d127d878c60906244e58ee82182bd9523cc5a729ee423823b64",
            marker_sha,
        )

    def test_paid_hardware_and_nonzero_cost_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            value = json.loads(CONFIG.read_text(encoding="utf-8"))
            path = Path(directory) / "deployment.json"
            value["space"]["hardware"] = "t4-small"
            write_json(path, value)
            with self.assertRaisesRegex(control.ModelHostError, "free cpu-basic"):
                control.validate_config(path)
            value["space"]["hardware"] = "cpu-basic"
            value["cost_limits_usd"]["max_hourly"] = "0.01"
            write_json(path, value)
            with self.assertRaisesRegex(control.ModelHostError, "exactly 0.00"):
                control.validate_config(path)

    def test_space_target_is_fixed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            value = json.loads(CONFIG.read_text(encoding="utf-8"))
            value["space"]["url"] = "https://other.hf.space"
            path = Path(directory) / "deployment.json"
            write_json(path, value)
            with self.assertRaisesRegex(control.ModelHostError, "approved private"):
                control.validate_config(path)


class DeployRollbackTests(unittest.TestCase):
    def _plan(self, root: Path) -> tuple[Path, dict[str, object]]:
        plan = control.create_plan(
            CONFIG, environ=ENV, created_at="2026-12-15T00:00:00Z"
        )
        path = root / "plan.json"
        control.write_plan(path, plan)
        return path, plan

    def test_dry_run_has_no_provider_or_state_side_effect(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path, plan = self._plan(root)
            provider = FakeProvider()
            state = root / "state"
            result = control.deploy(
                path,
                CONFIG,
                state,
                approved_sha256=plan["plan_sha256"],
                environ=ENV,
                apply=False,
                provider=provider,
            )
            self.assertFalse(result["applied"])
            self.assertEqual(0, provider.uploads)
            self.assertFalse(state.exists())

    def test_private_space_uses_proxy_header(self) -> None:
        config, _config_sha, _source, _manifest, _bundle = control.validate_config(
            CONFIG
        )
        requests: list[tuple[str, dict[str, str]]] = []

        def fake_http_json(
            url: str, headers: dict[str, str], _timeout: float
        ) -> dict[str, object]:
            requests.append((url, dict(headers)))
            if url.endswith("/healthz"):
                return {
                    "ok": True,
                    "model": config["model_pin"]["model_id"],
                    "revision": config["model_pin"]["revision"],
                }
            return {
                "data": [
                    {
                        "id": config["model_pin"]["model_id"],
                        "revision": config["model_pin"]["revision"],
                        "sha256": config["model_pin"]["sha256"],
                        "ready": True,
                    }
                ]
            }

        with patch.object(control, "_http_json", side_effect=fake_http_json):
            evidence = control.probe_endpoint(
                SPACE_URL,
                config,
                ENV["HF_TOKEN"],
                ENV["SCBE_GATEWAY_TOKEN"],
                1,
            )
        self.assertEqual(64, len(evidence))
        self.assertEqual(2, len(requests))
        for _url, headers in requests:
            self.assertNotIn("Authorization", headers)
            self.assertEqual(f"Bearer {ENV['HF_TOKEN']}", headers["X-HF-Authorization"])
        self.assertNotIn("X-SCBE-Key", requests[0][1])
        self.assertEqual(ENV["SCBE_GATEWAY_TOKEN"], requests[1][1]["X-SCBE-Key"])

    def test_plan_tamper_and_missing_tokens_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path, plan = self._plan(root)
            changed = json.loads(path.read_text(encoding="utf-8"))
            changed["cost_limits_usd"]["max_hourly"] = "1.00"
            write_json(path, changed)
            with self.assertRaisesRegex(
                control.ModelHostError, "plan content hash is invalid"
            ):
                control.deploy(
                    path,
                    CONFIG,
                    root / "state",
                    approved_sha256=plan["plan_sha256"],
                    environ=ENV,
                    apply=True,
                    provider=FakeProvider(),
                )
            path.unlink()
            path, plan = self._plan(root)
            with self.assertRaisesRegex(control.ModelHostError, "HF_TOKEN is required"):
                control.deploy(
                    path,
                    CONFIG,
                    root / "state",
                    approved_sha256=plan["plan_sha256"],
                    environ={k: v for k, v in ENV.items() if k != "HF_TOKEN"},
                    apply=True,
                    provider=FakeProvider(),
                )

    def test_provider_must_already_be_private_free_and_storage_free(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path, plan = self._plan(root)
            for provider, message in (
                (FakeProvider(private=False), "not private"),
                (FakeProvider(hardware="t4-small"), "free cpu-basic"),
            ):
                with (
                    self.subTest(message=message),
                    self.assertRaisesRegex(control.ModelHostError, message),
                ):
                    control.deploy(
                        path,
                        CONFIG,
                        root / "state",
                        approved_sha256=plan["plan_sha256"],
                        environ=ENV,
                        apply=True,
                        provider=provider,
                    )
                self.assertEqual(0, provider.uploads)

    def test_tampered_stored_bundle_cannot_deploy(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state = root / "state"
            path, plan = self._plan(root)
            config, _config_sha, source, _manifest, _bundle_sha = (
                control.validate_config(CONFIG)
            )
            bundle_dir = state / "bundles" / plan["bundle_sha256"]
            control._copy_bundle(
                source,
                config["required_files"],
                bundle_dir,
                plan["bundle_sha256"],
            )
            (bundle_dir / "README.md").write_text("tampered\n", encoding="utf-8")
            provider = FakeProvider()
            with self.assertRaisesRegex(
                control.ModelHostError, "stored bundle content hash is invalid"
            ):
                control.deploy(
                    path,
                    CONFIG,
                    state,
                    approved_sha256=plan["plan_sha256"],
                    environ=ENV,
                    apply=True,
                    provider=provider,
                    endpoint_probe=successful_probe,
                )
            self.assertEqual(0, provider.uploads)

    def test_verified_deploy_and_rollback_write_hash_bound_receipts(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state = root / "state"
            path, plan = self._plan(root)
            provider = FakeProvider()
            deployed = control.deploy(
                path,
                CONFIG,
                state,
                approved_sha256=plan["plan_sha256"],
                environ=ENV,
                apply=True,
                provider=provider,
                endpoint_probe=successful_probe,
                verified_at="2026-12-15T00:01:00Z",
            )
            self.assertTrue(deployed["applied"])
            self.assertFalse(deployed["paid_resource_created"])
            persisted = "\n".join(
                evidence_path.read_text(encoding="utf-8")
                for evidence_path in [path, *state.rglob("*.json")]
            )
            self.assertNotIn(ENV["HF_TOKEN"], persisted)
            self.assertNotIn(ENV["SCBE_GATEWAY_TOKEN"], persisted)
            rolled_back = control.rollback(
                CONFIG,
                state,
                to_receipt=deployed["deployment_receipt"],
                approved_receipt_sha256=deployed["deployment_receipt_sha256"],
                environ=ENV,
                apply=True,
                provider=provider,
                endpoint_probe=successful_probe,
                verified_at="2026-12-15T00:02:00Z",
            )
            self.assertTrue(rolled_back["applied"])
            self.assertEqual(2, provider.uploads)
            current = control.status(state)
            self.assertEqual("rollback", current["transition"])
            self.assertFalse(current["paid_resource_created"])

    def test_tampered_deploy_receipt_cannot_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state = root / "state"
            path, plan = self._plan(root)
            provider = FakeProvider()
            deployed = control.deploy(
                path,
                CONFIG,
                state,
                approved_sha256=plan["plan_sha256"],
                environ=ENV,
                apply=True,
                provider=provider,
                endpoint_probe=successful_probe,
            )
            receipt_path = state / "receipts" / deployed["deployment_receipt"]
            receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
            receipt["bundle_sha256"] = "0" * 64
            write_json(receipt_path, receipt)
            with self.assertRaisesRegex(
                control.ModelHostError, "content hash is invalid"
            ):
                control.rollback(
                    CONFIG,
                    state,
                    to_receipt=deployed["deployment_receipt"],
                    approved_receipt_sha256=deployed["deployment_receipt_sha256"],
                    environ=ENV,
                    apply=True,
                    provider=provider,
                    endpoint_probe=successful_probe,
                )


class AdoptCurrentTests(unittest.TestCase):
    def test_adopt_current_is_read_only_and_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "state"
            provider = provider_with_current_remote()
            first = control.adopt_current(
                CONFIG,
                state,
                environ=ENV,
                apply=True,
                provider=provider,
                endpoint_probe=successful_probe,
                verified_at="2026-12-15T00:03:00Z",
            )
            self.assertTrue(first["applied"])
            self.assertFalse(first["idempotent"])
            self.assertFalse(first["provider_mutated"])
            self.assertEqual(0, provider.uploads)

            second = control.adopt_current(
                CONFIG,
                state,
                environ=ENV,
                apply=True,
                provider=provider,
                endpoint_probe=successful_probe,
                verified_at="2026-12-15T00:04:00Z",
            )
            self.assertTrue(second["idempotent"])
            self.assertEqual(first["deployment_receipt"], second["deployment_receipt"])
            self.assertEqual(0, provider.uploads)
            self.assertEqual(1, len(list((state / "receipts").glob("deploy-*.json"))))
            archive = state / "archives" / provider.commit
            self.assertEqual(
                {
                    "app.py",
                    "Dockerfile",
                    "MODEL_PROVENANCE.json",
                    "NOTICE.md",
                    "README.md",
                    "requirements.txt",
                    "DEPLOYMENT.json",
                },
                {path.name for path in archive.iterdir() if path.is_file()},
            )
            active = json.loads((state / "active.json").read_text(encoding="utf-8"))
            self.assertEqual("adopt", active["transition"])
            persisted = "\n".join(
                path.read_text(encoding="utf-8") for path in state.rglob("*.json")
            )
            self.assertNotIn(ENV["HF_TOKEN"], persisted)
            self.assertNotIn(ENV["SCBE_GATEWAY_TOKEN"], persisted)

    def test_adopt_dry_run_verifies_without_local_or_provider_mutation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "state"
            provider = provider_with_current_remote()
            result = control.adopt_current(
                CONFIG,
                state,
                environ=ENV,
                apply=False,
                provider=provider,
                endpoint_probe=successful_probe,
            )
            self.assertFalse(result["applied"])
            self.assertFalse(result["provider_mutated"])
            self.assertEqual(0, provider.uploads)
            self.assertFalse(state.exists())

    def test_adopt_rejects_remote_file_or_marker_mismatch_without_upload(self) -> None:
        for filename, expected_error in (
            ("app.py", "remote source file hash does not match"),
            ("DEPLOYMENT.json", "deterministic marker"),
        ):
            with (
                self.subTest(filename=filename),
                tempfile.TemporaryDirectory() as directory,
            ):
                provider = provider_with_current_remote()
                provider.remote_files[filename] += b"tampered"
                with self.assertRaisesRegex(control.ModelHostError, expected_error):
                    control.adopt_current(
                        CONFIG,
                        Path(directory) / "state",
                        environ=ENV,
                        apply=True,
                        provider=provider,
                        endpoint_probe=successful_probe,
                    )
                self.assertEqual(0, provider.uploads)

    def test_adopt_rejects_nonfree_or_public_space_without_upload(self) -> None:
        for options, expected_error in (
            ({"private": False}, "not private"),
            ({"hardware": "t4-small"}, "free cpu-basic"),
        ):
            with (
                self.subTest(options=options),
                tempfile.TemporaryDirectory() as directory,
            ):
                provider = provider_with_current_remote(**options)
                with self.assertRaisesRegex(control.ModelHostError, expected_error):
                    control.adopt_current(
                        CONFIG,
                        Path(directory) / "state",
                        environ=ENV,
                        apply=True,
                        provider=provider,
                        endpoint_probe=successful_probe,
                    )
                self.assertEqual(0, provider.uploads)


if __name__ == "__main__":
    unittest.main()
