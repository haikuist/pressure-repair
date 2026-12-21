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
        self.assertEqual(report["version"], "0.8.1")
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

    def test_version_check_reports_manifest_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            root = Path(temp_name)
            (root / ".claude-plugin").mkdir()
            (root / ".codex-plugin").mkdir()
            (root / ".claude-plugin" / "plugin.json").write_text(
                json.dumps({"version": "0.8.1"}), encoding="utf-8"
            )
            (root / ".codex-plugin" / "plugin.json").write_text(
                json.dumps({"version": "0.8.2"}), encoding="utf-8"
            )
            version, errors = VR._current_version(root)
            self.assertIsNone(version)
            self.assertEqual(len(errors), 1)
            self.assertIn("disagree", errors[0])


if __name__ == "__main__":
    unittest.main()
