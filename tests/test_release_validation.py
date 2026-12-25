"""Tests for the lightweight release validation script."""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "validate_release.py"


def _load_validation():
    spec = importlib.util.spec_from_file_location("validate_release", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


VR = _load_validation()


class ReleaseValidationTests(unittest.TestCase):
    def test_repository_passes_release_validation(self) -> None:
        report = VR.validate_repository(REPO_ROOT)
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["version"], "0.8.5")
        self.assertGreater(report["stats"]["json_files"], 0)
        self.assertGreater(report["stats"]["readme_links"], 0)
        self.assertEqual(report["stats"]["rule_copies"], 4)

    def test_readme_link_checker_reports_missing_local_target(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            root = Path(temp_name)
            (root / "LICENSE").write_text("MIT\n", encoding="utf-8")
            (root / "README.md").write_text(
                "[ok](LICENSE)\n"
                "[web](https://example.com/path)\n"
                "[anchor](#install)\n"
                "[bad](missing.md)\n",
                encoding="utf-8",
            )
            (root / "README.zh-CN.md").write_text(
                "[好的](LICENSE)\n", encoding="utf-8"
            )
            checked, errors = VR.check_readme_local_links(root)
            self.assertEqual(checked, 3)
            self.assertEqual(len(errors), 1)
            self.assertIn("README.md:4", errors[0])
            self.assertIn("missing.md", errors[0])

    def test_root_dsh_bundle_declares_git_installable_package(self) -> None:
        """Repo-root package.json lets `dsh plugin add https://github.com/...` install a bundle.

        DSH Plugin Manager runs `pnpm add <git-url>` against the repository root
        and then requires the installed root package to declare `dsh.bundle.patch`.
        """
        root = REPO_ROOT
        root_manifest_path = root / "package.json"
        self.assertTrue(root_manifest_path.is_file())
        manifest = json.loads(root_manifest_path.read_text(encoding="utf-8"))
        adapter_manifest = json.loads(
            (root / "adapters" / "dsh" / "package.json").read_text(encoding="utf-8")
        )
        core_manifest = json.loads(
            (root / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")
        )

        self.assertEqual(manifest["name"], "dsh-pressure-repair")
        self.assertEqual(manifest["name"], adapter_manifest["name"])
        self.assertEqual(manifest["version"], core_manifest["version"])
        self.assertEqual(manifest["type"], "module")

        # No lifecycle build scripts: pnpm git installs must not trigger script approvals.
        scripts = manifest.get("scripts", {})
        for hook in ("preinstall", "install", "postinstall", "prepare", "prepack", "postpack"):
            self.assertNotIn(hook, scripts)

        bundle = manifest.get("dsh", {}).get("bundle")
        self.assertIsInstance(bundle, dict)
        patch_rel = bundle["patch"]
        self.assertTrue((root / patch_rel).is_file(), patch_rel)
        self.assertTrue((root / manifest["main"]).is_file(), manifest["main"])
        self.assertEqual(manifest["exports"]["."], "./adapters/dsh/index.js")
        self.assertTrue((root / manifest["exports"]["."]).is_file())

        # Patch rows reference the package by its npm name; it must match root name
        # so Cordis/Node resolves the entry from node_modules back to this package.
        patch_text = (root / patch_rel).read_text(encoding="utf-8")
        self.assertIn(f"name: {manifest['name']}", patch_text)
        self.assertIn("id: pressure-repair", patch_text)

        # `files` whitelist must ship the patch, entry, and locale files on git install.
        files_field = manifest.get("files", [])
        self.assertIsInstance(files_field, list)
        rel_paths = [
            patch_rel.lstrip("./"),
            manifest["exports"]["."].lstrip("./"),
        ]
        for locale_file in (root / "adapters" / "dsh" / "locale").glob("*.json"):
            rel_paths.append(locale_file.relative_to(root).as_posix())
        self.assertTrue(rel_paths)
        for rel in rel_paths:
            covered = any(
                rel == item or rel.startswith(item.rstrip("/") + "/")
                for item in files_field
            )
            self.assertTrue(covered, f"{rel} not covered by files={files_field}")

        # Locale export map points to real JSON dictionaries inside this package.
        locale_glob = manifest["exports"]["./locale/*.json"].lstrip("./")
        matched = list(root.glob(locale_glob))
        self.assertTrue(matched)
        for path in matched:
            json.loads(path.read_text(encoding="utf-8"))

    def _write_manifests(
        self,
        root: Path,
        core: tuple[str, str] = ("0.8.1", "0.8.1"),
        adapters: tuple[str, str, str] = ("1.0.0", "1.0.0", "1.0.0"),
    ) -> None:
        manifests = {
            ".claude-plugin/plugin.json": core[0],
            ".codex-plugin/plugin.json": core[1],
            "adapters/dsh/package.json": adapters[0],
            "adapters/antigravity/plugin.json": adapters[1],
            "adapters/workbuddy/.codebuddy-plugin/plugin.json": adapters[2],
        }
        for rel, version in manifests.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"version": version}), encoding="utf-8")

    def test_version_check_reports_manifest_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            root = Path(temp_name)
            self._write_manifests(root, core=("0.8.1", "0.8.3"))
            version, errors = VR._current_version(root)
            self.assertIsNone(version)
            self.assertEqual(len(errors), 1)
            self.assertIn("disagree", errors[0])

    def test_version_check_reports_adapter_manifest_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            root = Path(temp_name)
            self._write_manifests(
                root, adapters=("1.0.0", "1.0.1", "1.0.0")
            )
            version, errors = VR._current_version(root)
            self.assertEqual(version, "0.8.1")
            self.assertEqual(len(errors), 1)
            self.assertIn("adapter manifests disagree", errors[0])

    def test_version_check_requires_adapter_manifests(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            root = Path(temp_name)
            self._write_manifests(root)
            (root / "adapters/dsh/package.json").unlink()
            version, errors = VR._current_version(root)
            self.assertIsNone(version)
            self.assertTrue(any("adapters/dsh/package.json" in e for e in errors))


if __name__ == "__main__":
    unittest.main()
