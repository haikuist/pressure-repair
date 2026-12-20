"""Standard-library regression tests for Pressure Repair's local rule helper.

All tests point HOME/USERPROFILE at a temporary directory and call
``repair_rules.main([...])`` directly unless a test specifically exercises
Windows stdout encoding in a subprocess.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "skills" / "pressure-repair" / "scripts" / "repair_rules.py"


def _load_repair_rules():
    spec = importlib.util.spec_from_file_location("pressure_repair_rules", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


RR = _load_repair_rules()


class RepairRulesTests(unittest.TestCase):
    def setUp(self) -> None:
        self._saved_env = os.environ.copy()
        self._temp = tempfile.TemporaryDirectory()
        root = Path(self._temp.name)
        self.home = root / "home"
        self.home.mkdir()
        self.project_a = root / "project-a"
        self.project_b = root / "project-b"
        (self.project_a / ".git").mkdir(parents=True)
        (self.project_b / ".git").mkdir(parents=True)

        for key in (
            "PRESSURE_REPAIR_RULES_FILE",
            "PLUGIN_DATA",
            "CLAUDE_PLUGIN_DATA",
            "CODEX_HOME",
            "PLUGIN_ROOT",
            "CLAUDE_PLUGIN_ROOT",
            "CODEBUDDY_PLUGIN_ROOT",
        ):
            os.environ.pop(key, None)
        os.environ["HOME"] = str(self.home)
        os.environ["USERPROFILE"] = str(self.home)
        os.environ["HOMEDRIVE"] = self.home.drive or "C:"
        os.environ["HOMEPATH"] = str(self.home)[len(self.home.drive):] or "\\"

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._saved_env)
        self._temp.cleanup()

    @property
    def store_path(self) -> Path:
        return self.home / ".pressure-repair" / "rules.json"

    def run_main(self, args: list[str], stdin: str = "") -> tuple[int, str, str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        original_stdin = sys.stdin
        try:
            sys.stdin = io.StringIO(stdin)
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = RR.main(args)
        finally:
            sys.stdin = original_stdin
        return code, stdout.getvalue(), stderr.getvalue()

    def add_rule(self, project: Path, then: str, when: str = "") -> dict:
        code, out, err = self.run_main(
            [
                "add",
                "--when",
                when,
                "--then",
                then,
                "--project",
                str(project),
            ]
        )
        self.assertEqual(code, 0, err)
        return json.loads(out)["rule"]

    def load_adapter_hook(self, rel_path: str, module_name: str):
        script = REPO_ROOT / rel_path
        spec = importlib.util.spec_from_file_location(module_name, script)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def read_store(self) -> dict:
        return json.loads(self.store_path.read_text(encoding="utf-8"))

    def test_add_list_and_project_isolation(self) -> None:
        rule_a = self.add_rule(self.project_a, "only revise section 3", "when editing the report")
        rule_b = self.add_rule(self.project_b, "keep the navigation unchanged")

        code, out, err = self.run_main(["list", "--project", str(self.project_a)])
        self.assertEqual(code, 0, err)
        listed_a = json.loads(out)
        self.assertEqual(listed_a["count"], 1)
        self.assertEqual(listed_a["rules"][0]["id"], rule_a["id"])
        self.assertNotEqual(rule_a["id"], rule_b["id"])

        code, out, err = self.run_main(["list", "--project", str(self.project_b)])
        self.assertEqual(code, 0, err)
        listed_b = json.loads(out)
        self.assertEqual(listed_b["rules"][0]["then"], "keep the navigation unchanged")

    def test_cross_project_status_and_delete_are_rejected(self) -> None:
        rule = self.add_rule(self.project_a, "only change the intro paragraph")
        for args in (
            ["disable", rule["id"], "--project", str(self.project_b)],
            ["approve", rule["id"], "--project", str(self.project_b)],
            ["delete", rule["id"], "--yes", "--project", str(self.project_b)],
        ):
            code, _, err = self.run_main(args)
            self.assertEqual(code, 1)
            self.assertIn("different project", json.loads(err)["error"])

        listed = self.read_store()["rules"]
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["status"], "on")

    def test_file_lock_blocks_and_recovers(self) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = Path(f"{self.store_path}.lock")
        lock_path.write_text("another-owner\n", encoding="utf-8")

        with mock.patch.object(RR, "LOCK_TIMEOUT_SECONDS", 0.05):
            code, _, err = self.run_main(
                ["add", "--then", "preserve the table", "--project", str(self.project_a)]
            )
        self.assertEqual(code, 1)
        self.assertIn("busy", json.loads(err)["error"].lower())
        self.assertFalse(self.store_path.exists())

        lock_path.unlink()
        code, out, err = self.run_main(
            ["add", "--then", "preserve the table", "--project", str(self.project_a)]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["action"], "added")
        self.assertFalse(lock_path.exists())

    def test_candidate_is_not_active_until_explicit_approval(self) -> None:
        prompt = "still wrong, from now on only change the title color"
        code, _, err = self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps({"cwd": str(self.project_a), "prompt": prompt}),
        )
        self.assertEqual(code, 0, err)
        rules = self.read_store()["rules"]
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0]["status"], "suggested")
        rule_id = rules[0]["id"]

        code, out, err = self.run_main(
            ["hook-session-start"], stdin=json.dumps({"cwd": str(self.project_a)})
        )
        self.assertEqual(code, 0, err)
        context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(context, "")

        code, _, err = self.run_main(
            ["approve", rule_id, "--project", str(self.project_a)]
        )
        self.assertEqual(code, 0, err)
        code, out, err = self.run_main(
            ["hook-session-start"], stdin=json.dumps({"cwd": str(self.project_a)})
        )
        self.assertEqual(code, 0, err)
        context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("only change the title color", context)

    def test_dismissed_candidate_is_suppressed(self) -> None:
        prompt = "wrong again, keep the original data table"
        self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps({"cwd": str(self.project_a), "prompt": prompt}),
        )
        rule_id = self.read_store()["rules"][0]["id"]
        code, _, err = self.run_main(
            ["dismiss", rule_id, "--project", str(self.project_a)]
        )
        self.assertEqual(code, 0, err)

        code, out, err = self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps({"cwd": str(self.project_a), "prompt": prompt}),
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(out, "")
        rules = self.read_store()["rules"]
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0]["status"], "dismissed")

    def test_candidate_limit_is_five(self) -> None:
        prompts = [
            "still wrong, from now on only change the title color",
            "wrong again, keep the original data table",
            "redo, must output a test checklist",
            "you broke it, do not touch the navigation module",
            "still wrong, should check the footer field",
            "rework, next time write a short summary first",
        ]
        for prompt in prompts:
            code, _, err = self.run_main(
                ["hook-user-prompt"],
                stdin=json.dumps({"cwd": str(self.project_a), "prompt": prompt}),
            )
            self.assertEqual(code, 0, err)

        rules = self.read_store()["rules"]
        self.assertEqual(len(rules), 5)
        self.assertTrue(all(rule["status"] == "suggested" for rule in rules))

    def test_session_context_loads_at_most_five_rules(self) -> None:
        for index in range(6):
            self.add_rule(self.project_a, f"preserve approved detail {index}")
        code, out, err = self.run_main(["context", "--project", str(self.project_a)])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual(result["loaded_count"], 5)
        self.assertEqual(result["active_count"], 6)
        self.assertIn("1 older active rule(s) are not loaded", result["context"])

    def test_disable_enable_and_confirmed_delete_lifecycle(self) -> None:
        rule = self.add_rule(self.project_a, "keep the footer unchanged")
        code, _, err = self.run_main(
            ["disable", rule["id"], "--project", str(self.project_a)]
        )
        self.assertEqual(code, 0, err)

        code, out, err = self.run_main(["context", "--project", str(self.project_a)])
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["loaded_count"], 0)

        code, _, err = self.run_main(
            ["enable", rule["id"], "--project", str(self.project_a)]
        )
        self.assertEqual(code, 0, err)
        code, out, err = self.run_main(["context", "--project", str(self.project_a)])
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["loaded_count"], 1)

        code, _, err = self.run_main(
            ["delete", rule["id"], "--project", str(self.project_a)]
        )
        self.assertEqual(code, 1)
        self.assertIn("requires explicit confirmation", json.loads(err)["error"])

        code, _, err = self.run_main(
            ["delete", rule["id"], "--yes", "--project", str(self.project_a)]
        )
        self.assertEqual(code, 0, err)
        code, out, err = self.run_main(["list", "--project", str(self.project_a)])
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["count"], 0)

    def test_non_json_stdin_is_handled_safely(self) -> None:
        code, out, err = self.run_main(["hook-session-start"], stdin="{not json")
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["hookSpecificOutput"]["additionalContext"], "")

        code, out, err = self.run_main(["hook-user-prompt"], stdin="{not json")
        self.assertEqual(code, 0, err)
        self.assertEqual(out, "")

    def test_ordinary_prompt_creates_no_candidate(self) -> None:
        code, out, err = self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps({"cwd": str(self.project_a), "prompt": "Please shorten the title."}),
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(out, "")
        self.assertFalse(self.store_path.exists())

    def test_malformed_store_is_rejected_without_overwrite(self) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        broken = "{broken"
        self.store_path.write_text(broken, encoding="utf-8")
        code, _, err = self.run_main(["list", "--project", str(self.project_a)])
        self.assertEqual(code, 1)
        self.assertIn("Cannot read rule store", json.loads(err)["error"])
        self.assertEqual(self.store_path.read_text(encoding="utf-8"), broken)

    def test_status_reports_project_counts_and_session_summary(self) -> None:
        code, out, err = self.run_main(["status", "--project", str(self.project_a)])
        self.assertEqual(code, 0, err)
        fresh = json.loads(out)
        self.assertEqual(Path(fresh["project"]["path"]).resolve(), self.project_a.resolve())
        self.assertEqual(fresh["store"]["path"], str(self.store_path))
        self.assertEqual(fresh["store"]["source"], "default")
        self.assertFalse(fresh["store"]["exists"])
        self.assertEqual(fresh["total"], 0)
        self.assertTrue(all(value == 0 for value in fresh["counts"].values()))

        self.add_rule(self.project_a, "keep the verified evidence", "when revising")
        disabled = self.add_rule(self.project_a, "keep the footer unchanged")
        code, _, err = self.run_main(
            ["disable", disabled["id"], "--project", str(self.project_a)]
        )
        self.assertEqual(code, 0, err)
        code, _, err = self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps(
                {
                    "cwd": str(self.project_a),
                    "prompt": "still wrong, from now on only change the title color",
                }
            ),
        )
        self.assertEqual(code, 0, err)
        self.add_rule(self.project_b, "another project rule")

        code, out, err = self.run_main(["status", "--project", str(self.project_a)])
        self.assertEqual(code, 0, err)
        summary = json.loads(out)
        self.assertTrue(summary["store"]["exists"])
        self.assertEqual(summary["total"], 3)
        self.assertEqual(
            summary["counts"],
            {"on": 1, "off": 1, "suggested": 1, "dismissed": 0},
        )
        self.assertEqual(
            summary["session_start"],
            {"loaded_count": 1, "active_count": 1, "not_loaded_count": 0},
        )

    def test_doctor_reports_healthy_fresh_install(self) -> None:
        code, out, err = self.run_main(["doctor", "--project", str(self.project_a)])
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertTrue(report["ok"])
        self.assertEqual(report["summary"]["fail"], 0)
        self.assertEqual(report["store"]["path"], str(self.store_path))
        self.assertEqual(report["store"]["source"], "default")
        self.assertFalse(report["store"]["exists"])
        checks = {check["name"]: check for check in report["checks"]}
        self.assertEqual(checks["python_runtime"]["status"], "pass")
        self.assertEqual(checks["project_path"]["status"], "pass")
        self.assertEqual(checks["rule_store"]["status"], "pass")
        self.assertEqual(checks["hook_environment"]["status"], "warn")

        with mock.patch.dict(os.environ, {"PLUGIN_ROOT": str(self.project_a)}):
            code, out, err = self.run_main(["doctor", "--project", str(self.project_a)])
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        checks = {check["name"]: check for check in report["checks"]}
        self.assertEqual(checks["hook_environment"]["status"], "pass")

        self.add_rule(self.project_a, "preserve verified evidence")
        code, out, err = self.run_main(["doctor", "--project", str(self.project_a)])
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertEqual(report["counts"]["on"], 1)
        self.assertEqual(report["session_start"]["loaded_count"], 1)

    def test_doctor_fails_safely_on_malformed_store(self) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        broken = "{broken"
        self.store_path.write_text(broken, encoding="utf-8")
        code, out, err = self.run_main(["doctor", "--project", str(self.project_a)])
        self.assertEqual(code, 1)
        self.assertEqual(err, "")
        report = json.loads(out)
        self.assertFalse(report["ok"])
        failed = {check["name"] for check in report["checks"] if check["status"] == "fail"}
        self.assertIn("rule_store", failed)
        self.assertIn("session_start_context", failed)
        self.assertEqual(self.store_path.read_text(encoding="utf-8"), broken)

    def test_doctor_rejects_unsupported_schema_version_without_overwrite(self) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        original = json.dumps({"version": 2, "rules": []})
        self.store_path.write_text(original, encoding="utf-8")
        code, out, err = self.run_main(["doctor", "--project", str(self.project_a)])
        self.assertEqual(code, 1)
        self.assertEqual(err, "")
        report = json.loads(out)
        self.assertFalse(report["ok"])
        checks = {check["name"]: check for check in report["checks"]}
        self.assertEqual(checks["rule_store_version"]["status"], "fail")
        self.assertEqual(self.store_path.read_text(encoding="utf-8"), original)

    def test_chinese_rule_round_trip(self) -> None:
        self.add_rule(self.project_a, "只修改第二部分，保留数据表", "改稿时")
        code, out, err = self.run_main(["list", "--project", str(self.project_a)])
        self.assertEqual(code, 0, err)
        rule = json.loads(out)["rules"][0]
        self.assertEqual(rule["when"], "改稿时")
        # _normalize_text uses NFKC, which normalizes the full-width comma.
        self.assertEqual(rule["then"], "只修改第二部分,保留数据表")

    def test_windows_cp1252_environment_still_emits_utf8(self) -> None:
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "cp1252"
        add = subprocess.run(
            [
                sys.executable,
                str(SCRIPT_PATH),
                "add",
                "--when",
                "改稿时",
                "--then",
                "保留数据表",
                "--project",
                str(self.project_a),
            ],
            capture_output=True,
            env=env,
            timeout=20,
        )
        self.assertEqual(add.returncode, 0, add.stderr.decode("utf-8", "replace"))
        self.assertEqual(json.loads(add.stdout.decode("utf-8"))["action"], "added")

        listing = subprocess.run(
            [sys.executable, str(SCRIPT_PATH), "list", "--project", str(self.project_a)],
            capture_output=True,
            env=env,
            timeout=20,
        )
        self.assertEqual(listing.returncode, 0, listing.stderr.decode("utf-8", "replace"))
        result = json.loads(listing.stdout.decode("utf-8"))
        self.assertEqual(result["rules"][0]["then"], "保留数据表")

    def test_workbuddy_normalizes_timestamp_directory_to_parent(self) -> None:
        wb = self.load_adapter_hook(
            "adapters/workbuddy/hooks/pr_hook.py", "wb_pr_hook_normalize"
        )
        self.assertEqual(
            wb._normalize_project_dir(r"C:\workbuddy\2026-12-19-17-26-31"),
            r"C:\workbuddy",
        )
        self.assertEqual(
            wb._normalize_project_dir(r"C:\workbuddy\2026-12-19-17-26-31/"),
            r"C:\workbuddy",
        )
        self.assertEqual(
            wb._normalize_project_dir(r"C:\workbuddy\real-project"),
            r"C:\workbuddy\real-project",
        )

    def test_workbuddy_slug_decoding_handles_dashes(self) -> None:
        wb = self.load_adapter_hook(
            "adapters/workbuddy/hooks/pr_hook.py", "wb_pr_hook_slug"
        )
        plain = wb._decode_slug_candidates("c-demo-project")
        self.assertEqual(plain[0], r"C:\demo\project")

        ambiguous = wb._decode_slug_candidates("c-demo-my-project")
        self.assertEqual(ambiguous[0], r"C:\demo\my\project")
        self.assertIn(r"C:\demo\my-project", ambiguous)

    def test_workbuddy_parses_timestamped_transcript_slug(self) -> None:
        wb = self.load_adapter_hook(
            "adapters/workbuddy/hooks/pr_hook.py", "wb_pr_hook_transcript"
        )
        transcript = (
            Path(self._temp.name)
            / "c-demo-project-2026-12-19-17-26-31"
            / "transcript.jsonl"
        )
        with mock.patch.object(
            wb.os.path, "isdir", side_effect=lambda path: path == r"C:\demo\project"
        ):
            resolved = wb._project_from_transcript(str(transcript))
        self.assertEqual(resolved, r"C:\demo\project")

    def test_workbuddy_resolve_project_prefers_cwd_then_transcript(self) -> None:
        wb = self.load_adapter_hook(
            "adapters/workbuddy/hooks/pr_hook.py", "wb_pr_hook_resolve"
        )
        transcript = (
            Path(self._temp.name)
            / "c-demo-project-2026-12-19-17-26-31"
            / "transcript.jsonl"
        )
        self.assertEqual(
            wb.resolve_project_dir(
                {
                    "cwd": r"C:\workbuddy\2026-12-19-17-26-31",
                    "transcript_path": str(transcript),
                }
            ),
            r"C:\workbuddy",
        )
        with mock.patch.object(
            wb.os.path, "isdir", side_effect=lambda path: path == r"C:\demo\project"
        ):
            resolved = wb.resolve_project_dir({"transcript_path": str(transcript)})
        self.assertEqual(resolved, r"C:\demo\project")

    def test_antigravity_brain_scratch_scopes_to_home(self) -> None:
        ag = self.load_adapter_hook(
            "adapters/antigravity/hooks/pr_hook.py", "ag_pr_hook_scope"
        )
        scratch = self.home / ".gemini" / "antigravity" / "brain" / "cid" / "scratch"
        self.assertEqual(
            Path(ag._project_dir({"cwd": str(scratch)})).resolve(),
            self.home.resolve(),
        )
        self.assertEqual(
            Path(ag._project_dir({"cwd": str(self.project_a)})).resolve(),
            self.project_a.resolve(),
        )
        self.assertEqual(
            Path(ag._project_dir({"workspacePaths": [str(self.project_b)]})).resolve(),
            self.project_b.resolve(),
        )
        self.assertEqual(Path(ag._project_dir({})).resolve(), self.home.resolve())


if __name__ == "__main__":
    unittest.main()
