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
import shutil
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

    def seed_store_at(self, path: Path, project: Path, then: str, when: str = "") -> None:
        with mock.patch.dict(os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(path)}):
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

    def write_rule_store(self, path: Path, rules: list[dict]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"version": 1, "rules": rules}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    def make_rule(
        self,
        project_id: str,
        project_name: str,
        rule_id: str,
        then: str,
        *,
        when: str = "",
        status: str = "on",
        updated_at: str = "2026-12-20T00:00:00Z",
        origin: str = "user",
        seen_count: int = 1,
    ) -> dict:
        return {
            "id": rule_id,
            "project_id": project_id,
            "project_name": project_name,
            "when": when,
            "then": then,
            "status": status,
            "created_at": updated_at,
            "updated_at": updated_at,
            "origin": origin,
            "seen_count": seen_count,
        }

    def find_node(self) -> str:
        node = os.environ.get("NODE_EXE") or shutil.which("node")
        if not node:
            self.skipTest("Node.js is required for DSH JS/Python parity tests")
        return node

    def run_dsh_ops(
        self,
        ops: list[dict],
        extra_env: dict | None = None,
    ) -> list[dict]:
        node = self.find_node()
        workdir = Path(self._temp.name) / "dsh-parity"
        workdir.mkdir(parents=True, exist_ok=True)
        module_src = (REPO_ROOT / "adapters" / "dsh" / "index.js").read_text(
            encoding="utf-8"
        )
        module_src += (
            "\nexport { projectIdentity, extractCandidate, featureWeights, "
            "weightedSimilarity, ruleSimilarity, sameRuleKind, constraintSignature, "
            "readStore, writeStore, storePath, suggestCandidate, relevantRules, "
            "buildContext };\n"
        )
        module_path = workdir / "index_exported.mjs"
        module_path.write_text(module_src, encoding="utf-8")
        runner_path = workdir / "runner.mjs"
        runner_path.write_text(
            """
import fs from 'node:fs';
import { pathToFileURL } from 'node:url';

const mod = await import(pathToFileURL(process.argv[2]).href);
const request = JSON.parse(fs.readFileSync(0, 'utf8'));
const out = [];
for (const op of request.ops) {
  try {
    let result;
    switch (op.name) {
      case 'projectIdentity':
        result = mod.projectIdentity(op.args[0]);
        break;
      case 'extractCandidate':
        result = mod.extractCandidate(op.args[0]);
        break;
      case 'storePath':
        result = mod.storePath(op.args[0] ?? {});
        break;
      case 'readStore':
        result = mod.readStore(op.args[0]);
        break;
      case 'writeStore':
        result = mod.writeStore(op.args[0], op.args[1], op.args[2] ?? {});
        break;
      case 'buildContext':
        result = mod.buildContext(op.args[0] ?? {}, op.args[1]);
        break;
      case 'relevantRules':
        result = mod.relevantRules(op.args[0] ?? {}, op.args[1], op.args[2]);
        break;
      case 'suggestCandidate':
        result = mod.suggestCandidate(op.args[0] ?? {}, op.args[1], op.args[2]);
        break;
      case 'ruleSimilarity':
        result = mod.ruleSimilarity(op.args[0], op.args[1]);
        break;
      case 'sameRuleKind':
        result = mod.sameRuleKind(op.args[0], op.args[1]);
        break;
      case 'constraintSignature':
        result = mod.constraintSignature(op.args[0], op.args[1]);
        break;
      default:
        throw new Error(`unknown op: ${op.name}`);
    }
    out.push({ ok: true, result });
  } catch (error) {
    out.push({ ok: false, error: String((error && error.message) || error) });
  }
}
process.stdout.write(JSON.stringify(out));
""".lstrip(),
            encoding="utf-8",
        )
        env = os.environ.copy()
        for key, value in (extra_env or {}).items():
            if value is None:
                env.pop(key, None)
            else:
                env[key] = str(value)
        result = subprocess.run(
            [node, str(runner_path), str(module_path)],
            input=json.dumps({"ops": ops}, ensure_ascii=False),
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def run_dsh_concurrent_suggest(
        self,
        store_file: Path,
        then: str,
        cwd: str,
        concurrent_store: dict,
        extra_env: dict | None = None,
    ) -> dict:
        node = self.find_node()
        workdir = Path(self._temp.name) / "dsh-concurrent"
        workdir.mkdir(parents=True, exist_ok=True)
        module_src = (REPO_ROOT / "adapters" / "dsh" / "index.js").read_text(
            encoding="utf-8"
        )
        module_src += "\nexport { suggestCandidate };\n"
        module_path = workdir / "index_concurrent.mjs"
        module_path.write_text(module_src, encoding="utf-8")
        runner_path = workdir / "runner_concurrent.mjs"
        runner_path.write_text(
            """
import fs from 'node:fs';
import { pathToFileURL } from 'node:url';

const request = JSON.parse(fs.readFileSync(0, 'utf8'));
const originalWriteFileSync = fs.writeFileSync;
let injected = false;
fs.writeFileSync = function patchedWriteFileSync(file, data, options) {
  if (!injected && typeof file === 'string' && file === request.storeFile
      && options && options.flag === 'wx') {
    injected = true;
    originalWriteFileSync.call(fs, request.storeFile, request.concurrentText, 'utf8');
  }
  return originalWriteFileSync.call(fs, file, data, options);
};
const mod = await import(pathToFileURL(process.argv[2]).href);
try {
  const outcome = mod.suggestCandidate({}, request.then, request.cwd);
  process.stdout.write(JSON.stringify({ ok: true, outcome, injected }));
} catch (error) {
  process.stdout.write(JSON.stringify({
    ok: false,
    error: String((error && error.message) || error),
    injected,
  }));
}
""".lstrip(),
            encoding="utf-8",
        )
        env = os.environ.copy()
        for key, value in (extra_env or {}).items():
            if value is None:
                env.pop(key, None)
            else:
                env[key] = str(value)
        payload = {
            "storeFile": str(store_file),
            "then": then,
            "cwd": cwd,
            "concurrentText": json.dumps(concurrent_store, ensure_ascii=False),
        }
        result = subprocess.run(
            [node, str(runner_path), str(module_path)],
            input=json.dumps(payload, ensure_ascii=False),
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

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

    def test_store_path_priority_and_host_sandbox_vars_ignored(self) -> None:
        self.assertEqual(RR._store_location(), (self.store_path, "default"))
        self.assertEqual(RR.store_path(), self.store_path)

        override = Path(self._temp.name) / "explicit" / "rules.json"
        host_env = {
            "PLUGIN_DATA": str(Path(self._temp.name) / "plugin-data"),
            "CLAUDE_PLUGIN_DATA": str(Path(self._temp.name) / "claude-plugin-data"),
            "CODEX_HOME": str(Path(self._temp.name) / "codex-home"),
        }
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(override), **host_env}
        ):
            self.assertEqual(
                RR._store_location(), (override, "PRESSURE_REPAIR_RULES_FILE")
            )
            self.assertEqual(RR.store_path(), override)
            self.assertFalse(override.exists())

        with mock.patch.dict(os.environ, host_env):
            self.assertEqual(RR._store_location(), (self.store_path, "default"))
            self.assertEqual(RR.store_path(), self.store_path)

    def test_legacy_codex_store_is_copied_once_to_home(self) -> None:
        legacy = (
            Path(self._temp.name)
            / "codex-home"
            / "pressure-repair"
            / "rules.json"
        )
        self.seed_store_at(legacy, self.project_a, "keep the legacy codex rule")
        legacy_before = legacy.read_text(encoding="utf-8")
        codex_home = legacy.parents[1]

        with mock.patch.dict(os.environ, {"CODEX_HOME": str(codex_home)}):
            code, out, err = self.run_main(["list", "--project", str(self.project_a)])
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)["count"], 1)
            self.assertTrue(self.store_path.exists())
            self.assertEqual(
                json.loads(self.store_path.read_text(encoding="utf-8"))["rules"][0]["then"],
                "keep the legacy codex rule",
            )
            self.assertEqual(legacy.read_text(encoding="utf-8"), legacy_before)

            # A later legacy change is never re-imported over the existing home store.
            self.seed_store_at(legacy, self.project_a, "changed legacy rule")
            code, out, err = self.run_main(["list", "--project", str(self.project_a)])
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)["count"], 1)
            self.assertEqual(
                json.loads(self.store_path.read_text(encoding="utf-8"))["rules"][0]["then"],
                "keep the legacy codex rule",
            )

    def test_legacy_claude_plugin_data_is_copied_once_to_home(self) -> None:
        legacy = Path(self._temp.name) / "claude-data" / "rules.json"
        self.seed_store_at(
            legacy, self.project_a, "keep the legacy claude rule", "when revising"
        )
        with mock.patch.dict(
            os.environ, {"CLAUDE_PLUGIN_DATA": str(legacy.parent)}
        ):
            code, out, err = self.run_main(["list", "--project", str(self.project_a)])
            self.assertEqual(code, 0, err)
            listed = json.loads(out)
            self.assertEqual(listed["count"], 1)
            self.assertEqual(
                listed["rules"][0]["then"], "keep the legacy claude rule"
            )
            self.assertEqual(listed["rules"][0]["when"], "when revising")
            self.assertTrue(self.store_path.exists())

    def test_existing_home_store_is_never_overwritten_by_legacy_store(self) -> None:
        self.add_rule(self.project_a, "home canonical rule")
        home_before = self.store_path.read_text(encoding="utf-8")
        legacy = Path(self._temp.name) / "claude-data" / "rules.json"
        self.seed_store_at(legacy, self.project_a, "legacy rule that must not win")

        with mock.patch.dict(
            os.environ, {"CLAUDE_PLUGIN_DATA": str(legacy.parent)}
        ):
            code, out, err = self.run_main(["list", "--project", str(self.project_a)])
            self.assertEqual(code, 0, err)
            listed = json.loads(out)
            self.assertEqual(listed["count"], 1)
            self.assertEqual(listed["rules"][0]["then"], "home canonical rule")
            self.assertEqual(
                self.store_path.read_text(encoding="utf-8"), home_before
            )

            code, out, err = self.run_main(["doctor", "--project", str(self.project_a)])
            self.assertEqual(code, 0, err)
            report = json.loads(out)
            checks = {check["name"]: check for check in report["checks"]}
            self.assertEqual(checks["legacy_rule_store"]["status"], "warn")
            self.assertIn("not overwritten", checks["legacy_rule_store"]["detail"])
            self.assertEqual(
                self.store_path.read_text(encoding="utf-8"), home_before
            )

    def test_doctor_reports_legacy_store_without_modifying_files(self) -> None:
        legacy = Path(self._temp.name) / "codex-home" / "pressure-repair" / "rules.json"
        self.seed_store_at(legacy, self.project_a, "keep the legacy codex rule")
        codex_home = legacy.parents[1]
        with mock.patch.dict(os.environ, {"CODEX_HOME": str(codex_home)}):
            code, out, err = self.run_main(["doctor", "--project", str(self.project_a)])
            self.assertEqual(code, 0, err)
            report = json.loads(out)
            self.assertTrue(report["ok"])
            checks = {check["name"]: check for check in report["checks"]}
            self.assertEqual(checks["legacy_rule_store"]["status"], "warn")
            self.assertIn("copied once", checks["legacy_rule_store"]["detail"])
            self.assertFalse(self.store_path.exists())

            code, out, err = self.run_main(["status", "--project", str(self.project_a)])
            self.assertEqual(code, 0, err)
            summary = json.loads(out)
            self.assertEqual(len(summary["store"]["legacy"]), 1)
            self.assertEqual(summary["store"]["legacy"][0]["source"], "CODEX_HOME")
            self.assertFalse(self.store_path.exists())

            code, out, err = self.run_main(["list", "--project", str(self.project_a)])
            self.assertEqual(code, 0, err)
            self.assertTrue(self.store_path.exists())
            self.assertEqual(json.loads(out)["count"], 1)

    def test_unsupported_store_version_rejected_for_reads_and_writes(self) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        original = json.dumps(
            {"version": 2, "rules": [], "future_metadata": {"kept": True}},
            ensure_ascii=False,
        )
        self.store_path.write_text(original, encoding="utf-8")

        for args in (
            ["list", "--project", str(self.project_a)],
            ["context", "--project", str(self.project_a)],
            ["status", "--project", str(self.project_a)],
            ["add", "--then", "new rule", "--project", str(self.project_a)],
        ):
            code, _, err = self.run_main(args)
            self.assertEqual(code, 1, args)
            self.assertIn("version", json.loads(err)["error"].lower())
            self.assertEqual(
                self.store_path.read_text(encoding="utf-8"), original
            )

        with self.assertRaises(RR.RuleError):
            RR._write_store(self.store_path, {"version": 1, "rules": []})
        self.assertEqual(self.store_path.read_text(encoding="utf-8"), original)

        for bad_version in (0, "2", True, 2.0, None):
            self.store_path.write_text(
                json.dumps({"version": bad_version, "rules": []}), encoding="utf-8"
            )
            code, _, err = self.run_main(["list", "--project", str(self.project_a)])
            self.assertEqual(code, 1, bad_version)
            self.assertIn("version", json.loads(err)["error"].lower())

    def test_missing_version_is_version_one_and_preserves_extra_fields(self) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        self.store_path.write_text(
            json.dumps({"rules": [], "note": "keep me"}), encoding="utf-8"
        )
        code, out, err = self.run_main(
            [
                "add",
                "--then",
                "keep the extra top-level field",
                "--project",
                str(self.project_a),
            ]
        )
        self.assertEqual(code, 0, err)
        stored = self.read_store()
        self.assertEqual(stored["version"], 1)
        self.assertEqual(stored["note"], "keep me")
        self.assertEqual(stored["rules"][0]["then"], "keep the extra top-level field")

    def test_hooks_fail_open_on_broken_rule_store(self) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        cases = (
            "{broken",
            json.dumps({"version": 2, "rules": []}),
            json.dumps({"version": 1, "rules": [{"id": "incomplete"}]}),
        )
        for content in cases:
            self.store_path.write_text(content, encoding="utf-8")
            code, out, err = self.run_main(
                ["hook-session-start"],
                stdin=json.dumps({"cwd": str(self.project_a)}),
            )
            self.assertEqual(code, 0, content)
            self.assertEqual(
                json.loads(out)["hookSpecificOutput"]["additionalContext"], ""
            )
            self.assertEqual(self.store_path.read_text(encoding="utf-8"), content)

            code, out, err = self.run_main(
                ["hook-user-prompt"],
                stdin=json.dumps(
                    {
                        "cwd": str(self.project_a),
                        "prompt": "still wrong, keep the original data table",
                    }
                ),
            )
            self.assertEqual(code, 0, content)
            self.assertEqual(out, "")
            self.assertEqual(self.store_path.read_text(encoding="utf-8"), content)

    def test_root_hooks_use_silent_python_probe(self) -> None:
        config = json.loads(
            (REPO_ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8")
        )
        for event, subcommand in (
            ("SessionStart", "hook-session-start"),
            ("UserPromptSubmit", "hook-user-prompt"),
        ):
            hooks = [
                hook
                for group in config["hooks"][event]
                for hook in group["hooks"]
            ]
            self.assertTrue(hooks)
            for hook in hooks:
                command = hook["command"]
                self.assertIn('python -c "import sys" >/dev/null 2>&1', command)
                self.assertIn('python3 -c "import sys" >/dev/null 2>&1', command)
                self.assertLess(
                    command.index('python -c "import sys"'),
                    command.index('python3 -c "import sys"'),
                )
                self.assertIn("exec python", command)
                self.assertIn("exec python3", command)
                self.assertNotIn("||", command)
                self.assertIn(subcommand, command)
                self.assertIn("$CLAUDE_PLUGIN_ROOT", command)

                powershell = hook["powershell"]
                self.assertIn('python -c "import sys"', powershell)
                self.assertIn('python3 -c "import sys"', powershell)
                self.assertLess(
                    powershell.index('python -c "import sys"'),
                    powershell.index('python3 -c "import sys"'),
                )
                self.assertNotIn("||", powershell)
                self.assertIn(subcommand, powershell)
                self.assertIn("$env:CLAUDE_PLUGIN_ROOT", powershell)

    def test_dsh_js_python_path_priority_parity(self) -> None:
        host_env = {
            "CLAUDE_PLUGIN_DATA": str(Path(self._temp.name) / "claude-data"),
            "PLUGIN_DATA": str(Path(self._temp.name) / "plugin-data"),
            "CODEX_HOME": str(Path(self._temp.name) / "codex-home"),
        }
        for extra in ({}, host_env):
            with mock.patch.dict(os.environ, extra):
                py_path, py_source = RR._store_location()
            self.assertEqual(py_source, "default")
            results = self.run_dsh_ops(
                [{"name": "storePath", "args": [{}]}], extra_env=extra
            )
            self.assertTrue(results[0]["ok"], results[0])
            self.assertEqual(
                Path(results[0]["result"]).resolve(), py_path.resolve()
            )

        override = Path(self._temp.name) / "explicit" / "rules.json"
        extra = {"PRESSURE_REPAIR_RULES_FILE": str(override), **host_env}
        with mock.patch.dict(os.environ, extra):
            py_path, py_source = RR._store_location()
        self.assertEqual(py_source, "PRESSURE_REPAIR_RULES_FILE")
        results = self.run_dsh_ops(
            [{"name": "storePath", "args": [{}]}], extra_env=extra
        )
        self.assertEqual(
            Path(results[0]["result"]).resolve(), py_path.resolve()
        )

        config_override = Path(self._temp.name) / "config" / "rules.json"
        results = self.run_dsh_ops(
            [
                {
                    "name": "storePath",
                    "args": [{"rulesFile": str(config_override)}],
                }
            ],
            extra_env=extra,
        )
        self.assertEqual(
            Path(results[0]["result"]).resolve(), config_override.resolve()
        )

    def test_dsh_js_python_version_safety_parity(self) -> None:
        store_file = Path(self._temp.name) / "parity" / "rules.json"
        store_file.parent.mkdir(parents=True, exist_ok=True)
        original = json.dumps(
            {"version": 2, "rules": [], "future_metadata": {"kept": True}}
        )
        store_file.write_text(original, encoding="utf-8")

        with self.assertRaises(RR.RuleError):
            RR._read_store(store_file)
        with self.assertRaises(RR.RuleError):
            RR._write_store(store_file, {"version": 1, "rules": []})
        self.assertEqual(store_file.read_text(encoding="utf-8"), original)

        results = self.run_dsh_ops(
            [
                {"name": "readStore", "args": [str(store_file)]},
                {
                    "name": "writeStore",
                    "args": [str(store_file), {"version": 1, "rules": []}],
                },
            ]
        )
        self.assertFalse(results[0]["ok"])
        self.assertIn("version", results[0]["error"].lower())
        self.assertFalse(results[1]["ok"])
        self.assertEqual(store_file.read_text(encoding="utf-8"), original)

        for literal in ("1.0", "1e0", "2.0"):
            raw = '{"version":' + literal + ',"rules":[]}'
            store_file.write_text(raw, encoding="utf-8")
            with self.assertRaises(RR.RuleError):
                RR._read_store(store_file)
            with self.assertRaises(RR.RuleError):
                RR._write_store(store_file, {"version": 1, "rules": []})
            results = self.run_dsh_ops(
                [{"name": "readStore", "args": [str(store_file)]}]
            )
            self.assertFalse(results[0]["ok"], literal)
            self.assertIn("version", results[0]["error"].lower())
            self.assertEqual(store_file.read_text(encoding="utf-8"), raw)

        store_file.write_text(
            json.dumps({"rules": [], "extra": 1}), encoding="utf-8"
        )
        py_store = RR._read_store(store_file)
        self.assertEqual(py_store["version"], 1)
        self.assertEqual(py_store["extra"], 1)
        results = self.run_dsh_ops(
            [{"name": "readStore", "args": [str(store_file)]}]
        )
        self.assertTrue(results[0]["ok"], results[0])
        self.assertEqual(results[0]["result"]["version"], 1)
        self.assertEqual(results[0]["result"]["extra"], 1)

    def test_dsh_js_python_extraction_and_similarity_parity(self) -> None:
        prompts = [
            "still wrong, from now on only change the title color",
            "又不对，只修改第二段，保留数据表，不要解释",
            "wrong again, keep ナビ, only fix the footer",
            "redo, must output a test checklist",
            "请缩短标题。",
        ]
        results = self.run_dsh_ops(
            [{"name": "extractCandidate", "args": [p]} for p in prompts]
        )
        for prompt, result in zip(prompts, results):
            self.assertTrue(result["ok"], result)
            self.assertEqual(RR.extract_candidate_rule(prompt), result["result"])

        project_arg = str(self.project_a.resolve())
        subdir = self.project_a / "nested"
        subdir.mkdir(exist_ok=True)
        results = self.run_dsh_ops(
            [
                {"name": "projectIdentity", "args": [project_arg]},
                {"name": "projectIdentity", "args": [str(subdir.resolve())]},
            ]
        )
        for result, path in zip(results, (project_arg, str(subdir.resolve()))):
            self.assertTrue(result["ok"], result)
            expected = RR.project_identity(path)
            self.assertEqual(result["result"]["id"], expected["id"])
            self.assertEqual(result["result"]["name"], expected["name"])

        pairs = [
            (
                {"when": "", "then": "只修改标题颜色"},
                {"when": "", "then": "只修改标题颜色"},
            ),
            (
                {"when": "改稿时", "then": "保留数据表，只修改第二段"},
                {"when": "改稿时", "then": "保留数据表，只修改第二段"},
            ),
            (
                {"when": "", "then": "keep the footer unchanged"},
                {"when": "", "then": "keep the footer and navigation unchanged"},
            ),
            (
                {"when": "", "then": "only change 2 lines"},
                {"when": "", "then": "only change 3 lines"},
            ),
        ]
        ops = []
        for left, right in pairs:
            ops.append({"name": "ruleSimilarity", "args": [left, right]})
            ops.append({"name": "sameRuleKind", "args": [left, right]})
        results = self.run_dsh_ops(ops)
        for index, (left, right) in enumerate(pairs):
            similarity = results[2 * index]
            same_kind = results[2 * index + 1]
            self.assertTrue(similarity["ok"], similarity)
            self.assertTrue(same_kind["ok"], same_kind)
            self.assertAlmostEqual(
                RR.rule_similarity(left, right), similarity["result"], places=10
            )
            self.assertEqual(
                RR._same_rule_kind(left, right), same_kind["result"]
            )

    def test_dsh_js_python_suggest_candidate_and_context_parity(self) -> None:
        project_arg = str(self.project_a.resolve())
        project = RR.project_identity(project_arg)
        other = RR.project_identity(str(self.project_b.resolve()))

        texts = [
            "keep dismissed detail",
            "keep existing detail",
            "keep candidate detail",
            "only change the title color",
            "only change the title color",
            "keep the original data table",
            "keep the original data tables",
        ]
        seed_rules = [
            self.make_rule(
                project["id"],
                project["name"],
                "rule-dismissed",
                "keep dismissed detail",
                status="dismissed",
            ),
            self.make_rule(
                project["id"],
                project["name"],
                "rule-existing",
                "keep existing detail",
                status="on",
            ),
            self.make_rule(
                project["id"],
                project["name"],
                "rule-candidate",
                "keep candidate detail",
                status="suggested",
                updated_at="2026-12-20T00:00:05Z",
            ),
        ]
        py_store = Path(self._temp.name) / "py-suggest" / "rules.json"
        js_store = Path(self._temp.name) / "js-suggest" / "rules.json"
        self.write_rule_store(py_store, seed_rules)
        self.write_rule_store(js_store, seed_rules)

        def slim(outcome: dict) -> tuple:
            rule = outcome.get("rule")
            if rule is None:
                return (outcome.get("action"), None)
            return (
                outcome.get("action"),
                {
                    key: rule.get(key)
                    for key in (
                        "id",
                        "project_id",
                        "project_name",
                        "when",
                        "then",
                        "status",
                        "seen_count",
                        "origin",
                    )
                },
            )

        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(py_store)}
        ):
            py_outcomes = [
                slim(RR.suggest_candidate(text, project_arg)) for text in texts
            ]
        js_results = self.run_dsh_ops(
            [
                {
                    "name": "suggestCandidate",
                    "args": [{}, text, project_arg],
                }
                for text in texts
            ],
            extra_env={"PRESSURE_REPAIR_RULES_FILE": str(js_store)},
        )
        for py_outcome, js_result in zip(py_outcomes, js_results):
            self.assertTrue(js_result["ok"], js_result)
            self.assertEqual(py_outcome, slim(js_result["result"]))

        def normalized_store(path: Path) -> dict:
            data = json.loads(path.read_text(encoding="utf-8"))
            return {
                "version": data["version"],
                "rules": [
                    {
                        key: rule.get(key)
                        for key in (
                            "id",
                            "project_id",
                            "project_name",
                            "when",
                            "then",
                            "status",
                            "origin",
                            "seen_count",
                        )
                    }
                    for rule in data["rules"]
                ],
            }

        self.assertEqual(normalized_store(py_store), normalized_store(js_store))

        context_rules = []
        for index in range(6):
            context_rules.append(
                self.make_rule(
                    project["id"],
                    project["name"],
                    f"rule-active-{index}",
                    f"preserve approved detail {index}",
                    when="" if index % 2 == 0 else f"when editing section {index}",
                    status="on",
                    updated_at=f"2026-12-20T00:00:0{index}Z",
                )
            )
        context_rules.append(
            self.make_rule(
                other["id"],
                other["name"],
                "rule-other",
                "preserve approved detail 1",
                status="on",
                updated_at="2026-12-21T00:00:00Z",
            )
        )
        context_rules.append(
            self.make_rule(
                project["id"],
                project["name"],
                "rule-off",
                "preserve approved detail 1",
                status="off",
                updated_at="2026-12-21T00:00:00Z",
            )
        )
        context_store = Path(self._temp.name) / "context" / "rules.json"
        self.write_rule_store(context_store, context_rules)
        prompt = "please keep and preserve the approved detail 1 and 2"
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(context_store)}
        ):
            py_context = RR.build_context(project_arg)[3]
            py_relevant = [
                rule["id"]
                for rule in RR.find_relevant_rules(project["id"], prompt)
            ]
        results = self.run_dsh_ops(
            [
                {
                    "name": "buildContext",
                    "args": [{}, project_arg],
                },
                {
                    "name": "relevantRules",
                    "args": [{}, project["id"], prompt],
                },
            ],
            extra_env={"PRESSURE_REPAIR_RULES_FILE": str(context_store)},
        )
        self.assertTrue(results[0]["ok"], results[0])
        self.assertEqual(py_context, results[0]["result"])
        self.assertTrue(results[1]["ok"], results[1])
        self.assertEqual(
            py_relevant, [rule["id"] for rule in results[1]["result"]]
        )

    def test_dsh_js_legacy_store_migration_matches_python(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        legacy = Path(self._temp.name) / "js-legacy" / "claude-data" / "rules.json"
        self.write_rule_store(
            legacy,
            [
                self.make_rule(
                    project["id"],
                    project["name"],
                    "rule-legacy",
                    "keep the legacy rule",
                )
            ],
        )
        js_home = Path(self._temp.name) / "js-home"
        js_home.mkdir()
        env = {
            "HOME": str(js_home),
            "USERPROFILE": str(js_home),
            "HOMEDRIVE": js_home.drive or "C:",
            "HOMEPATH": str(js_home)[len(js_home.drive):] or "\\",
            "CLAUDE_PLUGIN_DATA": str(legacy.parent),
            "PRESSURE_REPAIR_RULES_FILE": None,
        }
        expected_home = js_home / ".pressure-repair" / "rules.json"
        results = self.run_dsh_ops(
            [{"name": "storePath", "args": [{}]}], extra_env=env
        )
        self.assertTrue(results[0]["ok"], results[0])
        self.assertEqual(
            Path(results[0]["result"]).resolve(), expected_home.resolve()
        )
        self.assertTrue(expected_home.exists())
        self.assertEqual(
            json.loads(expected_home.read_text(encoding="utf-8"))["rules"][0]["then"],
            "keep the legacy rule",
        )

        self.write_rule_store(
            legacy,
            [
                self.make_rule(
                    project["id"],
                    project["name"],
                    "rule-legacy",
                    "changed legacy rule",
                )
            ],
        )
        results = self.run_dsh_ops(
            [{"name": "storePath", "args": [{}]}], extra_env=env
        )
        self.assertTrue(results[0]["ok"], results[0])
        self.assertEqual(
            json.loads(expected_home.read_text(encoding="utf-8"))["rules"][0]["then"],
            "keep the legacy rule",
        )

    def test_dsh_js_legacy_semantic_digest_matches_python(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        rule = self.make_rule(
            project["id"],
            project["name"],
            "rule-semantic",
            "keep the semantic rule",
        )
        reordered_rule = {key: rule[key] for key in reversed(list(rule))}
        store_a = json.dumps(
            {"version": 1, "rules": [rule], "meta": {"b": 2, "a": 1}},
            ensure_ascii=False,
        )
        store_b = json.dumps(
            {"meta": {"a": 1, "b": 2}, "rules": [reordered_rule], "version": 1},
            ensure_ascii=False,
        )

        claude_dir = Path(self._temp.name) / "semantic-a"
        claude_file = claude_dir / "rules.json"
        claude_dir.mkdir(parents=True)
        claude_file.write_text(store_a, encoding="utf-8")
        codex_home = Path(self._temp.name) / "semantic-b"
        codex_file = codex_home / "pressure-repair" / "rules.json"
        codex_file.parent.mkdir(parents=True)
        codex_file.write_text(store_b, encoding="utf-8")
        legacy_env = {
            "CLAUDE_PLUGIN_DATA": str(claude_dir),
            "CODEX_HOME": str(codex_home),
        }

        py_home_file = (
            Path(self._temp.name)
            / "py-semantic-home"
            / ".pressure-repair"
            / "rules.json"
        )
        with mock.patch.dict(os.environ, legacy_env):
            state = RR._legacy_store_state(py_home_file)
            self.assertEqual(state["status"], "migratable")
            RR._maybe_migrate_legacy_store(py_home_file)
        self.assertTrue(py_home_file.exists())
        self.assertEqual(
            json.loads(py_home_file.read_text(encoding="utf-8"))["rules"][0]["then"],
            "keep the semantic rule",
        )

        js_home = Path(self._temp.name) / "js-semantic-home"
        js_home.mkdir()
        env = {
            "HOME": str(js_home),
            "USERPROFILE": str(js_home),
            "HOMEDRIVE": js_home.drive or "C:",
            "HOMEPATH": str(js_home)[len(js_home.drive):] or "\\",
            "PRESSURE_REPAIR_RULES_FILE": None,
            **legacy_env,
        }
        results = self.run_dsh_ops(
            [{"name": "storePath", "args": [{}]}], extra_env=env
        )
        self.assertTrue(results[0]["ok"], results[0])
        js_home_file = js_home / ".pressure-repair" / "rules.json"
        self.assertTrue(js_home_file.exists())
        self.assertEqual(
            json.loads(js_home_file.read_text(encoding="utf-8"))["rules"][0]["then"],
            "keep the semantic rule",
        )

        conflict_a = json.dumps(
            {"version": 1, "rules": [rule], "meta": "a"}, ensure_ascii=False
        )
        conflict_b = json.dumps(
            {"meta": "b", "rules": [reordered_rule], "version": 1},
            ensure_ascii=False,
        )
        claude_file.write_text(conflict_a, encoding="utf-8")
        codex_file.write_text(conflict_b, encoding="utf-8")
        py_conflict_home = (
            Path(self._temp.name)
            / "py-conflict-home"
            / ".pressure-repair"
            / "rules.json"
        )
        with mock.patch.dict(os.environ, legacy_env):
            state = RR._legacy_store_state(py_conflict_home)
            self.assertEqual(state["status"], "conflict")
            RR._maybe_migrate_legacy_store(py_conflict_home)
        self.assertFalse(py_conflict_home.exists())

        js_conflict_home = Path(self._temp.name) / "js-conflict-home"
        js_conflict_home.mkdir()
        conflict_env = {
            **env,
            "HOME": str(js_conflict_home),
            "USERPROFILE": str(js_conflict_home),
            "HOMEDRIVE": js_conflict_home.drive or "C:",
            "HOMEPATH": str(js_conflict_home)[len(js_conflict_home.drive):] or "\\",
        }
        results = self.run_dsh_ops(
            [{"name": "storePath", "args": [{}]}], extra_env=conflict_env
        )
        self.assertTrue(results[0]["ok"], results[0])
        self.assertFalse(
            (js_conflict_home / ".pressure-repair" / "rules.json").exists()
        )

    def test_dsh_js_migration_uses_shared_lock_and_exclusive_create(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        legacy = Path(self._temp.name) / "lock-legacy" / "rules.json"
        self.write_rule_store(
            legacy,
            [
                self.make_rule(
                    project["id"],
                    project["name"],
                    "rule-lock",
                    "keep the locked rule",
                )
            ],
        )
        js_home = Path(self._temp.name) / "js-lock-home"
        js_home.mkdir()
        home_file = js_home / ".pressure-repair" / "rules.json"
        home_file.parent.mkdir(parents=True)
        lock_file = Path(f"{home_file}.lock")
        lock_file.write_text("other-owner\n", encoding="utf-8")
        env = {
            "HOME": str(js_home),
            "USERPROFILE": str(js_home),
            "HOMEDRIVE": js_home.drive or "C:",
            "HOMEPATH": str(js_home)[len(js_home.drive):] or "\\",
            "CLAUDE_PLUGIN_DATA": str(legacy.parent),
            "PRESSURE_REPAIR_RULES_FILE": None,
        }

        results = self.run_dsh_ops(
            [{"name": "storePath", "args": [{}]}], extra_env=env
        )
        self.assertTrue(results[0]["ok"], results[0])
        self.assertFalse(home_file.exists())
        self.assertEqual(lock_file.read_text(encoding="utf-8"), "other-owner\n")

        lock_file.unlink()
        results = self.run_dsh_ops(
            [{"name": "storePath", "args": [{}]}], extra_env=env
        )
        self.assertTrue(results[0]["ok"], results[0])
        self.assertTrue(home_file.exists())
        self.assertFalse(lock_file.exists())
        self.assertEqual(
            json.loads(home_file.read_text(encoding="utf-8"))["rules"][0]["then"],
            "keep the locked rule",
        )

        existing = home_file.read_text(encoding="utf-8")
        results = self.run_dsh_ops(
            [
                {
                    "name": "writeStore",
                    "args": [
                        str(home_file),
                        {"version": 1, "rules": []},
                        {"exclusive": True},
                    ],
                }
            ]
        )
        self.assertFalse(results[0]["ok"])
        self.assertEqual(home_file.read_text(encoding="utf-8"), existing)

    def test_dsh_js_suggest_candidate_respects_shared_lock_and_migration(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        legacy = Path(self._temp.name) / "suggest-lock" / "rules.json"
        self.write_rule_store(
            legacy,
            [
                self.make_rule(
                    project["id"],
                    project["name"],
                    "rule-legacy-lock",
                    "keep the legacy rule",
                )
            ],
        )
        legacy_before = legacy.read_text(encoding="utf-8")
        js_home = Path(self._temp.name) / "js-suggest-lock-home"
        js_home.mkdir()
        home_file = js_home / ".pressure-repair" / "rules.json"
        home_file.parent.mkdir(parents=True)
        lock_file = Path(f"{home_file}.lock")
        lock_file.write_text("other-owner\n", encoding="utf-8")
        env = {
            "HOME": str(js_home),
            "USERPROFILE": str(js_home),
            "HOMEDRIVE": js_home.drive or "C:",
            "HOMEPATH": str(js_home)[len(js_home.drive):] or "\\",
            "CLAUDE_PLUGIN_DATA": str(legacy.parent),
            "PRESSURE_REPAIR_RULES_FILE": None,
        }
        project_arg = str(self.project_a.resolve())
        results = self.run_dsh_ops(
            [
                {
                    "name": "suggestCandidate",
                    "args": [{}, "only change the title color", project_arg],
                }
            ],
            extra_env=env,
        )
        self.assertFalse(results[0]["ok"])
        self.assertIn("busy", results[0]["error"].lower())
        self.assertFalse(home_file.exists())
        self.assertEqual(lock_file.read_text(encoding="utf-8"), "other-owner\n")
        self.assertEqual(legacy.read_text(encoding="utf-8"), legacy_before)

        lock_file.unlink()
        results = self.run_dsh_ops(
            [
                {
                    "name": "suggestCandidate",
                    "args": [{}, "only change the title color", project_arg],
                }
            ],
            extra_env=env,
        )
        self.assertTrue(results[0]["ok"], results[0])
        self.assertEqual(results[0]["result"]["action"], "created")
        self.assertFalse(lock_file.exists())
        stored = json.loads(home_file.read_text(encoding="utf-8"))
        then_values = {rule["then"] for rule in stored["rules"]}
        self.assertIn("keep the legacy rule", then_values)
        self.assertIn("only change the title color", then_values)

    def test_dsh_js_suggest_candidate_does_not_overwrite_concurrent_home_write(
        self,
    ) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        store_file = Path(self._temp.name) / "concurrent-home" / "rules.json"
        concurrent_rule = self.make_rule(
            project["id"],
            project["name"],
            "rule-concurrent",
            "keep the concurrent rule",
        )
        concurrent_store = {"version": 1, "rules": [concurrent_rule]}
        project_arg = str(self.project_a.resolve())
        result = self.run_dsh_concurrent_suggest(
            store_file,
            "only change the title color",
            project_arg,
            concurrent_store,
            extra_env={"PRESSURE_REPAIR_RULES_FILE": str(store_file)},
        )
        self.assertTrue(result["injected"], result)
        self.assertTrue(result["ok"], result)
        stored = json.loads(store_file.read_text(encoding="utf-8"))
        then_values = {rule["then"] for rule in stored["rules"]}
        self.assertIn("keep the concurrent rule", then_values)
        self.assertIn("only change the title color", then_values)

    def test_dsh_js_large_integer_unknown_field_blocks_auto_migration(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        rule = self.make_rule(
            project["id"],
            project["name"],
            "rule-bigint",
            "keep the big integer rule",
        )
        rules_json = json.dumps([rule], ensure_ascii=False)
        store_a = '{"version":1,"rules":' + rules_json + ',"meta":{"big":9007199254740992}}'
        store_b = '{"version":1,"rules":' + rules_json + ',"meta":{"big":9007199254740993}}'
        claude_dir = Path(self._temp.name) / "bigint-a"
        claude_file = claude_dir / "rules.json"
        claude_dir.mkdir(parents=True)
        claude_file.write_text(store_a, encoding="utf-8")
        codex_home = Path(self._temp.name) / "bigint-b"
        codex_file = codex_home / "pressure-repair" / "rules.json"
        codex_file.parent.mkdir(parents=True)
        codex_file.write_text(store_b, encoding="utf-8")
        legacy_env = {
            "CLAUDE_PLUGIN_DATA": str(claude_dir),
            "CODEX_HOME": str(codex_home),
        }

        py_home_file = (
            Path(self._temp.name)
            / "py-bigint-home"
            / ".pressure-repair"
            / "rules.json"
        )
        with mock.patch.dict(os.environ, legacy_env):
            state = RR._legacy_store_state(py_home_file)
            self.assertEqual(state["status"], "conflict")
            RR._maybe_migrate_legacy_store(py_home_file)
        self.assertFalse(py_home_file.exists())

        js_home = Path(self._temp.name) / "js-bigint-home"
        js_home.mkdir()
        env = {
            "HOME": str(js_home),
            "USERPROFILE": str(js_home),
            "HOMEDRIVE": js_home.drive or "C:",
            "HOMEPATH": str(js_home)[len(js_home.drive):] or "\\",
            "PRESSURE_REPAIR_RULES_FILE": None,
            **legacy_env,
        }
        results = self.run_dsh_ops(
            [{"name": "storePath", "args": [{}]}], extra_env=env
        )
        self.assertTrue(results[0]["ok"], results[0])
        js_home_file = js_home / ".pressure-repair" / "rules.json"
        self.assertFalse(js_home_file.exists())
        self.assertFalse(Path(f"{js_home_file}.lock").exists())

        # Intentional safety limit: any out-of-safe-range integer blocks automatic
        # migration in DSH, even when Python could migrate it losslessly.
        codex_file.unlink()
        with mock.patch.dict(os.environ, legacy_env):
            single_py_home = (
                Path(self._temp.name)
                / "py-bigint-single-home"
                / ".pressure-repair"
                / "rules.json"
            )
            self.assertEqual(
                RR._legacy_store_state(single_py_home)["status"], "migratable"
            )
        js_home_single = Path(self._temp.name) / "js-bigint-single-home"
        js_home_single.mkdir()
        single_env = {
            **env,
            "HOME": str(js_home_single),
            "USERPROFILE": str(js_home_single),
            "HOMEDRIVE": js_home_single.drive or "C:",
            "HOMEPATH": str(js_home_single)[len(js_home_single.drive):] or "\\",
        }
        results = self.run_dsh_ops(
            [{"name": "storePath", "args": [{}]}], extra_env=single_env
        )
        self.assertTrue(results[0]["ok"], results[0])
        self.assertFalse(
            (js_home_single / ".pressure-repair" / "rules.json").exists()
        )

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
