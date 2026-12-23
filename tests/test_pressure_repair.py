"""Standard-library regression tests for Pressure Repair's local rule helper.

All tests point HOME/USERPROFILE at a temporary directory and call
``repair_rules.main([...])`` directly unless a test specifically exercises
Windows stdout encoding in a subprocess.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path, PurePosixPath, PureWindowsPath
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
        scope: str | None = None,
    ) -> dict:
        rule = {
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
        if scope is not None:
            rule["scope"] = scope
        return rule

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
            "buildContext, userTextOf, logEvent, reclaimStaleLock, ruleId, "
            "seenCountOf, normalizeText, casefoldText, canonicalizeProjectPath, "
            "fsyncDirectory, canonicalJson, projectIdsForRoot };\n"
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
        result = mod.relevantRules(op.args[0] ?? {}, op.args[1], op.args[2], op.args[3] ?? null);
        break;
      case 'suggestCandidate':
        result = await mod.suggestCandidate(op.args[0] ?? {}, op.args[1], op.args[2]);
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
      case 'userTextOf':
        result = mod.userTextOf(op.args[0]);
        break;
      case 'logEvent':
        mod.logEvent(op.args[0] ?? {}, op.args[1], op.args[2] ?? {});
        result = null;
        break;
      case 'reclaimStaleLock':
        result = mod.reclaimStaleLock(op.args[0], op.args[1]);
        break;
      case 'ruleId':
        result = mod.ruleId(op.args[0], op.args[1], op.args[2]);
        break;
      case 'seenCountOf':
        result = mod.seenCountOf(op.args[0]);
        break;
      case 'normalizeText':
        result = mod.normalizeText(op.args[0]);
        break;
      case 'casefoldText':
        result = mod.casefoldText(op.args[0]);
        break;
      case 'canonicalizeProjectPath':
        result = mod.canonicalizeProjectPath(op.args[0], op.args[1]);
        break;
      case 'projectIdsForRoot':
        result = mod.projectIdsForRoot(op.args[0], op.args[1]);
        break;
      case 'canonicalJson':
        result = mod.canonicalJson(op.args[0]);
        break;
      case 'addRule':
        result = await mod.addRule(
          op.args[0] ?? {}, op.args[1], op.args[2], op.args[3], op.args[4] ?? null,
        );
        break;
      case 'approveRule':
        result = await mod.approveRule(
          op.args[0] ?? {}, op.args[1], op.args[2], op.args[3] ?? null,
        );
        break;
      case 'macRelevantDirect': {
        const originalPlatform = process.platform;
        Object.defineProperty(process, 'platform', { value: 'darwin', configurable: true });
        try {
          const project = mod.projectIdentity(op.args[0]);
          result = {
            project,
            relevant: mod.relevantRules(op.args[1] ?? {}, project.id, op.args[2]),
          };
        } finally {
          Object.defineProperty(process, 'platform', { value: originalPlatform, configurable: true });
        }
        break;
      }
      case 'prototypeScopeProbe': {
        const hadOwn = Object.prototype.hasOwnProperty.call(Object.prototype, 'scope');
        const previous = Object.prototype.scope;
        Object.prototype.scope = 'global';
        try {
          const config = op.args[0] ?? {};
          result = {
            read: mod.readStore(op.args[1]),
            contextB: mod.buildContext(config, op.args[4]),
            contextA: mod.buildContext(config, op.args[5]),
            relevantB: mod.relevantRules(config, op.args[2], op.args[3]),
          };
        } finally {
          if (hadOwn) Object.prototype.scope = previous;
          else delete Object.prototype.scope;
        }
        break;
      }
      case 'macLegacyProbe': {
        const originalPlatform = process.platform;
        Object.defineProperty(process, 'platform', { value: 'darwin', configurable: true });
        try {
          const cwd = op.args[0];
          const config = op.args[1] ?? {};
          const prompt = op.args[2];
          const project = mod.projectIdentity(cwd);
          const ids = mod.projectIdsForRoot(project.root);
          const context = mod.buildContext(config, cwd);
          const relevant = mod.relevantRules(config, project.id, prompt, ids);
          const suggestion = await mod.suggestCandidate(config, op.args[3], cwd);
          result = { project, ids, context, relevant, suggestion };
        } finally {
          Object.defineProperty(process, 'platform', { value: originalPlatform, configurable: true });
        }
        break;
      }
      case 'fsyncDirectoryProbe': {
        const calls = [];
        const originalOpen = fs.openSync;
        const originalFsync = fs.fsyncSync;
        const originalClose = fs.closeSync;
        fs.openSync = function(file, flags, mode) {
          calls.push(['open', String(file), String(flags)]);
          return 4242;
        };
        fs.fsyncSync = function(fd) { calls.push(['fsync', fd]); };
        fs.closeSync = function(fd) { calls.push(['close', fd]); };
        try {
          mod.fsyncDirectory(op.args[0], op.args[1]);
        } finally {
          fs.openSync = originalOpen;
          fs.fsyncSync = originalFsync;
          fs.closeSync = originalClose;
        }
        result = calls;
        break;
      }
      case 'writeStoreFsyncProbe': {
        const calls = [];
        const dir = String(op.args[3] ?? op.args[0]);
        const originalOpen = fs.openSync;
        const originalFsync = fs.fsyncSync;
        const originalClose = fs.closeSync;
        const originalPlatform = process.platform;
        fs.openSync = function(file, flags, mode) {
          if (String(file) === dir) {
            calls.push(['open-dir', String(file), String(flags)]);
            return 4242;
          }
          return originalOpen.call(fs, file, flags, mode);
        };
        fs.fsyncSync = function(fd) {
          if (fd === 4242) { calls.push(['fsync-dir', fd]); return; }
          return originalFsync.call(fs, fd);
        };
        fs.closeSync = function(fd) {
          if (fd === 4242) { calls.push(['close-dir', fd]); return; }
          return originalClose.call(fs, fd);
        };
        Object.defineProperty(process, 'platform', { value: 'linux', configurable: true });
        try {
          mod.writeStore(op.args[0], op.args[1], op.args[2] ?? {});
        } finally {
          Object.defineProperty(process, 'platform', { value: originalPlatform, configurable: true });
          fs.openSync = originalOpen;
          fs.fsyncSync = originalFsync;
          fs.closeSync = originalClose;
        }
        result = calls;
        break;
      }
      case 'preStep': {
        const handlers = {};
        const fakeCtx = {
          systemPrompt: { section() {} },
          on(event, handler) { handlers[event] = handler; },
        };
        mod.apply(fakeCtx, op.args[1] ?? {});
        const handler = handlers['agent/pre-step'];
        if (typeof handler !== 'function') throw new Error('agent/pre-step handler missing');
        const next = async () => ({ kind: 'continue', messages: [] });
        const first = await handler(op.args[0], next);
        const second = await handler(op.args[0], next);
        result = {
          firstMessages: (first.messages || []).length,
          secondMessages: (second.messages || []).length,
          firstText: first.messages && first.messages[0] && first.messages[0].content
            ? first.messages[0].content[0].text : '',
        };
        break;
      }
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
const originalOpenSync = fs.openSync;
let injected = false;
fs.openSync = function patchedOpenSync(file, flags, mode) {
  if (!injected && typeof file === 'string' && file === request.storeFile
      && typeof flags === 'string' && flags.includes('x')) {
    injected = true;
    originalWriteFileSync.call(fs, request.storeFile, request.concurrentText, 'utf8');
  }
  return originalOpenSync.call(fs, file, flags, mode);
};
const mod = await import(pathToFileURL(process.argv[2]).href);
try {
  const outcome = await mod.suggestCandidate({}, request.then, request.cwd);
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

    def run_dsh_async_lock_probe(
        self,
        store_file: Path,
        then: str,
        cwd: str,
    ) -> dict:
        node = self.find_node()
        workdir = Path(self._temp.name) / "dsh-async-probe"
        workdir.mkdir(parents=True, exist_ok=True)
        module_src = (REPO_ROOT / "adapters" / "dsh" / "index.js").read_text(
            encoding="utf-8"
        )
        module_src += "\nexport { suggestCandidate };\n"
        module_path = workdir / "index_async.mjs"
        module_path.write_text(module_src, encoding="utf-8")
        runner_path = workdir / "runner_async.mjs"
        runner_path.write_text(
            """
import fs from 'node:fs';
import { pathToFileURL } from 'node:url';

const request = JSON.parse(fs.readFileSync(0, 'utf8'));
const mod = await import(pathToFileURL(process.argv[2]).href);
let ticked = false;
const started = Date.now();
setTimeout(() => { ticked = true; }, 50);
let outcome = null;
let error = null;
try {
  outcome = await mod.suggestCandidate({}, request.then, request.cwd);
} catch (caught) {
  error = String((caught && caught.message) || caught);
}
process.stdout.write(JSON.stringify({
  ticked,
  elapsed: Date.now() - started,
  outcome,
  error,
}));
""".lstrip(),
            encoding="utf-8",
        )
        env = os.environ.copy()
        env["PRESSURE_REPAIR_RULES_FILE"] = str(store_file)
        result = subprocess.run(
            [node, str(runner_path), str(module_path)],
            input=json.dumps(
                {"then": then, "cwd": cwd}, ensure_ascii=False
            ),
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

    def test_store_lock_cleans_up_on_short_write(self) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = Path(f"{self.store_path}.lock")
        for failure in (mock.patch.object(RR.os, "write", return_value=1),
                        mock.patch.object(RR.os, "write", side_effect=OSError("disk full"))):
            with failure:
                with self.assertRaises(OSError):
                    with RR.file_lock(self.store_path):
                        pass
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
            self.assertFalse(legacy.exists())
            self.assertEqual(
                Path(f"{legacy}.migrated").read_text(encoding="utf-8"),
                legacy_before,
            )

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

    def test_upgrade_from_070_legacy_store_preserves_rules(self) -> None:
        project = RR.project_identity(str(self.project_a))
        plugin_dir = Path(self._temp.name) / "plugin-data-070"
        legacy = plugin_dir / "rules.json"
        plugin_dir.mkdir(parents=True)
        # 0.7.0 records written before origin/seen_count were guaranteed.
        legacy_store = {
            "version": 1,
            "rules": [
                {
                    "id": "rule-070-active",
                    "project_id": project["id"],
                    "project_name": project["name"],
                    "when": "when editing docs",
                    "then": "keep the changelog untouched",
                    "status": "on",
                    "created_at": "2026-09-01T10:00:00Z",
                    "updated_at": "2026-09-01T10:05:00Z",
                },
                {
                    "id": "rule-070-suggested",
                    "project_id": project["id"],
                    "project_name": project["name"],
                    "when": "",
                    "then": "run tests before claiming done",
                    "status": "suggested",
                    "created_at": "2026-09-01T10:01:00Z",
                    "updated_at": "2026-09-01T10:01:00Z",
                },
            ],
        }
        original = json.dumps(legacy_store, ensure_ascii=False, indent=2) + "\n"
        legacy.write_text(original, encoding="utf-8")

        with mock.patch.dict(os.environ, {"PLUGIN_DATA": str(plugin_dir)}):
            code, out, err = self.run_main(
                ["list", "--project", str(self.project_a)]
            )
            self.assertEqual(code, 0, err)
            listed = json.loads(out)
            self.assertEqual(listed["count"], 2)
            by_id = {rule["id"]: rule for rule in listed["rules"]}
            self.assertEqual(
                by_id["rule-070-active"]["then"], "keep the changelog untouched"
            )
            self.assertEqual(by_id["rule-070-active"]["status"], "on")
            self.assertEqual(by_id["rule-070-active"]["origin"], "user")
            self.assertEqual(by_id["rule-070-active"]["seen_count"], 1)
            self.assertEqual(by_id["rule-070-active"]["created_at"], "2026-09-01T10:00:00Z")
            self.assertEqual(
                by_id["rule-070-suggested"]["status"], "suggested"
            )

            stored = self.read_store()
            self.assertEqual(stored["version"], 1)
            self.assertEqual(len(stored["rules"]), 2)
            stored_by_id = {rule["id"]: rule for rule in stored["rules"]}
            self.assertEqual(
                stored_by_id["rule-070-active"]["then"],
                "keep the changelog untouched",
            )
            self.assertFalse(legacy.exists())
            migrated = Path(f"{legacy}.migrated")
            self.assertTrue(migrated.exists())
            self.assertEqual(migrated.read_text(encoding="utf-8"), original)

            code, out, err = self.run_main(
                ["context", "--project", str(self.project_a)]
            )
            self.assertEqual(code, 0, err)
            context = json.loads(out)["context"]
            self.assertIn("keep the changelog untouched", context)
            self.assertNotIn("run tests before claiming done", context)

            # Writing after migration keeps the old rules intact.
            self.add_rule(self.project_a, "new post-upgrade rule")
            stored = self.read_store()
            self.assertEqual(len(stored["rules"]), 3)
            then_values = {rule["then"] for rule in stored["rules"]}
            self.assertIn("keep the changelog untouched", then_values)
            self.assertIn("run tests before claiming done", then_values)
            self.assertIn("new post-upgrade rule", then_values)
            self.assertEqual(migrated.read_text(encoding="utf-8"), original)

    def test_upgrade_from_080_legacy_store_preserves_rules(self) -> None:
        project = RR.project_identity(str(self.project_a))
        claude_dir = Path(self._temp.name) / "claude-data-080"
        legacy = claude_dir / "rules.json"
        claude_dir.mkdir(parents=True)
        # 0.8.0 format: optional origin/seen_count and extra top-level metadata.
        legacy_store = {
            "version": 1,
            "rules": [
                {
                    "id": "rule-080-on",
                    "project_id": project["id"],
                    "project_name": project["name"],
                    "when": "when fixing bugs",
                    "then": "add a regression test",
                    "status": "on",
                    "created_at": "2026-10-02T08:00:00Z",
                    "updated_at": "2026-10-02T08:10:00Z",
                    "origin": "user",
                    "seen_count": 3,
                },
                {
                    "id": "rule-080-suggested",
                    "project_id": project["id"],
                    "project_name": project["name"],
                    "when": "",
                    "then": "update the docs in the same change",
                    "status": "suggested",
                    "created_at": "2026-10-02T08:05:00Z",
                    "updated_at": "2026-10-02T08:05:00Z",
                    "origin": "hook-candidate",
                    "seen_count": 2,
                },
            ],
            "host_notes": {"keep": "unknown top-level fields"},
        }
        original = json.dumps(legacy_store, ensure_ascii=False, indent=2) + "\n"
        legacy.write_text(original, encoding="utf-8")

        with mock.patch.dict(
            os.environ, {"CLAUDE_PLUGIN_DATA": str(claude_dir)}
        ):
            code, out, err = self.run_main(
                ["list", "--project", str(self.project_a)]
            )
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)["count"], 2)

            code, out, err = self.run_main(
                ["status", "--project", str(self.project_a)]
            )
            self.assertEqual(code, 0, err)
            summary = json.loads(out)
            self.assertEqual(summary["total"], 2)
            self.assertEqual(
                summary["counts"], {"on": 1, "off": 0, "suggested": 1, "dismissed": 0}
            )

            stored = self.read_store()
            self.assertEqual(stored["version"], 1)
            self.assertEqual(stored["host_notes"], {"keep": "unknown top-level fields"})
            by_id = {rule["id"]: rule for rule in stored["rules"]}
            self.assertEqual(by_id["rule-080-on"]["origin"], "user")
            self.assertEqual(by_id["rule-080-on"]["seen_count"], 3)
            self.assertEqual(by_id["rule-080-suggested"]["origin"], "hook-candidate")
            self.assertEqual(by_id["rule-080-suggested"]["seen_count"], 2)
            self.assertEqual(by_id["rule-080-on"]["then"], "add a regression test")

            self.assertFalse(legacy.exists())
            migrated = Path(f"{legacy}.migrated")
            self.assertTrue(migrated.exists())
            self.assertEqual(migrated.read_text(encoding="utf-8"), original)

            code, out, err = self.run_main(
                ["list", "--project", str(self.project_a)]
            )
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)["count"], 2)

    def test_current_version_reads_070_and_080_store_formats(self) -> None:
        project = RR.project_identity(str(self.project_a))
        base = Path(self._temp.name) / "direct-read"
        stores = {
            "070": {
                "version": 1,
                "rules": [
                    {
                        "id": "rule-direct-070",
                        "project_id": project["id"],
                        "project_name": project["name"],
                        "when": "",
                        "then": "keep the 0.7 rule",
                        "status": "on",
                        "created_at": "2026-09-01T10:00:00Z",
                        "updated_at": "2026-09-01T10:00:00Z",
                    }
                ],
            },
            "080": {
                "version": 1,
                "rules": [
                    {
                        "id": "rule-direct-080",
                        "project_id": project["id"],
                        "project_name": project["name"],
                        "when": "when reviewing",
                        "then": "keep the 0.8 rule",
                        "status": "on",
                        "created_at": "2026-10-02T08:00:00Z",
                        "updated_at": "2026-10-02T08:00:00Z",
                        "origin": "hook-candidate",
                        "seen_count": 4,
                    }
                ],
            },
        }
        for name, data in stores.items():
            path = base / name / "rules.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            with mock.patch.dict(
                os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(path)}
            ):
                code, out, err = self.run_main(
                    ["list", "--project", str(self.project_a)]
                )
                self.assertEqual(code, 0, err)
                listed = json.loads(out)
                self.assertEqual(listed["count"], 1)
                self.assertEqual(listed["rules"][0]["then"], data["rules"][0]["then"])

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
        # Migrated legacy stores are renamed so a manual home-store reset
        # does not resurrect them on the next run.
        self.assertFalse(claude_file.exists())
        self.assertFalse(codex_file.exists())
        self.assertTrue(Path(f"{claude_file}.migrated").exists())
        self.assertTrue(Path(f"{codex_file}.migrated").exists())
        py_home_file.unlink()
        with mock.patch.dict(os.environ, legacy_env):
            RR._maybe_migrate_legacy_store(py_home_file)
        self.assertFalse(py_home_file.exists())
        claude_file.write_text(store_a, encoding="utf-8")
        codex_file.write_text(store_b, encoding="utf-8")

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
        self.assertFalse(claude_file.exists())
        self.assertFalse(codex_file.exists())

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

    def test_cross_contract_paths_home_realpath_and_trim(self) -> None:
        custom_home = Path(self._temp.name) / "custom-home"
        custom_home.mkdir()
        home_env = {
            "HOME": str(custom_home),
            "USERPROFILE": str(custom_home),
            "HOMEDRIVE": custom_home.drive or "C:",
            "HOMEPATH": str(custom_home)[len(custom_home.drive):] or "\\",
            "PRESSURE_REPAIR_RULES_FILE": "  ~/custom/rules.json  ",
        }
        with mock.patch.dict(os.environ, home_env):
            py_path, py_source = RR._store_location()
        self.assertEqual(py_source, "PRESSURE_REPAIR_RULES_FILE")
        expected_override = (custom_home / "custom" / "rules.json").resolve()
        self.assertEqual(py_path.resolve(), expected_override)
        results = self.run_dsh_ops(
            [{"name": "storePath", "args": [{}]}], extra_env=home_env
        )
        self.assertTrue(results[0]["ok"], results[0])
        self.assertEqual(Path(results[0]["result"]).resolve(), expected_override)

        blank_env = {**home_env, "PRESSURE_REPAIR_RULES_FILE": "   "}
        with mock.patch.dict(os.environ, blank_env):
            py_path, py_source = RR._store_location()
        expected_default = (
            custom_home / ".pressure-repair" / "rules.json"
        ).resolve()
        self.assertEqual(py_source, "default")
        self.assertEqual(py_path.resolve(), expected_default)
        results = self.run_dsh_ops(
            [{"name": "storePath", "args": [{}]}], extra_env=blank_env
        )
        self.assertTrue(results[0]["ok"], results[0])
        self.assertEqual(Path(results[0]["result"]).resolve(), expected_default)

        tilde_project = custom_home / "tilde-project"
        (tilde_project / ".git").mkdir(parents=True)
        with mock.patch.dict(os.environ, home_env):
            py_tilde = RR.project_identity("~/tilde-project")
        js_tilde = self.run_dsh_ops(
            [{"name": "projectIdentity", "args": ["~/tilde-project"]}],
            extra_env=home_env,
        )[0]
        self.assertTrue(js_tilde["ok"], js_tilde)
        self.assertEqual(js_tilde["result"]["id"], py_tilde["id"])
        self.assertEqual(js_tilde["result"]["name"], py_tilde["name"])

        link = Path(self._temp.name) / "linked-project"
        try:
            os.symlink(self.project_a, link, target_is_directory=True)
            linked = True
        except (OSError, NotImplementedError):
            linked = False
        target = link if linked else self.project_a
        py_link = RR.project_identity(str(target))
        js_link = self.run_dsh_ops(
            [{"name": "projectIdentity", "args": [str(target)]}]
        )[0]
        self.assertTrue(js_link["ok"], js_link)
        self.assertEqual(js_link["result"]["id"], py_link["id"])
        self.assertEqual(js_link["result"]["name"], py_link["name"])
        if linked:
            self.assertEqual(
                py_link["id"], RR.project_identity(str(self.project_a))["id"]
            )
        if os.name == "nt":
            import ctypes

            long_project = (
                Path(self._temp.name) / "very_long_directory_for_short_path_probe"
            )
            (long_project / ".git").mkdir(parents=True)
            buffer = ctypes.create_unicode_buffer(32768)
            length = ctypes.windll.kernel32.GetShortPathNameW(
                str(long_project), buffer, len(buffer)
            )
            short_path = buffer.value if 0 < length < len(buffer) else str(long_project)
            if short_path != str(long_project):
                py_short = RR.project_identity(short_path)
                js_short = self.run_dsh_ops(
                    [{"name": "projectIdentity", "args": [short_path]}]
                )[0]
                self.assertTrue(js_short["ok"], js_short)
                self.assertEqual(js_short["result"]["id"], py_short["id"])
                self.assertEqual(
                    py_short["id"], RR.project_identity(str(long_project))["id"]
                )

        legacy_dir = custom_home / "legacy-root"
        legacy_dir.mkdir()
        project = RR.project_identity(str(self.project_a.resolve()))
        self.write_rule_store(
            legacy_dir / "rules.json",
            [
                self.make_rule(
                    project["id"],
                    project["name"],
                    "rule-tilde",
                    "keep tilde rule",
                )
            ],
        )
        legacy_env = {
            **blank_env,
            "CLAUDE_PLUGIN_DATA": "~/legacy-root",
            "PRESSURE_REPAIR_RULES_FILE": "",
        }
        with mock.patch.dict(os.environ, legacy_env):
            candidates = [
                path.resolve() for path, _source in RR._legacy_store_candidates()
            ]
        self.assertIn((legacy_dir / "rules.json").resolve(), candidates)
        results = self.run_dsh_ops(
            [{"name": "storePath", "args": [{}]}], extra_env=legacy_env
        )
        self.assertTrue(results[0]["ok"], results[0])
        migrated = custom_home / ".pressure-repair" / "rules.json"
        self.assertTrue(migrated.exists())
        self.assertEqual(
            json.loads(migrated.read_text(encoding="utf-8"))["rules"][0]["then"],
            "keep tilde rule",
        )

    def test_cross_contract_numeric_safety_and_main_read_path(self) -> None:
        store_file = Path(self._temp.name) / "numeric-parity" / "rules.json"
        store_file.parent.mkdir(parents=True, exist_ok=True)
        unsafe_literals = (
            "9007199254740992",
            "9007199254740993",
            "1e20",
            "1e309",
            "1e-400",
            "1e+21",
            "1.5e+25",
            "1e+100",
            "1e-7",
            "5e-324",
            "1.234567890123456789",
            "-0",
            "1.0",
            "1.50",
        )
        for literal in unsafe_literals:
            raw = '{"version":1,"rules":[],"meta":' + literal + "}"
            store_file.write_text(raw, encoding="utf-8")
            results = self.run_dsh_ops(
                [{"name": "readStore", "args": [str(store_file)]}]
            )
            self.assertFalse(results[0]["ok"], literal)
            self.assertIn("number", results[0]["error"].lower(), literal)
            if literal in ("9007199254740992", "9007199254740993"):
                py_data = RR._read_store(store_file)
                self.assertEqual(py_data["meta"], int(literal))

        store_file.write_text(
            '{"version":1,"rules":[],"meta":NaN}', encoding="utf-8"
        )
        with self.assertRaises(RR.RuleError):
            RR._read_store(store_file)
        nan_result = self.run_dsh_ops(
            [{"name": "readStore", "args": [str(store_file)]}]
        )[0]
        self.assertFalse(nan_result["ok"])

        store_file.write_text(
            '{"version":1,"rules":[],"meta":1.5}', encoding="utf-8"
        )
        py_safe = RR._read_store(store_file)
        safe_result = self.run_dsh_ops(
            [{"name": "readStore", "args": [str(store_file)]}]
        )[0]
        self.assertTrue(safe_result["ok"], safe_result)
        self.assertEqual(safe_result["result"]["meta"], py_safe["meta"])
        self.assertEqual(safe_result["result"]["meta"], 1.5)

        project = RR.project_identity(str(self.project_a.resolve()))
        main_store = Path(self._temp.name) / "numeric-home" / "rules.json"
        main_store.parent.mkdir(parents=True, exist_ok=True)
        rule = self.make_rule(
            project["id"], project["name"], "rule-big", "keep safe"
        )
        raw_main = json.dumps(
            {"version": 1, "rules": [rule], "meta": "__BIG__"},
            ensure_ascii=False,
        ).replace('"__BIG__"', "9007199254740993")
        main_store.write_text(raw_main, encoding="utf-8")
        py_main = RR._read_store(main_store)
        self.assertEqual(py_main["meta"], 9007199254740993)
        results = self.run_dsh_ops(
            [
                {"name": "readStore", "args": [str(main_store)]},
                {
                    "name": "suggestCandidate",
                    "args": [
                        {},
                        "only change the title color",
                        str(self.project_a.resolve()),
                    ],
                },
            ],
            extra_env={"PRESSURE_REPAIR_RULES_FILE": str(main_store)},
        )
        self.assertFalse(results[0]["ok"])
        self.assertIn("number", results[0]["error"].lower())
        self.assertFalse(results[1]["ok"])
        self.assertEqual(main_store.read_text(encoding="utf-8"), raw_main)

    def test_cross_contract_rework_signals_unicode_and_capped_reminder(self) -> None:
        false_prompts = (
            "Explain that again, only the summary",
            "Say that again, only shorter",
            "Can you show it again? keep it brief",
        )
        true_prompts = (
            "try again, only change the title color",
            "broken again, keep the footer",
            "failed again, do not touch the navigation module",
            "do it again, must output a test checklist",
            "wrong again, keep the original data table",
        )
        prompts = false_prompts + true_prompts
        results = self.run_dsh_ops(
            [{"name": "extractCandidate", "args": [prompt]} for prompt in prompts]
        )
        for prompt, result in zip(prompts, results):
            self.assertTrue(result["ok"], result)
            self.assertEqual(RR.extract_candidate_rule(prompt), result["result"])
        for prompt in false_prompts:
            self.assertEqual(RR.extract_candidate_rule(prompt), "")
            code, out, err = self.run_main(
                ["hook-user-prompt"],
                stdin=json.dumps({"cwd": str(self.project_a), "prompt": prompt}),
            )
            self.assertEqual(code, 0, err)
            self.assertEqual(out, "")
        for prompt in true_prompts:
            self.assertNotEqual(RR.extract_candidate_rule(prompt), "")

        mixed_prompts = (
            "这里still wrong啊，以后别动头部",
            "still wrong, 请only修第三段",
            "redo, 先keep旧版",
        )
        mixed_results = self.run_dsh_ops(
            [{"name": "extractCandidate", "args": [prompt]} for prompt in mixed_prompts]
        )
        for prompt, result in zip(mixed_prompts, mixed_results):
            self.assertTrue(result["ok"], result)
            py_candidate = RR.extract_candidate_rule(prompt)
            self.assertNotEqual(py_candidate, "")
            self.assertEqual(py_candidate, result["result"])
        signature_values = (
            "不要用API",
            "不要用SDK",
            "请only修第三段",
            "别skip测试",
            "保留 2 lines",
        )
        signature_results = self.run_dsh_ops(
            [
                {"name": "constraintSignature", "args": ["", value]}
                for value in signature_values
            ]
        )
        py_signatures = []
        for value, result in zip(signature_values, signature_results):
            self.assertTrue(result["ok"], result)
            py_sig = [list(part) for part in RR._constraint_signature("", value)]
            js_sig = json.loads(result["result"])
            self.assertEqual(py_sig, js_sig, value)
            py_signatures.append(py_sig)
        self.assertNotEqual(py_signatures[0], py_signatures[1])
        self.assertIn("API", py_signatures[0][3])
        self.assertIn("SDK", py_signatures[1][3])

        nfkc_values = [chr(cp) for cp in [0xA7F1] + list(range(0x1CCD6, 0x1CCFA))]
        nfkc_values.extend([chr(0xA7F1) + "\u0301", chr(0x1CCD6) + "ß"])
        norm_results = self.run_dsh_ops(
            [{"name": "normalizeText", "args": [value]} for value in nfkc_values]
        )
        for value, result in zip(nfkc_values, norm_results):
            self.assertTrue(result["ok"], result)
            self.assertEqual(RR._normalize_text(value), result["result"])
        folded_results = self.run_dsh_ops(
            [
                {"name": "casefoldText", "args": [result["result"]]}
                for result in norm_results
            ]
            + [
                {"name": "ruleId", "args": ["proj-nfkc", "", result["result"]]}
                for result in norm_results
            ]
        )
        count = len(norm_results)
        for index, value in enumerate(nfkc_values):
            py_norm = RR._normalize_text(value)
            folded = folded_results[index]
            rule_id = folded_results[count + index]
            self.assertTrue(folded["ok"], folded)
            self.assertTrue(rule_id["ok"], rule_id)
            self.assertEqual(py_norm.casefold(), folded["result"], hex(ord(value[0])))
            self.assertEqual(
                RR._rule_id("proj-nfkc", "", py_norm), rule_id["result"]
            )

        for project_id, when, then in (
            ("proj-x", "Straße", "Größe final"),
            ("proj-y", "İdem", "ẞ"),
            ("proj-dotless-i", "\u0131", ""),
            ("proj-cherokee", "\u13a0", ""),
            ("proj-cherokee-lower", "\uab70", ""),
        ):
            py_id = RR._rule_id(project_id, when, then)
            js_id = self.run_dsh_ops(
                [{"name": "ruleId", "args": [project_id, when, then]}]
            )[0]
            self.assertTrue(js_id["ok"], js_id)
            self.assertEqual(py_id, js_id["result"])

        counts = [0, None, "abc", "2", 2.9, True]
        js_counts = self.run_dsh_ops(
            [
                {"name": "seenCountOf", "args": [{"seen_count": count}]}
                for count in counts
            ]
        )
        for count, js_result in zip(counts, js_counts):
            self.assertTrue(js_result["ok"], js_result)
            self.assertEqual(RR._seen_count(count), js_result["result"], count)

        prompts_for_candidates = (
            "still wrong, from now on only change the title color",
            "wrong again, keep the original data table",
            "redo, must output a test checklist",
            "you broke it, do not touch the navigation module",
            "still wrong, should check the footer field",
        )
        for prompt in prompts_for_candidates:
            code, _, err = self.run_main(
                ["hook-user-prompt"],
                stdin=json.dumps({"cwd": str(self.project_a), "prompt": prompt}),
            )
            self.assertEqual(code, 0, err)
        self.assertEqual(len(self.read_store()["rules"]), 5)
        code, out, err = self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps(
                {
                    "cwd": str(self.project_a),
                    "prompt": "still wrong, only adjust the sidebar width",
                }
            ),
        )
        self.assertEqual(code, 0, err)
        context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("queue is full", context.lower())
        self.assertIn("5/5", context)

    def test_cross_contract_stale_lock_reclaim_and_async_wait(self) -> None:
        lock = Path(self._temp.name) / "stale.lock"
        lock.write_text("new-owner\n", encoding="utf-8")
        old = time.time() - 3600
        os.utime(lock, (old, old))
        self.assertFalse(RR._reclaim_stale_lock(lock, "old-owner"))
        self.assertEqual(lock.read_text(encoding="utf-8"), "new-owner\n")
        self.assertFalse(Path(f"{lock}.reclaim").exists())
        js_old = self.run_dsh_ops(
            [{"name": "reclaimStaleLock", "args": [str(lock), "old-owner"]}]
        )[0]
        self.assertTrue(js_old["ok"], js_old)
        self.assertFalse(js_old["result"])
        self.assertEqual(lock.read_text(encoding="utf-8"), "new-owner\n")
        js_new = self.run_dsh_ops(
            [{"name": "reclaimStaleLock", "args": [str(lock), "new-owner"]}]
        )[0]
        self.assertTrue(js_new["ok"], js_new)
        self.assertTrue(js_new["result"])
        self.assertFalse(lock.exists())

        lock.write_text("new-owner\n", encoding="utf-8")
        os.utime(lock, (old, old))
        self.assertTrue(RR._reclaim_stale_lock(lock, "new-owner"))
        self.assertFalse(lock.exists())

        lock.write_text("old-owner\n", encoding="utf-8")
        os.utime(lock, (old, old))
        reclaim = Path(f"{lock}.reclaim")
        reclaim.write_text("", encoding="utf-8")
        with mock.patch.object(RR.os, "write", return_value=0):
            self.assertFalse(RR._reclaim_stale_lock(lock, "old-owner"))
        self.assertTrue(reclaim.exists())
        self.assertEqual(reclaim.read_text(encoding="utf-8"), "")
        js_empty = self.run_dsh_ops(
            [{"name": "reclaimStaleLock", "args": [str(lock), "old-owner"]}]
        )[0]
        self.assertTrue(js_empty["ok"], js_empty)
        self.assertFalse(js_empty["result"])
        self.assertTrue(reclaim.exists())
        reclaim.write_text("dead-reclaim\n", encoding="utf-8")
        os.utime(reclaim, (old, old))
        os.utime(lock, (old, old))
        self.assertFalse(RR._reclaim_stale_lock(lock, "old-owner"))
        self.assertFalse(reclaim.exists())
        self.assertTrue(RR._reclaim_stale_lock(lock, "old-owner"))
        self.assertFalse(lock.exists())

        store_file = Path(self._temp.name) / "async-home" / "rules.json"
        store_file.parent.mkdir(parents=True, exist_ok=True)
        async_lock = Path(f"{store_file}.lock")
        async_lock.write_text("other-owner\n", encoding="utf-8")
        probe = self.run_dsh_async_lock_probe(
            store_file,
            "only change the title color",
            str(self.project_a.resolve()),
        )
        self.assertTrue(probe["ticked"], probe)
        self.assertIn("busy", (probe["error"] or "").lower())
        self.assertGreaterEqual(probe["elapsed"], 1800)
        self.assertFalse(store_file.exists())
        self.assertEqual(async_lock.read_text(encoding="utf-8"), "other-owner\n")

        messages = [
            {"role": "user", "content": [{"type": "text", "text": "old rework"}]},
            {"role": "user", "content": "latest plain string"},
            {
                "role": "user",
                "source": {"kind": "pressure-repair"},
                "content": [{"type": "text", "text": "injected"}],
            },
        ]
        result = self.run_dsh_ops(
            [{"name": "userTextOf", "args": [messages]}]
        )[0]
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["result"], "latest plain string")

    def test_dsh_debug_log_is_opt_in_rotating_and_private(self) -> None:
        store_file = Path(self._temp.name) / "log-home" / "rules.json"
        store_file.parent.mkdir(parents=True, exist_ok=True)
        log_file = store_file.parent / "dsh-hook-log.jsonl"
        result = self.run_dsh_ops(
            [
                {
                    "name": "logEvent",
                    "args": [
                        {"rulesFile": str(store_file)},
                        "section",
                        {"chars": 1},
                    ],
                }
            ],
            extra_env={"PRESSURE_REPAIR_DEBUG": None},
        )
        self.assertTrue(result[0]["ok"], result[0])
        self.assertFalse(log_file.exists())

        log_file.write_bytes(b"x" * (1024 * 1024 + 1))
        results = self.run_dsh_ops(
            [
                {
                    "name": "logEvent",
                    "args": [
                        {"rulesFile": str(store_file)},
                        "section",
                        {"chars": 1},
                    ],
                }
            ],
            extra_env={"PRESSURE_REPAIR_DEBUG": "1"},
        )
        self.assertTrue(results[0]["ok"], results[0])
        rotated = Path(f"{log_file}.1")
        self.assertTrue(rotated.exists())
        lines = log_file.read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(lines), 1)
        entry = json.loads(lines[0])
        self.assertEqual(entry["event"], "section")
        self.assertNotIn("env", entry)

    def test_python_migration_state_check_runs_inside_lock(self) -> None:
        legacy = (
            Path(self._temp.name)
            / "lock-legacy"
            / "pressure-repair"
            / "rules.json"
        )
        self.seed_store_at(legacy, self.project_a, "keep the legacy locked rule")
        seen = []
        original = RR._legacy_store_state

        def wrapped(target):
            seen.append(Path(f"{target}.lock").exists())
            return original(target)

        with mock.patch.dict(
            os.environ, {"CODEX_HOME": str(legacy.parents[1])}
        ):
            with mock.patch.object(RR, "_legacy_store_state", side_effect=wrapped):
                RR._maybe_migrate_legacy_store(self.store_path)
        self.assertTrue(seen)
        self.assertTrue(all(seen))
        self.assertTrue(self.store_path.exists())

    def test_python_add_rule_hint_doctor_version_and_store_validation(self) -> None:
        rule = self.add_rule(self.project_a, "keep the footer unchanged")
        self.run_main(
            ["disable", rule["id"], "--project", str(self.project_a)]
        )
        code, out, err = self.run_main(
            [
                "add",
                "--then",
                "keep the footer unchanged",
                "--project",
                str(self.project_a),
            ]
        )
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual(result["action"], "unchanged")
        self.assertIn("hint", result)
        self.assertIn("enable", result["hint"])
        self.assertIn(rule["id"], result["hint"])

        self.store_path.write_text(json.dumps({"version": 1}), encoding="utf-8")
        code, out, err = self.run_main(
            ["doctor", "--project", str(self.project_a)]
        )
        self.assertEqual(code, 1)
        self.assertEqual(err, "")
        report = json.loads(out)
        checks = {check["name"]: check for check in report["checks"]}
        self.assertEqual(checks["rule_store"]["status"], "fail")
        self.assertEqual(checks["rule_store_version"]["status"], "pass")
        self.assertEqual(report["store"]["version"], 1)

        for literal in ("1.0", "1e0"):
            original = '{"version":' + literal + ',"rules":[]}'
            self.store_path.write_text(original, encoding="utf-8")
            code, out, err = self.run_main(
                ["doctor", "--project", str(self.project_a)]
            )
            self.assertEqual(code, 1)
            self.assertEqual(err, "")
            report = json.loads(out)
            checks = {check["name"]: check for check in report["checks"]}
            self.assertEqual(checks["rule_store"]["status"], "fail")
            self.assertEqual(checks["rule_store_version"]["status"], "fail")
            self.assertIn(
                "Unsupported schema version", checks["rule_store_version"]["detail"]
            )
            self.assertEqual(
                self.store_path.read_text(encoding="utf-8"), original
            )

        for raw, expected_detail in (
            ('{"version":1,"rules":[],"meta":NaN}', "Could not determine"),
            ('{"version":null,"rules":[]}', "Unsupported schema version"),
            (
                '{"version":1,"rules":[],"meta":' + "9" * 5000 + "}",
                "Could not determine",
            ),
        ):
            self.store_path.write_text(raw, encoding="utf-8")
            code, out, err = self.run_main(
                ["doctor", "--project", str(self.project_a)]
            )
            self.assertEqual(code, 1, raw[:30])
            self.assertEqual(err, "")
            report = json.loads(out)
            checks = {check["name"]: check for check in report["checks"]}
            self.assertEqual(checks["rule_store"]["status"], "fail")
            self.assertEqual(checks["rule_store_version"]["status"], "fail")
            self.assertIn(
                expected_detail, checks["rule_store_version"]["detail"]
            )
            self.assertEqual(self.store_path.read_text(encoding="utf-8"), raw)

        invalid_bytes = b'{"version":1,"rules":[],"meta":"\xff"}'
        self.store_path.write_bytes(invalid_bytes)
        code, out, err = self.run_main(
            ["doctor", "--project", str(self.project_a)]
        )
        self.assertEqual(code, 1)
        self.assertEqual(err, "")
        self.assertFalse(json.loads(out)["ok"])
        self.assertEqual(self.store_path.read_bytes(), invalid_bytes)

        original = json.dumps(
            {
                "version": 1,
                "rules": [
                    {
                        "id": "r",
                        "project_id": "p",
                        "project_name": "n",
                        "when": "",
                        "then": "x",
                        "status": "on",
                        "created_at": "t",
                        "updated_at": None,
                    }
                ],
            }
        )
        self.store_path.write_text(original, encoding="utf-8")
        code, _, err = self.run_main(["list", "--project", str(self.project_a)])
        self.assertEqual(code, 1)
        self.assertIn("invalid rule record", json.loads(err)["error"])
        self.assertEqual(self.store_path.read_text(encoding="utf-8"), original)

        nan_store = '{"version":1,"rules":[],"meta":NaN}'
        self.store_path.write_text(nan_store, encoding="utf-8")
        code, _, err = self.run_main(["list", "--project", str(self.project_a)])
        self.assertEqual(code, 1)
        self.assertIn("unsupported JSON constant", json.loads(err)["error"])
        self.assertEqual(self.store_path.read_text(encoding="utf-8"), nan_store)

    def test_workbuddy_and_antigravity_override_logs_and_seen_lock(self) -> None:
        wb = self.load_adapter_hook(
            "adapters/workbuddy/hooks/pr_hook.py", "wb_fix2"
        )
        with mock.patch.object(wb.os, "name", "posix"):
            posix_candidates = wb._decode_slug_candidates("-Users-demo-project")
        self.assertTrue(posix_candidates)
        self.assertEqual(posix_candidates[0], "/Users/demo/project")
        for candidate in posix_candidates:
            self.assertTrue(candidate.startswith("/"))
            self.assertNotIn(":", candidate)
        self.assertEqual(wb.resolve_project_dir({}), str(Path.home()))

        override = str(Path(self._temp.name) / "wb-explicit.json")
        captured = {}

        class _Result:
            stdout = ""
            returncode = 0

        def fake_run(cmd, **kwargs):
            captured["env"] = kwargs.get("env", {})
            return _Result()

        env_in = {
            "PRESSURE_REPAIR_RULES_FILE": "  " + override + "  ",
            "CLAUDE_PLUGIN_DATA": str(Path(self._temp.name) / "claude-data"),
        }
        with mock.patch.dict(os.environ, env_in), mock.patch.object(
            wb.subprocess, "run", fake_run
        ), mock.patch.object(sys, "stdin", io.StringIO("")), contextlib.redirect_stdout(
            io.StringIO()
        ):
            code = wb.main(["pr_hook.py", "SessionStart"])
        self.assertEqual(code, 0)
        self.assertEqual(captured["env"]["PRESSURE_REPAIR_RULES_FILE"], override)
        self.assertEqual(
            captured["env"].get("CLAUDE_PLUGIN_DATA"),
            str(Path(self._temp.name) / "claude-data"),
        )

        log_path = self.home / ".pressure-repair" / "hook-log.jsonl"
        wb._log("SessionStart", str(self.project_a), "{}")
        self.assertFalse(log_path.exists())
        with mock.patch.dict(os.environ, {"PRESSURE_REPAIR_DEBUG": "1"}):
            wb._log("SessionStart", str(self.project_a), "{}")
        self.assertTrue(log_path.exists())
        entry = json.loads(
            log_path.read_text(encoding="utf-8").splitlines()[-1]
        )
        self.assertNotIn("env", entry)
        self.assertNotIn("home", entry)
        if os.name != "nt":
            self.assertEqual(log_path.stat().st_mode & 0o777, 0o600)

        ag_override = str(Path(self._temp.name) / "ag-explicit.json")
        env_ag = {
            "PRESSURE_REPAIR_RULES_FILE": "  " + ag_override + "  ",
            "CLAUDE_PLUGIN_DATA": str(Path(self._temp.name) / "claude-data"),
        }
        with mock.patch.dict(os.environ, env_ag):
            ag = self.load_adapter_hook(
                "adapters/antigravity/hooks/pr_hook.py", "ag_fix2"
            )
            # Importing the hook must not mutate the caller's environment.
            self.assertEqual(
                os.environ.get("PRESSURE_REPAIR_RULES_FILE"),
                env_ag["PRESSURE_REPAIR_RULES_FILE"],
            )
            self.assertEqual(
                os.environ.get("CLAUDE_PLUGIN_DATA"),
                str(Path(self._temp.name) / "claude-data"),
            )
            with mock.patch.object(
                sys, "stdin", io.StringIO("")
            ), contextlib.redirect_stdout(io.StringIO()):
                code = ag.main(["pr_hook.py", "SessionStart"])
            self.assertEqual(code, 0)
            self.assertEqual(
                os.environ.get("PRESSURE_REPAIR_RULES_FILE"), ag_override
            )
            self.assertEqual(
                os.environ.get("CLAUDE_PLUGIN_DATA"),
                str(Path(self._temp.name) / "claude-data"),
            )
        state_path = self.home / ".pressure-repair" / "antigravity-seen.json"
        self.assertTrue(ag._seen_once("conv-1", "prompt one", RR))
        self.assertFalse(ag._seen_once("conv-1", "prompt one", RR))
        self.assertTrue(state_path.exists())
        leftovers = list(state_path.parent.glob("*.tmp")) + list(
            state_path.parent.glob(".*.tmp")
        )
        self.assertEqual(leftovers, [])
        self.assertFalse(Path(f"{state_path}.lock").exists())

    def test_workbuddy_and_antigravity_hooks_migrate_legacy_store(self) -> None:
        # WorkBuddy: legacy CLAUDE_PLUGIN_DATA store, no explicit override,
        # no home store yet.
        wb_legacy_dir = Path(self._temp.name) / "wb-legacy"
        wb_legacy = wb_legacy_dir / "rules.json"
        self.seed_store_at(wb_legacy, self.project_a, "keep workbuddy legacy")
        self.assertFalse(self.store_path.exists())
        wb = self.load_adapter_hook(
            "adapters/workbuddy/hooks/pr_hook.py", "wb_pr_hook_migrate"
        )
        with mock.patch.dict(
            os.environ,
            {
                "CLAUDE_PLUGIN_DATA": str(wb_legacy_dir),
                "PRESSURE_REPAIR_DEBUG": "",
            },
        ), mock.patch.object(
            sys, "stdin", io.StringIO(json.dumps({"cwd": str(self.project_a)}))
        ):
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                code = wb.main(["pr_hook.py", "SessionStart"])
        self.assertEqual(code, 0)
        self.assertTrue(self.store_path.exists())
        self.assertEqual(
            self.read_store()["rules"][0]["then"], "keep workbuddy legacy"
        )
        wb_output = json.loads(stdout.getvalue().strip())
        self.assertIn(
            "keep workbuddy legacy",
            wb_output["hookSpecificOutput"]["additionalContext"],
        )

        # Antigravity: legacy CODEX_HOME store, separate fresh home, no override.
        ag_home = Path(self._temp.name) / "ag-home"
        ag_home.mkdir()
        codex_home = Path(self._temp.name) / "ag-codex-home"
        ag_legacy = codex_home / "pressure-repair" / "rules.json"
        self.seed_store_at(ag_legacy, self.project_a, "keep antigravity legacy")
        ag_env = {
            "HOME": str(ag_home),
            "USERPROFILE": str(ag_home),
            "HOMEDRIVE": ag_home.drive or "C:",
            "HOMEPATH": str(ag_home)[len(ag_home.drive):] or "\\",
            "CODEX_HOME": str(codex_home),
            "PRESSURE_REPAIR_DEBUG": "",
        }
        with mock.patch.dict(os.environ, ag_env):
            os.environ.pop("PRESSURE_REPAIR_RULES_FILE", None)
            ag = self.load_adapter_hook(
                "adapters/antigravity/hooks/pr_hook.py", "ag_pr_hook_migrate"
            )
            with mock.patch.object(
                sys,
                "stdin",
                io.StringIO(json.dumps({"cwd": str(self.project_a)})),
            ):
                stdout = io.StringIO()
                with contextlib.redirect_stdout(stdout):
                    code = ag.main(["pr_hook.py", "SessionStart"])
        self.assertEqual(code, 0)
        ag_store = ag_home / ".pressure-repair" / "rules.json"
        self.assertTrue(ag_store.exists())
        self.assertEqual(
            json.loads(ag_store.read_text(encoding="utf-8"))["rules"][0]["then"],
            "keep antigravity legacy",
        )
        self.assertIn("keep antigravity legacy", stdout.getvalue())

    def test_codex_and_workbuddy_hooks_align_python_probe(self) -> None:
        codex = json.loads(
            (REPO_ROOT / "hooks" / "codex-hooks.json").read_text(encoding="utf-8")
        )
        for event in ("SessionStart", "UserPromptSubmit"):
            hook = codex["hooks"][event][0]["hooks"][0]
            command = hook["command"]
            self.assertIn('python -c "import sys"', command)
            self.assertIn('python3 -c "import sys"', command)
            self.assertLess(
                command.index('python -c "import sys"'),
                command.index('python3 -c "import sys"'),
            )
            self.assertNotIn("command -v", command)
            windows = hook["commandWindows"]
            self.assertIn("import sys", windows)
            self.assertIn("python", windows)
            self.assertIn("python3", windows)
            self.assertIn("Get-Command", windows)
        wb_hooks = json.loads(
            (REPO_ROOT / "adapters" / "workbuddy" / "hooks" / "hooks.json").read_text(
                encoding="utf-8"
            )
        )
        for event in ("SessionStart", "UserPromptSubmit"):
            command = wb_hooks["hooks"][event][0]["hooks"][0]["command"]
            self.assertIn("for PY in python python3", command)
            self.assertIn('-c "import sys"', command)
            self.assertNotIn("for PY in python3 python", command)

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
        with mock.patch.object(wb.os, "name", "nt"):
            plain = wb._decode_slug_candidates("c-demo-project")
            self.assertEqual(plain[0], r"C:\demo\project")

            ambiguous = wb._decode_slug_candidates("c-demo-my-project")
            self.assertEqual(ambiguous[0], r"C:\demo\my\project")
            self.assertIn(r"C:\demo\my-project", ambiguous)
        with mock.patch.object(wb.os, "name", "posix"):
            plain_posix = wb._decode_slug_candidates("c-demo-project")
            self.assertEqual(plain_posix[0], "/c/demo/project")
            ambiguous_posix = wb._decode_slug_candidates("c-demo-my-project")
            self.assertEqual(ambiguous_posix[0], "/c/demo/my/project")
            self.assertIn("/c/demo/my-project", ambiguous_posix)

    def test_workbuddy_parses_timestamped_transcript_slug(self) -> None:
        wb = self.load_adapter_hook(
            "adapters/workbuddy/hooks/pr_hook.py", "wb_pr_hook_transcript"
        )
        transcript = (
            Path(self._temp.name)
            / "c-demo-project-2026-12-19-17-26-31"
            / "transcript.jsonl"
        )
        with mock.patch.object(wb.os, "name", "nt"), mock.patch.object(
            wb, "Path", PureWindowsPath
        ), mock.patch.object(
            wb.os.path, "isdir", side_effect=lambda path: path == r"C:\demo\project"
        ):
            resolved = wb._project_from_transcript(str(transcript))
        self.assertEqual(resolved, r"C:\demo\project")

    def test_workbuddy_parses_posix_timestamped_transcript_slug(self) -> None:
        wb = self.load_adapter_hook(
            "adapters/workbuddy/hooks/pr_hook.py", "wb_pr_hook_posix_transcript"
        )
        transcript = (
            Path(self._temp.name)
            / "-Users-demo-project-2026-12-21-22-30-00"
            / "transcript.jsonl"
        )
        with mock.patch.object(wb.os, "name", "posix"), mock.patch.object(
            wb, "Path", PurePosixPath
        ), mock.patch.object(
            wb.os.path,
            "isdir",
            side_effect=lambda path: path == "/Users/demo/project",
        ):
            resolved = wb._project_from_transcript(str(transcript))
        self.assertEqual(resolved, "/Users/demo/project")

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
        with mock.patch.object(wb.os, "name", "nt"), mock.patch.object(
            wb, "Path", PureWindowsPath
        ), mock.patch.object(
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

    # --- Regression tests for review findings #1-#13 ----------------

    def test_claude_and_codex_hooks_pass_utf8_and_stdin_decodes_utf8(self) -> None:
        for rel in ("hooks/hooks.json", "hooks/codex-hooks.json"):
            data = json.loads((REPO_ROOT / rel).read_text(encoding="utf-8"))
            for event in ("SessionStart", "UserPromptSubmit"):
                hook = data["hooks"][event][0]["hooks"][0]
                command = hook["command"]
                self.assertIn("exec python -X utf8", command, rel)
                self.assertIn("exec python3 -X utf8", command, rel)
                if "powershell" in hook:
                    self.assertIn("& $py -X utf8", hook["powershell"], rel)
                if "commandWindows" in hook:
                    self.assertIn("& $py -X utf8", hook["commandWindows"], rel)

        env = os.environ.copy()
        env.pop("PYTHONUTF8", None)
        env["PYTHONIOENCODING"] = "cp936" if os.name == "nt" else "cp1252"
        env["PRESSURE_REPAIR_RULES_FILE"] = str(self.store_path)
        prompt = "还是不对，不要重写整个报告，只改第三节"
        payload = json.dumps(
            {"prompt": prompt, "cwd": str(self.project_a)}, ensure_ascii=False
        ).encode("utf-8")
        result = subprocess.run(
            [sys.executable, str(SCRIPT_PATH), "hook-user-prompt"],
            input=payload,
            capture_output=True,
            env=env,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        output = json.loads(result.stdout.decode("utf-8"))
        context = output["hookSpecificOutput"]["additionalContext"]
        self.assertIn("不要重写整个报告", context)
        self.assertIn("只改第三节", context)
        rules = self.read_store()["rules"]
        self.assertTrue(any("不要重写整个报告" in rule["then"] for rule in rules))

        chinese_project = Path(self._temp.name) / "中文项目"
        (chinese_project / ".git").mkdir(parents=True)
        self.add_rule(chinese_project, "保留原始数据表")
        session_payload = json.dumps(
            {"cwd": str(chinese_project)}, ensure_ascii=False
        ).encode("utf-8")
        session = subprocess.run(
            [sys.executable, str(SCRIPT_PATH), "hook-session-start"],
            input=session_payload,
            capture_output=True,
            env=env,
            timeout=20,
        )
        self.assertEqual(session.returncode, 0, session.stderr.decode("utf-8", "replace"))
        session_output = json.loads(session.stdout.decode("utf-8"))
        self.assertIn(
            "保留原始数据表",
            session_output["hookSpecificOutput"]["additionalContext"],
        )

    def test_main_reports_write_oserror_and_replace_retries_on_windows(self) -> None:
        src = Path("src.tmp")
        dst = Path("dst.json")
        calls = []

        def flaky_replace(left, right):
            calls.append((left, right))
            if len(calls) < 3:
                raise PermissionError("sharing violation")

        with mock.patch.object(RR.os, "name", "nt"), mock.patch.object(
            RR.os, "replace", side_effect=flaky_replace
        ), mock.patch.object(RR.time, "sleep") as sleep_mock:
            RR._replace_with_retry(src, dst)
        self.assertEqual(len(calls), 3)
        self.assertEqual(sleep_mock.call_count, 2)

        with mock.patch.object(RR.os, "name", "nt"), mock.patch.object(
            RR.os, "replace", side_effect=PermissionError("denied")
        ), mock.patch.object(RR.time, "sleep"):
            with self.assertRaises(PermissionError):
                RR._replace_with_retry(src, dst)

        with mock.patch.object(
            RR.os, "replace", side_effect=PermissionError("denied")
        ), mock.patch.object(RR.time, "sleep"):
            code, out, err = self.run_main(
                ["add", "--then", "keep footer", "--project", str(self.project_a)]
            )
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertNotIn("Traceback", err)
        self.assertIn("Rule store operation failed", json.loads(err)["error"])
        self.assertFalse(self.store_path.exists())

        self.add_rule(self.project_a, "first rule while handle open")
        with open(self.store_path, "r", encoding="utf-8"):
            code, out, err = self.run_main(
                [
                    "add",
                    "--then",
                    "second rule while handle open",
                    "--project",
                    str(self.project_a),
                ]
            )
        if os.name == "nt":
            self.assertEqual(code, 1, err)
            self.assertIn("Rule store operation failed", json.loads(err)["error"])
            self.assertEqual(len(self.read_store()["rules"]), 1)
        else:
            self.assertEqual(code, 0, err)
            self.assertEqual(len(self.read_store()["rules"]), 2)

    def test_store_lock_read_error_respects_deadline(self) -> None:
        store = Path(self._temp.name) / "lock-deadline" / "rules.json"
        store.parent.mkdir(parents=True)
        lock = Path(f"{store}.lock")
        lock.write_text("owner\n", encoding="utf-8")
        for error in (PermissionError("denied"), FileNotFoundError("gone")):
            started = time.monotonic()
            with mock.patch.object(RR, "LOCK_TIMEOUT_SECONDS", 0.15), mock.patch.object(
                RR.Path, "read_text", side_effect=error
            ):
                with self.assertRaises(RR.RuleError) as caught:
                    with RR._store_lock(store):
                        pass
            elapsed = time.monotonic() - started
            self.assertIn("busy", str(caught.exception))
            self.assertGreaterEqual(elapsed, 0.1)
            self.assertLess(elapsed, 2.0)
        lock.unlink()
        with RR._store_lock(store):
            self.assertTrue(lock.exists())
        self.assertFalse(lock.exists())

    def test_candidate_length_uses_code_points_in_python_and_js(self) -> None:
        prompts = [
            "still wrong, 不要重写" + "🙂" * 260,
            "still wrong, keep the report short " + "🙂" * 510,
        ]
        results = self.run_dsh_ops(
            [{"name": "extractCandidate", "args": [p]} for p in prompts]
        )
        for prompt, result in zip(prompts, results):
            self.assertTrue(result["ok"], result)
            py_candidate = RR.extract_candidate_rule(prompt)
            self.assertEqual(py_candidate, result["result"])
            self.assertLessEqual(len(py_candidate), RR.MAX_THEN_CHARS)
        self.assertGreater(len(RR.extract_candidate_rule(prompts[0])), 250)
        self.assertEqual(len(RR.extract_candidate_rule(prompts[1])), RR.MAX_THEN_CHARS)

    def test_js_suggest_candidate_rejects_control_characters_like_python(self) -> None:
        project_arg = str(self.project_a.resolve())
        bad_then = "do not rewrite\x00the report"
        py_store = Path(self._temp.name) / "py-control" / "rules.json"
        js_store = Path(self._temp.name) / "js-control" / "rules.json"
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(py_store)}
        ):
            with self.assertRaises(RR.RuleError) as caught:
                RR.suggest_candidate(bad_then, project_arg)
        self.assertIn("control characters", str(caught.exception))
        self.assertFalse(py_store.exists())
        result = self.run_dsh_ops(
            [
                {
                    "name": "suggestCandidate",
                    "args": [{}, bad_then, project_arg],
                }
            ],
            extra_env={"PRESSURE_REPAIR_RULES_FILE": str(js_store)},
        )[0]
        self.assertFalse(result["ok"])
        self.assertIn("control characters", result["error"])
        self.assertFalse(js_store.exists())

    def test_workbuddy_missing_transcript_candidates_fall_back_to_home(self) -> None:
        wb = self.load_adapter_hook(
            "adapters/workbuddy/hooks/pr_hook.py", "wb_pr_hook_missing_transcript"
        )
        transcript = (
            Path(self._temp.name)
            / "d-nonexistent-deep-project-2026-12-19-17-26-31"
            / "transcript.jsonl"
        )
        with mock.patch.object(
            wb.os.path, "isdir", side_effect=lambda path: False
        ):
            self.assertEqual(wb._project_from_transcript(str(transcript)), "")
            self.assertEqual(
                Path(wb.resolve_project_dir({"transcript_path": str(transcript)})).resolve(),
                self.home.resolve(),
            )

    def test_utf8_bom_store_is_tolerated_by_python_and_js(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        rule = self.make_rule(
            project["id"], project["name"], "rule-bom", "keep bom rule"
        )
        raw = (
            json.dumps(
                {"version": 1, "rules": [rule]}, ensure_ascii=False, indent=2
            )
            + "\n"
        ).encode("utf-8")
        py_store = Path(self._temp.name) / "bom-py" / "rules.json"
        py_store.parent.mkdir(parents=True)
        py_store.write_bytes(b"\xef\xbb\xbf" + raw)
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(py_store)}
        ):
            code, out, err = self.run_main(
                ["list", "--project", str(self.project_a)]
            )
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)["rules"][0]["then"], "keep bom rule")
            code, out, err = self.run_main(
                ["doctor", "--project", str(self.project_a)]
            )
            self.assertEqual(code, 0, out + err)
            code, out, err = self.run_main(
                [
                    "add",
                    "--then",
                    "only change the footer width",
                    "--project",
                    str(self.project_a),
                ]
            )
            self.assertEqual(code, 0, err)
            self.assertFalse(py_store.read_bytes().startswith(b"\xef\xbb\xbf"))

        js_store = Path(self._temp.name) / "bom-js" / "rules.json"
        js_store.parent.mkdir(parents=True)
        js_store.write_bytes(b"\xef\xbb\xbf" + raw)
        results = self.run_dsh_ops(
            [
                {"name": "readStore", "args": [str(js_store)]},
                {
                    "name": "suggestCandidate",
                    "args": [
                        {},
                        "only change the title color",
                        str(self.project_a.resolve()),
                    ],
                },
            ],
            extra_env={"PRESSURE_REPAIR_RULES_FILE": str(js_store)},
        )
        self.assertTrue(results[0]["ok"], results[0])
        self.assertEqual(results[0]["result"]["rules"][0]["then"], "keep bom rule")
        self.assertTrue(results[1]["ok"], results[1])
        self.assertEqual(results[1]["result"]["action"], "created")
        self.assertFalse(js_store.read_bytes().startswith(b"\xef\xbb\xbf"))

    def test_project_identity_casefolds_on_macos_in_python_and_js(self) -> None:
        with mock.patch.object(RR.os, "name", "posix"), mock.patch.object(
            RR.sys, "platform", "darwin"
        ), mock.patch.object(
            RR,
            "_project_root",
            side_effect=[PurePosixPath("/Users/demo/Project"), PurePosixPath("/users/demo/project")],
        ):
            left = RR.project_identity("ignored")
            right = RR.project_identity("ignored")
        self.assertEqual(left["id"], right["id"])
        with mock.patch.object(RR.os, "name", "posix"), mock.patch.object(
            RR.sys, "platform", "linux"
        ), mock.patch.object(
            RR,
            "_project_root",
            side_effect=[PurePosixPath("/Users/demo/Project"), PurePosixPath("/users/demo/project")],
        ):
            left = RR.project_identity("ignored")
            right = RR.project_identity("ignored")
        self.assertNotEqual(left["id"], right["id"])

        results = self.run_dsh_ops(
            [
                {
                    "name": "canonicalizeProjectPath",
                    "args": ["/Users/demo/Project", "darwin"],
                },
                {
                    "name": "canonicalizeProjectPath",
                    "args": ["/Users/demo/Project", "win32"],
                },
                {
                    "name": "canonicalizeProjectPath",
                    "args": ["/Users/demo/Project", "linux"],
                },
            ]
        )
        self.assertEqual(results[0]["result"], "/users/demo/project")
        self.assertEqual(results[1]["result"], "/users/demo/project")
        self.assertEqual(results[2]["result"], "/Users/demo/Project")

    def test_doctor_write_probe_detects_unwritable_and_cleans_up(self) -> None:
        self.add_rule(self.project_a, "keep doctor probe clean")
        code, out, err = self.run_main(["doctor", "--project", str(self.project_a)])
        self.assertEqual(code, 0, out + err)
        checks = {c["name"]: c for c in json.loads(out)["checks"]}
        self.assertEqual(checks["rule_store_write"]["status"], "pass")
        leftovers = list(self.home.rglob(".pressure-repair-write-test.*"))
        self.assertEqual(leftovers, [])
        with mock.patch.object(
            RR.tempfile, "mkstemp", side_effect=PermissionError("denied")
        ):
            code, out, err = self.run_main(
                ["doctor", "--project", str(self.project_a)]
            )
        self.assertEqual(code, 0, out + err)
        checks = {c["name"]: c for c in json.loads(out)["checks"]}
        self.assertEqual(checks["rule_store_write"]["status"], "warn")
        self.assertIn("Could not confirm write access", checks["rule_store_write"]["detail"])
        self.assertTrue(RR._directory_writable(self.project_a))

    def test_store_write_fsyncs_parent_directory_on_posix(self) -> None:
        directory = Path(self._temp.name) / "fsync-dir"
        directory.mkdir()
        with mock.patch.object(RR.os, "name", "posix"), mock.patch.object(
            RR.os, "open", return_value=123
        ) as open_mock, mock.patch.object(RR.os, "fsync") as fsync_mock, mock.patch.object(
            RR.os, "close"
        ) as close_mock:
            RR._fsync_directory(directory)
        self.assertEqual(open_mock.call_args[0][0], str(directory))
        fsync_mock.assert_called_once_with(123)
        close_mock.assert_called_once_with(123)
        with mock.patch.object(RR.os, "name", "nt"), mock.patch.object(
            RR.os, "open"
        ) as open_mock:
            RR._fsync_directory(directory)
        open_mock.assert_not_called()
        with mock.patch.object(RR, "_fsync_directory") as fsync_dir:
            self.add_rule(self.project_a, "keep fsync ordering")
        fsync_dir.assert_called_once_with(self.store_path.parent)

        js_probe = self.run_dsh_ops(
            [
                {"name": "fsyncDirectoryProbe", "args": [str(directory), "linux"]},
                {"name": "fsyncDirectoryProbe", "args": [str(directory), "win32"]},
            ]
        )
        self.assertEqual(
            js_probe[0]["result"],
            [["open", str(directory), "r"], ["fsync", 4242], ["close", 4242]],
        )
        self.assertEqual(js_probe[1]["result"], [])
        js_store = Path(self._temp.name) / "js-fsync" / "rules.json"
        js_store.parent.mkdir(parents=True)
        write_probe = self.run_dsh_ops(
            [
                {
                    "name": "writeStoreFsyncProbe",
                    "args": [
                        str(js_store),
                        {"version": 1, "rules": []},
                        {},
                        str(js_store.parent),
                    ],
                }
            ]
        )[0]
        self.assertTrue(write_probe["ok"], write_probe)
        self.assertIn(["open-dir", str(js_store.parent), "r"], write_probe["result"])
        self.assertIn(["fsync-dir", 4242], write_probe["result"])

    def test_seen_count_coercion_and_migration_digest_parity(self) -> None:
        values = [
            None,
            True,
            False,
            3,
            3.5,
            -2.5,
            "3",
            " 3 ",
            "+4",
            "-3",
            "3.5",
            "3.0",
            "1_0",
            "0x10",
            "1e2",
            "",
            "abc",
            [],
            {},
        ]
        results = self.run_dsh_ops(
            [{"name": "seenCountOf", "args": [{"seen_count": value}]} for value in values]
        )
        for value, result in zip(values, results):
            self.assertTrue(result["ok"], result)
            self.assertEqual(RR._seen_count(value), result["result"], repr(value))
        self.assertEqual(RR._seen_count(float("inf")), 1)

        project = RR.project_identity(str(self.project_a.resolve()))
        base_rule = self.make_rule(
            project["id"],
            project["name"],
            "rule-seen",
            "keep seen rule",
            seen_count=2,
        )
        a_dir = Path(self._temp.name) / "legacy-seen-a"
        a_file = a_dir / "rules.json"
        self.write_rule_store(a_file, [base_rule])
        b_dir = Path(self._temp.name) / "legacy-seen-b"
        b_file = b_dir / "pressure-repair" / "rules.json"
        b_file.parent.mkdir(parents=True)
        raw_b = json.dumps(
            {"version": 1, "rules": [{**base_rule, "seen_count": 2.0}]},
            ensure_ascii=False,
        )
        self.assertIn('"seen_count": 2.0', raw_b)
        b_file.write_text(raw_b, encoding="utf-8")
        home = Path(self._temp.name) / "legacy-seen-home" / "rules.json"
        with mock.patch.dict(
            os.environ,
            {"CLAUDE_PLUGIN_DATA": str(a_dir), "CODEX_HOME": str(b_dir)},
        ):
            state = RR._legacy_store_state(home)
        self.assertEqual(state["status"], "migratable", state)
        js_canonical = self.run_dsh_ops(
            [
                {"name": "canonicalJson", "args": [{"seen_count": 2}]},
                {"name": "canonicalJson", "args": [{"seen_count": 2.0}]},
            ]
        )
        self.assertEqual(js_canonical[0]["result"], js_canonical[1]["result"])

    def test_dsh_pre_step_dedupes_same_session_prompt(self) -> None:
        project_arg = str(self.project_a.resolve())
        store = Path(self._temp.name) / "dsh-prestep" / "rules.json"
        store.parent.mkdir(parents=True)
        payload = {
            "agent": {"session": {"id": "sess-1", "header": {"cwd": project_arg}}},
            "messages": [
                {"role": "user", "content": "still wrong, only change the title color"}
            ],
        }
        results = self.run_dsh_ops(
            [{"name": "preStep", "args": [payload, {}]}],
            extra_env={"PRESSURE_REPAIR_RULES_FILE": str(store)},
        )
        self.assertTrue(results[0]["ok"], results[0])
        outcome = results[0]["result"]
        self.assertEqual(outcome["firstMessages"], 1)
        self.assertEqual(outcome["secondMessages"], 0)
        self.assertIn("ask once", outcome["firstText"])
        stored = json.loads(store.read_text(encoding="utf-8"))["rules"]
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["seen_count"], 1)

        other_session = {
            **payload,
            "agent": {"session": {"id": "sess-2", "header": {"cwd": project_arg}}},
        }
        results = self.run_dsh_ops(
            [{"name": "preStep", "args": [other_session, {}]}],
            extra_env={"PRESSURE_REPAIR_RULES_FILE": str(store)},
        )
        self.assertTrue(results[0]["ok"], results[0])
        self.assertEqual(results[0]["result"]["firstMessages"], 1)
        stored = json.loads(store.read_text(encoding="utf-8"))["rules"]
        self.assertEqual(stored[0]["seen_count"], 2)

    def test_workbuddy_and_antigravity_project_heuristics_are_tightened(self) -> None:
        wb = self.load_adapter_hook(
            "adapters/workbuddy/hooks/pr_hook.py", "wb_pr_hook_tightened"
        )
        self.assertEqual(
            wb._normalize_project_dir(r"C:\workbuddy\2026-12-19-17-26-31"),
            r"C:\workbuddy",
        )
        self.assertEqual(
            wb._normalize_project_dir(r"C:\WorkBuddy\2026-12-19-17-26-31"),
            r"C:\WorkBuddy",
        )
        self.assertEqual(
            wb._normalize_project_dir(r"D:\projects\2026-12-19-17-26-31"),
            r"D:\projects\2026-12-19-17-26-31",
        )
        ag = self.load_adapter_hook(
            "adapters/antigravity/hooks/pr_hook.py", "ag_pr_hook_tightened"
        )
        scratch = self.home / ".gemini" / "antigravity" / "brain" / "cid" / "scratch"
        self.assertEqual(
            Path(ag._project_dir({"cwd": str(scratch)})).resolve(),
            self.home.resolve(),
        )
        real_project = self.project_a / "antigravity" / "brain" / "report"
        real_project.mkdir(parents=True)
        self.assertEqual(
            Path(ag._project_dir({"cwd": str(real_project)})).resolve(),
            real_project.resolve(),
        )
        nested_scratch = scratch / "subdir"
        nested_scratch.mkdir(parents=True)
        self.assertEqual(
            Path(ag._project_dir({"cwd": str(nested_scratch)})).resolve(),
            nested_scratch.resolve(),
        )

    def test_macos_legacy_project_id_rules_survive_upgrade_in_python_and_js(self) -> None:
        mac_project = Path(self._temp.name) / "MacCaseProj"
        (mac_project / ".git").mkdir(parents=True)
        root = RR._project_root(str(mac_project))
        base = str(root).replace("\\", "/").rstrip("/")
        legacy_id = "proj-" + hashlib.sha256(base.encode("utf-8")).hexdigest()[:12]
        legacy_rule = self.make_rule(
            legacy_id,
            root.name,
            "rule-mac-legacy",
            "keep the legacy mac rule",
        )
        self.write_rule_store(self.store_path, [legacy_rule])

        with mock.patch.object(RR.sys, "platform", "darwin"):
            new_project = RR.project_identity(str(mac_project))
            self.assertNotEqual(new_project["id"], legacy_id)
            self.assertIn(legacy_id, RR.project_ids(str(mac_project)))
            self.assertEqual(RR.project_ids(str(mac_project))[0], new_project["id"])

            project, loaded, active, context = RR.build_context(str(mac_project))
            self.assertEqual(project["id"], new_project["id"])
            self.assertEqual(loaded, 1)
            self.assertEqual(active, 1)
            self.assertIn("keep the legacy mac rule", context)

            listing = RR.list_rules(str(mac_project))
            self.assertEqual(listing["count"], 1)
            self.assertEqual(listing["rules"][0]["id"], "rule-mac-legacy")
            self.assertEqual(listing["rules"][0]["then"], "keep the legacy mac rule")
            self.assertEqual(RR.status_summary(str(mac_project))["total"], 1)
            doctor = RR.doctor_report(str(mac_project))
            self.assertEqual(doctor["total"], 1)
            self.assertEqual(doctor["counts"]["on"], 1)

            run_context = RR.prompt_hook_context(
                "still wrong, keep the legacy mac rule", str(mac_project)
            )
            self.assertIn("keep the legacy mac rule", run_context)
            relevant = RR.find_relevant_rules(
                new_project["id"],
                "keep the legacy mac rule",
                allowed_project_ids=RR.project_ids(str(mac_project)),
            )
            self.assertEqual([rule["id"] for rule in relevant], ["rule-mac-legacy"])
            direct_relevant = RR.find_relevant_rules(
                new_project["id"], "keep the legacy mac rule"
            )
            self.assertEqual(
                [rule["id"] for rule in direct_relevant], ["rule-mac-legacy"]
            )

        js_probe = self.run_dsh_ops(
            [
                {
                    "name": "macLegacyProbe",
                    "args": [
                        str(mac_project),
                        {},
                        "keep the legacy mac rule",
                        "keep the legacy mac rule",
                    ],
                }
            ],
            extra_env={"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)},
        )[0]
        self.assertTrue(js_probe["ok"], js_probe)
        js_result = js_probe["result"]
        self.assertEqual(js_result["project"]["id"], new_project["id"])
        self.assertIn(legacy_id, js_result["ids"])
        self.assertIn("keep the legacy mac rule", js_result["context"])
        self.assertEqual(
            [rule["id"] for rule in js_result["relevant"]], ["rule-mac-legacy"]
        )
        self.assertEqual(js_result["suggestion"]["action"], "existing")

        with mock.patch.object(RR.sys, "platform", "darwin"):
            self.add_rule(mac_project, "only change the footer width")
            listing = RR.list_rules(str(mac_project))
            self.assertEqual(listing["count"], 2)
            by_id = {rule["id"]: rule for rule in listing["rules"]}
            self.assertEqual(by_id["rule-mac-legacy"]["project_id"], legacy_id)
            new_ids = {
                rule["project_id"]
                for rule in listing["rules"]
                if rule["id"] != "rule-mac-legacy"
            }
            self.assertEqual(new_ids, {new_project["id"]})
            disabled = RR.change_status(
                "rule-mac-legacy", "off", str(mac_project)
            )
            self.assertEqual(disabled["action"], "disabled")
            enabled = RR.change_status(
                "rule-mac-legacy", "on", str(mac_project)
            )
            self.assertEqual(enabled["action"], "enabled")

    # --- scope layering (0.8.3 Python core) ------------------------------

    def test_rule_scope_defaults_legacy_missing_field_and_validation(self) -> None:
        rule = self.add_rule(self.project_a, "keep the header unchanged")
        self.assertEqual(rule["scope"], "project")
        stored = self.read_store()["rules"]
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["scope"], "project")

        # Legacy store rule without scope is treated as project-scoped.
        legacy = self.make_rule(
            RR.project_identity(str(self.project_b.resolve()))["id"],
            self.project_b.name,
            "rule-legacy-no-scope",
            "keep the legacy footer unchanged",
        )
        self.assertNotIn("scope", legacy)
        self.write_rule_store(self.store_path, [legacy])
        code, out, err = self.run_main(["list", "--project", str(self.project_b)])
        self.assertEqual(code, 0, err)
        listed = json.loads(out)
        self.assertEqual(listed["count"], 1)
        self.assertEqual(listed["rules"][0]["scope"], "project")
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            _, loaded, _, context = RR.build_context(str(self.project_b))
            self.assertEqual(loaded, 1)
            self.assertIn("keep the legacy footer unchanged", context)
            relevant = RR.find_relevant_rules(
                RR.project_identity(str(self.project_b.resolve()))["id"],
                "keep the legacy footer unchanged",
            )
            self.assertEqual([r["id"] for r in relevant], ["rule-legacy-no-scope"])
            self.assertEqual(relevant[0]["scope"], "project")
            # Legacy project rule stays scoped to its own project.
            self.assertEqual(RR.build_context(str(self.project_a))[1], 0)

        with self.assertRaises(RR.RuleError):
            RR.add_rule("", "keep invalid scope", str(self.project_a), scope="team")
        with self.assertRaises(RR.RuleError):
            RR._normalize_scope("team")

        malformed = [dict(legacy, scope="team")]
        raw = json.dumps({"version": 1, "rules": malformed}, ensure_ascii=False)
        self.store_path.write_text(raw, encoding="utf-8")
        code, out, err = self.run_main(["list", "--project", str(self.project_b)])
        self.assertEqual(code, 1)
        self.assertIn("unsupported scope", json.loads(err)["error"].lower())
        self.assertEqual(self.store_path.read_text(encoding="utf-8"), raw)

    def test_approve_candidate_can_promote_to_global(self) -> None:
        prompt = "still wrong, from now on only change the title color"
        self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps({"cwd": str(self.project_a), "prompt": prompt}),
        )
        candidate = self.read_store()["rules"][0]
        self.assertEqual(candidate["status"], "suggested")
        self.assertEqual(candidate["scope"], "project")

        code, out, err = self.run_main(
            [
                "approve",
                candidate["id"],
                "--scope",
                "global",
                "--project",
                str(self.project_a),
            ]
        )
        self.assertEqual(code, 0, err)
        approved = json.loads(out)
        self.assertEqual(approved["action"], "approved")
        self.assertEqual(approved["rule"]["scope"], "global")
        self.assertEqual(
            self.read_store()["rules"][0]["scope"], "global"
        )
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            _, loaded, _, context = RR.build_context(str(self.project_b))
            self.assertEqual(loaded, 1)
            self.assertIn("only change the title color", context)
            relevant = RR.find_relevant_rules(
                RR.project_identity(str(self.project_b.resolve()))["id"],
                "only change the title color",
            )
            self.assertEqual([rule["id"] for rule in relevant], [candidate["id"]])
            self.assertEqual(relevant[0]["scope"], "global")

        # A candidate approved without --scope remains project-scoped.
        prompt_b = "wrong again, keep the original data table"
        self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps({"cwd": str(self.project_a), "prompt": prompt_b}),
        )
        second = next(
            rule
            for rule in self.read_store()["rules"]
            if rule["then"] == "keep the original data table"
        )
        code, out, err = self.run_main(
            ["approve", second["id"], "--project", str(self.project_a)]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["rule"]["scope"], "project")
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            _, loaded, _, context = RR.build_context(str(self.project_b))
            self.assertEqual(loaded, 1)
            self.assertNotIn("keep the original data table", context)
            self.assertIn("only change the title color", context)

        # Function API also supports promotion and rejects invalid scope.
        third = self.make_rule(
            RR.project_identity(str(self.project_a.resolve()))["id"],
            self.project_a.name,
            "rule-promote-fn",
            "preserve the release checklist",
            status="suggested",
        )
        store = self.read_store()
        store["rules"].append(third)
        self.store_path.write_text(
            json.dumps(store, ensure_ascii=False), encoding="utf-8"
        )
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            promoted = RR.approve_rule(
                "rule-promote-fn", str(self.project_a), scope="global"
            )
        self.assertEqual(promoted["action"], "approved")
        self.assertEqual(promoted["rule"]["scope"], "global")
        self.store_path.write_text(
            json.dumps(store, ensure_ascii=False), encoding="utf-8"
        )
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            with self.assertRaises(RR.RuleError):
                RR.approve_rule("rule-promote-fn", str(self.project_a), scope="wat")
            # --scope global shorthand also works.
            with mock.patch.dict(
                os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
            ):
                promoted2 = RR.approve_rule(
                    "rule-promote-fn", str(self.project_a), scope="global"
                )
        self.assertEqual(promoted2["rule"]["scope"], "global")

    def test_global_scope_cross_project_injection_and_project_isolation(self) -> None:
        code, out, err = self.run_main(
            [
                "add",
                "--then",
                "keep the global header format",
                "--scope",
                "global",
                "--project",
                str(self.project_a),
            ]
        )
        self.assertEqual(code, 0, err)
        global_rule = json.loads(out)["rule"]
        self.assertEqual(global_rule["scope"], "global")

        project_a_rule = self.add_rule(
            self.project_a, "keep the project a footer only"
        )
        project_b_rule = self.add_rule(
            self.project_b, "keep the project b navigation only"
        )
        self.assertEqual(project_a_rule["scope"], "project")
        self.assertEqual(project_b_rule["scope"], "project")

        # Project B sees its own rule and the global rule, not project A's rule.
        code, out, err = self.run_main(["list", "--project", str(self.project_b)])
        self.assertEqual(code, 0, err)
        listed_b = json.loads(out)
        self.assertEqual(listed_b["count"], 2)
        ids_b = {rule["id"] for rule in listed_b["rules"]}
        self.assertEqual(ids_b, {global_rule["id"], project_b_rule["id"]})
        scopes_b = {rule["id"]: rule["scope"] for rule in listed_b["rules"]}
        self.assertEqual(scopes_b[global_rule["id"]], "global")

        code, out, err = self.run_main(["list", "--all", "--project", str(self.project_b)])
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["count"], 3)

        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            _, loaded, active, context = RR.build_context(str(self.project_b))
            self.assertEqual(loaded, 2)
            self.assertEqual(active, 2)
            self.assertIn("keep the global header format", context)
            self.assertIn("keep the project b navigation only", context)
            self.assertNotIn("keep the project a footer only", context)
            self.assertIn("current user instruction always overrides", context)

            _, loaded_a, _, context_a = RR.build_context(str(self.project_a))
            self.assertEqual(loaded_a, 2)
            self.assertIn("keep the global header format", context_a)
            self.assertIn("keep the project a footer only", context_a)
            self.assertNotIn("keep the project b navigation only", context_a)

            project_b = RR.project_identity(str(self.project_b.resolve()))
            relevant_b = RR.find_relevant_rules(
                project_b["id"],
                "keep the global header format and keep the project a footer only "
                "and keep the project b navigation only",
                limit=10,
            )
            relevant_ids_b = {rule["id"] for rule in relevant_b}
            self.assertIn(global_rule["id"], relevant_ids_b)
            self.assertIn(project_b_rule["id"], relevant_ids_b)
            self.assertNotIn(project_a_rule["id"], relevant_ids_b)

            hook_context = RR.prompt_hook_context(
                "still wrong, keep the global header format", str(self.project_b)
            )
            self.assertIn("keep the global header format", hook_context)
            self.assertIn("current user instruction always overrides", hook_context)
            self.assertNotIn("keep the project a footer only", hook_context)

        # Status and doctor count effective rules for project B.
        code, out, err = self.run_main(["status", "--project", str(self.project_b)])
        self.assertEqual(code, 0, err)
        summary = json.loads(out)
        self.assertEqual(summary["total"], 2)
        self.assertEqual(summary["counts"]["on"], 2)
        self.assertEqual(summary["session_start"]["active_count"], 2)
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            doctor = RR.doctor_report(str(self.project_b))
        self.assertEqual(doctor["total"], 2)
        self.assertEqual(doctor["counts"]["on"], 2)

        # Global rules are manageable from another project; project rules are not.
        code, _, err = self.run_main(
            ["disable", global_rule["id"], "--project", str(self.project_b)]
        )
        self.assertEqual(code, 0, err)
        code, out, err = self.run_main(["context", "--project", str(self.project_b)])
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["loaded_count"], 1)
        code, _, err = self.run_main(
            ["enable", global_rule["id"], "--project", str(self.project_b)]
        )
        self.assertEqual(code, 0, err)
        code, _, err = self.run_main(
            ["disable", project_a_rule["id"], "--project", str(self.project_b)]
        )
        self.assertEqual(code, 1)
        self.assertIn("different project", json.loads(err)["error"])

        # Global rule prevents duplicate project rules in other projects.
        code, out, err = self.run_main(
            [
                "add",
                "--then",
                "keep the global header format",
                "--project",
                str(self.project_b),
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["action"], "unchanged")
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            existing = RR.suggest_candidate(
                "keep the global header format", str(self.project_b)
            )
        self.assertEqual(existing["action"], "existing")

    def test_scope_limits_remain_five_and_relevant_three_combined(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        rules = []
        for index in range(4):
            rules.append(
                self.make_rule(
                    project["id"],
                    project["name"],
                    f"rule-project-{index}",
                    f"preserve project detail {index}",
                    updated_at=f"2026-12-20T00:00:0{index}Z",
                    scope="project",
                )
            )
        for index in range(2):
            rules.append(
                self.make_rule(
                    project["id"],
                    project["name"],
                    f"rule-global-{index}",
                    f"preserve global detail {index}",
                    updated_at=f"2026-12-20T00:00:1{index}Z",
                    scope="global",
                )
            )
        self.write_rule_store(self.store_path, rules)
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            _, loaded, active, context = RR.build_context(str(self.project_a))
            self.assertEqual(loaded, 5)
            self.assertEqual(active, 6)
            self.assertIn("1 older active rule(s) are not loaded", context)
            self.assertIn("current user instruction always overrides", context)

        # Relevant-rule injection stays capped at 3 across both scopes.
        relevant_store = Path(self._temp.name) / "relevant-scope" / "rules.json"
        relevant_rules = []
        for index in range(6):
            relevant_rules.append(
                self.make_rule(
                    project["id"],
                    project["name"],
                    f"rule-rel-{index}",
                    "keep the approved shared detail",
                    when="" if index % 2 == 0 else f"when editing part {index}",
                    updated_at=f"2026-12-20T00:00:0{index}Z",
                    scope="global" if index < 3 else "project",
                )
            )
        self.write_rule_store(relevant_store, relevant_rules)
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(relevant_store)}
        ):
            relevant = RR.find_relevant_rules(
                project["id"], "keep the approved shared detail"
            )
            self.assertEqual(len(relevant), RR.MAX_RELEVANT_RULES)
            self.assertEqual(len({rule["id"] for rule in relevant}), 3)
            self.assertTrue(
                all(
                    rule["scope"] in ("project", "global") for rule in relevant
                )
            )

    # --- scope layering (0.8.3 DSH JS adapter parity) ----------------------

    def _scope_store_rules(self, project_a: dict, project_b: dict) -> list[dict]:
        return [
            self.make_rule(
                str(project_a["id"]), project_a["name"], "rule-a-legacy",
                "keep the legacy alpha footer",
            ),
            self.make_rule(
                str(project_a["id"]), project_a["name"], "rule-a-project",
                "keep the alpha project header", scope="project",
            ),
            self.make_rule(
                str(project_a["id"]), project_a["name"], "rule-a-global",
                "keep the shared global banner", scope="global",
            ),
            self.make_rule(
                str(project_b["id"]), project_b["name"], "rule-b-project",
                "keep the beta project sidebar", scope="project",
            ),
            self.make_rule(
                str(project_b["id"]), project_b["name"], "rule-b-global",
                "keep the beta global checklist", scope="global",
            ),
            self.make_rule(
                str(project_a["id"]), project_a["name"], "rule-a-global-off",
                "keep the disabled global banner", status="off", scope="global",
            ),
            self.make_rule(
                str(project_b["id"]), project_b["name"], "rule-b-global-dismissed",
                "keep the dismissed global checklist", status="dismissed", scope="global",
            ),
        ]

    def test_dsh_js_scope_defaults_global_injection_and_validation(self) -> None:
        project_a = RR.project_identity(str(self.project_a.resolve()))
        project_b = RR.project_identity(str(self.project_b.resolve()))
        self.write_rule_store(
            self.store_path, self._scope_store_rules(project_a, project_b)
        )
        config = {"rulesFile": str(self.store_path)}
        ids_result = self.run_dsh_ops(
            [{"name": "projectIdsForRoot", "args": [str(self.project_b.resolve())]}]
        )
        self.assertTrue(ids_result[0]["ok"], ids_result[0])
        accepted_b = ids_result[0]["result"]
        self.assertIn(str(project_b["id"]), accepted_b)
        results = self.run_dsh_ops(
            [
                {"name": "buildContext", "args": [config, str(self.project_b)]},
                {"name": "buildContext", "args": [config, str(self.project_a)]},
                {
                    "name": "relevantRules",
                    "args": [config, str(project_b["id"]),
                             "keep the shared global banner", accepted_b],
                },
                {
                    "name": "relevantRules",
                    "args": [config, str(project_b["id"]),
                             "keep the alpha project header", accepted_b],
                },
                {
                    "name": "relevantRules",
                    "args": [config, str(project_b["id"]),
                             "keep the legacy alpha footer", accepted_b],
                },
                {
                    "name": "relevantRules",
                    "args": [config, str(project_a["id"]),
                             "keep the legacy alpha footer", [str(project_a["id"])]],
                },
                {
                    "name": "relevantRules",
                    "args": [config, str(project_b["id"]),
                             "keep the disabled global banner", accepted_b],
                },
                {
                    "name": "relevantRules",
                    "args": [config, str(project_b["id"]),
                             "keep the dismissed global checklist", accepted_b],
                },
            ]
        )
        for item in results:
            self.assertTrue(item["ok"], item)

        context_b = results[0]["result"]
        context_a = results[1]["result"]
        self.assertIn("keep the shared global banner", context_b)
        self.assertIn("keep the beta global checklist", context_b)
        self.assertIn("keep the beta project sidebar", context_b)
        self.assertNotIn("keep the legacy alpha footer", context_b)
        self.assertNotIn("keep the alpha project header", context_b)
        self.assertIn("keep the legacy alpha footer", context_a)
        self.assertIn("keep the alpha project header", context_a)
        self.assertIn("keep the shared global banner", context_a)
        self.assertIn("keep the beta global checklist", context_a)
        self.assertNotIn("keep the beta project sidebar", context_a)
        # Disabled and dismissed global rules stay out of every project.
        self.assertNotIn("keep the disabled global banner", context_b)
        self.assertNotIn("keep the dismissed global checklist", context_b)
        self.assertNotIn("keep the disabled global banner", context_a)
        self.assertNotIn("keep the dismissed global checklist", context_a)

        global_rel = results[2]["result"]
        self.assertEqual(global_rel[0]["id"], "rule-a-global")
        self.assertEqual(global_rel[0]["scope"], "global")
        alpha_rel_ids = [rule["id"] for rule in results[3]["result"]]
        self.assertNotIn("rule-a-project", alpha_rel_ids)
        legacy_rel_ids = [rule["id"] for rule in results[4]["result"]]
        self.assertNotIn("rule-a-legacy", legacy_rel_ids)
        own_legacy = results[5]["result"]
        self.assertEqual(own_legacy[0]["id"], "rule-a-legacy")
        self.assertEqual(own_legacy[0]["scope"], "project")
        self.assertNotIn("rule-a-global-off", [rule["id"] for rule in results[6]["result"]])
        self.assertNotIn(
            "rule-b-global-dismissed", [rule["id"] for rule in results[7]["result"]]
        )

        results = self.run_dsh_ops(
            [
                {
                    "name": "suggestCandidate",
                    "args": [config, "keep the shared global banner", str(self.project_b)],
                },
                {
                    "name": "suggestCandidate",
                    "args": [config, "brand new scope candidate for beta", str(self.project_b)],
                },
            ]
        )
        for item in results:
            self.assertTrue(item["ok"], item)
        existing = results[0]["result"]
        self.assertEqual(existing["action"], "existing")
        self.assertEqual(existing["rule"]["scope"], "global")
        created = results[1]["result"]
        self.assertEqual(created["action"], "created")
        self.assertEqual(created["rule"]["scope"], "project")
        stored = self.read_store()["rules"]
        new_rule = next(
            rule for rule in stored if rule["then"] == "brand new scope candidate for beta"
        )
        self.assertEqual(new_rule["scope"], "project")
        self.assertEqual(new_rule["project_id"], str(project_b["id"]))

        # Cross-project suggestCandidate matrix: only rules that apply to project B
        # (its own rules, legacy project rules, and global rules) are matched.
        matrix_store = Path(self._temp.name) / "scope-matrix" / "rules.json"
        matrix_store.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.store_path, matrix_store)
        matrix_config = {"rulesFile": str(matrix_store)}
        results = self.run_dsh_ops(
            [
                {
                    "name": "suggestCandidate",
                    "args": [matrix_config, "keep the alpha project header", str(self.project_b)],
                },
                {
                    "name": "suggestCandidate",
                    "args": [matrix_config, "keep the legacy alpha footer", str(self.project_b)],
                },
                {
                    "name": "suggestCandidate",
                    "args": [matrix_config, "keep the dismissed global checklist", str(self.project_b)],
                },
                {
                    "name": "suggestCandidate",
                    "args": [matrix_config, "keep the disabled global banner", str(self.project_b)],
                },
            ]
        )
        for item in results:
            self.assertTrue(item["ok"], item)
        self.assertEqual(results[0]["result"]["action"], "created")
        self.assertEqual(results[1]["result"]["action"], "created")
        self.assertEqual(results[2]["result"]["action"], "suppressed")
        self.assertEqual(results[3]["result"]["action"], "existing")

        # 4 project-B suggested + 1 global suggested from project A fill the cap.
        cap_store = Path(self._temp.name) / "scope-cap" / "rules.json"
        cap_rules = [
            self.make_rule(
                str(project_b["id"]), project_b["name"], f"rule-sug-{i}",
                f"candidate suggestion number {i}", status="suggested", scope="project",
            )
            for i in range(4)
        ] + [
            self.make_rule(
                str(project_a["id"]), project_a["name"], "rule-sug-global",
                "global suggested candidate number zero", status="suggested", scope="global",
            )
        ]
        self.write_rule_store(cap_store, cap_rules)
        results = self.run_dsh_ops(
            [
                {
                    "name": "suggestCandidate",
                    "args": [{"rulesFile": str(cap_store)},
                             "another fresh candidate for beta", str(self.project_b)],
                }
            ]
        )
        self.assertTrue(results[0]["ok"], results[0])
        self.assertEqual(results[0]["result"]["action"], "capped")

        # Suggested rules belonging to a different project must not fill B's cap.
        cap_store2 = Path(self._temp.name) / "scope-cap2" / "rules.json"
        cap_rules2 = [
            self.make_rule(
                str(project_a["id"]), project_a["name"], f"rule-a-sug-{i}",
                f"alpha only suggestion number {i}", status="suggested", scope="project",
            )
            for i in range(4)
        ] + [
            self.make_rule(
                str(project_b["id"]), project_b["name"], "rule-b-sug-0",
                "beta only suggestion number zero", status="suggested", scope="project",
            )
        ]
        self.write_rule_store(cap_store2, cap_rules2)
        results = self.run_dsh_ops(
            [
                {
                    "name": "suggestCandidate",
                    "args": [{"rulesFile": str(cap_store2)},
                             "another fresh beta candidate", str(self.project_b)],
                }
            ]
        )
        self.assertTrue(results[0]["ok"], results[0])
        self.assertEqual(results[0]["result"]["action"], "created")

        # Invalid scope values are rejected on read and the store is left untouched.
        for index, bad_scope in enumerate(("team", None, 7)):
            invalid_store = Path(self._temp.name) / f"invalid-scope-{index}" / "rules.json"
            bad = self.make_rule(
                str(project_a["id"]), project_a["name"], "rule-bad",
                "keep bad scope", scope="project",
            )
            bad["scope"] = bad_scope
            self.write_rule_store(invalid_store, [bad])
            raw_bad = invalid_store.read_text(encoding="utf-8")
            results = self.run_dsh_ops(
                [
                    {"name": "readStore", "args": [str(invalid_store)]},
                    {
                        "name": "buildContext",
                        "args": [{"rulesFile": str(invalid_store)}, str(self.project_b)],
                    },
                    {
                        "name": "suggestCandidate",
                        "args": [{"rulesFile": str(invalid_store)},
                                 "keep another candidate", str(self.project_b)],
                    },
                ]
            )
            for item in results:
                self.assertFalse(item["ok"], (bad_scope, item))
            self.assertIn("unsupported scope", results[0]["error"].lower())
            self.assertEqual(invalid_store.read_text(encoding="utf-8"), raw_bad)

    def test_dsh_js_scope_matches_python_contract(self) -> None:
        project_a = RR.project_identity(str(self.project_a.resolve()))
        project_b = RR.project_identity(str(self.project_b.resolve()))
        self.write_rule_store(
            self.store_path, self._scope_store_rules(project_a, project_b)
        )
        config = {"rulesFile": str(self.store_path)}
        prompt = "keep the shared global banner and keep the beta project sidebar"
        results = self.run_dsh_ops(
            [
                {"name": "buildContext", "args": [config, str(self.project_b)]},
                {
                    "name": "relevantRules",
                    "args": [config, str(project_b["id"]), prompt, [str(project_b["id"])]],
                },
            ]
        )
        for item in results:
            self.assertTrue(item["ok"], item)
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            _, loaded, active, context = RR.build_context(str(self.project_b))
            relevant = RR.find_relevant_rules(str(project_b["id"]), prompt, limit=10)
        self.assertEqual(loaded, active)
        js_lines = {
            line[2:] for line in results[0]["result"].splitlines() if line.startswith("- ")
        }
        py_lines = {line[2:] for line in context.splitlines() if line.startswith("- ")}
        self.assertEqual(js_lines, py_lines)
        self.assertEqual(len(js_lines), loaded)
        js_ids = sorted(rule["id"] for rule in results[1]["result"])
        py_ids = sorted(rule["id"] for rule in relevant)
        self.assertEqual(js_ids, py_ids)
        self.assertIn("rule-a-global", js_ids)
        self.assertIn("rule-b-project", js_ids)
        self.assertNotIn("rule-a-project", js_ids)
        self.assertNotIn("rule-a-legacy", js_ids)

        # A rule written as global by the Python CLI is visible to the JS adapter
        # from another project.
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            code, out, err = self.run_main(
                [
                    "add",
                    "--then",
                    "keep the python written global rule",
                    "--scope",
                    "global",
                    "--project",
                    str(self.project_a),
                ]
            )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["rule"]["scope"], "global")
        results = self.run_dsh_ops(
            [{"name": "buildContext", "args": [config, str(self.project_b)]}]
        )
        self.assertTrue(results[0]["ok"], results[0])
        self.assertIn("keep the python written global rule", results[0]["result"])

    def test_dsh_js_prestep_injects_global_rule_from_other_project(self) -> None:
        project_a = RR.project_identity(str(self.project_a.resolve()))
        project_b = RR.project_identity(str(self.project_b.resolve()))
        self.write_rule_store(
            self.store_path,
            [
                self.make_rule(
                    str(project_a["id"]), project_a["name"], "rule-a-global",
                    "keep the shared global banner", scope="global",
                ),
                self.make_rule(
                    str(project_a["id"]), project_a["name"], "rule-a-project",
                    "keep the alpha project header", scope="project",
                ),
            ],
        )
        payload = {
            "agent": {"session": {"id": "scope-sess-1", "header": {"cwd": str(self.project_b)}}},
            # The alpha rule scores above RELEVANCE_THRESHOLD (0.54) for this prompt,
            # so its absence from the injection is caused by scope, not by scoring.
            "messages": [{
                "role": "user",
                "content": "still wrong, the alpha project header is still missing, keep the shared global banner",
            }],
        }
        results = self.run_dsh_ops(
            [{"name": "preStep", "args": [payload, {}]}],
            extra_env={"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)},
        )
        self.assertTrue(results[0]["ok"], results[0])
        outcome = results[0]["result"]
        self.assertEqual(outcome["firstMessages"], 1)
        self.assertIn("Relevant approved project rules:", outcome["firstText"])
        self.assertIn("keep the shared global banner", outcome["firstText"])
        self.assertNotIn("keep the alpha project header", outcome["firstText"])
        self.assertEqual(len(self.read_store()["rules"]), 2)

    def test_dsh_js_scope_respects_load_and_relevant_caps(self) -> None:
        project_a = RR.project_identity(str(self.project_a.resolve()))
        project_b = RR.project_identity(str(self.project_b.resolve()))
        rules = [
            self.make_rule(
                str(project_b["id"]), project_b["name"], f"rule-b-{i}",
                f"keep the shared detail project {i}", scope="project",
                updated_at=f"2026-12-20T00:00:0{i}Z",
            )
            for i in range(4)
        ] + [
            self.make_rule(
                str(project_a["id"]), project_a["name"], f"rule-g-{i}",
                f"keep the shared detail global {i}", scope="global",
                updated_at=f"2026-12-20T00:00:1{i}Z",
            )
            for i in range(2)
        ]
        self.write_rule_store(self.store_path, rules)
        config = {"rulesFile": str(self.store_path)}
        results = self.run_dsh_ops(
            [
                {"name": "buildContext", "args": [config, str(self.project_b)]},
                {
                    "name": "relevantRules",
                    "args": [config, str(project_b["id"]),
                             "keep the shared detail", [str(project_b["id"])]],
                },
            ]
        )
        for item in results:
            self.assertTrue(item["ok"], item)
        context = results[0]["result"]
        loaded_lines = [line for line in context.splitlines() if line.startswith("- ")]
        self.assertEqual(len(loaded_lines), RR.MAX_LOAD_RULES)
        self.assertIn("1 older active rule(s) are not loaded", context)
        # The two global rules are the newest, so both are among the 5 loaded.
        self.assertIn("keep the shared detail global 0", context)
        self.assertIn("keep the shared detail global 1", context)
        relevant = results[1]["result"]
        self.assertEqual(len(relevant), RR.MAX_RELEVANT_RULES)
        self.assertEqual(len({rule["id"] for rule in relevant}), RR.MAX_RELEVANT_RULES)
        self.assertTrue(all(rule["scope"] in ("project", "global") for rule in relevant))

    # --- 0.8.3 scope parity follow-up fixes ------------------------------

    def test_scope_parity_direct_relevant_and_js_scope_writes(self) -> None:
        # Direct relevantRules call on macOS must find legacy-id rules,
        # matching Python's ProjectId alias carrier.
        mac_project = Path(self._temp.name) / "MacDirectScope"
        (mac_project / ".git").mkdir(parents=True)
        root = RR._project_root(str(mac_project))
        base = str(root).replace("\\", "/").rstrip("/")
        legacy_id = "proj-" + hashlib.sha256(base.encode("utf-8")).hexdigest()[:12]
        legacy_rule = self.make_rule(
            legacy_id,
            root.name,
            "rule-mac-direct-scope",
            "keep the mac scoped legacy rule",
        )
        self.write_rule_store(self.store_path, [legacy_rule])
        with mock.patch.object(RR.sys, "platform", "darwin"):
            py_project = RR.project_identity(str(mac_project))
            self.assertNotEqual(py_project["id"], legacy_id)
            py_relevant = RR.find_relevant_rules(
                py_project["id"], "keep the mac scoped legacy rule"
            )
            self.assertEqual(
                [rule["id"] for rule in py_relevant], ["rule-mac-direct-scope"]
            )
        js_direct = self.run_dsh_ops(
            [
                {
                    "name": "macRelevantDirect",
                    "args": [
                        str(mac_project),
                        {"rulesFile": str(self.store_path)},
                        "keep the mac scoped legacy rule",
                    ],
                }
            ]
        )[0]
        self.assertTrue(js_direct["ok"], js_direct)
        self.assertEqual(js_direct["result"]["project"]["id"], py_project["id"])
        self.assertEqual(
            [rule["id"] for rule in js_direct["result"]["relevant"]],
            ["rule-mac-direct-scope"],
        )

        # JS addRule supports scope project/global like Python add_rule.
        js_store = Path(self._temp.name) / "js-scope-write" / "rules.json"
        js_store.parent.mkdir(parents=True)
        config = {"rulesFile": str(js_store)}
        project_a = RR.project_identity(str(self.project_a.resolve()))
        project_b = RR.project_identity(str(self.project_b.resolve()))
        results = self.run_dsh_ops(
            [
                {
                    "name": "addRule",
                    "args": [
                        config,
                        "when reviewing",
                        "keep the js global header",
                        str(self.project_a),
                        "global",
                    ],
                },
                {
                    "name": "addRule",
                    "args": [
                        config,
                        "",
                        "keep the js project footer",
                        str(self.project_a),
                    ],
                },
                {
                    "name": "buildContext",
                    "args": [config, str(self.project_b)],
                },
                {
                    "name": "buildContext",
                    "args": [config, str(self.project_a)],
                },
            ]
        )
        for item in results:
            self.assertTrue(item["ok"], item)
        self.assertEqual(results[0]["result"]["action"], "added")
        self.assertEqual(results[0]["result"]["rule"]["scope"], "global")
        self.assertEqual(results[0]["result"]["rule"]["project_id"], str(project_a["id"]))
        self.assertEqual(results[1]["result"]["action"], "added")
        self.assertEqual(results[1]["result"]["rule"]["scope"], "project")
        self.assertIn("keep the js global header", results[2]["result"])
        self.assertNotIn("keep the js project footer", results[2]["result"])
        self.assertIn("keep the js global header", results[3]["result"])
        self.assertIn("keep the js project footer", results[3]["result"])
        stored = json.loads(js_store.read_text(encoding="utf-8"))["rules"]
        scopes = {rule["then"]: rule["scope"] for rule in stored}
        self.assertEqual(scopes["keep the js global header"], "global")
        self.assertEqual(scopes["keep the js project footer"], "project")
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(js_store)}
        ):
            py_list_b = RR.list_rules(str(self.project_b))
        self.assertIn("keep the js global header", {r["then"] for r in py_list_b["rules"]})
        self.assertNotIn("keep the js project footer", {r["then"] for r in py_list_b["rules"]})

        # Invalid scope writes are rejected without modifying the store.
        before = js_store.read_bytes()
        invalid_add = self.run_dsh_ops(
            [
                {
                    "name": "addRule",
                    "args": [config, "", "keep invalid add", str(self.project_a), "team"],
                },
                {
                    "name": "addRule",
                    "args": [config, "", "keep invalid add number", str(self.project_a), 7],
                },
            ]
        )
        for item in invalid_add:
            self.assertFalse(item["ok"], item)
            self.assertIn("scope", item["error"].lower())
        self.assertEqual(js_store.read_bytes(), before)

        # JS approveRule can promote a candidate to global, preserve project
        # default, normalize legacy missing scope, and enforce authorization.
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(js_store)}
        ):
            candidate = RR.suggest_candidate(
                "preserve the js approved checklist", str(self.project_b)
            )["rule"]
        old_suggested = self.make_rule(
            str(project_b["id"]),
            project_b["name"],
            "rule-old-suggested",
            "preserve the old suggested checklist",
            status="suggested",
        )
        store_data = json.loads(js_store.read_text(encoding="utf-8"))
        store_data["rules"].append(old_suggested)
        js_store.write_text(
            json.dumps(store_data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        results = self.run_dsh_ops(
            [
                {
                    "name": "approveRule",
                    "args": [config, candidate["id"], str(self.project_b), "global"],
                },
                {
                    "name": "approveRule",
                    "args": [config, "rule-old-suggested", str(self.project_b)],
                },
                {
                    "name": "buildContext",
                    "args": [config, str(self.project_a)],
                },
                {
                    "name": "buildContext",
                    "args": [config, str(self.project_b)],
                },
            ]
        )
        for item in results:
            self.assertTrue(item["ok"], item)
        self.assertEqual(results[0]["result"]["action"], "approved")
        self.assertEqual(results[0]["result"]["rule"]["scope"], "global")
        self.assertEqual(results[1]["result"]["action"], "approved")
        self.assertEqual(results[1]["result"]["rule"]["scope"], "project")
        self.assertIn("preserve the js approved checklist", results[2]["result"])
        self.assertNotIn("preserve the old suggested checklist", results[2]["result"])
        self.assertIn("preserve the old suggested checklist", results[3]["result"])
        stored = {
            rule["id"]: rule for rule in json.loads(js_store.read_text(encoding="utf-8"))["rules"]
        }
        self.assertEqual(stored[candidate["id"]]["scope"], "global")
        self.assertEqual(stored["rule-old-suggested"]["scope"], "project")

        before = js_store.read_bytes()
        invalid_approve = self.run_dsh_ops(
            [
                {
                    "name": "approveRule",
                    "args": [config, candidate["id"], str(self.project_b), "team"],
                },
                {
                    "name": "approveRule",
                    "args": [config, candidate["id"], str(self.project_b), 7],
                },
            ]
        )
        for item in invalid_approve:
            self.assertFalse(item["ok"], item)
            self.assertIn("scope", item["error"].lower())
        self.assertEqual(js_store.read_bytes(), before)

        # Cross-project approval of a private suggested rule remains rejected.
        private_candidate = self.make_rule(
            str(project_a["id"]),
            project_a["name"],
            "rule-a-private-suggested",
            "preserve the private alpha checklist",
            status="suggested",
            scope="project",
        )
        store_data = json.loads(js_store.read_text(encoding="utf-8"))
        store_data["rules"].append(private_candidate)
        js_store.write_text(
            json.dumps(store_data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        before = js_store.read_bytes()
        rejected = self.run_dsh_ops(
            [
                {
                    "name": "approveRule",
                    "args": [
                        config,
                        "rule-a-private-suggested",
                        str(self.project_b),
                        "global",
                    ],
                }
            ]
        )[0]
        self.assertFalse(rejected["ok"], rejected)
        self.assertIn("different project", rejected["error"].lower())
        self.assertEqual(js_store.read_bytes(), before)

    def test_numeric_invalid_scope_error_matches_python_and_js(self) -> None:
        project_a = RR.project_identity(str(self.project_a.resolve()))
        invalid_values = ["team", None, 7, True, 5.0, 5.5, [], {}]
        for index, value in enumerate(invalid_values):
            raw_rule = self.make_rule(
                str(project_a["id"]),
                project_a["name"],
                "rule-bad-scope",
                "keep bad scope",
                scope="project",
            )
            raw_rule["scope"] = value
            store = Path(self._temp.name) / f"bad-scope-parity-{index}" / "rules.json"
            store.parent.mkdir(parents=True)
            raw = json.dumps({"version": 1, "rules": [raw_rule]}, ensure_ascii=False)
            store.write_text(raw, encoding="utf-8")
            with self.assertRaises(RR.RuleError) as caught:
                RR._read_store(store)
            py_error = str(caught.exception)
            self.assertIn("unsupported scope", py_error.lower(), repr(value))
            js_result = self.run_dsh_ops(
                [
                    {"name": "readStore", "args": [str(store)]},
                    {
                        "name": "buildContext",
                        "args": [{"rulesFile": str(store)}, str(self.project_a)],
                    },
                ]
            )
            for item in js_result:
                self.assertFalse(item["ok"], (value, item))
                self.assertEqual(item["error"], py_error, repr(value))
            self.assertEqual(store.read_text(encoding="utf-8"), raw)

    def test_js_scope_ignores_prototype_pollution(self) -> None:
        project_a = RR.project_identity(str(self.project_a.resolve()))
        project_b = RR.project_identity(str(self.project_b.resolve()))
        legacy = self.make_rule(
            str(project_a["id"]),
            project_a["name"],
            "rule-legacy-prototype",
            "keep the legacy prototype-safe rule",
        )
        self.assertNotIn("scope", legacy)
        self.write_rule_store(self.store_path, [legacy])
        config = {"rulesFile": str(self.store_path)}
        result = self.run_dsh_ops(
            [
                {
                    "name": "prototypeScopeProbe",
                    "args": [
                        config,
                        str(self.store_path),
                        str(project_b["id"]),
                        "keep the legacy prototype-safe rule",
                        str(self.project_b),
                        str(self.project_a),
                    ],
                }
            ]
        )[0]
        self.assertTrue(result["ok"], result)
        probe = result["result"]
        self.assertEqual(len(probe["read"]["rules"]), 1)
        self.assertEqual(
            probe["read"]["rules"][0].get("scope"), None
        )
        # Missing scope stays project even when Object.prototype.scope='global'.
        self.assertEqual(probe["contextB"], "")
        self.assertIn("keep the legacy prototype-safe rule", probe["contextA"])
        self.assertEqual(probe["relevantB"], [])

    # --- scope follow-up F2/F3 -------------------------------------------

    def test_approve_scope_project_rejects_other_projects_global_rule(self) -> None:
        project_a = RR.project_identity(str(self.project_a.resolve()))
        project_b = RR.project_identity(str(self.project_b.resolve()))
        code, out, err = self.run_main(
            [
                "add",
                "--then",
                "keep the shared global approval rule",
                "--scope",
                "global",
                "--project",
                str(self.project_a),
            ]
        )
        self.assertEqual(code, 0, err)
        rule = json.loads(out)["rule"]
        self.assertEqual(rule["scope"], "global")

        # From project B, narrowing A's global rule to project scope must fail
        # instead of silently hiding it from B's view.
        before = self.store_path.read_bytes()
        code, out, err = self.run_main(
            [
                "approve",
                rule["id"],
                "--scope",
                "project",
                "--project",
                str(self.project_b),
            ]
        )
        self.assertEqual(code, 1, out)
        self.assertIn("different project", json.loads(err)["error"].lower())
        self.assertEqual(self.store_path.read_bytes(), before)
        # Approval without an explicit scope is also rejected for another
        # project's global rule (approve is owner-project only).
        code, out, err = self.run_main(
            ["approve", rule["id"], "--project", str(self.project_b)]
        )
        self.assertEqual(code, 1, out)
        self.assertIn("different project", json.loads(err)["error"].lower())
        self.assertEqual(self.store_path.read_bytes(), before)
        stored = self.read_store()["rules"][0]
        self.assertEqual(stored["scope"], "global")
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            self.assertIn(
                "keep the shared global approval rule",
                RR.build_context(str(self.project_b))[3],
            )

        # The owning project may narrow its own global rule to project scope.
        code, out, err = self.run_main(
            [
                "approve",
                rule["id"],
                "--scope",
                "project",
                "--project",
                str(self.project_a),
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["action"], "approved")
        self.assertEqual(json.loads(out)["rule"]["scope"], "project")
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            self.assertNotIn(
                "keep the shared global approval rule",
                RR.build_context(str(self.project_b))[3],
            )
            self.assertIn(
                "keep the shared global approval rule",
                RR.build_context(str(self.project_a))[3],
            )

        # Suggested global rule from A: B cannot approve it as project.
        suggested = self.make_rule(
            str(project_a["id"]),
            project_a["name"],
            "rule-global-suggested-a",
            "keep the suggested global approval rule",
            status="suggested",
            scope="global",
        )
        self.write_rule_store(self.store_path, [suggested])
        raw_store = self.store_path.read_bytes()
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            with self.assertRaises(RR.RuleError) as caught:
                RR.approve_rule(
                    "rule-global-suggested-a", str(self.project_b), scope="project"
                )
        self.assertIn("different project", str(caught.exception).lower())
        self.assertEqual(self.store_path.read_bytes(), raw_store)

        # JS approveRule has the same F2 guard and store behavior.
        js_store = Path(self._temp.name) / "f2-js" / "rules.json"
        js_store.parent.mkdir(parents=True)
        config = {"rulesFile": str(js_store)}
        results = self.run_dsh_ops(
            [
                {
                    "name": "addRule",
                    "args": [
                        config,
                        "",
                        "keep the js shared global approval rule",
                        str(self.project_a),
                        "global",
                    ],
                }
            ]
        )
        self.assertTrue(results[0]["ok"], results[0])
        global_rule = results[0]["result"]["rule"]
        self.assertEqual(global_rule["scope"], "global")
        before_js = js_store.read_bytes()
        rejected = self.run_dsh_ops(
            [
                {
                    "name": "approveRule",
                    "args": [config, global_rule["id"], str(self.project_b), "project"],
                }
            ]
        )[0]
        self.assertFalse(rejected["ok"], rejected)
        self.assertIn("different project", rejected["error"].lower())
        self.assertEqual(js_store.read_bytes(), before_js)
        rejected_no_scope = self.run_dsh_ops(
            [
                {
                    "name": "approveRule",
                    "args": [config, global_rule["id"], str(self.project_b)],
                }
            ]
        )[0]
        self.assertFalse(rejected_no_scope["ok"], rejected_no_scope)
        self.assertIn("different project", rejected_no_scope["error"].lower())
        self.assertEqual(js_store.read_bytes(), before_js)
        self.assertIn(
            "keep the js shared global approval rule",
            self.run_dsh_ops(
                [{"name": "buildContext", "args": [config, str(self.project_b)]}]
            )[0]["result"],
        )
        allowed = self.run_dsh_ops(
            [
                {
                    "name": "approveRule",
                    "args": [config, global_rule["id"], str(self.project_a), "project"],
                },
                {"name": "buildContext", "args": [config, str(self.project_b)]},
                {"name": "buildContext", "args": [config, str(self.project_a)]},
            ]
        )
        for item in allowed:
            self.assertTrue(item["ok"], item)
        self.assertEqual(allowed[0]["result"]["action"], "approved")
        self.assertEqual(allowed[0]["result"]["rule"]["scope"], "project")
        self.assertNotIn("keep the js shared global approval rule", allowed[1]["result"])
        self.assertIn("keep the js shared global approval rule", allowed[2]["result"])

        # Same guard for JS suggested global rule owned by A.
        js_suggested_store = Path(self._temp.name) / "f2-js-suggested" / "rules.json"
        self.write_rule_store(
            js_suggested_store,
            [
                self.make_rule(
                    str(project_a["id"]),
                    project_a["name"],
                    "rule-js-global-suggested",
                    "keep the js suggested global rule",
                    status="suggested",
                    scope="global",
                )
            ],
        )
        js_suggested_config = {"rulesFile": str(js_suggested_store)}
        before_suggested = js_suggested_store.read_bytes()
        rejected_suggested = self.run_dsh_ops(
            [
                {
                    "name": "approveRule",
                    "args": [
                        js_suggested_config,
                        "rule-js-global-suggested",
                        str(self.project_b),
                        "project",
                    ],
                }
            ]
        )[0]
        self.assertFalse(rejected_suggested["ok"], rejected_suggested)
        self.assertIn("different project", rejected_suggested["error"].lower())
        self.assertEqual(js_suggested_store.read_bytes(), before_suggested)

    def test_add_scope_change_applies_to_existing_rule_in_python_and_js(self) -> None:
        # Python: existing project rule + add --global -> updated, not unchanged.
        rule = self.add_rule(self.project_a, "keep the shared scope change rule")
        self.assertEqual(rule["scope"], "project")
        code, out, err = self.run_main(
            [
                "add",
                "--then",
                "keep the shared scope change rule",
                "--global",
                "--project",
                str(self.project_a),
            ]
        )
        self.assertEqual(code, 0, err)
        updated = json.loads(out)
        self.assertEqual(updated["action"], "updated")
        self.assertEqual(updated["rule"]["id"], rule["id"])
        self.assertEqual(updated["rule"]["scope"], "global")
        self.assertEqual(self.read_store()["rules"][0]["scope"], "global")
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            self.assertIn(
                "keep the shared scope change rule",
                RR.build_context(str(self.project_b))[3],
            )

        # Explicitly scoping back to project also returns updated.
        code, out, err = self.run_main(
            [
                "add",
                "--then",
                "keep the shared scope change rule",
                "--scope",
                "project",
                "--project",
                str(self.project_a),
            ]
        )
        self.assertEqual(code, 0, err)
        updated = json.loads(out)
        self.assertEqual(updated["action"], "updated")
        self.assertEqual(updated["rule"]["scope"], "project")
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            self.assertNotIn(
                "keep the shared scope change rule",
                RR.build_context(str(self.project_b))[3],
            )

        # Omitting --scope still leaves an existing matching rule unchanged.
        self.run_main(
            [
                "add",
                "--then",
                "keep the shared scope change rule",
                "--global",
                "--project",
                str(self.project_a),
            ]
        )
        code, out, err = self.run_main(
            [
                "add",
                "--then",
                "keep the shared scope change rule",
                "--project",
                str(self.project_a),
            ]
        )
        self.assertEqual(code, 0, err)
        unchanged = json.loads(out)
        self.assertEqual(unchanged["action"], "unchanged")
        self.assertEqual(unchanged["rule"]["scope"], "global")

        # JS addRule mirrors F3.
        js_store = Path(self._temp.name) / "f3-js" / "rules.json"
        js_store.parent.mkdir(parents=True)
        config = {"rulesFile": str(js_store)}
        results = self.run_dsh_ops(
            [
                {
                    "name": "addRule",
                    "args": [
                        config,
                        "",
                        "keep the js shared scope change rule",
                        str(self.project_a),
                        "project",
                    ],
                },
                {
                    "name": "addRule",
                    "args": [
                        config,
                        "",
                        "keep the js shared scope change rule",
                        str(self.project_a),
                        "global",
                    ],
                },
                {"name": "buildContext", "args": [config, str(self.project_b)]},
                {
                    "name": "addRule",
                    "args": [
                        config,
                        "",
                        "keep the js shared scope change rule",
                        str(self.project_a),
                        "project",
                    ],
                },
                {"name": "buildContext", "args": [config, str(self.project_b)]},
                {
                    "name": "addRule",
                    "args": [
                        config,
                        "",
                        "keep the js shared scope change rule",
                        str(self.project_a),
                        "global",
                    ],
                },
                {
                    "name": "addRule",
                    "args": [
                        config,
                        "",
                        "keep the js shared scope change rule",
                        str(self.project_a),
                    ],
                },
            ]
        )
        for item in results:
            self.assertTrue(item["ok"], item)
        self.assertEqual(results[0]["result"]["action"], "added")
        self.assertEqual(results[0]["result"]["rule"]["scope"], "project")
        self.assertEqual(results[1]["result"]["action"], "updated")
        self.assertEqual(results[1]["result"]["rule"]["scope"], "global")
        self.assertIn("keep the js shared scope change rule", results[2]["result"])
        self.assertEqual(results[3]["result"]["action"], "updated")
        self.assertEqual(results[3]["result"]["rule"]["scope"], "project")
        self.assertNotIn("keep the js shared scope change rule", results[4]["result"])
        self.assertEqual(results[5]["result"]["action"], "updated")
        self.assertEqual(results[5]["result"]["rule"]["scope"], "global")
        self.assertEqual(results[6]["result"]["action"], "unchanged")
        self.assertEqual(results[6]["result"]["rule"]["scope"], "global")
        stored = json.loads(js_store.read_text(encoding="utf-8"))["rules"]
        self.assertEqual(stored[0]["scope"], "global")


if __name__ == "__main__":
    unittest.main()
