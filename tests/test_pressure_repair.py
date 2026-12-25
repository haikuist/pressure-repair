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
        source: str | None = None,
        seen_count: int = 1,
        scope: str | None = None,
        tags: list | None = None,
        file_globs: list | None = None,
        supersedes: str | None = None,
        last_triggered_at: str | None = None,
        always: bool | None = None,
        hits: int | None = None,
        reinforce_count: int | None = None,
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
        if source is not None:
            rule["source"] = source
        if scope is not None:
            rule["scope"] = scope
        if tags is not None:
            rule["tags"] = tags
        if file_globs is not None:
            rule["file_globs"] = file_globs
        if supersedes is not None:
            rule["supersedes"] = supersedes
        if last_triggered_at is not None:
            rule["last_triggered_at"] = last_triggered_at
        if always is not None:
            rule["always"] = always
        if hits is not None:
            rule["hits"] = hits
        if reinforce_count is not None:
            rule["reinforce_count"] = reinforce_count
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
            "seenCountOf, ruleSource, publicRule, normalizeText, casefoldText, "
            "canonicalizeProjectPath, fsyncDirectory, canonicalJson, "
            "projectIdsForRoot, normalizeContextPath, selectSyncRules, renderSyncBody, sanitizeSyncText, "
            "parseSyncBlock, applySyncBlock, syncSha256, globMatch, ruleTags, "
            "ruleFileGlobs, ruleSupersedes, ruleLastTriggeredAt, "
            "selectResidentRules, retrieveInjection, muteRuleOnce, "
            "injectionFingerprint, readSessionMutes, logInjectionFingerprint };\n"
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
      case 'normalizeContextPathAlias': {
        const originalRealpath = fs.realpathSync;
        const alias = op.args[2];
        const real = op.args[3];
        const resolvedReal = originalRealpath(real);
        fs.realpathSync = (candidate) => String(candidate).startsWith(alias)
          ? String(candidate).replace(alias, resolvedReal) : originalRealpath(candidate);
        try {
          result = mod.normalizeContextPath(op.args[0], op.args[1]);
        } finally {
          fs.realpathSync = originalRealpath;
        }
        break;
      }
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
      case 'relevantRulesContext':
        result = mod.relevantRules(
          op.args[0] ?? {}, op.args[1], op.args[2], op.args[3] ?? null, op.args[4] ?? null,
        );
        break;
      case 'selectResidentRules':
        result = mod.selectResidentRules(op.args[0] ?? {}, op.args[1], op.args[2] ?? null);
        break;
      case 'retrieveInjection':
        result = await mod.retrieveInjection(op.args[0] ?? {}, op.args[1], op.args[2] ?? {});
        break;
      case 'muteRuleOnce':
        result = await mod.muteRuleOnce(
          op.args[0] ?? {}, op.args[1], op.args[2], op.args[3] ?? null,
          op.args[4] ?? true,
        );
        break;
      case 'unmuteRule':
        result = await mod.unmuteRule(
          op.args[0] ?? {}, op.args[1], op.args[2], op.args[3] ?? null,
        );
        break;
      case 'injectionFingerprint':
        result = mod.injectionFingerprint(op.args[0] ?? []);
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
      case 'ruleSource':
        result = mod.ruleSource(op.args[0]);
        break;
      case 'publicRule':
        result = mod.publicRule(op.args[0]);
        break;
      case 'prototypeSourceProbe': {
        const hadOwn = Object.prototype.hasOwnProperty.call(Object.prototype, 'source');
        const previous = Object.prototype.source;
        Object.prototype.source = 'hook-candidate';
        try {
          result = mod.ruleSource(op.args[0]);
        } finally {
          if (hadOwn) Object.prototype.source = previous;
          else delete Object.prototype.source;
        }
        break;
      }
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
          op.args[5] ?? null,
        );
        break;
      case 'approveRule':
        result = await mod.approveRule(
          op.args[0] ?? {}, op.args[1], op.args[2], op.args[3] ?? null,
          op.args[4] ?? null,
        );
        break;
      case 'syncProject':
        result = await mod.syncProject(
          op.args[0] ?? {}, op.args[1], op.args[2] ?? {},
        );
        break;
      case 'globMatch':
        result = mod.globMatch(op.args[0], op.args[1]);
        break;
      case 'syncProjectRenameFailure': {
        const config = op.args[0] ?? {};
        const cwd = op.args[1];
        const options = op.args[2] ?? {};
        const failTarget = String(op.args[3] ?? '');
        const originalRename = fs.renameSync;
        fs.renameSync = function(source, destination) {
          if (String(destination).replace(/\\\\/g, '/').endsWith(failTarget)) {
            const error = new Error('injected rename failure');
            error.code = 'EPERM';
            throw error;
          }
          return originalRename.apply(fs, arguments);
        };
        try {
          result = await mod.syncProject(config, cwd, options);
        } finally {
          fs.renameSync = originalRename;
        }
        break;
      }
      case 'syncProjectFsyncFailure': {
        const config = op.args[0] ?? {};
        const cwd = op.args[1];
        const options = op.args[2] ?? {};
        const originalFsync = fs.fsyncSync;
        let injected = false;
        fs.fsyncSync = function(fd) {
          if (!injected) {
            injected = true;
            throw new Error('injected fsync failure');
          }
          return originalFsync.apply(fs, arguments);
        };
        try {
          result = await mod.syncProject(config, cwd, options);
        } finally {
          fs.fsyncSync = originalFsync;
        }
        break;
      }
      case 'sanitizeSyncText': {
        const warnings = [];
        const text = mod.sanitizeSyncText(op.args[0], op.args[1] ?? '', op.args[2] ?? '', warnings);
        result = { text, warnings };
        break;
      }
      case 'renderSyncBody': {
        const rendered = mod.renderSyncBody(op.args[0] ?? []);
        result = { body: rendered.body, warnings: rendered.warnings, sha256: mod.syncSha256(rendered.body) };
        break;
      }
      case 'parseSyncBlock':
        result = mod.parseSyncBlock(op.args[0] ?? '');
        break;
      case 'applySyncBlock':
        result = mod.applySyncBlock(op.args[0] ?? null, op.args[1], op.args[2], op.args[3]);
        break;
      case 'selectSyncRules':
        result = mod.selectSyncRules(
          op.args[0] ?? { rules: [] }, new Set(op.args[1] ?? []), op.args[2] ?? {},
        ).map((rule) => rule.id);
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
      case 'preStepSequence': {
        const handlers = {};
        const fakeCtx = {
          systemPrompt: { section() {} },
          on(event, handler) { handlers[event] = handler; },
        };
        mod.apply(fakeCtx, op.args[1] ?? {});
        const handler = handlers['agent/pre-step'];
        if (typeof handler !== 'function') throw new Error('agent/pre-step handler missing');
        const next = async () => ({ kind: 'continue', messages: [] });
        result = [];
        for (const payload of op.args[0] || []) {
          const decision = await handler(payload, next);
          const messages = decision.messages || [];
          result.push({
            messages: messages.length,
            text: messages[0] && messages[0].content && messages[0].content[0]
              ? messages[0].content[0].text : '',
          });
        }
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
        # No active approved rules yet — capture guidance is injected so the
        # model knows to propose rules from corrections.
        self.assertIn("rule capture is ready", context)
        # But the suggested candidate must NOT appear as if it were active.
        self.assertNotIn("only change the title color", context)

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
        # Hybrid slot budget: 2 resident slots at session start (dynamic slots
        # are retrieved per task and never padded).
        self.assertEqual(result["loaded_count"], RR.MAX_RESIDENT_RULES)
        self.assertEqual(result["active_count"], 6)
        self.assertIn("4 active rule(s) are not loaded", result["context"])
        self.assertNotIn("older active", result["context"])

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
        # Non-json stdin falls through to zero active rules → capture guidance.
        self.assertIn("rule capture is ready", payload["hookSpecificOutput"]["additionalContext"])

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
        self.assertEqual(fresh["scopes"], {"project": 0, "global": 0})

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
        self.assertEqual(summary["scopes"], {"project": 3, "global": 0})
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
        self.assertIn("3.12-3.13", checks["python_runtime"]["detail"])
        self.assertEqual(RR.MIN_PYTHON_VERSION, (3, 12))
        with mock.patch.object(
            RR.sys, "version_info", mock.Mock(major=3, minor=11)
        ):
            status, detail = RR._python_support_status()
        self.assertEqual(status, "fail")
        self.assertIn("minimum supported version 3.12", detail)
        with mock.patch.object(
            RR.sys, "version_info", mock.Mock(major=3, minor=14)
        ):
            status, detail = RR._python_support_status()
        self.assertEqual(status, "warn")
        self.assertIn("not yet supported or tested", detail)
        with mock.patch.object(
            RR.sys, "version_info", mock.Mock(major=3, minor=11)
        ):
            code, out, err = self.run_main(
                ["list", "--project", str(self.project_a)]
            )
        self.assertEqual(code, 1, out)
        self.assertIn("3.12-3.13", json.loads(err)["error"])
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
            subcommand = "hook-session-start" if event == "SessionStart" else "hook-user-prompt"
            self.assertNotIn("powershell", windows.lower())
            self.assertIn('python -c "import sys"', windows)
            self.assertIn('python3 -c "import sys"', windows)
            self.assertLess(
                windows.index('python -c "import sys"'),
                windows.index('python3 -c "import sys"'),
            )
            self.assertIn("& $py -X utf8", windows)
            self.assertIn("$env:PLUGIN_ROOT/skills/pressure-repair/scripts/repair_rules.py", windows)
            self.assertIn(subcommand, windows)
            self.assertIn("$LASTEXITCODE", windows)

            # Execute the non-nested PowerShell command with PLUGIN_ROOT expanded.
            env = os.environ.copy()
            env["PLUGIN_ROOT"] = str(REPO_ROOT)
            env["PRESSURE_REPAIR_RULES_FILE"] = str(
                Path(self._temp.name) / f"direct-hook-{event}.json"
            )
            payload = {
                "cwd": str(self.project_a),
                "session_id": "direct-hook-smoke",
                "prompt": "",
            }
            if os.name == "nt":
                proc = subprocess.run(
                    ["powershell", "-NoProfile", "-Command", windows],
                    env=env,
                    input=json.dumps(payload),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=20,
                )
            else:
                direct = f'"{sys.executable}" -X utf8 "{REPO_ROOT}/skills/pressure-repair/scripts/repair_rules.py" {subcommand}'
                proc = subprocess.run(
                    direct,
                    shell=True,
                    env=env,
                    input=json.dumps(payload),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=20,
                )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            if event == "SessionStart":
                self.assertIn("SessionStart", proc.stdout)
            else:
                self.assertEqual(proc.stdout, "")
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
                    windows = hook["commandWindows"]
                    self.assertNotIn("powershell", windows.lower(), rel)
                    self.assertIn("& $py -X utf8", windows, rel)
                    self.assertIn('python -c "import sys"', windows, rel)
                    self.assertIn('python3 -c "import sys"', windows, rel)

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
            # Single project rule is already resident in SessionStart, so
            # prompt-time dynamic retrieval does not duplicate it.
            self.assertEqual(run_context, "")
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
            # Global rules are dynamic-only; resident slots are project-scoped.
            self.assertEqual(loaded, 0)
            self.assertNotIn("only change the title color", context)
            relevant = RR.find_relevant_rules(
                RR.project_identity(str(self.project_b.resolve()))["id"],
                "only change the title color",
            )
            self.assertEqual([rule["id"] for rule in relevant], [candidate["id"]])
            self.assertEqual(relevant[0]["scope"], "global")
            self.assertIn(
                "only change the title color",
                RR.prompt_hook_context(
                    "still wrong, only change the title color", str(self.project_b)
                ),
            )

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
            self.assertEqual(loaded, 0)
            self.assertNotIn("only change the title color", context)
            self.assertNotIn("keep the original data table", context)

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
            # Resident slots are project-scoped only; the global rule stays
            # available to dynamic retrieval and still contributes to active.
            self.assertEqual(loaded, 1)
            self.assertEqual(active, 2)
            self.assertNotIn("keep the global header format", context)
            self.assertIn("keep the project b navigation only", context)
            self.assertNotIn("keep the project a footer only", context)
            self.assertIn("current user instruction always overrides", context)
            self.assertIn(RR.INJECTION_HEADER_ZH, context)

            _, loaded_a, _, context_a = RR.build_context(str(self.project_a))
            self.assertEqual(loaded_a, 1)
            self.assertNotIn("keep the global header format", context_a)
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
        self.assertEqual(summary["scopes"], {"project": 1, "global": 1})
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
            self.assertEqual(loaded, RR.MAX_RESIDENT_RULES)
            self.assertEqual(active, 6)
            self.assertIn("4 active rule(s) are not loaded", context)
            self.assertNotIn("older active", context)
            self.assertIn("current user instruction always overrides", context)
            self.assertIn(RR.INJECTION_HEADER_ZH, context)
            self.assertNotIn("preserve global detail", context)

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
        # Resident session context is project-scoped only; global rules are
        # retrieved dynamically when relevant (asserted below).
        self.assertNotIn("keep the shared global banner", context_b)
        self.assertNotIn("keep the beta global checklist", context_b)
        self.assertIn("keep the beta project sidebar", context_b)
        self.assertNotIn("keep the legacy alpha footer", context_b)
        self.assertNotIn("keep the alpha project header", context_b)
        self.assertIn("keep the legacy alpha footer", context_a)
        self.assertIn("keep the alpha project header", context_a)
        self.assertNotIn("keep the shared global banner", context_a)
        self.assertNotIn("keep the beta global checklist", context_a)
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
        self.assertEqual(loaded, 1)
        self.assertEqual(active, 3)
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
            [
                {"name": "buildContext", "args": [config, str(self.project_b)]},
                {
                    "name": "relevantRules",
                    "args": [
                        config,
                        str(project_b["id"]),
                        "keep the python written global rule",
                    ],
                },
            ]
        )
        self.assertTrue(results[0]["ok"], results[0])
        self.assertNotIn("keep the python written global rule", results[0]["result"])
        self.assertTrue(results[1]["ok"], results[1])
        self.assertIn(
            "keep the python written global rule",
            [rule["then"] for rule in results[1]["result"]],
        )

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
        self.assertIn("Relevant approved rules:", outcome["firstText"])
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
        self.assertEqual(len(loaded_lines), RR.MAX_RESIDENT_RULES)
        self.assertIn("4 active rule(s) are not loaded", context)
        self.assertNotIn("older active", context)
        # Global rules are dynamic-only; the two newest project rules fill
        # the resident slots.
        self.assertNotIn("keep the shared detail global 0", context)
        self.assertNotIn("keep the shared detail global 1", context)
        self.assertIn("keep the shared detail project 3", context)
        self.assertIn("keep the shared detail project 2", context)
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
        self.assertNotIn("keep the js global header", results[2]["result"])
        self.assertNotIn("keep the js project footer", results[2]["result"])
        self.assertNotIn("keep the js global header", results[3]["result"])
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
        self.assertNotIn("preserve the js approved checklist", results[2]["result"])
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
        # Zero active rules in project B returns CAPTURE_GUIDANCE (never the
        # legacy project-A rule as if it were active).
        self.assertEqual(probe["contextB"], RR.CAPTURE_GUIDANCE)
        self.assertNotIn("keep the legacy prototype-safe rule", probe["contextB"])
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
            self.assertNotIn(
                "keep the shared global approval rule",
                RR.build_context(str(self.project_b))[3],
            )
            self.assertIn(
                "keep the shared global approval rule",
                [
                    rule["then"]
                    for rule in RR.find_relevant_rules(
                        project_b["id"],
                        "keep the shared global approval rule",
                    )
                ],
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
            self.assertEqual(
                RR.find_relevant_rules(
                    project_b["id"], "keep the shared global approval rule"
                ),
                [],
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
        js_global_visible = self.run_dsh_ops(
            [
                {"name": "buildContext", "args": [config, str(self.project_b)]},
                {
                    "name": "relevantRules",
                    "args": [
                        config,
                        str(project_b["id"]),
                        "keep the js shared global approval rule",
                    ],
                },
            ]
        )
        self.assertNotIn(
            "keep the js shared global approval rule",
            js_global_visible[0]["result"],
        )
        self.assertIn(
            "keep the js shared global approval rule",
            [rule["then"] for rule in js_global_visible[1]["result"]],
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
            self.assertNotIn(
                "keep the shared scope change rule",
                RR.build_context(str(self.project_b))[3],
            )
            self.assertIn(
                "keep the shared scope change rule",
                [
                    rule["then"]
                    for rule in RR.find_relevant_rules(
                        RR.project_identity(str(self.project_b.resolve()))["id"],
                        "keep the shared scope change rule",
                    )
                ],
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
            self.assertEqual(
                RR.find_relevant_rules(
                    RR.project_identity(str(self.project_b.resolve()))["id"],
                    "keep the shared scope change rule",
                ),
                [],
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
        self.assertNotIn("keep the js shared scope change rule", results[2]["result"])
        self.assertEqual(results[3]["result"]["action"], "updated")
        self.assertEqual(results[3]["result"]["rule"]["scope"], "project")
        self.assertNotIn("keep the js shared scope change rule", results[4]["result"])
        self.assertEqual(results[5]["result"]["action"], "updated")
        self.assertEqual(results[5]["result"]["rule"]["scope"], "global")
        self.assertEqual(results[6]["result"]["action"], "unchanged")
        self.assertEqual(results[6]["result"]["rule"]["scope"], "global")
        stored = json.loads(js_store.read_text(encoding="utf-8"))["rules"]
        self.assertEqual(stored[0]["scope"], "global")

        # A creates a global rule; B must not narrow it via add --scope project.
        guard_text = "keep the cross project narrowing guard rule"
        code, out, err = self.run_main(
            [
                "add",
                "--then",
                guard_text,
                "--scope",
                "global",
                "--project",
                str(self.project_a),
            ]
        )
        self.assertEqual(code, 0, err)
        guard_rule = json.loads(out)["rule"]
        self.assertEqual(guard_rule["scope"], "global")
        before_guard = self.store_path.read_bytes()
        code, out, err = self.run_main(
            [
                "add",
                "--then",
                guard_text,
                "--scope",
                "project",
                "--project",
                str(self.project_b),
            ]
        )
        self.assertEqual(code, 1, out)
        self.assertIn("different project", json.loads(err)["error"].lower())
        self.assertEqual(self.store_path.read_bytes(), before_guard)
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            guarded = next(
                rule
                for rule in RR.list_rules(str(self.project_b))["rules"]
                if rule["id"] == guard_rule["id"]
            )
            self.assertEqual(guarded["scope"], "global")
            self.assertNotIn(guard_text, RR.build_context(str(self.project_b))[3])
            self.assertIn(
                guard_text,
                [
                    rule["then"]
                    for rule in RR.find_relevant_rules(
                        RR.project_identity(str(self.project_b.resolve()))["id"],
                        guard_text,
                    )
                ],
            )
        # The owning project may narrow its own global rule to project scope.
        code, out, err = self.run_main(
            [
                "add",
                "--then",
                guard_text,
                "--scope",
                "project",
                "--project",
                str(self.project_a),
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["action"], "updated")
        self.assertEqual(json.loads(out)["rule"]["scope"], "project")

        # off/dismissed duplicate adds keep the reactivation hint and do not
        # silently change scope.
        off_rule = self.add_rule(self.project_a, "keep the disabled scope hint rule")
        code, _, err = self.run_main(
            ["disable", off_rule["id"], "--project", str(self.project_a)]
        )
        self.assertEqual(code, 0, err)
        code, out, err = self.run_main(
            [
                "add",
                "--then",
                "keep the disabled scope hint rule",
                "--global",
                "--project",
                str(self.project_a),
            ]
        )
        self.assertEqual(code, 0, err)
        hinted = json.loads(out)
        self.assertEqual(hinted["action"], "unchanged")
        self.assertEqual(hinted["rule"]["scope"], "project")
        self.assertIn("off", hinted["hint"])
        stored_off = next(
            rule
            for rule in self.read_store()["rules"]
            if rule["id"] == off_rule["id"]
        )
        self.assertEqual(stored_off["scope"], "project")

        # JS parity: A's global rule cannot be narrowed by B via addRule.
        js_before_guard = js_store.read_bytes()
        js_guard = self.run_dsh_ops(
            [
                {
                    "name": "addRule",
                    "args": [
                        config,
                        "",
                        "keep the js cross project narrowing guard rule",
                        str(self.project_a),
                        "global",
                    ],
                }
            ]
        )[0]
        self.assertTrue(js_guard["ok"], js_guard)
        js_guard_rule = js_guard["result"]["rule"]
        self.assertEqual(js_guard_rule["scope"], "global")
        js_before_reject = js_store.read_bytes()
        js_reject = self.run_dsh_ops(
            [
                {
                    "name": "addRule",
                    "args": [
                        config,
                        "",
                        "keep the js cross project narrowing guard rule",
                        str(self.project_b),
                        "project",
                    ],
                }
            ]
        )[0]
        self.assertFalse(js_reject["ok"], js_reject)
        self.assertIn("different project", js_reject["error"].lower())
        self.assertEqual(js_store.read_bytes(), js_before_reject)
        js_ctx_b = self.run_dsh_ops(
            [{"name": "buildContext", "args": [config, str(self.project_b)]}]
        )[0]
        self.assertNotIn("keep the js cross project narrowing guard rule", js_ctx_b["result"])
        js_own = self.run_dsh_ops(
            [
                {
                    "name": "addRule",
                    "args": [
                        config,
                        "",
                        "keep the js cross project narrowing guard rule",
                        str(self.project_a),
                        "project",
                    ],
                }
            ]
        )[0]
        self.assertTrue(js_own["ok"], js_own)
        self.assertEqual(js_own["result"]["action"], "updated")
        self.assertEqual(js_own["result"]["rule"]["scope"], "project")

        # JS off/dismissed hint branch stays ahead of scope updates.
        js_hint_store = Path(self._temp.name) / "f3-js-hint" / "rules.json"
        project_a = RR.project_identity(str(self.project_a.resolve()))
        self.write_rule_store(
            js_hint_store,
            [
                self.make_rule(
                    str(project_a["id"]),
                    project_a["name"],
                    "rule-js-off-hint",
                    "keep the js disabled hint rule",
                    status="off",
                    scope="project",
                ),
                self.make_rule(
                    str(project_a["id"]),
                    project_a["name"],
                    "rule-js-dismissed-hint",
                    "keep the js dismissed hint rule",
                    status="dismissed",
                    scope="project",
                ),
            ],
        )
        js_hint_config = {"rulesFile": str(js_hint_store)}
        js_hint_results = self.run_dsh_ops(
            [
                {
                    "name": "addRule",
                    "args": [
                        js_hint_config,
                        "",
                        "keep the js disabled hint rule",
                        str(self.project_a),
                        "global",
                    ],
                },
                {
                    "name": "addRule",
                    "args": [
                        js_hint_config,
                        "",
                        "keep the js dismissed hint rule",
                        str(self.project_a),
                        "global",
                    ],
                },
            ]
        )
        for item in js_hint_results:
            self.assertTrue(item["ok"], item)
            self.assertEqual(item["result"]["action"], "unchanged")
            self.assertEqual(item["result"]["rule"]["scope"], "project")
            self.assertIn("hint", item["result"])
        self.assertIn(
            "off",
            js_hint_results[0]["result"]["hint"],
        )
        self.assertIn(
            "dismissed",
            js_hint_results[1]["result"]["hint"],
        )
        stored_hints = {
            rule["id"]: rule
            for rule in json.loads(js_hint_store.read_text(encoding="utf-8"))["rules"]
        }
        self.assertEqual(stored_hints["rule-js-off-hint"]["scope"], "project")
        self.assertEqual(stored_hints["rule-js-dismissed-hint"]["scope"], "project")

    # --- 0.8.4 evidence fields (source + seen_count) --------------------

    def test_rule_evidence_fields_defaults_and_source_writes_in_python_and_js(self) -> None:
        project_a = RR.project_identity(str(self.project_a.resolve()))

        # Legacy rule without source/origin/seen_count reads as source=user,
        # origin=user, seen_count=1 without rewriting the store.
        legacy = {
            "id": "rule-evidence-legacy-empty",
            "project_id": str(project_a["id"]),
            "project_name": project_a["name"],
            "when": "",
            "then": "keep legacy evidence defaults",
            "status": "on",
            "scope": "project",
            "created_at": "2026-12-20T00:00:00Z",
            "updated_at": "2026-12-20T00:00:00Z",
        }
        self.write_rule_store(self.store_path, [legacy])
        before_legacy = self.store_path.read_bytes()
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            listed = RR.list_rules(str(self.project_a))["rules"][0]
            self.assertEqual(listed["source"], "user")
            self.assertEqual(listed["origin"], "user")
            self.assertEqual(listed["seen_count"], 1)
            self.assertEqual(RR._rule_source(legacy), "user")
            self.assertEqual(RR._rule_source({"origin": "hook-candidate"}), "hook-candidate")
            self.assertEqual(
                RR._rule_source({"source": "  hook-candidate  ", "origin": "user"}),
                "hook-candidate",
            )
            self.assertEqual(RR._rule_source({"source": 7, "origin": "hook-candidate"}), "hook-candidate")
            self.assertEqual(RR._rule_source({"source": "  ", "origin": None}), "user")
        self.assertEqual(self.store_path.read_bytes(), before_legacy)

        # JS agrees on legacy derivation and treats missing origin as user.
        js_sources = self.run_dsh_ops(
            [
                {"name": "ruleSource", "args": [legacy]},
                {"name": "ruleSource", "args": [{"origin": "hook-candidate"}]},
                {"name": "ruleSource", "args": [{"source": "  hook-candidate  ", "origin": "user"}]},
                {"name": "ruleSource", "args": [{"source": 7, "origin": "hook-candidate"}]},
                {"name": "ruleSource", "args": [{"source": "  ", "origin": None}]},
                {"name": "ruleSource", "args": [{}]},
            ]
        )
        self.assertEqual(
            [item["result"] for item in js_sources],
            ["user", "hook-candidate", "hook-candidate", "hook-candidate", "user", "user"],
        )
        extra_cases = [
            ({"source": "bogus", "origin": "hook-candidate"}, "hook-candidate"),
            ({"origin": "hook"}, "hook-candidate"),
            ({"source": "User"}, "user"),
            ({"source": "bogus"}, "user"),
            ({"source": "", "origin": "invalid"}, "user"),
            ({"source": "hook"}, "hook-candidate"),
            ({"source": " HOOK-CANDIDATE "}, "hook-candidate"),
        ]
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            for rule, expected in extra_cases:
                self.assertEqual(RR._rule_source(rule), expected, rule)
        js_extra = self.run_dsh_ops(
            [{"name": "ruleSource", "args": [rule]} for rule, _ in extra_cases]
        )
        self.assertEqual(
            [item["result"] for item in js_extra],
            [expected for _, expected in extra_cases],
        )

        # Python new writes carry source/seen_count and legacy rules keep raw
        # fields on disk without being rewritten by reads.
        code, out, err = self.run_main(
            ["add", "--then", "keep python evidence fields", "--project", str(self.project_a)]
        )
        self.assertEqual(code, 0, err)
        added = json.loads(out)["rule"]
        self.assertEqual(added["source"], "user")
        self.assertEqual(added["origin"], "user")
        self.assertEqual(added["seen_count"], 1)
        stored = self.read_store()["rules"]
        stored_added = next(r for r in stored if r["then"] == "keep python evidence fields")
        self.assertEqual(stored_added["source"], "user")
        self.assertEqual(stored_added["seen_count"], 1)
        legacy_on_disk = next(r for r in stored if r["id"] == "rule-evidence-legacy-empty")
        self.assertNotIn("source", legacy_on_disk)
        self.assertNotIn("seen_count", legacy_on_disk)

        code, out, err = self.run_main(
            [
                "hook-user-prompt",
            ],
            stdin=json.dumps(
                {
                    "cwd": str(self.project_a),
                    "prompt": "still wrong, from now on only keep the proof table",
                }
            ),
        )
        self.assertEqual(code, 0, err)
        suggested = next(
            r for r in self.read_store()["rules"] if r["status"] == "suggested"
        )
        self.assertEqual(suggested["source"], "hook-candidate")
        self.assertEqual(suggested["origin"], "hook-candidate")
        self.assertEqual(suggested["seen_count"], 1)

        # JS writes the same evidence fields for add and suggest.
        js_store = Path(self._temp.name) / "evidence-js" / "rules.json"
        js_add = self.run_dsh_ops(
            [
                {
                    "name": "addRule",
                    "args": [
                        {"rulesFile": str(js_store)},
                        "",
                        "keep js evidence fields",
                        str(self.project_a),
                    ],
                },
                {
                    "name": "suggestCandidate",
                    "args": [
                        {"rulesFile": str(js_store)},
                        "preserve the js proof table only",
                        str(self.project_a),
                    ],
                },
            ]
        )
        for item in js_add:
            self.assertTrue(item["ok"], item)
        self.assertEqual(js_add[0]["result"]["rule"]["source"], "user")
        self.assertEqual(js_add[0]["result"]["rule"]["seen_count"], 1)
        self.assertEqual(js_add[1]["result"]["rule"]["source"], "hook-candidate")
        self.assertEqual(js_add[1]["result"]["rule"]["seen_count"], 1)
        js_stored = {
            r["then"]: r for r in json.loads(js_store.read_text(encoding="utf-8"))["rules"]
        }
        self.assertEqual(js_stored["keep js evidence fields"]["source"], "user")
        self.assertEqual(js_stored["preserve the js proof table only"]["source"], "hook-candidate")

        # A source polluted on Object.prototype is ignored.
        proto = self.run_dsh_ops(
            [
                {
                    "name": "prototypeSourceProbe",
                    "args": [legacy],
                }
            ]
        )[0]
        self.assertTrue(proto["ok"], proto)
        self.assertEqual(proto["result"], "user")

    def test_seen_count_increments_on_repeated_triggers_python_and_js(self) -> None:
        prompt = "wrong again, keep the original data table"
        # Python: suggested candidate increments on repeats, then approval keeps
        # counting repeated active triggers; dismissed rules never increment.
        for expected in (1, 2, 3):
            code, out, err = self.run_main(
                ["hook-user-prompt"],
                stdin=json.dumps({"cwd": str(self.project_a), "prompt": prompt}),
            )
            self.assertEqual(code, 0, err)
            rule = self.read_store()["rules"][0]
            self.assertEqual(rule["seen_count"], expected)
            if expected == 2:
                rule_id = rule["id"]
                code, _, err = self.run_main(
                    ["approve", rule_id, "--project", str(self.project_a)]
                )
                self.assertEqual(code, 0, err)
                approved = self.read_store()["rules"][0]
                self.assertEqual(approved["status"], "on")
                self.assertEqual(approved["seen_count"], 2)
                self.assertEqual(approved["source"], "hook-candidate")
        self.assertEqual(rule["status"], "on")

        dismissed_prompt = "redo, keep the dismissed evidence table"
        for _ in range(2):
            code, _, err = self.run_main(
                ["hook-user-prompt"],
                stdin=json.dumps({"cwd": str(self.project_a), "prompt": dismissed_prompt}),
            )
            self.assertEqual(code, 0, err)
        dismissed = next(
            r for r in self.read_store()["rules"] if r["status"] == "suggested"
        )
        code, _, err = self.run_main(
            ["dismiss", dismissed["id"], "--project", str(self.project_a)]
        )
        self.assertEqual(code, 0, err)
        before_dismissed = {
            r["id"]: dict(r) for r in self.read_store()["rules"]
        }
        code, out, err = self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps({"cwd": str(self.project_a), "prompt": dismissed_prompt}),
        )
        self.assertEqual(code, 0, err)
        after_rules = {
            r["id"]: r for r in self.read_store()["rules"]
        }
        self.assertEqual(
            after_rules[dismissed["id"]], before_dismissed[dismissed["id"]]
        )
        self.assertEqual(after_rules[dismissed["id"]]["status"], "dismissed")
        self.assertEqual(after_rules[dismissed["id"]]["seen_count"], 2)

        # JS parity: suggest twice -> suggested count 2; approve; suggest again
        # -> active count 3; repeated dismissed stays at its count.
        js_store = Path(self._temp.name) / "evidence-count-js" / "rules.json"
        config = {"rulesFile": str(js_store)}
        first = self.run_dsh_ops(
            [
                {"name": "suggestCandidate", "args": [config, prompt, str(self.project_a)]},
                {"name": "suggestCandidate", "args": [config, prompt, str(self.project_a)]},
            ]
        )
        for item in first:
            self.assertTrue(item["ok"], item)
        self.assertEqual(first[0]["result"]["action"], "created")
        self.assertEqual(first[1]["result"]["action"], "updated")
        self.assertEqual(first[1]["result"]["rule"]["seen_count"], 2)
        js_rule_id = first[1]["result"]["rule"]["id"]
        approved = self.run_dsh_ops(
            [
                {
                    "name": "approveRule",
                    "args": [config, js_rule_id, str(self.project_a)],
                },
                {
                    "name": "preStepSequence",
                    "args": [
                        [
                            {
                                "agent": {
                                    "session": {
                                        "id": "sess-active-count",
                                        "header": {"cwd": str(self.project_a)},
                                    }
                                },
                                "messages": [
                                    {
                                        "id": "msg-active-1",
                                        "role": "user",
                                        "content": prompt,
                                    }
                                ],
                            }
                        ],
                        config,
                    ],
                },
            ]
        )
        for item in approved:
            self.assertTrue(item["ok"], item)
        self.assertEqual(approved[0]["result"]["rule"]["seen_count"], 2)
        self.assertEqual(approved[0]["result"]["rule"]["source"], "hook-candidate")
        self.assertEqual(approved[1]["result"][0]["messages"], 1)
        js_active = next(
            r for r in json.loads(js_store.read_text(encoding="utf-8"))["rules"]
            if r["id"] == js_rule_id
        )
        self.assertEqual(js_active["seen_count"], 3)
        self.assertEqual(js_active["status"], "on")

        js_dismissed_prompt = "redo, keep the js dismissed evidence table"
        created = self.run_dsh_ops(
            [
                {
                    "name": "suggestCandidate",
                    "args": [config, js_dismissed_prompt, str(self.project_a)],
                }
            ]
        )[0]
        self.assertTrue(created["ok"], created)
        js_dismissed_id = created["result"]["rule"]["id"]
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(js_store)}
        ):
            RR.dismiss_rule(js_dismissed_id, str(self.project_a))
        before_js_dismissed = json.loads(js_store.read_text(encoding="utf-8"))
        suppressed = self.run_dsh_ops(
            [
                {
                    "name": "suggestCandidate",
                    "args": [config, js_dismissed_prompt, str(self.project_a)],
                }
            ]
        )[0]
        self.assertTrue(suppressed["ok"], suppressed)
        self.assertEqual(suppressed["result"]["action"], "suppressed")
        after_js_dismissed = json.loads(js_store.read_text(encoding="utf-8"))
        self.assertEqual(after_js_dismissed, before_js_dismissed)

    def test_injection_ordering_prefers_higher_seen_count_python_and_js(self) -> None:
        project_a = RR.project_identity(str(self.project_a.resolve()))
        rules = []
        counts = [4, 1, 5, 2, 3, 6]
        for index, count in enumerate(counts):
            rules.append(
                self.make_rule(
                    str(project_a["id"]),
                    project_a["name"],
                    f"rule-order-{index}",
                    f"preserve ordered detail {index}",
                    updated_at=f"2026-12-20T00:00:0{index}Z",
                    seen_count=count,
                )
            )
        self.write_rule_store(self.store_path, rules)
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            _, loaded, active, context = RR.build_context(str(self.project_a))
        self.assertEqual(loaded, RR.MAX_RESIDENT_RULES)
        self.assertEqual(active, 6)
        expected_order = [
            "preserve ordered detail 5",
            "preserve ordered detail 2",
        ]
        positions = [context.index(text) for text in expected_order]
        self.assertEqual(positions, sorted(positions))
        for index in (0, 1, 3, 4):
            self.assertNotIn(f"preserve ordered detail {index}", context)

        # JS buildContext matches selection and ordering exactly.
        js_store = Path(self._temp.name) / "evidence-order-js" / "rules.json"
        self.write_rule_store(js_store, rules)
        js_context = self.run_dsh_ops(
            [{"name": "buildContext", "args": [{"rulesFile": str(js_store)}, str(self.project_a)]}]
        )[0]
        self.assertTrue(js_context["ok"], js_context)
        js_positions = [js_context["result"].index(text) for text in expected_order]
        self.assertEqual(js_positions, sorted(js_positions))
        self.assertNotIn("preserve ordered detail 1", js_context["result"])
        self.assertEqual(
            js_context["result"].count("preserve ordered detail"),
            context.count("preserve ordered detail"),
        )
        js_pos_map = {
            text: js_context["result"].index(text) for text in expected_order
        }
        self.assertEqual([js_pos_map[text] for text in expected_order], sorted(js_pos_map.values()))

        # Relevant rules: equal text/score, higher seen_count ranks first.
        project_b = RR.project_identity(str(self.project_b.resolve()))
        relevant_rules = [
            self.make_rule(
                str(project_a["id"]),
                project_a["name"],
                "rule-rel-low",
                "keep the shared footer evidence",
                status="on",
                scope="global",
                updated_at="2026-12-20T00:00:00Z",
                seen_count=1,
            ),
            self.make_rule(
                str(project_b["id"]),
                project_b["name"],
                "rule-rel-high",
                "keep the shared footer evidence",
                status="on",
                scope="project",
                updated_at="2026-12-20T00:00:00Z",
                seen_count=5,
            ),
        ]
        self.write_rule_store(self.store_path, relevant_rules)
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            relevant = RR.find_relevant_rules(
                str(project_b["id"]), "keep the shared footer evidence", limit=2
            )
        self.assertEqual(
            [rule["id"] for rule in relevant],
            ["rule-rel-high", "rule-rel-low"],
        )
        js_rel_store = Path(self._temp.name) / "evidence-rel-js" / "rules.json"
        self.write_rule_store(js_rel_store, relevant_rules)
        js_relevant = self.run_dsh_ops(
            [
                {
                    "name": "relevantRules",
                    "args": [
                        {"rulesFile": str(js_rel_store)},
                        str(project_b["id"]),
                        "keep the shared footer evidence",
                    ],
                }
            ]
        )[0]
        self.assertTrue(js_relevant["ok"], js_relevant)
        self.assertEqual(
            [rule["id"] for rule in js_relevant["result"]],
            ["rule-rel-high", "rule-rel-low"],
        )
        self.assertEqual(
            [rule["seen_count"] for rule in js_relevant["result"]],
            [5, 1],
        )

    # --- evidence review fixes (H-1, H-2, M-1, M-2, M-3, L-1) ------------

    def test_active_rule_evidence_counts_on_surfaced_injection_without_candidate(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        prompt = "还是不对，导航栏颜色又错了"
        self.assertEqual(RR.extract_candidate_rule(prompt), "")
        old_time = "2020-01-01T00:00:00Z"
        self.write_rule_store(
            self.store_path,
            [
                self.make_rule(
                    str(project["id"]),
                    project["name"],
                    "rule-active-h1",
                    "不要改动导航栏颜色",
                    updated_at=old_time,
                    seen_count=1,
                    source="user",
                )
            ],
        )

        # Python user-prompt hook: active resident rule is counted on rework
        # without duplicating it in dynamic prompt text or emitting capture guidance.
        for expected in (2, 3):
            code, out, err = self.run_main(
                ["hook-user-prompt"],
                stdin=json.dumps(
                    {"cwd": str(self.project_a), "prompt": prompt},
                    ensure_ascii=False,
                ),
            )
            self.assertEqual(code, 0, err)
            self.assertEqual(out, "")
            stored = self.read_store()["rules"][0]
            self.assertEqual(stored["status"], "on")
            self.assertEqual(stored["seen_count"], expected)
            self.assertEqual(stored["source"], "user")
            self.assertNotEqual(stored["updated_at"], old_time)
        self.assertEqual(len(self.read_store()["rules"]), 1)

        # JS pre-step parity: same rule/prompt, two distinct user messages.
        js_store = Path(self._temp.name) / "h1-js" / "rules.json"
        self.write_rule_store(
            js_store,
            [
                self.make_rule(
                    str(project["id"]),
                    project["name"],
                    "rule-active-h1",
                    "不要改动导航栏颜色",
                    updated_at=old_time,
                    seen_count=1,
                    source="user",
                )
            ],
        )
        config = {"rulesFile": str(js_store)}
        payloads = [
            {
                "agent": {"session": {"id": "sess-h1", "header": {"cwd": str(self.project_a)}}},
                "messages": [{"id": f"msg-h1-{index}", "role": "user", "content": prompt}],
            }
            for index in (1, 2)
        ]
        js_results = self.run_dsh_ops(
            [{"name": "preStepSequence", "args": [payloads, config]}]
        )[0]
        self.assertTrue(js_results["ok"], js_results)
        for entry in js_results["result"]:
            self.assertEqual(entry["messages"], 0)
        js_stored = json.loads(js_store.read_text(encoding="utf-8"))["rules"][0]
        self.assertEqual(js_stored["seen_count"], 3)
        self.assertEqual(js_stored["source"], "user")
        self.assertNotEqual(js_stored["updated_at"], old_time)
        self.assertEqual(len(json.loads(js_store.read_text(encoding="utf-8"))["rules"]), 1)

    def test_dsh_pre_step_counts_new_same_prompt_message_and_python_parity(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        prompt = "wrong again, keep the original data table"
        old_time = "2020-01-01T00:00:00Z"

        # Python hook counts the same active rule on every new rework prompt
        # without duplicating the already-resident rule in dynamic text.
        self.write_rule_store(
            self.store_path,
            [
                self.make_rule(
                    str(project["id"]),
                    project["name"],
                    "rule-active-h2",
                    "keep the original data table",
                    updated_at=old_time,
                    seen_count=1,
                )
            ],
        )
        for expected in (2, 3):
            code, out, err = self.run_main(
                ["hook-user-prompt"],
                stdin=json.dumps(
                    {"cwd": str(self.project_a), "prompt": prompt},
                    ensure_ascii=False,
                ),
            )
            self.assertEqual(code, 0, err)
            self.assertEqual(out, "")
            stored = self.read_store()["rules"][0]
            self.assertEqual(stored["seen_count"], expected)
            self.assertNotEqual(stored["updated_at"], old_time)

        # DSH pre-step: same turn re-entry dedupes, a new user message with the
        # exact same text is processed and increments evidence.
        js_store = Path(self._temp.name) / "h2-js" / "rules.json"
        rule = self.make_rule(
            str(project["id"]),
            project["name"],
            "rule-active-h2",
            "keep the original data table",
            updated_at=old_time,
            seen_count=1,
        )
        self.write_rule_store(js_store, [rule])
        config = {"rulesFile": str(js_store)}
        session = {"id": "sess-h2", "header": {"cwd": str(self.project_a)}}

        def msg(msg_id: str) -> dict:
            return {"id": msg_id, "role": "user", "content": prompt}

        payload_first = {
            "agent": {"session": session},
            "messages": [msg("msg-h2-1")],
        }
        payload_second = {
            "agent": {"session": session},
            "messages": [
                msg("msg-h2-1"),
                {"role": "assistant", "content": "done"},
                msg("msg-h2-2"),
            ],
        }
        payload_third = {
            "agent": {"session": session},
            "messages": [
                msg("msg-h2-1"),
                {"role": "assistant", "content": "done"},
                msg("msg-h2-2"),
                {"role": "assistant", "content": "done again"},
                msg("msg-h2-3"),
            ],
        }
        results = self.run_dsh_ops(
            [
                {
                    "name": "preStepSequence",
                    "args": [
                        [payload_first, payload_first, payload_second, payload_second, payload_third],
                        config,
                    ],
                }
            ]
        )[0]
        self.assertTrue(results["ok"], results)
        entries = results["result"]
        self.assertEqual([e["messages"] for e in entries], [0, 0, 0, 0, 0])
        stored = json.loads(js_store.read_text(encoding="utf-8"))["rules"][0]
        self.assertEqual(stored["seen_count"], 4)
        self.assertNotEqual(stored["updated_at"], old_time)

        # Without message ids, a new appended user message changes the index
        # and is still processed, while same-turn re-entry dedupes.
        js_store_no_id = Path(self._temp.name) / "h2-js-noid" / "rules.json"
        self.write_rule_store(js_store_no_id, [rule])
        config_no_id = {"rulesFile": str(js_store_no_id)}
        no_id_first = {
            "agent": {"session": {"id": "sess-h2-noid", "header": {"cwd": str(self.project_a)}}},
            "messages": [{"role": "user", "content": prompt}],
        }
        no_id_second = {
            "agent": {"session": {"id": "sess-h2-noid", "header": {"cwd": str(self.project_a)}}},
            "messages": [
                {"role": "user", "content": prompt},
                {"role": "assistant", "content": "done"},
                {"role": "user", "content": prompt},
            ],
        }
        no_id_results = self.run_dsh_ops(
            [
                {
                    "name": "preStepSequence",
                    "args": [
                        [no_id_first, no_id_first, no_id_second],
                        config_no_id,
                    ],
                }
            ]
        )[0]
        self.assertTrue(no_id_results["ok"], no_id_results)
        self.assertEqual(
            [e["messages"] for e in no_id_results["result"]], [0, 0, 0]
        )
        stored_no_id = json.loads(js_store_no_id.read_text(encoding="utf-8"))["rules"][0]
        self.assertEqual(stored_no_id["seen_count"], 3)

    def test_source_normalization_legacy_hook_and_public_store_parity(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        legacy = {
            "id": "rule-hook-origin",
            "project_id": str(project["id"]),
            "project_name": project["name"],
            "when": "",
            "then": "keep the legacy hook origin rule",
            "status": "on",
            "scope": "project",
            "created_at": "2026-12-20T00:00:00Z",
            "updated_at": "2026-12-20T00:00:00Z",
            "origin": "hook",
            "seen_count": 1,
        }
        self.write_rule_store(self.store_path, [legacy])
        before = self.store_path.read_bytes()
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            py_public = RR.list_rules(str(self.project_a))["rules"][0]
            py_expected = RR._public_rule(legacy)
        self.assertEqual(py_public["source"], "hook-candidate")
        self.assertEqual(py_public["origin"], "hook-candidate")
        self.assertEqual(py_expected["source"], py_public["source"])
        self.assertEqual(self.store_path.read_bytes(), before)

        # JS public output and read paths agree and leave bytes untouched.
        config = {"rulesFile": str(self.store_path)}
        js_results = self.run_dsh_ops(
            [
                {"name": "readStore", "args": [str(self.store_path)]},
                {"name": "publicRule", "args": [legacy]},
                {
                    "name": "relevantRules",
                    "args": [
                        config,
                        str(project["id"]),
                        "keep the legacy hook origin rule",
                    ],
                },
            ],
            extra_env={"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)},
        )
        for item in js_results:
            self.assertTrue(item["ok"], item)
        self.assertEqual(js_results[1]["result"]["source"], "hook-candidate")
        self.assertEqual(js_results[1]["result"]["origin"], "hook-candidate")
        js_relevant = js_results[2]["result"]
        self.assertEqual(len(js_relevant), 1)
        self.assertEqual(js_relevant[0]["source"], "hook-candidate")
        self.assertEqual(js_relevant[0]["origin"], "hook-candidate")
        self.assertEqual(self.store_path.read_bytes(), before)

        # Invalid source values never leak into public output and fall back to
        # a valid legacy origin, then to user, identically on both sides.
        cases = [
            ({"source": "bogus", "origin": "hook-candidate"}, "hook-candidate"),
            ({"source": "bogus", "origin": "hook"}, "hook-candidate"),
            ({"source": "bogus"}, "user"),
            ({"origin": "hook"}, "hook-candidate"),
            ({"source": "User"}, "user"),
            ({"source": " HOOK-CANDIDATE "}, "hook-candidate"),
            ({"source": "hook"}, "hook-candidate"),
        ]
        js_cases = self.run_dsh_ops(
            [{"name": "ruleSource", "args": [rule]} for rule, _ in cases]
        )
        self.assertEqual(
            [item["result"] for item in js_cases],
            [expected for _, expected in cases],
        )
        for rule, expected in cases:
            self.assertEqual(RR._rule_source(rule), expected, rule)
            merged = {**legacy, **rule}
            if "origin" not in rule:
                merged.pop("origin", None)
            public = RR._public_rule(merged)
            self.assertEqual(public["source"], expected, rule)
            self.assertEqual(public["origin"], expected, rule)

    def test_dismissed_rule_does_not_block_global_active_rule_evidence(self) -> None:
        project_a = RR.project_identity(str(self.project_a.resolve()))
        project_b = RR.project_identity(str(self.project_b.resolve()))
        dismissed = self.make_rule(
            str(project_a["id"]),
            project_a["name"],
            "rule-dismissed-m2",
            "keep shared footer",
            status="dismissed",
            updated_at="2026-12-20T00:00:00Z",
            seen_count=2,
        )
        active_global = self.make_rule(
            str(project_b["id"]),
            project_b["name"],
            "rule-global-m2",
            "keep shared footer",
            status="on",
            scope="global",
            updated_at="2026-12-20T00:00:00Z",
            seen_count=4,
        )
        self.write_rule_store(self.store_path, [dismissed, active_global])
        prompt = "wrong again, keep shared footer"
        code, out, err = self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps(
                {"cwd": str(self.project_a), "prompt": prompt},
                ensure_ascii=False,
            ),
        )
        self.assertEqual(code, 0, err)
        context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("keep shared footer", context)
        stored = {r["id"]: r for r in self.read_store()["rules"]}
        self.assertEqual(stored["rule-global-m2"]["seen_count"], 5)
        self.assertEqual(stored["rule-dismissed-m2"]["seen_count"], 2)
        self.assertEqual(stored["rule-dismissed-m2"]["status"], "dismissed")

        js_store = Path(self._temp.name) / "m2-js" / "rules.json"
        self.write_rule_store(js_store, [dismissed, active_global])
        config = {"rulesFile": str(js_store)}
        payload = {
            "agent": {"session": {"id": "sess-m2", "header": {"cwd": str(self.project_a)}}},
            "messages": [{"id": "msg-m2-1", "role": "user", "content": prompt}],
        }
        js_result = self.run_dsh_ops(
            [{"name": "preStepSequence", "args": [[payload], config]}]
        )[0]
        self.assertTrue(js_result["ok"], js_result)
        self.assertEqual(js_result["result"][0]["messages"], 1)
        self.assertIn("keep shared footer", js_result["result"][0]["text"])
        js_stored = {r["id"]: r for r in json.loads(js_store.read_text(encoding="utf-8"))["rules"]}
        self.assertEqual(js_stored["rule-global-m2"]["seen_count"], 5)
        self.assertEqual(js_stored["rule-dismissed-m2"]["seen_count"], 2)
        self.assertEqual(js_stored["rule-dismissed-m2"]["status"], "dismissed")

    def test_seen_count_store_numeric_formats_match_python_and_js(self) -> None:
        values = [
            "３",
            "１２",
            "٣",
            "9007199254740993",
            "1_0",
            " +4_0 ",
            "-0",
            "0",
            0,
            0.9,
            -0.5,
            1e20,
            9007199254740991,
            9007199254740993,
            2.5,
        ]
        js_values = self.run_dsh_ops(
            [{"name": "seenCountOf", "args": [{"seen_count": value}]} for value in values]
        )
        for value, item in zip(values, js_values):
            self.assertTrue(item["ok"], item)
            self.assertEqual(RR._seen_count(value), item["result"], repr(value))
        self.assertEqual(RR._seen_count("9007199254740991"), 9007199254740991)
        self.assertEqual(RR._seen_count("9007199254740993"), 1)
        self.assertEqual(RR._seen_count("３"), 1)

        project = RR.project_identity(str(self.project_a.resolve()))
        cases = [
            ("2.0", 2),
            ("1e1", 10),
            ("9007199254740993", 1),
            ("9007199254740991", 9007199254740991),
            ('"３"', 1),
            ('"5"', 5),
            ("2.5", 2),
            ("1e400", 1),
            ("{}", 1),
        ]
        for index, (literal, expected) in enumerate(cases):
            rule = self.make_rule(
                str(project["id"]),
                project["name"],
                f"rule-seen-format-{index}",
                "keep seen format rule evidence",
                updated_at="2026-12-20T00:00:00Z",
            )
            raw = json.dumps({"version": 1, "rules": [rule]}, ensure_ascii=False)
            raw = raw.replace('"seen_count": 1', f'"seen_count": {literal}', 1)
            store = Path(self._temp.name) / f"seen-format-{index}" / "rules.json"
            store.parent.mkdir(parents=True)
            store.write_text(raw, encoding="utf-8")
            with mock.patch.dict(
                os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(store)}
            ):
                py_list = RR.list_rules(str(self.project_a))["rules"]
                self.assertEqual(len(py_list), 1)
                self.assertEqual(py_list[0]["seen_count"], expected, literal)
                _, loaded, _, context = RR.build_context(str(self.project_a))
                self.assertEqual(loaded, 1, literal)
                self.assertIn("keep seen format rule evidence", context)
            config = {"rulesFile": str(store)}
            js_result = self.run_dsh_ops(
                [
                    {"name": "readStore", "args": [str(store)]},
                    {"name": "buildContext", "args": [config, str(self.project_a)]},
                    {
                        "name": "relevantRules",
                        "args": [
                            config,
                            str(project["id"]),
                            "keep seen format rule evidence",
                        ],
                    },
                ],
                extra_env={"PRESSURE_REPAIR_RULES_FILE": str(store)},
            )
            for item in js_result:
                self.assertTrue(item["ok"], (literal, item))
            self.assertIn("keep seen format rule evidence", js_result[1]["result"])
            self.assertEqual(len(js_result[2]["result"]), 1, literal)
            self.assertEqual(js_result[2]["result"][0]["seen_count"], expected, literal)

        # Python trigger writes normalize 2.0 to an integer increment that JS
        # can still read and rank.
        float_store = Path(self._temp.name) / "seen-format-write" / "rules.json"
        float_store.parent.mkdir(parents=True)
        rule = self.make_rule(
            str(project["id"]),
            project["name"],
            "rule-seen-float-write",
            "keep seen format rule evidence",
            updated_at="2026-12-20T00:00:00Z",
        )
        raw = json.dumps({"version": 1, "rules": [rule]}, ensure_ascii=False).replace(
            '"seen_count": 1', '"seen_count": 2.0', 1
        )
        float_store.write_text(raw, encoding="utf-8")
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(float_store)}
        ):
            code, out, err = self.run_main(
                ["hook-user-prompt"],
                stdin=json.dumps(
                    {
                        "cwd": str(self.project_a),
                        "prompt": "wrong again, keep seen format rule evidence",
                    },
                    ensure_ascii=False,
                ),
            )
            self.assertEqual(code, 0, err)
        rewritten = float_store.read_text(encoding="utf-8")
        self.assertIn('"seen_count": 3', rewritten)
        self.assertNotIn('"seen_count": 3.0', rewritten)
        js_after = self.run_dsh_ops(
            [
                {"name": "readStore", "args": [str(float_store)]},
                {
                    "name": "relevantRules",
                    "args": [
                        {"rulesFile": str(float_store)},
                        str(project["id"]),
                        "keep seen format rule evidence",
                    ],
                },
            ]
        )
        for item in js_after:
            self.assertTrue(item["ok"], item)
        self.assertEqual(js_after[1]["result"][0]["seen_count"], 3)

    # --- evidence re-review fixes (N-1, N-2, N-3) ------------------------

    def _raw_rule_with_seen_literal(self, rule: dict, literal: str) -> str:
        clone = dict(rule)
        clone["seen_count"] = "__SEEN_LITERAL__"
        text = json.dumps(clone, ensure_ascii=False)
        return text.replace('"__SEEN_LITERAL__"', literal, 1)

    def test_write_store_sanitizes_seen_count_for_untouched_rules(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        project_arg = str(self.project_a)
        prompt = "wrong again, keep target evidence rule"

        def build_store(path: Path, *, include_target: bool = True) -> list[str]:
            rules = []
            if include_target:
                rules.append(
                    self._raw_rule_with_seen_literal(
                        self.make_rule(
                            str(project["id"]),
                            project["name"],
                            "rule-n1-target",
                            "keep target evidence rule",
                            status="on",
                            updated_at="2026-12-20T00:00:00Z",
                        ),
                        "1",
                    )
                )
            rules.append(
                self._raw_rule_with_seen_literal(
                    self.make_rule(
                        str(project["id"]),
                        project["name"],
                        "rule-n1-off-inf",
                        "keep off untouched rule",
                        status="off",
                        updated_at="2026-12-20T00:00:00Z",
                    ),
                    "1e400",
                )
            )
            rules.append(
                self._raw_rule_with_seen_literal(
                    self.make_rule(
                        str(project["id"]),
                        project["name"],
                        "rule-n1-dismissed-neginf",
                        "keep dismissed untouched rule",
                        status="dismissed",
                        updated_at="2026-12-20T00:00:00Z",
                    ),
                    "-1e400",
                )
            )
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                '{"version": 1, "rules": [' + ", ".join(rules) + "]}\n",
                encoding="utf-8",
            )
            return ["rule-n1-target", "rule-n1-off-inf", "rule-n1-dismissed-neginf"]

        def assert_safe_roundtrip(
            path: Path, *, expected_target: int | None = None, require_context: bool = True
        ) -> dict:
            raw = path.read_text(encoding="utf-8")
            self.assertNotIn("Infinity", raw)
            self.assertNotIn("NaN", raw)
            self.assertNotIn(": null", raw)
            py_store = RR._read_store(path)
            js_read = self.run_dsh_ops(
                [
                    {"name": "readStore", "args": [str(path)]},
                    {"name": "buildContext", "args": [{"rulesFile": str(path)}, project_arg]},
                ]
            )
            for item in js_read:
                self.assertTrue(item["ok"], item)
            by_id = {rule["id"]: rule for rule in py_store["rules"]}
            js_by_id = {rule["id"]: rule for rule in js_read[0]["result"]["rules"]}
            self.assertEqual(set(by_id), set(js_by_id))
            for rule_id, rule in by_id.items():
                self.assertIsInstance(rule["seen_count"], int, rule_id)
                self.assertGreaterEqual(rule["seen_count"], 1, rule_id)
                self.assertIsInstance(js_by_id[rule_id]["seen_count"], int, rule_id)
                self.assertGreaterEqual(js_by_id[rule_id]["seen_count"], 1, rule_id)
                self.assertEqual(rule["seen_count"], js_by_id[rule_id]["seen_count"], rule_id)
            self.assertEqual(by_id["rule-n1-off-inf"]["seen_count"], 1)
            self.assertEqual(by_id["rule-n1-dismissed-neginf"]["seen_count"], 1)
            if expected_target is not None:
                self.assertEqual(by_id["rule-n1-target"]["seen_count"], expected_target)
            if require_context:
                self.assertIn("keep target evidence rule", js_read[1]["result"])
            else:
                self.assertNotIn("keep target evidence rule", js_read[1]["result"])
            return by_id

        # Python explicit add writes a new rule while normalizing untouched
        # 1e400 / -1e400 seen_count values to safe integers.
        add_store = Path(self._temp.name) / "n1-add" / "rules.json"
        build_store(add_store, include_target=True)
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(add_store)}
        ):
            code, out, err = self.run_main(
                ["add", "--then", "new explicit n1 rule", "--project", project_arg]
            )
            self.assertEqual(code, 0, err)
        after_add = assert_safe_roundtrip(add_store)
        self.assertEqual(
            {r["then"] for r in after_add.values()},
            {
                "keep target evidence rule",
                "keep off untouched rule",
                "keep dismissed untouched rule",
                "new explicit n1 rule",
            },
        )
        self.assertEqual(after_add["rule-n1-off-inf"]["status"], "off")

        # Python hook trigger writes an active-rule increment; untouched rules
        # with overflowing literals stay readable to both hosts.
        hook_store = Path(self._temp.name) / "n1-hook" / "rules.json"
        build_store(hook_store)
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(hook_store)}
        ):
            code, out, err = self.run_main(
                ["hook-user-prompt"],
                stdin=json.dumps(
                    {"cwd": project_arg, "prompt": prompt}, ensure_ascii=False
                ),
            )
            self.assertEqual(code, 0, err)
            self.assertEqual(out, "")
        after_hook = assert_safe_roundtrip(hook_store, expected_target=2)
        self.assertEqual(after_hook["rule-n1-off-inf"]["seen_count"], 1)
        self.assertEqual(after_hook["rule-n1-dismissed-neginf"]["seen_count"], 1)

        # Python change_status path also normalizes untouched rules.
        status_store = Path(self._temp.name) / "n1-status" / "rules.json"
        build_store(status_store)
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(status_store)}
        ):
            code, out, err = self.run_main(
                ["disable", "rule-n1-target", "--project", project_arg]
            )
            self.assertEqual(code, 0, err)
        after_status = assert_safe_roundtrip(status_store, require_context=False)
        self.assertEqual(after_status["rule-n1-target"]["status"], "off")
        self.assertEqual(after_status["rule-n1-off-inf"]["seen_count"], 1)

        # JS suggestCandidate writes a new candidate without turning untouched
        # 1e400 into null, and Python can still read the resulting store.
        js_store = Path(self._temp.name) / "n1-js-suggest" / "rules.json"
        build_store(js_store)
        js_suggest = self.run_dsh_ops(
            [
                {
                    "name": "suggestCandidate",
                    "args": [
                        {"rulesFile": str(js_store)},
                        "preserve a fresh js candidate",
                        project_arg,
                    ],
                }
            ],
            extra_env={"PRESSURE_REPAIR_RULES_FILE": str(js_store)},
        )[0]
        self.assertTrue(js_suggest["ok"], js_suggest)
        after_js_suggest = assert_safe_roundtrip(js_store, expected_target=1)
        self.assertEqual(after_js_suggest["rule-n1-off-inf"]["seen_count"], 1)
        self.assertEqual(after_js_suggest["rule-n1-dismissed-neginf"]["seen_count"], 1)

        # JS real pre-step path increments the target while untouched rules keep
        # safe integer seen_count values and both hosts re-read successfully.
        js_store2 = Path(self._temp.name) / "n1-js-prestep" / "rules.json"
        build_store(js_store2)
        payload = {
            "agent": {"session": {"id": "sess-n1", "header": {"cwd": project_arg}}},
            "messages": [{"id": "msg-n1-1", "role": "user", "content": prompt}],
        }
        js_step = self.run_dsh_ops(
            [
                {
                    "name": "preStepSequence",
                    "args": [[payload], {"rulesFile": str(js_store2)}],
                }
            ],
            extra_env={"PRESSURE_REPAIR_RULES_FILE": str(js_store2)},
        )[0]
        self.assertTrue(js_step["ok"], js_step)
        self.assertEqual(js_step["result"][0]["messages"], 0)
        after_js_step = assert_safe_roundtrip(js_store2, expected_target=2)
        self.assertEqual(after_js_step["rule-n1-off-inf"]["seen_count"], 1)
        self.assertEqual(after_js_step["rule-n1-dismissed-neginf"]["seen_count"], 1)

    def test_source_normalization_unicode_trim_and_casefold_parity(self) -> None:
        cases = [
            ({"source": "uſer", "origin": "hook-candidate"}, "user"),
            ({"source": "\ufeffhook-candidate", "origin": "user"}, "user"),
            ({"source": "\u001chook-candidate", "origin": "user"}, "hook-candidate"),
            ({"source": "\u3000HOOK-CANDIDATE\u3000", "origin": "user"}, "hook-candidate"),
            ({"source": "\u2003user\u2003", "origin": "hook-candidate"}, "user"),
            ({"source": "\u00a0hook\u00a0"}, "hook-candidate"),
            ({"source": "\u0085USER\u0085"}, "user"),
        ]
        base = {
            "id": "rule-n2",
            "project_id": "proj-n2",
            "project_name": "project-n2",
            "when": "",
            "then": "keep n2 source",
            "status": "on",
            "scope": "project",
            "created_at": "2026-12-20T00:00:00Z",
            "updated_at": "2026-12-20T00:00:00Z",
            "seen_count": 1,
        }
        js_results = self.run_dsh_ops(
            [
                {"name": "ruleSource", "args": [rule]}
                for rule, _ in cases
            ]
            + [
                {"name": "publicRule", "args": [{**base, **rule}]}
                for rule, _ in cases
            ]
        )
        for index, (rule, expected) in enumerate(cases):
            js_source = js_results[index]
            self.assertTrue(js_source["ok"], js_source)
            self.assertEqual(js_source["result"], expected, rule)
            self.assertEqual(RR._rule_source(rule), expected, rule)
            public = RR._public_rule({**base, **rule})
            self.assertEqual(public["source"], expected, rule)
            self.assertEqual(public["origin"], expected, rule)
            js_public = js_results[len(cases) + index]
            self.assertTrue(js_public["ok"], js_public)
            self.assertEqual(js_public["result"]["source"], expected, rule)
            self.assertEqual(js_public["result"]["origin"], expected, rule)

    def test_dsh_pre_step_empty_message_id_falls_back_to_index(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        project_arg = str(self.project_a)
        prompt = "wrong again, keep empty id rule layout"
        store = Path(self._temp.name) / "n3-js" / "rules.json"
        self.write_rule_store(
            store,
            [
                self.make_rule(
                    str(project["id"]),
                    project["name"],
                    "rule-n3-active",
                    "keep empty id rule layout",
                    updated_at="2026-12-20T00:00:00Z",
                    seen_count=1,
                )
            ],
        )
        config = {"rulesFile": str(store)}
        session = {"id": "sess-n3", "header": {"cwd": project_arg}}
        empty_msg = {"id": "", "role": "user", "content": prompt}
        payload_first = {
            "agent": {"session": session},
            "messages": [dict(empty_msg)],
        }
        payload_second = {
            "agent": {"session": session},
            "messages": [
                dict(empty_msg),
                {"role": "assistant", "content": "done"},
                dict(empty_msg),
            ],
        }
        results = self.run_dsh_ops(
            [
                {
                    "name": "preStepSequence",
                    "args": [
                        [payload_first, payload_first, payload_second],
                        config,
                    ],
                }
            ],
            extra_env={"PRESSURE_REPAIR_RULES_FILE": str(store)},
        )[0]
        self.assertTrue(results["ok"], results)
        entries = results["result"]
        self.assertEqual([entry["messages"] for entry in entries], [0, 0, 0])
        stored = json.loads(store.read_text(encoding="utf-8"))["rules"][0]
        self.assertEqual(stored["seen_count"], 3)
        self.assertEqual(stored["status"], "on")

    # --- sync: managed-block projection (0.8.5) -----------------------------

    def test_sync_projects_approved_rules_into_managed_block_and_is_idempotent(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        self.write_rule_store(
            self.store_path,
            [
                self.make_rule(
                    str(project["id"]), project["name"], "rule-sync-on",
                    "keep the approved table", seen_count=2,
                ),
                self.make_rule(
                    str(project["id"]), project["name"], "rule-sync-global",
                    "keep the global checklist", scope="global",
                ),
                self.make_rule(
                    str(project["id"]), project["name"], "rule-sync-off",
                    "keep the disabled rule", status="off",
                ),
                self.make_rule(
                    str(project["id"]), project["name"], "rule-sync-suggested",
                    "keep the suggested rule", status="suggested",
                ),
                self.make_rule(
                    str(project["id"]), project["name"], "rule-sync-dismissed",
                    "keep the dismissed rule", status="dismissed",
                ),
            ],
        )
        target = self.project_a / "CLAUDE.md"
        target.write_text("# Alpha project\n\nExisting notes.\n", encoding="utf-8")

        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertEqual(report["count"], 2)
        self.assertEqual(len(report["sha256"]), 8)
        self.assertEqual(report["targets"][0]["status"], "written")
        text = target.read_text(encoding="utf-8")
        self.assertIn("# Alpha project", text)
        self.assertIn("Existing notes.", text)
        self.assertIn(
            f"<!-- pressure-repair:start count=2 sha256={report['sha256']} -->", text
        )
        self.assertIn("<!-- pressure-repair:end -->", text)
        self.assertIn("- keep the approved table", text)
        self.assertIn("- keep the global checklist", text)
        self.assertNotIn("keep the disabled rule", text)
        self.assertNotIn("keep the suggested rule", text)
        self.assertNotIn("keep the dismissed rule", text)
        lines = text.splitlines()
        start = next(
            i for i, line in enumerate(lines)
            if line.startswith("<!-- pressure-repair:start")
        )
        end = next(
            i for i, line in enumerate(lines)
            if line.strip() == "<!-- pressure-repair:end -->"
        )
        body = "\n".join(lines[start + 1:end]) + "\n"
        self.assertEqual(
            hashlib.sha256(body.encode("utf-8")).hexdigest()[:8], report["sha256"]
        )

        # Idempotent rerun: unchanged and zero write.
        before = target.read_bytes()
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["targets"][0]["status"], "unchanged")
        self.assertEqual(target.read_bytes(), before)

        # A new approved rule replaces the block in place.
        self.run_main(
            ["add", "--then", "keep the new release note", "--project", str(self.project_a)]
        )
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertEqual(report["targets"][0]["status"], "written")
        self.assertEqual(report["count"], 3)
        text = target.read_text(encoding="utf-8")
        self.assertIn("keep the new release note", text)
        self.assertIn("# Alpha project", text)

    def test_sync_corrupt_markers_abort_with_line_number_and_no_write(self) -> None:
        target = self.project_a / "CLAUDE.md"
        start_only = "line1\n<!-- pressure-repair:start count=1 sha256=abcd1234 -->\n- old\n"
        target.write_text(start_only, encoding="utf-8")
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 1)
        error = json.loads(err)["error"]
        self.assertIn("line 2", error)
        self.assertIn("no matching end marker", error)
        self.assertEqual(target.read_text(encoding="utf-8"), start_only)

        duplicate = (
            "<!-- pressure-repair:start count=1 sha256=abcd1234 -->\n"
            "<!-- pressure-repair:start count=1 sha256=abcd1234 -->\n"
            "<!-- pressure-repair:end -->\n"
        )
        target.write_text(duplicate, encoding="utf-8")
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 1)
        error = json.loads(err)["error"]
        self.assertIn("duplicate start marker at line 2", error)
        self.assertEqual(target.read_text(encoding="utf-8"), duplicate)

        end_only = "text\n<!-- pressure-repair:end -->\n"
        target.write_text(end_only, encoding="utf-8")
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 1)
        self.assertIn("line 2", json.loads(err)["error"])
        self.assertEqual(target.read_text(encoding="utf-8"), end_only)

    def test_sync_redacts_credentials_and_privacy_without_echoing_secrets(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        github = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
        api_key = "sk-" + "abcdefghijklmnopqrstuvwx1234"
        aws = "AKIA" + "ABCDEFGHIJKLMNOP"
        jwt = (
            "eyJhbGciOiJIUzI1NiJ9."
            "eyJzdWIiOiIxMjM0NTY3ODkwIn0."
            "dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"
        )
        slack = "xoxb-123456789012-abcdefghijkl"
        pem_body = "MIIEpAIBAAKCAQEA7OldPublicPemBody0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        pem = (
            "-----BEGIN RSA PRIVATE KEY-----\n"
            + pem_body
            + "\n-----END RSA PRIVATE KEY-----"
        )
        then = (
            f"use {github} and {api_key} and {aws} and {jwt} and {slack} and {pem} "
            "for alice@example.com at /home/alice/proj and 10.1.2.3"
        )
        self.write_rule_store(
            self.store_path,
            [
                self.make_rule(
                    str(project["id"]), project["name"], "rule-sync-secret", then
                ),
            ],
        )
        target = self.project_a / "CLAUDE.md"
        target.write_text("# notes\n", encoding="utf-8")
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        kinds = {warning["kind"] for warning in report["warnings"]}
        for kind in (
            "github-token", "api-key", "aws-key", "jwt", "slack-token",
            "private-key", "email", "home-path", "ipv4",
        ):
            self.assertIn(kind, kinds)
        text = target.read_text(encoding="utf-8")
        for raw in (github, api_key, aws, jwt, slack, pem, pem_body, "alice@example.com",
                    "/home/alice", "10.1.2.3"):
            self.assertNotIn(raw, text)
            self.assertNotIn(raw, out)
        for placeholder in (
            "[REDACTED:GITHUB_TOKEN]", "[REDACTED:API_KEY]", "[REDACTED:AWS_KEY]",
            "[REDACTED:JWT]", "[REDACTED:SLACK_TOKEN]", "[REDACTED:PRIVATE_KEY]",
            "[REDACTED:EMAIL]", "[REDACTED:HOME_PATH]", "[REDACTED:IPV4]",
        ):
            self.assertIn(placeholder, text)

    def test_sync_global_projection_project_only_and_supersedes(self) -> None:
        project_a = RR.project_identity(str(self.project_a.resolve()))
        project_b = RR.project_identity(str(self.project_b.resolve()))
        self.write_rule_store(
            self.store_path,
            [
                self.make_rule(
                    str(project_a["id"]), project_a["name"], "rule-a-only",
                    "keep the alpha private note",
                ),
                self.make_rule(
                    str(project_a["id"]), project_a["name"], "rule-a-global",
                    "keep the shared global banner", scope="global",
                ),
                self.make_rule(
                    str(project_b["id"]), project_b["name"], "rule-b-only",
                    "keep the beta private note",
                ),
                self.make_rule(
                    str(project_b["id"]), project_b["name"], "rule-b-old",
                    "keep the old beta footer",
                ),
                self.make_rule(
                    str(project_b["id"]), project_b["name"], "rule-b-new",
                    "keep the new beta footer", supersedes="rule-b-old",
                ),
            ],
        )
        target = self.project_b / "CLAUDE.md"
        target.write_text("# beta\n", encoding="utf-8")
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_b), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        text = target.read_text(encoding="utf-8")
        self.assertIn("keep the shared global banner", text)
        self.assertIn("keep the beta private note", text)
        self.assertIn("keep the new beta footer", text)
        self.assertNotIn("keep the alpha private note", text)
        self.assertNotIn("keep the old beta footer", text)

        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_b), "--target", "CLAUDE.md",
             "--project-only"]
        )
        self.assertEqual(code, 0, err)
        text = target.read_text(encoding="utf-8")
        self.assertNotIn("keep the shared global banner", text)
        self.assertIn("keep the beta private note", text)

    def test_sync_dry_run_and_target_creation(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        self.write_rule_store(
            self.store_path,
            [
                self.make_rule(
                    str(project["id"]), project["name"], "rule-sync-dry",
                    "keep the dry run rule",
                ),
            ],
        )
        code, out, err = self.run_main(["sync", "--project", str(self.project_a)])
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertEqual({t["status"] for t in report["targets"]}, {"skipped"})
        self.assertFalse((self.project_a / "CLAUDE.md").exists())

        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md",
             "--dry-run"]
        )
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertTrue(report["dry_run"])
        self.assertEqual(report["targets"][0]["status"], "would-create")
        self.assertIn("keep the dry run rule", report["targets"][0]["diff"])
        self.assertFalse((self.project_a / "CLAUDE.md").exists())

        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["targets"][0]["status"], "created")
        self.assertTrue((self.project_a / "CLAUDE.md").exists())

        code, out, err = self.run_main(["sync", "--project", str(self.project_a)])
        self.assertEqual(code, 0, err)
        statuses = {t["target"]: t["status"] for t in json.loads(out)["targets"]}
        self.assertEqual(statuses["CLAUDE.md"], "unchanged")
        self.assertEqual(statuses["AGENTS.md"], "skipped")

    def test_sync_hit_priority_tags_file_globs_and_cap(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        rules = [
            self.make_rule(
                str(project["id"]), project["name"], f"rule-cap-{index}",
                f"keep the shared detail {index}", seen_count=index + 1,
            )
            for index in range(6)
        ] + [
            self.make_rule(
                str(project["id"]), project["name"], "rule-cap-hit-tag",
                "keep the tagged detail", seen_count=1, tags=["writing"],
            ),
            self.make_rule(
                str(project["id"]), project["name"], "rule-cap-hit-glob",
                "keep the glob detail", seen_count=1, file_globs=["docs/*.md"],
            ),
        ]
        self.write_rule_store(self.store_path, rules)
        selected = RR.select_sync_rules(
            str(self.project_a), tags=["writing"], files=["docs/guide.md"]
        )
        ids = [rule["id"] for rule in selected]
        self.assertEqual(len(ids), RR.MAX_SYNC_RULES)
        self.assertEqual(set(ids[:2]), {"rule-cap-hit-tag", "rule-cap-hit-glob"})
        plain = [rule["id"] for rule in RR.select_sync_rules(str(self.project_a))]
        self.assertEqual(len(plain), RR.MAX_SYNC_RULES)
        self.assertNotIn("rule-cap-0", plain)

    def test_sync_optional_fields_defaults_parity_and_trigger_timestamps(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        legacy = self.make_rule(
            str(project["id"]), project["name"], "rule-opt-legacy",
            "keep the legacy option",
        )
        self.write_rule_store(self.store_path, [legacy])
        public = RR._public_rule(legacy)
        self.assertEqual(public["tags"], [])
        self.assertEqual(public["file_globs"], [])
        self.assertIsNone(public["supersedes"])
        self.assertIsNone(public["last_triggered_at"])

        code, out, err = self.run_main(
            [
                "add", "--then", "keep the tagged new rule",
                "--project", str(self.project_a),
                "--tag", "writing", "--tag", "docs",
                "--file-glob", "*.md",
                "--supersedes", "rule-opt-legacy",
            ]
        )
        self.assertEqual(code, 0, err)
        added = json.loads(out)["rule"]
        self.assertEqual(added["tags"], ["writing", "docs"])
        self.assertEqual(added["file_globs"], ["*.md"])
        self.assertEqual(added["supersedes"], "rule-opt-legacy")
        self.assertIsNone(added["last_triggered_at"])
        stored = self.read_store()["rules"]
        new_rule = next(r for r in stored if r["then"] == "keep the tagged new rule")
        self.assertEqual(new_rule["tags"], ["writing", "docs"])
        self.assertEqual(new_rule["file_globs"], ["*.md"])
        self.assertEqual(new_rule["supersedes"], "rule-opt-legacy")

        js = self.run_dsh_ops(
            [
                {"name": "publicRule", "args": [legacy]},
                {"name": "publicRule", "args": [new_rule]},
            ]
        )
        for item in js:
            self.assertTrue(item["ok"], item)
        self.assertEqual(js[0]["result"]["tags"], [])
        self.assertEqual(js[0]["result"]["file_globs"], [])
        self.assertIsNone(js[0]["result"]["supersedes"])
        self.assertIsNone(js[0]["result"]["last_triggered_at"])
        self.assertEqual(js[1]["result"]["tags"], ["writing", "docs"])
        self.assertEqual(js[1]["result"]["file_globs"], ["*.md"])
        self.assertEqual(js[1]["result"]["supersedes"], "rule-opt-legacy")

        # last_triggered_at is set when a candidate is triggered (Python).
        prompt = "wrong again, keep the trigger timestamp rule"
        code, _, err = self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps({"cwd": str(self.project_a), "prompt": prompt}),
        )
        self.assertEqual(code, 0, err)
        cand = next(
            r for r in self.read_store()["rules"]
            if r["then"] == "keep the trigger timestamp rule"
        )
        self.assertEqual(cand["seen_count"], 1)
        self.assertTrue(cand.get("last_triggered_at"))
        first_ts = cand["last_triggered_at"]
        code, _, err = self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps({"cwd": str(self.project_a), "prompt": prompt}),
        )
        self.assertEqual(code, 0, err)
        cand = next(
            r for r in self.read_store()["rules"]
            if r["then"] == "keep the trigger timestamp rule"
        )
        self.assertEqual(cand["seen_count"], 2)
        self.assertGreaterEqual(cand["last_triggered_at"], first_ts)

        # ...and on the JS side too.
        js_store = Path(self._temp.name) / "sync-opt-js" / "rules.json"
        self.write_rule_store(
            js_store,
            [
                self.make_rule(
                    str(project["id"]), project["name"], "rule-opt-js",
                    "keep the js trigger timestamp", status="suggested",
                ),
            ],
        )
        results = self.run_dsh_ops(
            [
                {
                    "name": "suggestCandidate",
                    "args": [{}, "keep the js trigger timestamp", str(self.project_a)],
                }
            ],
            extra_env={"PRESSURE_REPAIR_RULES_FILE": str(js_store)},
        )
        self.assertTrue(results[0]["ok"], results[0])
        js_rule = json.loads(js_store.read_text(encoding="utf-8"))["rules"][0]
        self.assertEqual(js_rule["seen_count"], 2)
        self.assertTrue(js_rule.get("last_triggered_at"))

    def test_sync_replaces_block_in_place_and_preserves_crlf(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        self.write_rule_store(
            self.store_path,
            [
                self.make_rule(
                    str(project["id"]), project["name"], "rule-rep-1",
                    "keep the first rule",
                ),
            ],
        )
        target = self.project_a / "CLAUDE.md"
        target.write_bytes(b"# top\r\n\r\nbefore\r\n")
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        first = target.read_bytes()
        self.assertIn(b"<!-- pressure-repair:start", first)
        self.assertNotIn(b"\n", first.replace(b"\r\n", b""))

        target.write_bytes(first + b"\r\nafter-text\r\n")
        self.run_main(
            ["add", "--then", "keep the second rule", "--project", str(self.project_a)]
        )
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["targets"][0]["status"], "written")
        data = target.read_bytes()
        self.assertTrue(data.startswith(b"# top\r\n\r\nbefore\r\n"))
        self.assertTrue(data.endswith(b"\r\nafter-text\r\n"))
        self.assertIn(b"keep the second rule", data)
        self.assertNotIn(b"\n", data.replace(b"\r\n", b""))

    def test_sync_js_python_parity_managed_block_redaction_and_corruption(self) -> None:
        project_a = RR.project_identity(str(self.project_a.resolve()))
        project_b = RR.project_identity(str(self.project_b.resolve()))
        secret_then = (
            "use ghp_" + "Z" * 36 + " and sk-" + "q" * 20 + " for bob@example.com"
        )
        rules = [
            self.make_rule(
                str(project_a["id"]), project_a["name"], "rule-p-global",
                "keep the shared global note", scope="global", seen_count=3,
            ),
            self.make_rule(
                str(project_b["id"]), project_b["name"], "rule-p-old",
                "keep the old note",
            ),
            self.make_rule(
                str(project_b["id"]), project_b["name"], "rule-p-new",
                "keep the new note", supersedes="rule-p-old",
            ),
            self.make_rule(
                str(project_b["id"]), project_b["name"], "rule-p-secret",
                secret_then, tags=["docs"], file_globs=["*.md"],
            ),
            self.make_rule(
                str(project_b["id"]), project_b["name"], "rule-p-off",
                "keep the off note", status="off",
            ),
        ]
        self.write_rule_store(self.store_path, rules)
        claude = self.project_b / "CLAUDE.md"
        agents = self.project_b / "AGENTS.md"
        original_claude = "# beta\r\n\r\nnotes\r\n"
        original_agents = "# agents\n"
        config = {"rulesFile": str(self.store_path)}
        targets = ["CLAUDE.md", "AGENTS.md"]

        claude.write_bytes(original_claude.encode("utf-8"))
        agents.write_bytes(original_agents.encode("utf-8"))
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            py_report = RR.sync_project(str(self.project_b), targets=targets)
        py_claude = claude.read_bytes()
        py_agents = agents.read_bytes()

        claude.write_bytes(original_claude.encode("utf-8"))
        agents.write_bytes(original_agents.encode("utf-8"))
        results = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [config, str(self.project_b), {"targets": targets}],
                }
            ]
        )
        self.assertTrue(results[0]["ok"], results[0])
        js_report = results[0]["result"]
        self.assertEqual(js_report["count"], py_report["count"])
        self.assertEqual(js_report["sha256"], py_report["sha256"])
        self.assertEqual(js_report["rules"], py_report["rules"])
        self.assertEqual(js_report["warnings"], py_report["warnings"])
        self.assertEqual(
            [(t["target"], t["status"]) for t in js_report["targets"]],
            [(t["target"], t["status"]) for t in py_report["targets"]],
        )
        self.assertEqual(claude.read_bytes(), py_claude)
        self.assertEqual(agents.read_bytes(), py_agents)
        self.assertIn(b"\r\n", py_claude)
        text = py_claude.decode("utf-8")
        self.assertNotIn("ghp_", text)
        self.assertIn("[REDACTED:GITHUB_TOKEN]", text)
        self.assertIn("keep the new note", text)
        self.assertNotIn("keep the old note", text)
        self.assertIn("keep the shared global note", text)

        # Corrupt marker parity: both sides abort with the same message.
        corrupt = "intro\n<!-- pressure-repair:start count=1 sha256=abcd1234 -->\n- stale\n"
        claude.write_text(corrupt, encoding="utf-8")
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_b), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 1)
        py_error = json.loads(err)["error"]
        self.assertIn("line 2", py_error)
        results = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [config, str(self.project_b), {"targets": ["CLAUDE.md"]}],
                }
            ]
        )
        self.assertFalse(results[0]["ok"])
        self.assertEqual(results[0]["error"], py_error)
        self.assertEqual(claude.read_text(encoding="utf-8"), corrupt)

    def test_sync_managed_block_targets_bom_crlf_append_and_explicit_auto_parity(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        self.write_rule_store(
            self.store_path,
            [
                self.make_rule(
                    str(project["id"]), project["name"], "rule-target-1",
                    "keep the managed block rule", seen_count=2,
                )
            ],
        )
        project_arg = str(self.project_a)
        claude = self.project_a / "CLAUDE.md"
        agents = self.project_a / "AGENTS.md"
        rules_file = self.project_a / ".pressure-repair" / "RULES.md"
        cursor = self.project_a / ".cursorrules"
        original_claude = b"\xef\xbb\xbf# Top\r\n\r\nnotes without newline"
        original_agents = b"# Agents\r\n\r\nnotes"

        def reset_targets() -> None:
            claude.write_bytes(original_claude)
            agents.write_bytes(original_agents)
            cursor.unlink(missing_ok=True)
            if (self.project_a / ".pressure-repair").exists():
                shutil.rmtree(self.project_a / ".pressure-repair")

        reset_targets()
        args = [
            "sync", "--project", project_arg,
            "--target", "auto", "--target", ".pressure-repair/RULES.md",
        ]
        code, out, err = self.run_main(args)
        self.assertEqual(code, 0, err)
        py_report = json.loads(out)
        py_statuses = {item["target"]: item["status"] for item in py_report["targets"]}
        self.assertEqual(
            py_statuses,
            {
                "CLAUDE.md": "written",
                "AGENTS.md": "written",
                ".cursorrules": "skipped",
                ".pressure-repair/RULES.md": "created",
            },
        )
        self.assertTrue(claude.read_bytes().startswith(b"\xef\xbb\xbf"))
        claude_body = claude.read_bytes()[3:]
        self.assertIn(b"keep the managed block rule", claude_body)
        self.assertNotIn(b"\n", claude_body.replace(b"\r\n", b""))
        self.assertTrue(claude_body.startswith(b"# Top\r\n\r\nnotes without newline"))
        self.assertIn(b"<!-- pressure-repair:start count=1 sha256=", claude_body)
        self.assertTrue(agents.read_bytes().endswith(b"<!-- pressure-repair:end -->\r\n"))
        self.assertNotIn(b"\n", agents.read_bytes().replace(b"\r\n", b""))
        self.assertTrue(rules_file.exists())
        self.assertFalse(rules_file.read_bytes().startswith(b"\xef\xbb\xbf"))
        self.assertIn(b"keep the managed block rule", rules_file.read_bytes())
        py_files = {
            "CLAUDE.md": claude.read_bytes(),
            "AGENTS.md": agents.read_bytes(),
            ".pressure-repair/RULES.md": rules_file.read_bytes(),
        }

        # Second run is a zero-write no-op for existing targets and still skips missing auto target.
        before = {path: path.read_bytes() for path in (claude, agents, rules_file)}
        code, out, err = self.run_main(args)
        self.assertEqual(code, 0, err)
        rerun = {item["target"]: item["status"] for item in json.loads(out)["targets"]}
        self.assertEqual(rerun["CLAUDE.md"], "unchanged")
        self.assertEqual(rerun["AGENTS.md"], "unchanged")
        self.assertEqual(rerun[".pressure-repair/RULES.md"], "unchanged")
        self.assertEqual(rerun[".cursorrules"], "skipped")
        for path, data in before.items():
            self.assertEqual(path.read_bytes(), data)

        # Tampered header (wrong count and sha) is replaced in place with corrected metadata.
        tampered = claude.read_bytes().replace(
            f"count=1 sha256={py_report['sha256']}".encode(),
            b"count=9 sha256=00000000",
            1,
        )
        claude.write_bytes(tampered)
        code, out, err = self.run_main([
            "sync", "--project", project_arg, "--target", "CLAUDE.md",
        ])
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["targets"][0]["status"], "written")
        repaired = claude.read_bytes()
        self.assertEqual(repaired.count(b"<!-- pressure-repair:start"), 1)
        self.assertIn(f"count=1 sha256={py_report['sha256']}".encode(), repaired)
        self.assertNotIn(b"count=9 sha256=00000000", repaired)

        # JS parity on fresh targets: same statuses and byte-identical outputs.
        reset_targets()
        claude.write_bytes(original_claude)
        agents.write_bytes(original_agents)
        js_results = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [
                        {"rulesFile": str(self.store_path)},
                        project_arg,
                        {"targets": ["auto", ".pressure-repair/RULES.md"]},
                    ],
                }
            ]
        )[0]
        self.assertTrue(js_results["ok"], js_results)
        js_report = js_results["result"]
        self.assertEqual(
            {item["target"]: item["status"] for item in js_report["targets"]},
            py_statuses,
        )
        self.assertEqual(js_report["sha256"], py_report["sha256"])
        self.assertEqual(js_report["count"], py_report["count"])
        self.assertEqual(claude.read_bytes(), py_files["CLAUDE.md"])
        self.assertEqual(agents.read_bytes(), py_files["AGENTS.md"])
        self.assertEqual(rules_file.read_bytes(), py_files[".pressure-repair/RULES.md"])

    def test_sync_corrupt_markers_invalid_utf8_and_atomic_targets_parity(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        self.write_rule_store(
            self.store_path,
            [
                self.make_rule(
                    str(project["id"]), project["name"], "rule-corrupt",
                    "keep the corrupt marker rule",
                )
            ],
        )
        claude = self.project_a / "CLAUDE.md"
        agents = self.project_a / "AGENTS.md"
        config = {"rulesFile": str(self.store_path)}
        corrupt_cases = [
            (
                "x\n<!-- pressure-repair:start count=1 sha256=abcd1234 -->\n- old\n"
                "<!-- pressure-repair:end -->\n<!-- pressure-repair:end -->\n",
                "duplicate end marker at line 5",
            ),
            (
                "a\n<!-- pressure-repair:end -->\nb\n"
                "<!-- pressure-repair:start count=1 sha256=abcd1234 -->\n",
                "end marker at line 2 appears before start marker at line 4",
            ),
            (
                "intro\n<!-- pressure-repair:start count=1 sha256=NOTHEX -->\n"
                "- old\n<!-- pressure-repair:end -->\n",
                "malformed start marker at line 2",
            ),
            (
                "intro\n<!-- pressure-repair:start count=1 sha256=abcd1234 -->\n"
                "- old\n<!-- pressure-repair:end --> trailing\n",
                "malformed end marker at line 4",
            ),
        ]
        for content, expected in corrupt_cases:
            claude.write_text(content, encoding="utf-8")
            code, out, err = self.run_main(
                ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
            )
            self.assertEqual(code, 1, content)
            py_error = json.loads(err)["error"]
            self.assertIn(expected, py_error)
            self.assertEqual(claude.read_text(encoding="utf-8"), content)
            js = self.run_dsh_ops(
                [
                    {
                        "name": "syncProject",
                        "args": [config, str(self.project_a), {"targets": ["CLAUDE.md"]}],
                    }
                ]
            )[0]
            self.assertFalse(js["ok"], js)
            self.assertEqual(js["error"], py_error)

        # Invalid UTF-8 target: both abort without rewriting the bytes.
        bad_bytes = b"# ok\n\xff\xfe broken target\n"
        claude.write_bytes(bad_bytes)
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 1)
        py_error = json.loads(err)["error"]
        self.assertIn("invalid UTF-8", py_error)
        self.assertEqual(claude.read_bytes(), bad_bytes)
        js = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [config, str(self.project_a), {"targets": ["CLAUDE.md"]}],
                }
            ]
        )[0]
        self.assertFalse(js["ok"], js)
        self.assertEqual(js["error"], py_error)
        self.assertEqual(claude.read_bytes(), bad_bytes)

        # Multiple targets are planned before writing: a corrupt second target
        # leaves the first target untouched (Python and JS).
        claude.write_text("# clean target\n", encoding="utf-8")
        agents.write_text(
            "intro\n<!-- pressure-repair:start count=1 sha256=abcd1234 -->\n- stale\n",
            encoding="utf-8",
        )
        clean_before = claude.read_bytes()
        corrupt_agents = agents.read_bytes()
        code, out, err = self.run_main(
            [
                "sync", "--project", str(self.project_a),
                "--target", "CLAUDE.md", "--target", "AGENTS.md",
            ]
        )
        self.assertEqual(code, 1)
        self.assertIn("AGENTS.md", json.loads(err)["error"])
        self.assertEqual(claude.read_bytes(), clean_before)
        self.assertEqual(agents.read_bytes(), corrupt_agents)
        js = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [
                        config,
                        str(self.project_a),
                        {"targets": ["CLAUDE.md", "AGENTS.md"]},
                    ],
                }
            ]
        )[0]
        self.assertFalse(js["ok"], js)
        self.assertEqual(claude.read_bytes(), clean_before)

        # Unsupported target errors match.
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "nope.md"]
        )
        self.assertEqual(code, 1)
        py_error = json.loads(err)["error"]
        self.assertEqual(py_error, "Unsupported sync target: nope.md")
        js = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [config, str(self.project_a), {"targets": ["nope.md"]}],
                }
            ]
        )[0]
        self.assertFalse(js["ok"], js)
        self.assertEqual(js["error"], py_error)

    def test_sync_dry_run_existing_diff_redaction_and_no_write_parity(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        github = "ghp_" + "B" * 36
        email = "carol@example.com"
        self.write_rule_store(
            self.store_path,
            [
                self.make_rule(
                    str(project["id"]), project["name"], "rule-dry-write",
                    f"use {github} from {email} and keep the existing header",
                )
            ],
        )
        claude = self.project_a / "CLAUDE.md"
        original = "# Notes\n\nExisting body.\n"
        claude.write_text(original, encoding="utf-8")
        config = {"rulesFile": str(self.store_path)}
        code, out, err = self.run_main(
            [
                "sync", "--project", str(self.project_a), "--target", "CLAUDE.md",
                "--dry-run",
            ]
        )
        self.assertEqual(code, 0, err)
        py_report = json.loads(out)
        self.assertTrue(py_report["dry_run"])
        self.assertEqual(py_report["targets"][0]["status"], "would-write")
        py_diff = py_report["targets"][0]["diff"]
        self.assertIn("[REDACTED:GITHUB_TOKEN]", py_diff)
        self.assertIn("[REDACTED:EMAIL]", py_diff)
        self.assertNotIn(github, out)
        self.assertNotIn(email, out)
        self.assertEqual(
            {w["kind"] for w in py_report["warnings"]},
            {"github-token", "email"},
        )
        self.assertEqual(claude.read_text(encoding="utf-8"), original)

        js_report = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [
                        config,
                        str(self.project_a),
                        {"targets": ["CLAUDE.md"], "dryRun": True},
                    ],
                }
            ]
        )[0]
        self.assertTrue(js_report["ok"], js_report)
        js_result = js_report["result"]
        self.assertEqual(js_result["count"], py_report["count"])
        self.assertEqual(js_result["sha256"], py_report["sha256"])
        self.assertEqual(js_result["rules"], py_report["rules"])
        self.assertEqual(js_result["warnings"], py_report["warnings"])
        self.assertEqual(
            [(t["target"], t["status"], t["diff"]) for t in js_result["targets"]],
            [(t["target"], t["status"], t["diff"]) for t in py_report["targets"]],
        )
        self.assertEqual(claude.read_text(encoding="utf-8"), original)

        # After a real write, dry-run reports unchanged with no diff and no write.
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        written = claude.read_bytes()
        code, out, err = self.run_main(
            [
                "sync", "--project", str(self.project_a), "--target", "CLAUDE.md",
                "--dry-run",
            ]
        )
        self.assertEqual(code, 0, err)
        unchanged = json.loads(out)["targets"][0]
        self.assertEqual(unchanged["status"], "unchanged")
        self.assertNotIn("diff", unchanged)
        self.assertEqual(claude.read_bytes(), written)

        # Changing the rule set yields a would-write diff replacing only the block.
        self.add_rule(self.project_a, "keep the updated dry run rule")
        code, out, err = self.run_main(
            [
                "sync", "--project", str(self.project_a), "--target", "CLAUDE.md",
                "--dry-run",
            ]
        )
        self.assertEqual(code, 0, err)
        py_changed = json.loads(out)["targets"][0]
        self.assertEqual(py_changed["status"], "would-write")
        self.assertIn("-", py_changed["diff"])
        self.assertIn("+", py_changed["diff"])
        self.assertEqual(claude.read_bytes(), written)
        js_changed = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [
                        config,
                        str(self.project_a),
                        {"targets": ["CLAUDE.md"], "dryRun": True},
                    ],
                }
            ]
        )[0]
        self.assertTrue(js_changed["ok"], js_changed)
        self.assertEqual(js_changed["result"]["targets"][0]["diff"], py_changed["diff"])
        self.assertEqual(claude.read_bytes(), written)

    def test_sync_render_body_all_redactions_trim_and_warning_parity(self) -> None:
        github = "ghp_" + "C" * 36
        api_key = "sk-" + "abcdefghijklmnopqrstuvwxyz1234"
        aws = "AKIA" + "ABCDEFGHIJKLMNOP"
        jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"
        slack = "xoxb-123456789012-abcdefghijkl"
        pem_body = "MIIEpAIBAAKCAQEA7RenderPemBody0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        pem = (
            "-----BEGIN RSA PRIVATE KEY-----\n"
            + pem_body
            + "\n-----END RSA PRIVATE KEY-----"
        )
        rules = [
            {
                "id": "rule-render-all",
                "when": "\u001c  rework mentions " + github + " and " + api_key + "  \u3000",
                "then": (
                    f"use {aws} and {jwt} and {slack} and {pem} for "
                    "dave@example.com at C:\\Users\\dave\\proj and /home/dave/app "
                    "and 192.168.1.10 and dave@example.com"
                ),
            }
        ]
        body, warnings = RR._render_sync_body(rules)
        js = self.run_dsh_ops([{"name": "renderSyncBody", "args": [rules]}])[0]
        self.assertTrue(js["ok"], js)
        self.assertEqual(js["result"]["body"], body)
        self.assertEqual(js["result"]["warnings"], warnings)
        self.assertEqual(
            js["result"]["sha256"],
            hashlib.sha256(body.encode("utf-8")).hexdigest()[:8],
        )
        for raw in (
            github, api_key, aws, jwt, slack, pem, pem_body,
            "dave@example.com", "C:\\Users\\dave", "/home/dave", "192.168.1.10",
        ):
            self.assertNotIn(raw, body)
        for placeholder in (
            "[REDACTED:GITHUB_TOKEN]", "[REDACTED:API_KEY]", "[REDACTED:AWS_KEY]",
            "[REDACTED:JWT]", "[REDACTED:SLACK_TOKEN]", "[REDACTED:PRIVATE_KEY]",
            "[REDACTED:EMAIL]", "[REDACTED:HOME_PATH]", "[REDACTED:IPV4]",
        ):
            self.assertIn(placeholder, body)
        self.assertTrue(body.startswith(RR.SYNC_BODY_HEADER + "\n\n- When rework mentions "))
        # Only one warning per (rule, field, kind) despite two emails in then.
        email_warnings = [
            w for w in warnings
            if w["rule_id"] == "rule-render-all" and w["kind"] == "email"
        ]
        self.assertEqual(len(email_warnings), 1)
        self.assertEqual(email_warnings[0]["field"], "then")

    def test_sync_optional_metadata_add_legacy_defaults_and_selection_sorting_parity(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        project_arg = str(self.project_a)
        legacy = self.make_rule(
            str(project["id"]), project["name"], "rule-legacy-opt",
            "keep the legacy optional rule",
        )
        legacy.update(
            {
                "tags": "not-a-list",
                "file_globs": [1, " docs/*.md ", "docs/*.md", "  "],
                "supersedes": "   ",
                "last_triggered_at": 123,
            }
        )
        self.write_rule_store(self.store_path, [legacy])
        before = self.store_path.read_bytes()
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            py_public = RR.list_rules(project_arg)["rules"][0]
            self.assertEqual(py_public["tags"], [])
            self.assertEqual(py_public["file_globs"], ["docs/*.md"])
            self.assertIsNone(py_public["supersedes"])
            self.assertIsNone(py_public["last_triggered_at"])
            self.assertEqual(RR._normalize_string_list("oops"), [])
        self.assertEqual(self.store_path.read_bytes(), before)
        js_public = self.run_dsh_ops(
            [{"name": "publicRule", "args": [legacy]}]
        )[0]
        self.assertTrue(js_public["ok"], js_public)
        for key in ("tags", "file_globs", "supersedes", "last_triggered_at"):
            self.assertEqual(js_public["result"][key], py_public[key], key)

        js_store = Path(self._temp.name) / "sync-opt-add-js" / "rules.json"
        js_add = self.run_dsh_ops(
            [
                {
                    "name": "addRule",
                    "args": [
                        {"rulesFile": str(js_store)},
                        "",
                        "keep js extras rule",
                        project_arg,
                        None,
                        {
                            "tags": [" writing ", "docs", "writing", 7],
                            "fileGlobs": ["docs/**/*.md", " docs/*.md "],
                            "supersedes": " rule-old ",
                        },
                    ],
                },
                {
                    "name": "addRule",
                    "args": [
                        {"rulesFile": str(js_store)},
                        "",
                        "retain unrelated zebra quirk",
                        project_arg,
                        None,
                        {"tags": [], "file_globs": ["README.md"]},
                    ],
                },
            ]
        )
        for item in js_add:
            self.assertTrue(item["ok"], item)
        added = js_add[0]["result"]["rule"]
        self.assertEqual(added["tags"], ["writing", "docs"])
        self.assertEqual(added["file_globs"], ["docs/**/*.md", "docs/*.md"])
        self.assertEqual(added["supersedes"], "rule-old")
        self.assertEqual(js_add[1]["result"]["rule"]["file_globs"], ["README.md"])
        raw_js = json.loads(js_store.read_text(encoding="utf-8"))["rules"]
        self.assertEqual(raw_js[0]["supersedes"], "rule-old")

        # Selection ordering: seen_count, then last_triggered_at fallback to
        # updated_at, with tags/file_globs hits taking priority slots.
        rules = [
            self.make_rule(
                str(project["id"]), project["name"], "r-high-count",
                "keep high count", seen_count=5,
                updated_at="2026-12-20T00:00:00Z",
                last_triggered_at="2020-01-01T00:00:00Z",
            ),
            self.make_rule(
                str(project["id"]), project["name"], "r-count3-new",
                "keep count3 new", seen_count=3,
                updated_at="2020-01-01T00:00:00Z",
                last_triggered_at="2026-12-23T00:00:00Z",
            ),
            self.make_rule(
                str(project["id"]), project["name"], "r-count2-ts",
                "keep count2 ts", seen_count=2,
                updated_at="2020-01-01T00:00:00Z",
                last_triggered_at="2026-12-23T00:00:00Z",
            ),
            self.make_rule(
                str(project["id"]), project["name"], "r-count2-fallback",
                "keep count2 fallback", seen_count=2,
                updated_at="2026-12-22T00:00:00Z",
            ),
            self.make_rule(
                str(project["id"]), project["name"], "r-count2-oldts",
                "keep count2 old ts", seen_count=2,
                updated_at="2026-12-30T00:00:00Z",
                last_triggered_at="2026-12-21T00:00:00Z",
            ),
            self.make_rule(
                str(project["id"]), project["name"], "r-count1",
                "keep count1", seen_count=1,
                updated_at="2026-12-30T00:00:00Z",
            ),
            self.make_rule(
                str(project["id"]), project["name"], "r-hit-tag",
                "keep hit tag", seen_count=1,
                tags=["Writing"], updated_at="2020-01-01T00:00:00Z",
            ),
            self.make_rule(
                str(project["id"]), project["name"], "r-hit-glob-root",
                "keep hit root glob", seen_count=1,
                file_globs=["**/*.md"], updated_at="2020-01-01T00:00:00Z",
            ),
            self.make_rule(
                str(project["id"]), project["name"], "r-hit-glob-docs",
                "keep hit docs glob", seen_count=1,
                file_globs=["docs/**/*.md"], updated_at="2020-01-01T00:00:00Z",
            ),
            self.make_rule(
                str(project["id"]), project["name"], "r-super-old",
                "keep superseded old", seen_count=9,
                last_triggered_at="2026-12-30T00:00:00Z",
            ),
            self.make_rule(
                str(project["id"]), project["name"], "r-super-new",
                "keep superseding new", seen_count=1,
                supersedes="r-super-old",
                last_triggered_at="2026-12-29T00:00:00Z",
            ),
        ]
        self.write_rule_store(self.store_path, rules)
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            plain = RR.select_sync_rules(project_arg)
            plain_ids = [rule["id"] for rule in plain]
            hinted = RR.select_sync_rules(
                project_arg, tags=[" writing "], files=["README.md", "docs/a/b.md"]
            )
            hinted_ids = [rule["id"] for rule in hinted]
        self.assertEqual(
            plain_ids,
            [
                "r-high-count", "r-count3-new", "r-count2-ts",
                "r-count2-fallback", "r-count2-oldts",
            ],
        )
        self.assertNotIn("r-super-old", plain_ids)

        js_config = {"rulesFile": str(self.store_path)}
        accepted_ids = RR.project_ids(project_arg)
        js_plain = self.run_dsh_ops(
            [
                {"name": "selectSyncRules", "args": [{"rules": rules}, accepted_ids, {}]},
                {
                    "name": "selectSyncRules",
                    "args": [
                        {"rules": rules},
                        accepted_ids,
                        {"tags": [" writing "], "files": ["README.md", "docs/a/b.md"]},
                    ],
                },
            ]
        )
        for item in js_plain:
            self.assertTrue(item["ok"], item)
        self.assertEqual(js_plain[0]["result"], plain_ids)
        self.assertEqual(js_plain[1]["result"], hinted_ids)
        self.assertEqual(len(hinted_ids), 5)
        self.assertEqual(
            set(hinted_ids[:3]),
            {"r-hit-tag", "r-hit-glob-root", "r-hit-glob-docs"},
        )
        self.assertEqual(hinted_ids[3:], ["r-high-count", "r-count3-new"])
        self.assertTrue(RR._glob_match("docs/**/*.md", "docs/guide.md"))
        self.assertTrue(RR._glob_match("docs/**/*.md", "docs/a/b.md"))
        self.assertTrue(RR._glob_match("**/*.md", "README.md"))
        self.assertFalse(RR._glob_match("docs/*.md", "docs/a/b.md"))

        # CLI sync uses --tag / --file hints and matches JS on the rendered target.
        target = self.project_a / "CLAUDE.md"
        target.write_text("# hints\n", encoding="utf-8")
        code, out, err = self.run_main(
            [
                "sync", "--project", project_arg, "--target", "CLAUDE.md",
                "--tag", "writing", "--file", "README.md", "--file", "docs/a/b.md",
            ]
        )
        self.assertEqual(code, 0, err)
        py_report = json.loads(out)
        self.assertEqual(py_report["rules"], hinted_ids)
        py_written = target.read_bytes()
        target.write_text("# hints\n", encoding="utf-8")
        js_hinted = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [
                        js_config,
                        project_arg,
                        {
                            "targets": ["CLAUDE.md"],
                            "tags": ["writing"],
                            "files": ["README.md", "docs/a/b.md"],
                        },
                    ],
                }
            ]
        )[0]
        self.assertTrue(js_hinted["ok"], js_hinted)
        self.assertEqual(js_hinted["result"]["rules"], hinted_ids)
        self.assertEqual(target.read_bytes(), py_written)

    def test_sync_empty_store_and_cli_error_parity(self) -> None:
        project_arg = str(self.project_a)
        target = self.project_a / "CLAUDE.md"
        code, out, err = self.run_main(
            ["sync", "--project", project_arg, "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertEqual(report["count"], 0)
        self.assertEqual(report["rules"], [])
        text = target.read_text(encoding="utf-8")
        self.assertIn("count=0 sha256=", text)
        self.assertIn(RR.SYNC_BODY_HEADER, text)
        block_text = text.split("<!-- pressure-repair:start")[1].split("<!-- pressure-repair:end")[0]
        self.assertFalse(
            [line for line in block_text.splitlines() if line.startswith("- ")]
        )
        before = target.read_bytes()
        code, out, err = self.run_main(
            ["sync", "--project", project_arg, "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["targets"][0]["status"], "unchanged")
        self.assertEqual(target.read_bytes(), before)

        js_store = Path(self._temp.name) / "sync-empty-js" / "rules.json"
        target.unlink()
        js_copy = self.project_a / "AGENTS.md"
        js_copy.unlink(missing_ok=True)
        js = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [
                        {"rulesFile": str(js_store)},
                        project_arg,
                        {"targets": ["AGENTS.md"]},
                    ],
                }
            ]
        )[0]
        self.assertTrue(js["ok"], js)
        self.assertEqual(js["result"]["count"], 0)
        self.assertEqual(js["result"]["sha256"], report["sha256"])
        self.assertEqual(js_copy.read_text(encoding="utf-8"), before.decode("utf-8"))

    # --- sync deep-review fixes (H/M/L) ---------------------------------

    def test_sync_h01_private_key_block_redaction_public_entry(self) -> None:
        body_b64 = "MIIEpAIBAAKCAQEA7PublicCliPemBodyMaterial0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        full_pem = "-----BEGIN PRIVATE KEY-----\n" + body_b64 + "\n-----END PRIVATE KEY-----"
        trunc_secret = "ABCDEFGHIJKLMNOPQRSTUVWXYZtruncatedKeyBody1234567890"
        trunc_pem = "-----BEGIN PRIVATE KEY-----\n" + trunc_secret
        target = self.project_a / "CLAUDE.md"
        target.write_text("# notes\n", encoding="utf-8")
        for pem_text in (full_pem, trunc_pem):
            code, out, err = self.run_main(
                ["add", "--then", pem_text, "--project", str(self.project_a)]
            )
            self.assertEqual(code, 0, err)
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        py_report = json.loads(out)
        py_target = target.read_bytes()
        for secret in (body_b64, trunc_secret, "-----END PRIVATE KEY-----"):
            self.assertNotIn(secret, target.read_text(encoding="utf-8"))
            self.assertNotIn(secret, out)
            self.assertNotIn(secret, err)
        self.assertIn("[REDACTED:PRIVATE_KEY]", target.read_text(encoding="utf-8"))
        self.assertIn(
            "private-key", {w["kind"] for w in py_report["warnings"]}
        )

        # JS public addRule -> syncProject parity.
        js_store = Path(self._temp.name) / "h01-js" / "rules.json"
        config = {"rulesFile": str(js_store)}
        target.write_text("# notes\n", encoding="utf-8")
        js = self.run_dsh_ops(
            [
                {"name": "addRule", "args": [config, "", full_pem, str(self.project_a)]},
                {"name": "addRule", "args": [config, "", trunc_pem, str(self.project_a)]},
                {
                    "name": "syncProject",
                    "args": [config, str(self.project_a), {"targets": ["CLAUDE.md"]}],
                },
            ]
        )
        for item in js:
            self.assertTrue(item["ok"], item)
        js_json = json.dumps(js[2]["result"], ensure_ascii=False)
        for secret in (body_b64, trunc_secret, "-----END PRIVATE KEY-----"):
            self.assertNotIn(secret, js_json)
            self.assertNotIn(secret, target.read_text(encoding="utf-8"))
        self.assertEqual(target.read_bytes(), py_target)
        self.assertIn(
            "private-key", {w["kind"] for w in js[2]["result"]["warnings"]}
        )

    def test_sync_h02_dry_run_diff_redacts_existing_block_secrets(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        token = "ghp_" + "A7b8C9d0" * 5
        api_key = "sk-" + "q" * 20
        pem_body = "MIIEoldSecretBody0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        old_lines = [
            RR.SYNC_BODY_HEADER,
            "",
            f"- When old: legacy {token} and {api_key} and /home/olduser/proj",
            f"- old pem -----BEGIN RSA PRIVATE KEY----- {pem_body} -----END RSA PRIVATE KEY-----",
        ]
        old_body = "\n".join(old_lines) + "\n"
        old_sha = hashlib.sha256(old_body.encode("utf-8")).hexdigest()[:8]
        old_block = (
            f"<!-- pressure-repair:start count=1 sha256={old_sha} -->\n"
            + old_body
            + "<!-- pressure-repair:end -->\n"
        )
        target = self.project_a / "CLAUDE.md"
        original = ("# Header\n" + old_block).encode("utf-8")
        target.write_bytes(original)
        self.write_rule_store(
            self.store_path,
            [
                self.make_rule(
                    str(project["id"]), project["name"], "rule-h02-clean",
                    "clean replacement text",
                )
            ],
        )
        code, out, err = self.run_main(
            [
                "sync", "--project", str(self.project_a), "--target", "CLAUDE.md",
                "--dry-run",
            ]
        )
        self.assertEqual(code, 0, err)
        py_report = json.loads(out)
        self.assertEqual(py_report["targets"][0]["status"], "would-write")
        py_diff = py_report["targets"][0]["diff"]
        for secret in (token, api_key, pem_body, "olduser"):
            self.assertNotIn(secret, out)
            self.assertNotIn(secret, err)
            self.assertNotIn(secret, py_diff)
        minus_lines = [line for line in py_diff.splitlines() if line.startswith("-")]
        self.assertTrue(
            any("[REDACTED:GITHUB_TOKEN]" in line for line in minus_lines)
        )
        self.assertTrue(any("[REDACTED:PRIVATE_KEY]" in line for line in minus_lines))
        self.assertEqual(target.read_bytes(), original)

        js = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [
                        {"rulesFile": str(self.store_path)},
                        str(self.project_a),
                        {"targets": ["CLAUDE.md"], "dryRun": True},
                    ],
                }
            ]
        )[0]
        self.assertTrue(js["ok"], js)
        js_json = json.dumps(js["result"], ensure_ascii=False)
        for secret in (token, api_key, pem_body, "olduser"):
            self.assertNotIn(secret, js_json)
        self.assertEqual(js["result"]["targets"][0]["diff"], py_diff)
        self.assertEqual(target.read_bytes(), original)

    def test_sync_h03_dry_run_default_store_does_not_migrate_legacy(self) -> None:
        def snapshot_tree(root: Path) -> dict:
            result = {}
            for path in sorted(root.rglob("*")):
                rel = str(path.relative_to(root))
                if path.is_dir():
                    result[rel] = ("dir", 0)
                else:
                    result[rel] = (
                        hashlib.sha256(path.read_bytes()).hexdigest(),
                        path.stat().st_mtime_ns,
                    )
            return result

        legacy_rule = self.make_rule(
            "proj-legacy", "legacy", "r-legacy-h03", "keep the legacy rule",
            scope="global",
        )
        # Python isolated subprocess environment.
        py_root = Path(self._temp.name) / "h03-py"
        py_home = py_root / "home"
        py_legacy = py_root / "legacy_plugin"
        py_proj = py_root / "proj"
        for directory in (py_home, py_legacy, py_proj / ".git"):
            directory.mkdir(parents=True, exist_ok=True)
        self.write_rule_store(py_legacy / "rules.json", [legacy_rule])
        env = os.environ.copy()
        for key in (
            "PRESSURE_REPAIR_RULES_FILE", "PLUGIN_DATA", "CLAUDE_PLUGIN_DATA",
            "CODEX_HOME", "PLUGIN_ROOT", "CLAUDE_PLUGIN_ROOT",
        ):
            env.pop(key, None)
        env["HOME"] = str(py_home)
        env["USERPROFILE"] = str(py_home)
        env["HOMEDRIVE"] = py_home.drive or "C:"
        env["HOMEPATH"] = str(py_home)[len(py_home.drive):] or "\\"
        env["PLUGIN_DATA"] = str(py_legacy)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        before_py = snapshot_tree(py_root)
        proc = subprocess.run(
            [
                sys.executable, "-B", str(SCRIPT_PATH), "sync",
                "--project", str(py_proj), "--target", "CLAUDE.md", "--dry-run",
            ],
            capture_output=True, text=True, encoding="utf-8", env=env, timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        report = json.loads(proc.stdout)
        self.assertTrue(report["dry_run"])
        self.assertEqual(report["targets"][0]["status"], "would-create")
        self.assertFalse((py_proj / "CLAUDE.md").exists())
        self.assertFalse((py_home / ".pressure-repair").exists())
        self.assertFalse((py_legacy / "rules.json.migrated").exists())
        self.assertTrue((py_legacy / "rules.json").exists())
        self.assertEqual(snapshot_tree(py_root), before_py)

        # JS isolated subprocess environment via run_dsh_ops.
        js_root = Path(self._temp.name) / "h03-js"
        js_home = js_root / "home"
        js_legacy = js_root / "legacy_plugin"
        js_proj = js_root / "proj"
        for directory in (js_home, js_legacy, js_proj / ".git"):
            directory.mkdir(parents=True, exist_ok=True)
        self.write_rule_store(js_legacy / "rules.json", [legacy_rule])
        before_js = snapshot_tree(js_root)
        extra_env = {
            "HOME": str(js_home),
            "USERPROFILE": str(js_home),
            "HOMEDRIVE": js_home.drive or "C:",
            "HOMEPATH": str(js_home)[len(js_home.drive):] or "\\",
            "PLUGIN_DATA": str(js_legacy),
            "CLAUDE_PLUGIN_DATA": None,
            "CODEX_HOME": None,
            "PRESSURE_REPAIR_RULES_FILE": None,
        }
        js = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [
                        {}, str(js_proj), {"targets": ["CLAUDE.md"], "dryRun": True},
                    ],
                }
            ],
            extra_env=extra_env,
        )[0]
        self.assertTrue(js["ok"], js)
        self.assertTrue(js["result"]["dry_run"])
        self.assertEqual(js["result"]["targets"][0]["status"], "would-create")
        self.assertFalse((js_proj / "CLAUDE.md").exists())
        self.assertFalse((js_home / ".pressure-repair").exists())
        self.assertFalse((js_legacy / "rules.json.migrated").exists())
        self.assertEqual(snapshot_tree(js_root), before_js)

    def test_sync_m01_marker_parsing_ascii_count_feff_and_cross_relay(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        self.write_rule_store(
            self.store_path,
            [
                self.make_rule(
                    str(project["id"]), project["name"], "rule-m01",
                    "keep marker parsing rule",
                )
            ],
        )
        target = self.project_a / "CLAUDE.md"
        config = {"rulesFile": str(self.store_path)}

        def both_fail(content: bytes, expected: str) -> None:
            target.write_bytes(content)
            code, out, err = self.run_main(
                ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
            )
            self.assertEqual(code, 1, err)
            self.assertNotIn("Traceback", err)
            py_error = json.loads(err)["error"]
            self.assertIn(expected, py_error)
            self.assertEqual(target.read_bytes(), content)
            js = self.run_dsh_ops(
                [
                    {
                        "name": "syncProject",
                        "args": [config, str(self.project_a), {"targets": ["CLAUDE.md"]}],
                    }
                ]
            )[0]
            self.assertFalse(js["ok"], js)
            self.assertEqual(js["error"], py_error)
            self.assertEqual(target.read_bytes(), content)

        both_fail(
            (
                "# T\n\ufeff<!-- pressure-repair:start count=1 sha256=abcd1234 -->\n"
                "- x\n<!-- pressure-repair:end -->\n"
            ).encode("utf-8"),
            "malformed start marker at line 2",
        )
        both_fail(
            (
                "# T\n<!-- pressure-repair:start count=1 sha256=abcd1234 -->\n"
                "- x\n\ufeff<!-- pressure-repair:end -->\n"
            ).encode("utf-8"),
            "malformed end marker at line 4",
        )
        both_fail(
            (
                "# T\n<!-- pressure-repair:start count=\u0661 sha256=abcd1234 -->\n"
                "- x\n<!-- pressure-repair:end -->\n"
            ).encode("utf-8"),
            "malformed start marker at line 2",
        )
        both_fail(
            (
                "# T\n<!-- pressure-repair:start count=" + "9" * 5000
                + " sha256=abcd1234 -->\n- x\n<!-- pressure-repair:end -->\n"
            ).encode("utf-8"),
            "malformed start marker at line 2",
        )

        # Cross-relay: Python output is unchanged to JS and vice versa.
        target.write_text("# T\n", encoding="utf-8")
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        py_bytes = target.read_bytes()
        js_existing = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [config, str(self.project_a), {"targets": ["CLAUDE.md"]}],
                }
            ]
        )[0]
        self.assertTrue(js_existing["ok"], js_existing)
        self.assertEqual(js_existing["result"]["targets"][0]["status"], "unchanged")
        self.assertEqual(target.read_bytes(), py_bytes)
        target.write_text("# T\n", encoding="utf-8")
        js_fresh = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [config, str(self.project_a), {"targets": ["CLAUDE.md"]}],
                }
            ]
        )[0]
        self.assertTrue(js_fresh["ok"], js_fresh)
        self.assertEqual(target.read_bytes(), py_bytes)
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["targets"][0]["status"], "unchanged")
        self.assertEqual(target.read_bytes(), py_bytes)

    def test_sync_m02_render_roundtrip_multiline_cr_and_marker_text(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        rules = [
            self.make_rule(
                str(project["id"]), project["name"], "r-nl-marker",
                "keep first\n<!-- pressure-repair:end -->\nkeep tail",
            ),
            self.make_rule(
                str(project["id"]), project["name"], "r-cr",
                "keep alpha\rbeta",
            ),
            self.make_rule(
                str(project["id"]), project["name"], "r-crlf",
                "keep gamma\r\ndelta", when="when line1\r\nwhen line2",
            ),
        ]
        self.write_rule_store(self.store_path, rules)
        body, _warnings = RR._render_sync_body(rules)
        self.assertNotIn("\r", body)
        self.assertEqual(body.count("\n"), 5)
        block = RR._render_sync_block(body, 3, "abcd1234", "\n")
        self.assertEqual(RR._parse_sync_block(block)["body"], body)
        js_rendered = self.run_dsh_ops(
            [{"name": "renderSyncBody", "args": [rules]}]
        )[0]
        self.assertTrue(js_rendered["ok"], js_rendered)
        self.assertEqual(js_rendered["result"]["body"], body)

        target = self.project_a / "CLAUDE.md"
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        py_bytes = target.read_bytes()
        text = target.read_text(encoding="utf-8")
        self.assertEqual(
            [line for line in text.splitlines() if line == "<!-- pressure-repair:end -->"],
            ["<!-- pressure-repair:end -->"],
        )
        self.assertFalse(
            any(
                RR._is_marker_line(line, "<!-- pressure-repair:end")
                for line in text.splitlines()
                if line != "<!-- pressure-repair:end -->"
            )
        )
        bullet_lines = [line for line in text.splitlines() if line.startswith("- ")]
        self.assertEqual(len(bullet_lines), 3)
        py_stat = target.stat()
        time.sleep(0.02)
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["targets"][0]["status"], "unchanged")
        self.assertEqual(target.read_bytes(), py_bytes)
        self.assertEqual(target.stat().st_mtime_ns, py_stat.st_mtime_ns)

        target.unlink()
        js = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [
                        {"rulesFile": str(self.store_path)},
                        str(self.project_a),
                        {"targets": ["CLAUDE.md"]},
                    ],
                }
            ]
        )[0]
        self.assertTrue(js["ok"], js)
        self.assertEqual(target.read_bytes(), py_bytes)
        js_stat = target.stat()
        time.sleep(0.02)
        js_again = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [
                        {"rulesFile": str(self.store_path)},
                        str(self.project_a),
                        {"targets": ["CLAUDE.md"]},
                    ],
                }
            ]
        )[0]
        self.assertTrue(js_again["ok"], js_again)
        self.assertEqual(js_again["result"]["targets"][0]["status"], "unchanged")
        self.assertEqual(target.stat().st_mtime_ns, js_stat.st_mtime_ns)

    def test_sync_m03_supersedes_scoped_to_applicable_rules(self) -> None:
        project_a = RR.project_identity(str(self.project_a.resolve()))
        project_b = RR.project_identity(str(self.project_b.resolve()))
        rules = [
            self.make_rule(
                str(project_a["id"]), project_a["name"], "r-global-G",
                "keep global shared policy", scope="global",
            ),
            self.make_rule(
                str(project_a["id"]), project_a["name"], "r-local-A-new",
                "project a replacement", scope="project",
                supersedes="r-global-G",
            ),
            self.make_rule(
                str(project_b["id"]), project_b["name"], "r-b-off-super",
                "disabled b rule", scope="project", status="off",
                supersedes="r-global-G",
            ),
        ]
        self.write_rule_store(self.store_path, rules)
        config = {"rulesFile": str(self.store_path)}
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            py_a = RR.sync_project(str(self.project_a), targets=["CLAUDE.md"], dry_run=True)
            py_b = RR.sync_project(str(self.project_b), targets=["CLAUDE.md"], dry_run=True)
            py_b_only = RR.sync_project(
                str(self.project_b), targets=["CLAUDE.md"], dry_run=True, project_only=True
            )
        self.assertEqual(py_a["rules"], ["r-local-A-new"])
        self.assertEqual(py_b["rules"], ["r-global-G"])
        self.assertEqual(py_b_only["rules"], [])
        for py_report, cwd, options in (
            (py_a, self.project_a, {"targets": ["CLAUDE.md"], "dryRun": True}),
            (py_b, self.project_b, {"targets": ["CLAUDE.md"], "dryRun": True}),
            (
                py_b_only,
                self.project_b,
                {"targets": ["CLAUDE.md"], "dryRun": True, "projectOnly": True},
            ),
        ):
            js = self.run_dsh_ops(
                [{"name": "syncProject", "args": [config, str(cwd), options]}]
            )[0]
            self.assertTrue(js["ok"], js)
            self.assertEqual(js["result"]["rules"], py_report["rules"])

    def test_sync_m04_add_existing_branches_apply_extras_and_supersedes(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        old_rule = self.make_rule(
            str(project["id"]), project["name"], "r-old-m04",
            "keep legacy footer 123", when="when release", scope="project",
        )
        candidate = self.make_rule(
            str(project["id"]), project["name"], "r-cand-m04",
            "use modern header 456", when="when release", scope="project",
            status="suggested",
        )
        self.write_rule_store(self.store_path, [old_rule, candidate])
        code, out, err = self.run_main(
            [
                "add", "--when", "when release", "--then", "use modern header 456",
                "--scope", "project", "--supersedes", "r-old-m04",
                "--tag", "release", "--file-glob", "docs/*.md",
                "--project", str(self.project_a),
            ]
        )
        self.assertEqual(code, 0, err)
        approved = json.loads(out)
        self.assertEqual(approved["action"], "approved")
        self.assertEqual(approved["rule"]["id"], "r-cand-m04")
        self.assertEqual(approved["rule"]["supersedes"], "r-old-m04")
        self.assertEqual(approved["rule"]["tags"], ["release"])
        self.assertEqual(approved["rule"]["file_globs"], ["docs/*.md"])
        stored = {r["id"]: r for r in self.read_store()["rules"]}
        self.assertEqual(stored["r-cand-m04"]["supersedes"], "r-old-m04")
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            report = RR.sync_project(
                str(self.project_a), targets=["CLAUDE.md"], dry_run=True
            )
        self.assertEqual(report["rules"], ["r-cand-m04"])

        # Existing on rule with same text applies extras and reports updated.
        code, out, err = self.run_main(
            [
                "add", "--when", "when release", "--then", "use modern header 456",
                "--scope", "project", "--tag", "updated",
                "--file-glob", "src/*.js", "--supersedes", "",
                "--project", str(self.project_a),
            ]
        )
        self.assertEqual(code, 0, err)
        updated = json.loads(out)
        self.assertEqual(updated["action"], "updated")
        self.assertEqual(updated["rule"]["tags"], ["updated"])
        self.assertEqual(updated["rule"]["file_globs"], ["src/*.js"])
        self.assertIsNone(updated["rule"]["supersedes"])

        # Off/dismissed branch keeps hint/action but persists extras.
        off_rule = self.make_rule(
            str(project["id"]), project["name"], "r-off-m04",
            "keep disabled extras rule", status="off",
        )
        self.write_rule_store(self.store_path, [off_rule])
        code, out, err = self.run_main(
            [
                "add", "--when", "", "--then", "keep disabled extras rule",
                "--tag", "offtag", "--file-glob", "*.md",
                "--project", str(self.project_a),
            ]
        )
        self.assertEqual(code, 0, err)
        off_result = json.loads(out)
        self.assertEqual(off_result["action"], "unchanged")
        self.assertIn("off", off_result["hint"])
        self.assertEqual(off_result["rule"]["tags"], ["offtag"])
        self.assertEqual(off_result["rule"]["file_globs"], ["*.md"])

        # JS parity: suggested approval with extras/supersedes, on update, off extras.
        js_store = Path(self._temp.name) / "m04-js" / "rules.json"
        self.write_rule_store(js_store, [old_rule, candidate])
        js_config = {"rulesFile": str(js_store)}
        js_ops = self.run_dsh_ops(
            [
                {
                    "name": "addRule",
                    "args": [
                        js_config, "when release", "use modern header 456",
                        str(self.project_a), "project",
                        {
                            "supersedes": "r-old-m04",
                            "tags": ["release"],
                            "fileGlobs": ["docs/*.md"],
                        },
                    ],
                },
                {
                    "name": "syncProject",
                    "args": [
                        js_config, str(self.project_a),
                        {"targets": ["CLAUDE.md"], "dryRun": True},
                    ],
                },
                {
                    "name": "addRule",
                    "args": [
                        js_config, "when release", "use modern header 456",
                        str(self.project_a), "project",
                        {
                            "supersedes": "",
                            "tags": ["updated"],
                            "fileGlobs": ["src/*.js"],
                        },
                    ],
                },
            ]
        )
        for item in js_ops:
            self.assertTrue(item["ok"], item)
        self.assertEqual(js_ops[0]["result"]["action"], "approved")
        self.assertEqual(js_ops[0]["result"]["rule"]["supersedes"], "r-old-m04")
        self.assertEqual(js_ops[0]["result"]["rule"]["tags"], ["release"])
        self.assertEqual(js_ops[1]["result"]["rules"], ["r-cand-m04"])
        self.assertEqual(js_ops[2]["result"]["action"], "updated")
        self.assertEqual(js_ops[2]["result"]["rule"]["tags"], ["updated"])
        self.assertEqual(js_ops[2]["result"]["rule"]["file_globs"], ["src/*.js"])
        self.assertIsNone(js_ops[2]["result"]["rule"]["supersedes"])
        js_off_store = Path(self._temp.name) / "m04-js-off" / "rules.json"
        self.write_rule_store(js_off_store, [off_rule])
        js_off = self.run_dsh_ops(
            [
                {
                    "name": "addRule",
                    "args": [
                        {"rulesFile": str(js_off_store)}, "", "keep disabled extras rule",
                        str(self.project_a), None,
                        {"tags": ["offtag"], "fileGlobs": ["*.md"]},
                    ],
                }
            ]
        )[0]
        self.assertTrue(js_off["ok"], js_off)
        self.assertEqual(js_off["result"]["action"], "unchanged")
        self.assertIn("off", js_off["result"]["hint"])
        self.assertEqual(js_off["result"]["rule"]["tags"], ["offtag"])

    def test_sync_m05_glob_question_emoji_parity_and_cap_selection(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        rules = [
            self.make_rule(
                str(project["id"]), project["name"], "rule-emoji-hit",
                "emoji glob hit rule", scope="global", seen_count=1,
                file_globs=["docs/file?.md"],
            )
        ]
        for index, seen in enumerate((10, 11, 12, 13, 14)):
            rules.append(
                self.make_rule(
                    str(project["id"]), project["name"], f"rule-plain-{index}",
                    f"plain rule {index}", scope="global", seen_count=seen,
                    file_globs=[],
                )
            )
        self.write_rule_store(self.store_path, rules)
        self.assertTrue(RR._glob_match("docs/file?.md", "docs/file😀.md"))
        js_glob = self.run_dsh_ops(
            [{"name": "globMatch", "args": ["docs/file?.md", "docs/file😀.md"]}]
        )[0]
        self.assertTrue(js_glob["ok"], js_glob)
        self.assertTrue(js_glob["result"])

        target = self.project_a / "CLAUDE.md"
        code, out, err = self.run_main(
            [
                "sync", "--project", str(self.project_a), "--target", "CLAUDE.md",
                "--file", "docs/file😀.md",
            ]
        )
        self.assertEqual(code, 0, err)
        py_report = json.loads(out)
        self.assertEqual(
            py_report["rules"],
            ["rule-emoji-hit", "rule-plain-4", "rule-plain-3", "rule-plain-2", "rule-plain-1"],
        )
        py_bytes = target.read_bytes()
        py_stat = target.stat()

        config = {"rulesFile": str(self.store_path)}
        target.unlink()
        js = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [
                        config, str(self.project_a),
                        {"targets": ["CLAUDE.md"], "files": ["docs/file😀.md"]},
                    ],
                }
            ]
        )[0]
        self.assertTrue(js["ok"], js)
        self.assertEqual(js["result"]["rules"], py_report["rules"])
        self.assertEqual(js["result"]["sha256"], py_report["sha256"])
        self.assertEqual(target.read_bytes(), py_bytes)
        js_stat = target.stat()

        time.sleep(0.02)
        code, out, err = self.run_main(
            [
                "sync", "--project", str(self.project_a), "--target", "CLAUDE.md",
                "--file", "docs/file😀.md",
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["targets"][0]["status"], "unchanged")
        self.assertEqual(target.stat().st_mtime_ns, js_stat.st_mtime_ns)
        self.assertEqual(target.read_bytes(), py_bytes)
        self.assertNotEqual(py_stat.st_mtime_ns, 0)

    def test_sync_m06_double_bom_preserved_parity(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        self.write_rule_store(
            self.store_path,
            [
                self.make_rule(
                    str(project["id"]), project["name"], "rule-m06",
                    "keep double bom rule", scope="global",
                )
            ],
        )
        original = b"\xef\xbb\xbf\xef\xbb\xbf" + b"# Top\r\nnotes\r\n"
        target = self.project_a / "CLAUDE.md"
        target.write_bytes(original)
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["targets"][0]["status"], "written")
        py_bytes = target.read_bytes()
        self.assertTrue(py_bytes.startswith(b"\xef\xbb\xbf\xef\xbb\xbf"))
        self.assertFalse(py_bytes.startswith(b"\xef\xbb\xbf\xef\xbb\xbf\xef\xbb\xbf"))
        body = py_bytes.decode("utf-8-sig")
        self.assertTrue(body.startswith("\ufeff# Top\r\nnotes\r\n"))
        self.assertIn("keep double bom rule", body)
        py_stat = target.stat()

        config = {"rulesFile": str(self.store_path)}
        target.write_bytes(original)
        py_bytes_before_js = py_bytes
        js = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [config, str(self.project_a), {"targets": ["CLAUDE.md"]}],
                }
            ]
        )[0]
        self.assertTrue(js["ok"], js)
        self.assertEqual(js["result"]["targets"][0]["status"], "written")
        self.assertEqual(target.read_bytes(), py_bytes)

        time.sleep(0.02)
        js_again = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [config, str(self.project_a), {"targets": ["CLAUDE.md"]}],
                }
            ]
        )[0]
        self.assertTrue(js_again["ok"], js_again)
        self.assertEqual(js_again["result"]["targets"][0]["status"], "unchanged")
        self.assertEqual(target.read_bytes(), py_bytes_before_js)
        js_stat = target.stat()
        time.sleep(0.02)
        js_again = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [config, str(self.project_a), {"targets": ["CLAUDE.md"]}],
                }
            ]
        )[0]
        self.assertTrue(js_again["ok"], js_again)
        self.assertEqual(js_again["result"]["targets"][0]["status"], "unchanged")
        self.assertEqual(target.stat().st_mtime_ns, js_stat.st_mtime_ns)
        self.assertEqual(py_stat.st_size, len(py_bytes_before_js))

    def test_sync_m07_fractional_timestamp_order_and_cap_selection(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        timestamps = [
            ("r-oldest-C", "2026-12-24T00:00:00Z"),
            ("r-newest-N", "2026-12-24T00:00:00.900Z"),
            ("r-f1", "2026-12-24T00:00:00.100Z"),
            ("r-f2", "2026-12-24T00:00:00.200Z"),
            ("r-f3", "2026-12-24T00:00:00.300Z"),
            ("r-f4", "2026-12-24T00:00:00.400Z"),
        ]
        rules = [
            self.make_rule(
                str(project["id"]), project["name"], rule_id,
                f"rule body {rule_id}", scope="global", seen_count=4,
                last_triggered_at=stamp,
            )
            for rule_id, stamp in timestamps
        ]
        self.write_rule_store(self.store_path, rules)
        target = self.project_a / "CLAUDE.md"
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        py_report = json.loads(out)
        expected = ["r-newest-N", "r-f4", "r-f3", "r-f2", "r-f1"]
        self.assertEqual(py_report["rules"], expected)
        py_bytes = target.read_bytes()

        config = {"rulesFile": str(self.store_path)}
        target.unlink()
        js = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [config, str(self.project_a), {"targets": ["CLAUDE.md"]}],
                }
            ]
        )[0]
        self.assertTrue(js["ok"], js)
        self.assertEqual(js["result"]["rules"], expected)
        self.assertEqual(js["result"]["sha256"], py_report["sha256"])
        self.assertEqual(target.read_bytes(), py_bytes)
        py_stat = target.stat()
        time.sleep(0.02)
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["targets"][0]["status"], "unchanged")
        self.assertEqual(target.stat().st_mtime_ns, py_stat.st_mtime_ns)
        self.assertEqual(target.read_bytes(), py_bytes)

    def test_sync_m08_redacts_xapp_lowercase_windows_and_root_paths(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        secret_xapp = "xapp-1-A0123456789-1234567890123-" + "f" * 40
        win_lower = r"c:\users\AliceReviewer\.ssh\id_rsa"
        win_slash = "c:/users/BobReviewer/.ssh/config"
        root_path = "/root/.ssh/config"
        then = f"use {secret_xapp} and {win_lower} and {win_slash} and {root_path}"
        self.write_rule_store(
            self.store_path,
            [
                self.make_rule(
                    str(project["id"]), project["name"], "rule-m08",
                    then, scope="global",
                )
            ],
        )
        target = self.project_a / "CLAUDE.md"
        target.write_text("# T\n", encoding="utf-8")
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        py_report = json.loads(out)
        py_bytes = target.read_bytes()
        py_text = py_bytes.decode("utf-8")
        for leaked in (secret_xapp, "AliceReviewer", "BobReviewer", "/root/.ssh"):
            self.assertNotIn(leaked, py_text)
            self.assertNotIn(leaked, out)
            self.assertNotIn(leaked, err)
        self.assertIn("[REDACTED:SLACK_TOKEN]", py_text)
        self.assertIn("[REDACTED:HOME_PATH]", py_text)
        kinds = {warning["kind"] for warning in py_report["warnings"]}
        self.assertIn("slack-token", kinds)
        self.assertIn("home-path", kinds)

        config = {"rulesFile": str(self.store_path)}
        target.write_text("# T\n", encoding="utf-8")
        js = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [config, str(self.project_a), {"targets": ["CLAUDE.md"]}],
                }
            ]
        )[0]
        self.assertTrue(js["ok"], js)
        self.assertEqual(target.read_bytes(), py_bytes)
        js_kinds = {warning["kind"] for warning in js["result"]["warnings"]}
        self.assertIn("slack-token", js_kinds)
        self.assertIn("home-path", js_kinds)
        py_stat = target.stat()
        time.sleep(0.02)
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["targets"][0]["status"], "unchanged")
        self.assertEqual(target.stat().st_mtime_ns, py_stat.st_mtime_ns)
        self.assertEqual(target.read_bytes(), py_bytes)

    def test_sync_m09_multi_target_rollback_error_and_cleanup_parity(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        self.write_rule_store(
            self.store_path,
            [
                self.make_rule(
                    str(project["id"]), project["name"], "rule-m09",
                    "keep multi target rule", scope="global",
                )
            ],
        )
        claude = self.project_a / "CLAUDE.md"
        agents = self.project_a / "AGENTS.md"
        original_claude = b"# A\nold\n"
        original_agents = b"# B\nold\n"
        claude.write_bytes(original_claude)
        agents.write_bytes(original_agents)
        real_replace = RR._replace_with_retry

        def flaky_replace(source: Path, target: Path) -> None:
            if Path(target).name == "AGENTS.md":
                raise PermissionError("injected rename failure")
            real_replace(source, target)

        with mock.patch.object(RR, "_replace_with_retry", side_effect=flaky_replace):
            with self.assertRaises(RR.RuleError) as caught:
                RR.sync_project(
                    str(self.project_a), targets=["CLAUDE.md", "AGENTS.md"]
                )
        self.assertIn("AGENTS.md", str(caught.exception))
        self.assertIn("Sync target write failed", str(caught.exception))
        self.assertEqual(claude.read_bytes(), original_claude)
        self.assertEqual(agents.read_bytes(), original_agents)
        self.assertEqual(list(self.project_a.glob(".*.tmp")), [])

        # Read-only target mode is restored to writable before temp cleanup.
        claude.write_bytes(original_claude)
        os.chmod(claude, 0o444)

        def always_fail(source: Path, target: Path) -> None:
            raise PermissionError("injected readonly rename failure")

        try:
            with mock.patch.object(RR, "_replace_with_retry", side_effect=always_fail):
                with self.assertRaises(RR.RuleError):
                    RR.sync_project(str(self.project_a), targets=["CLAUDE.md"])
            self.assertEqual(list(self.project_a.glob(".*.tmp")), [])
        finally:
            os.chmod(claude, 0o644)

        # CLI reports the sync target (not the rule store) and OSError wording.
        with mock.patch.object(RR, "sync_project", side_effect=OSError("disk full")):
            code, out, err = self.run_main(
                ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
            )
        self.assertEqual(code, 1, out)
        self.assertIn("Sync target operation failed", json.loads(err)["error"])
        self.assertNotIn("Rule store operation failed", err)

        # JS multi-target failure rolls back the first target and reports the second.
        claude.write_bytes(original_claude)
        agents.write_bytes(original_agents)
        config = {"rulesFile": str(self.store_path)}
        js = self.run_dsh_ops(
            [
                {
                    "name": "syncProjectRenameFailure",
                    "args": [
                        config,
                        str(self.project_a),
                        {"targets": ["CLAUDE.md", "AGENTS.md"]},
                        "AGENTS.md",
                    ],
                }
            ]
        )[0]
        self.assertFalse(js["ok"], js)
        self.assertIn("Sync target write failed for AGENTS.md", js["error"])
        self.assertEqual(claude.read_bytes(), original_claude)
        self.assertEqual(agents.read_bytes(), original_agents)
        self.assertEqual(list(self.project_a.glob(".*.tmp")), [])

    def test_sync_l01_fsync_failure_cleans_tmp_python_and_js(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        self.write_rule_store(
            self.store_path,
            [
                self.make_rule(
                    str(project["id"]), project["name"], "rule-l01",
                    "keep fsync cleanup rule", scope="global",
                )
            ],
        )
        target = self.project_a / "CLAUDE.md"
        real_fsync = RR.os.fsync
        calls = []

        def failing_fsync(fd: int) -> None:
            calls.append(fd)
            if len(calls) == 1:
                raise OSError("injected fsync failure")
            real_fsync(fd)

        with mock.patch.object(RR.os, "fsync", side_effect=failing_fsync):
            with self.assertRaises(RR.RuleError) as caught:
                RR.sync_project(str(self.project_a), targets=["CLAUDE.md"])
        self.assertIn("CLAUDE.md", str(caught.exception))
        self.assertFalse(target.exists())
        self.assertEqual(list(self.project_a.glob(".*.tmp")), [])

        config = {"rulesFile": str(self.store_path)}
        js = self.run_dsh_ops(
            [
                {
                    "name": "syncProjectFsyncFailure",
                    "args": [config, str(self.project_a), {"targets": ["CLAUDE.md"]}],
                }
            ]
        )[0]
        self.assertFalse(js["ok"], js)
        self.assertIn("injected fsync failure", js["error"])
        self.assertFalse(target.exists())
        self.assertEqual(list(self.project_a.glob(".*.tmp")), [])

        # A subsequent clean sync succeeds on both sides.
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["targets"][0]["status"], "created")
        self.assertIn("keep fsync cleanup rule", target.read_text(encoding="utf-8"))
        self.assertEqual(list(self.project_a.glob(".*.tmp")), [])

    def test_sync_l02_cr_only_newline_preserved_parity(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        self.write_rule_store(
            self.store_path,
            [
                self.make_rule(
                    str(project["id"]), project["name"], "rule-l02",
                    "keep cr newline rule", scope="global",
                )
            ],
        )
        original = b"# Title\rtext\r"
        target = self.project_a / "CLAUDE.md"
        target.write_bytes(original)
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["targets"][0]["status"], "written")
        py_bytes = target.read_bytes()
        self.assertNotIn(b"\n", py_bytes)
        self.assertNotIn(b"\r\n", py_bytes)
        self.assertTrue(py_bytes.startswith(b"# Title\rtext\r\r<!-- pressure-repair:start"))
        self.assertIn(b"<!-- pressure-repair:end -->\r", py_bytes)
        py_stat = target.stat()

        config = {"rulesFile": str(self.store_path)}
        target.write_bytes(original)
        js = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [config, str(self.project_a), {"targets": ["CLAUDE.md"]}],
                }
            ]
        )[0]
        self.assertTrue(js["ok"], js)
        self.assertEqual(js["result"]["targets"][0]["status"], "written")
        self.assertEqual(target.read_bytes(), py_bytes)

        time.sleep(0.02)
        js_again = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [config, str(self.project_a), {"targets": ["CLAUDE.md"]}],
                }
            ]
        )[0]
        self.assertTrue(js_again["ok"], js_again)
        self.assertEqual(js_again["result"]["targets"][0]["status"], "unchanged")
        self.assertEqual(target.read_bytes(), py_bytes)
        js_stat = target.stat()
        time.sleep(0.02)
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["targets"][0]["status"], "unchanged")
        self.assertEqual(target.stat().st_mtime_ns, js_stat.st_mtime_ns)
        self.assertEqual(py_stat.st_size, len(py_bytes))

    def test_sync_l03_feff_seen_count_trim_parity_and_selection(self) -> None:
        self.assertEqual(RR._seen_count("\ufeff5"), 1)
        self.assertEqual(RR._seen_count("\u30005"), 5)
        js_counts = self.run_dsh_ops(
            [
                {"name": "seenCountOf", "args": [{"seen_count": "\ufeff5"}]},
                {"name": "seenCountOf", "args": [{"seen_count": "\u30005"}]},
            ]
        )
        self.assertEqual([item["result"] for item in js_counts], [1, 5])

        project = RR.project_identity(str(self.project_a.resolve()))
        self.write_rule_store(
            self.store_path,
            [
                self.make_rule(
                    str(project["id"]), project["name"], "r-a-feff5",
                    "alpha rule body", scope="global", seen_count="\ufeff5",
                ),
                self.make_rule(
                    str(project["id"]), project["name"], "r-b-count3",
                    "beta rule body", scope="global", seen_count=3,
                ),
            ],
        )
        target = self.project_a / "CLAUDE.md"
        target.write_text("# T\n", encoding="utf-8")
        before_bytes = target.read_bytes()
        before_mtime = target.stat().st_mtime_ns
        code, out, err = self.run_main(
            [
                "sync", "--project", str(self.project_a), "--target", "CLAUDE.md",
                "--dry-run",
            ]
        )
        self.assertEqual(code, 0, err)
        py_report = json.loads(out)
        self.assertEqual(py_report["rules"], ["r-b-count3", "r-a-feff5"])
        config = {"rulesFile": str(self.store_path)}
        js = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [
                        config, str(self.project_a),
                        {"targets": ["CLAUDE.md"], "dryRun": True},
                    ],
                }
            ]
        )[0]
        self.assertTrue(js["ok"], js)
        self.assertEqual(js["result"]["rules"], py_report["rules"])
        self.assertEqual(js["result"]["sha256"], py_report["sha256"])
        self.assertEqual(target.read_bytes(), before_bytes)
        self.assertEqual(target.stat().st_mtime_ns, before_mtime)

    def test_sync_l04_lone_surrogate_stable_python_and_js(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        rule = self.make_rule(
            str(project["id"]), project["name"], "rule-l04",
            "prefix \ud800 suffix", scope="global",
        )
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        raw_store = json.dumps(
            {"version": 1, "rules": [rule]}, ensure_ascii=True, indent=2
        )
        self.assertIn("\\ud800", raw_store)
        self.store_path.write_text(raw_store, encoding="utf-8")

        target = self.project_a / "CLAUDE.md"
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        self.assertNotIn("Traceback", err)
        py_report = json.loads(out)
        py_bytes = target.read_bytes()
        py_text = py_bytes.decode("utf-8")
        self.assertIn("prefix \ufffd suffix", py_text)
        self.assertNotIn("\ud800", py_text)
        py_stat = target.stat()

        config = {"rulesFile": str(self.store_path)}
        target.unlink()
        js = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [config, str(self.project_a), {"targets": ["CLAUDE.md"]}],
                }
            ]
        )[0]
        self.assertTrue(js["ok"], js)
        self.assertEqual(js["result"]["targets"][0]["status"], "created")
        self.assertEqual(js["result"]["sha256"], py_report["sha256"])
        self.assertEqual(target.read_bytes(), py_bytes)
        js_stat = target.stat()
        time.sleep(0.02)
        js_again = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [config, str(self.project_a), {"targets": ["CLAUDE.md"]}],
                }
            ]
        )[0]
        self.assertTrue(js_again["ok"], js_again)
        self.assertEqual(js_again["result"]["targets"][0]["status"], "unchanged")
        self.assertEqual(target.stat().st_mtime_ns, js_stat.st_mtime_ns)
        self.assertEqual(target.read_bytes(), py_bytes)
        py_stat = target.stat()
        time.sleep(0.02)
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["targets"][0]["status"], "unchanged")
        self.assertEqual(target.stat().st_mtime_ns, py_stat.st_mtime_ns)
        self.assertEqual(target.read_bytes(), py_bytes)

    def test_sync_r01_add_null_extras_preserves_metadata_parity(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        rules = [
            self.make_rule(
                str(project["id"]), project["name"], "r-target-old",
                "old superseded body", scope="global",
            ),
            self.make_rule(
                str(project["id"]), project["name"], "r-current",
                "existing rule with extras", when="when keep extras",
                scope="global", supersedes="r-target-old",
                tags=["keep-tag"], file_globs=["docs/*.md"],
            ),
        ]
        self.write_rule_store(self.store_path, rules)
        before_py = self.store_path.read_bytes()
        code, out, err = self.run_main(
            [
                "add", "--when", "when keep extras",
                "--then", "existing rule with extras",
                "--project", str(self.project_a),
            ]
        )
        self.assertEqual(code, 0, err)
        py_add = json.loads(out)
        self.assertEqual(py_add["action"], "unchanged")
        self.assertEqual(py_add["rule"]["supersedes"], "r-target-old")
        self.assertEqual(py_add["rule"]["tags"], ["keep-tag"])
        self.assertEqual(py_add["rule"]["file_globs"], ["docs/*.md"])
        self.assertEqual(self.store_path.read_bytes(), before_py)
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            direct = RR.add_rule(
                "when keep extras", "existing rule with extras",
                str(self.project_a), tags=None, file_globs=None, supersedes=None,
            )
        self.assertEqual(direct["action"], "unchanged")
        self.assertEqual(direct["rule"]["supersedes"], "r-target-old")
        self.assertEqual(direct["rule"]["tags"], ["keep-tag"])
        self.assertEqual(direct["rule"]["file_globs"], ["docs/*.md"])
        self.assertEqual(self.store_path.read_bytes(), before_py)
        code, out, err = self.run_main(
            [
                "sync", "--project", str(self.project_a),
                "--target", "CLAUDE.md", "--dry-run",
            ]
        )
        self.assertEqual(code, 0, err)
        py_sync = json.loads(out)
        self.assertEqual(py_sync["rules"], ["r-current"])

        js_store = Path(self._temp.name) / "r01-js-rules.json"
        self.write_rule_store(js_store, rules)
        js_before = js_store.read_bytes()
        config = {"rulesFile": str(js_store)}
        js_ops = self.run_dsh_ops(
            [
                {
                    "name": "addRule",
                    "args": [
                        config, "when keep extras", "existing rule with extras",
                        str(self.project_a), None,
                        {"tags": None, "fileGlobs": None, "supersedes": None},
                    ],
                },
                {
                    "name": "addRule",
                    "args": [
                        config, "when keep extras", "existing rule with extras",
                        str(self.project_a), None,
                        {"tags": None, "file_globs": None, "supersedes": None},
                    ],
                },
                {
                    "name": "syncProject",
                    "args": [
                        config, str(self.project_a),
                        {"targets": ["CLAUDE.md"], "dryRun": True},
                    ],
                },
            ]
        )
        for item in js_ops:
            self.assertTrue(item["ok"], item)
        for item in js_ops[:2]:
            self.assertEqual(item["result"]["action"], "unchanged")
            self.assertEqual(item["result"]["rule"]["supersedes"], "r-target-old")
            self.assertEqual(item["result"]["rule"]["tags"], ["keep-tag"])
            self.assertEqual(item["result"]["rule"]["file_globs"], ["docs/*.md"])
        self.assertEqual(js_store.read_bytes(), js_before)
        stored_js = {
            rule["id"]: rule
            for rule in json.loads(js_store.read_text(encoding="utf-8"))["rules"]
        }
        self.assertEqual(stored_js["r-current"]["supersedes"], "r-target-old")
        self.assertEqual(stored_js["r-current"]["tags"], ["keep-tag"])
        self.assertEqual(stored_js["r-current"]["file_globs"], ["docs/*.md"])
        self.assertEqual(js_ops[2]["result"]["rules"], py_sync["rules"])
        self.assertEqual(js_ops[2]["result"]["sha256"], py_sync["sha256"])

    def test_sync_r02_home_path_explicit_ascii_whitespace_parity(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        then = (
            "path C:\\Users\\Bob\x1csecretfile.txt end and cmd /root\ufefffoo end"
            " and C:\\Users\\Ann\tfile end and C:/Users/Carol\x85foo ok"
        )
        self.write_rule_store(
            self.store_path,
            [
                self.make_rule(
                    str(project["id"]), project["name"], "rule-r02",
                    then, scope="global",
                )
            ],
        )
        target = self.project_a / "CLAUDE.md"
        target.write_text("# T\n", encoding="utf-8")
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        py_report = json.loads(out)
        self.assertEqual(py_report["targets"][0]["status"], "written")
        py_bytes = target.read_bytes()
        py_text = py_bytes.decode("utf-8")
        self.assertIn("[REDACTED:HOME_PATH]", py_text)
        self.assertIn("home-path", {w["kind"] for w in py_report["warnings"]})

        config = {"rulesFile": str(self.store_path)}
        time.sleep(0.02)
        js_unchanged = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [config, str(self.project_a), {"targets": ["CLAUDE.md"]}],
                }
            ]
        )[0]
        self.assertTrue(js_unchanged["ok"], js_unchanged)
        self.assertEqual(js_unchanged["result"]["targets"][0]["status"], "unchanged")
        self.assertEqual(js_unchanged["result"]["sha256"], py_report["sha256"])
        self.assertEqual(target.read_bytes(), py_bytes)

        target.write_text("# T\n", encoding="utf-8")
        js_created = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [config, str(self.project_a), {"targets": ["CLAUDE.md"]}],
                }
            ]
        )[0]
        self.assertTrue(js_created["ok"], js_created)
        self.assertEqual(js_created["result"]["targets"][0]["status"], "written")
        self.assertEqual(js_created["result"]["sha256"], py_report["sha256"])
        self.assertEqual(target.read_bytes(), py_bytes)
        js_stat = target.stat()
        time.sleep(0.02)
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["targets"][0]["status"], "unchanged")
        self.assertEqual(target.stat().st_mtime_ns, js_stat.st_mtime_ns)
        self.assertEqual(target.read_bytes(), py_bytes)

    def test_sync_r03_lone_surrogate_rule_id_sync_return_parity(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        rule = self.make_rule(
            str(project["id"]), project["name"], "rule-\ud800",
            "clean body alice@example.com", scope="global",
        )
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        raw_store = json.dumps(
            {"version": 1, "rules": [rule]}, ensure_ascii=True, indent=2
        )
        self.assertIn("\\ud800", raw_store)
        self.store_path.write_text(raw_store, encoding="utf-8")

        target = self.project_a / "CLAUDE.md"
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        self.assertNotIn("Traceback", err)
        py_report = json.loads(out)
        self.assertEqual(py_report["targets"][0]["status"], "created")
        self.assertEqual(py_report["rules"], ["rule-\ufffd"])
        self.assertTrue(
            all(w["rule_id"] == "rule-\ufffd" for w in py_report["warnings"])
        )
        self.assertTrue(py_report["warnings"])
        py_bytes = target.read_bytes()
        py_stat = target.stat()
        time.sleep(0.02)
        code, out, err = self.run_main(
            ["sync", "--project", str(self.project_a), "--target", "CLAUDE.md"]
        )
        self.assertEqual(code, 0, err)
        self.assertNotIn("Traceback", err)
        py_report2 = json.loads(out)
        self.assertEqual(py_report2["targets"][0]["status"], "unchanged")
        self.assertEqual(py_report2["rules"], ["rule-\ufffd"])
        self.assertEqual(target.stat().st_mtime_ns, py_stat.st_mtime_ns)
        self.assertEqual(target.read_bytes(), py_bytes)

        config = {"rulesFile": str(self.store_path)}
        target.unlink()
        js = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [config, str(self.project_a), {"targets": ["CLAUDE.md"]}],
                }
            ]
        )[0]
        self.assertTrue(js["ok"], js)
        self.assertEqual(js["result"]["targets"][0]["status"], "created")
        self.assertEqual(js["result"]["rules"], py_report["rules"])
        self.assertEqual(js["result"]["warnings"], py_report["warnings"])
        self.assertEqual(js["result"]["sha256"], py_report["sha256"])
        self.assertEqual(target.read_bytes(), py_bytes)
        js_stat = target.stat()
        time.sleep(0.02)
        js_again = self.run_dsh_ops(
            [
                {
                    "name": "syncProject",
                    "args": [config, str(self.project_a), {"targets": ["CLAUDE.md"]}],
                }
            ]
        )[0]
        self.assertTrue(js_again["ok"], js_again)
        self.assertEqual(js_again["result"]["targets"][0]["status"], "unchanged")
        self.assertEqual(target.stat().st_mtime_ns, js_stat.st_mtime_ns)
        self.assertEqual(target.read_bytes(), py_bytes)

    # --- Capture reliability review fixes (H-01..L-03) -------------------

    def test_capture_h01_dsh_mirrors_signals_guidance_and_parity(self) -> None:
        fixture = json.loads(
            (REPO_ROOT / "tests" / "fixtures" / "capture_corpus.json").read_text(
                encoding="utf-8"
            )
        )
        prompts = (
            [item["text"] for item in fixture["items"]]
            + list(fixture["negative_daily"])
            + list(fixture["positive_extra"])
            + list(fixture["quality_expectations"].keys())
        )
        results = self.run_dsh_ops(
            [{"name": "extractCandidate", "args": [prompt]} for prompt in prompts]
        )
        for prompt, result in zip(prompts, results):
            self.assertTrue(result["ok"], result)
            self.assertEqual(RR.extract_candidate_rule(prompt), result["result"], prompt)
        positive = [item for item in fixture["items"] if item["label"] == "positive"]
        negative = [item for item in fixture["items"] if item["label"] == "negative"]
        self.assertEqual(
            sum(
                bool(RR._REWORK_SIGNAL_RE.search(RR._normalize_text(item["text"])))
                for item in positive
            ),
            16,
        )
        self.assertEqual(
            sum(
                bool(RR._REWORK_SIGNAL_RE.search(RR._normalize_text(item["text"])))
                for item in negative
            ),
            0,
        )
        self.assertGreaterEqual(
            sum(bool(RR.extract_candidate_rule(item["text"])) for item in positive), 11
        )
        self.assertEqual(
            sum(bool(RR.extract_candidate_rule(item["text"])) for item in negative), 0
        )

        js_config = {"rulesFile": str(Path(self._temp.name) / "h01-js-rules.json")}
        context = self.run_dsh_ops(
            [{"name": "buildContext", "args": [js_config, str(self.project_a)]}]
        )[0]
        self.assertTrue(context["ok"], context)
        self.assertEqual(context["result"], RR.CAPTURE_GUIDANCE)
        self.assertIn("rule capture is ready", context["result"])
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            _project, _loaded, _active, guidance = RR.build_context(str(self.project_a))
        self.assertEqual(guidance, RR.CAPTURE_GUIDANCE)

        prompt = "That's wrong, change it to blue"
        payload = {
            "agent": {
                "session": {"id": "sess-h01", "header": {"cwd": str(self.project_a)}}
            },
            "messages": [{"role": "user", "id": "msg-h01", "content": prompt}],
        }
        js_store = Path(self._temp.name) / "h01-dsh.json"
        js_result = self.run_dsh_ops(
            [
                {
                    "name": "preStepSequence",
                    "args": [[payload], {"rulesFile": str(js_store)}],
                }
            ]
        )[0]
        self.assertTrue(js_result["ok"], js_result)
        self.assertEqual(js_result["result"][0]["messages"], 1)
        self.assertIn("change it to blue", js_result["result"][0]["text"])
        js_rules = json.loads(js_store.read_text(encoding="utf-8"))["rules"]
        self.assertEqual([rule["then"] for rule in js_rules], ["change it to blue"])
        self.assertEqual(js_rules[0]["status"], "suggested")
        code, out, err = self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps({"cwd": str(self.project_a), "prompt": prompt}),
        )
        self.assertEqual(code, 0, err)
        py_rules = self.read_store()["rules"]
        self.assertEqual([rule["then"] for rule in py_rules], ["change it to blue"])

    def test_capture_h02_daily_negatives_no_candidates_no_writes_no_queue_flood(self) -> None:
        fixture = json.loads(
            (REPO_ROOT / "tests" / "fixtures" / "capture_corpus.json").read_text(
                encoding="utf-8"
            )
        )
        negatives = fixture["negative_daily"]
        self.assertEqual(len(negatives), 65)
        js_candidates = self.run_dsh_ops(
            [{"name": "extractCandidate", "args": [prompt]} for prompt in negatives]
        )
        for prompt, result in zip(negatives, js_candidates):
            self.assertTrue(result["ok"], result)
            self.assertEqual(RR.extract_candidate_rule(prompt), "", prompt)
            self.assertEqual(result["result"], "", prompt)

        for prompt in negatives:
            code, out, err = self.run_main(
                ["hook-user-prompt"],
                stdin=json.dumps({"cwd": str(self.project_a), "prompt": prompt}),
            )
            self.assertEqual(code, 0, err)
            self.assertNotIn("Candidate rule for user approval", out)
        self.assertFalse(self.store_path.exists())

        code, out, err = self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps(
                {
                    "cwd": str(self.project_a),
                    "prompt": "还是不对，以后注释统一用中文",
                }
            ),
        )
        self.assertEqual(code, 0, err)
        context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("Candidate rule for user approval", context)
        self.assertNotIn("queue is full", context.lower())
        rules = self.read_store()["rules"]
        self.assertEqual([rule["then"] for rule in rules], ["以后注释统一用中文"])

        js_store = Path(self._temp.name) / "h02-dsh.json"
        payloads = [
            {
                "agent": {
                    "session": {
                        "id": f"neg-session-{index}",
                        "header": {"cwd": str(self.project_a)},
                    }
                },
                "messages": [
                    {
                        "role": "user",
                        "id": f"neg-message-{index}",
                        "content": prompt,
                    }
                ],
            }
            for index, prompt in enumerate(negatives)
        ]
        js_result = self.run_dsh_ops(
            [
                {
                    "name": "preStepSequence",
                    "args": [payloads, {"rulesFile": str(js_store)}],
                }
            ]
        )[0]
        self.assertTrue(js_result["ok"], js_result)
        self.assertFalse(js_store.exists())
        real_payload = {
            "agent": {
                "session": {"id": "neg-real", "header": {"cwd": str(self.project_a)}}
            },
            "messages": [
                {
                    "role": "user",
                    "id": "neg-real-message",
                    "content": "还是不对，以后注释统一用中文",
                }
            ],
        }
        js_real = self.run_dsh_ops(
            [
                {
                    "name": "preStepSequence",
                    "args": [[real_payload], {"rulesFile": str(js_store)}],
                }
            ]
        )[0]
        self.assertTrue(js_real["ok"], js_real)
        js_rules = json.loads(js_store.read_text(encoding="utf-8"))["rules"]
        self.assertEqual([rule["then"] for rule in js_rules], ["以后注释统一用中文"])

    # --- Retrieval injection layer (hybrid 2 resident + up to 3 dynamic) ---

    def test_retrieval_hybrid_budget_resident_two_dynamic_three_parity(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        other = RR.project_identity(str(self.project_b.resolve()))
        rules = [
            self.make_rule(
                project["id"], project["name"], "rule-res-high", "always high",
                always=True, reinforce_count=9,
            ),
            self.make_rule(
                project["id"], project["name"], "rule-res-mid", "always mid",
                always=True, reinforce_count=5,
            ),
            self.make_rule(
                project["id"], project["name"], "rule-res-low", "always low",
                always=True, reinforce_count=1,
            ),
            self.make_rule(
                other["id"], other["name"], "rule-global-always", "global always",
                scope="global", always=True, reinforce_count=99,
            ),
            self.make_rule(
                project["id"], project["name"], "rule-dyn-path", "adjust build pipeline",
                file_globs=["tests/**"], reinforce_count=1,
            ),
            self.make_rule(
                project["id"], project["name"], "rule-dyn-key1", "run alpha tests",
                reinforce_count=1,
            ),
            self.make_rule(
                project["id"], project["name"], "rule-dyn-key2", "run beta tests",
                reinforce_count=2,
            ),
            self.make_rule(
                project["id"], project["name"], "rule-dyn-key3", "run gamma tests",
                reinforce_count=3,
            ),
            self.make_rule(
                project["id"], project["name"], "rule-off", "run alpha tests",
                status="off",
            ),
            self.make_rule(
                project["id"], project["name"], "rule-suggested", "run alpha tests",
                status="suggested",
            ),
            self.make_rule(
                project["id"], project["name"], "rule-dismissed", "run alpha tests",
                status="dismissed",
            ),
        ]
        self.write_rule_store(self.store_path, rules)
        context = {
            "prompt": "run alpha tests",
            "files": [str(self.project_a / "tests" / "test_a.py")],
            "tags": ["tests"],
            "command": "",
            "tool": "",
        }
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            resident = RR.select_resident_rules(str(self.project_a))
            self.assertEqual(
                [rule["id"] for rule in resident],
                ["rule-res-high", "rule-res-mid"],
            )
            _, loaded, active, resident_text = RR.build_context(str(self.project_a))
            self.assertEqual(loaded, RR.MAX_RESIDENT_RULES)
            self.assertEqual(active, 8)
            self.assertIn("always high", resident_text)
            self.assertIn("always mid", resident_text)
            self.assertNotIn("always low", resident_text)
            self.assertNotIn("global always", resident_text)
            self.assertIn("6 active rule(s) are not loaded", resident_text)
            self.assertIn(RR.INJECTION_HEADER_ZH, resident_text)

            ranked = RR.find_relevant_rules(
                project["id"],
                "run alpha tests",
                limit=10,
                allowed_project_ids=RR.project_ids(str(self.project_a)),
                files=context["files"],
                tags=context["tags"],
                project_start=str(self.project_a),
            )
            ranked_ids = [rule["id"] for rule in ranked]
            self.assertEqual(ranked_ids[0], "rule-dyn-path")
            self.assertNotIn("rule-off", ranked_ids)
            self.assertNotIn("rule-suggested", ranked_ids)
            self.assertNotIn("rule-dismissed", ranked_ids)
            self.assertNotIn("rule-global-always", ranked_ids)
            self.assertEqual(
                [rule["id"] for rule in RR.find_relevant_rules(
                    project["id"],
                    "run alpha tests",
                    allowed_project_ids=RR.project_ids(str(self.project_a)),
                    files=context["files"],
                    tags=context["tags"],
                    project_start=str(self.project_a),
                )],
                ranked_ids[: RR.MAX_DYNAMIC_RULES],
            )

            result = RR.retrieve_injection(
                str(self.project_a),
                "run alpha tests",
                files=context["files"],
                tags=context["tags"],
            )
            self.assertEqual([r["id"] for r in result["resident"]], ["rule-res-high", "rule-res-mid"])
            self.assertEqual([r["id"] for r in result["dynamic"]], ranked_ids[:3])
            self.assertEqual(result["count"], RR.MAX_INJECTION_RULES)
            self.assertEqual(len(result["rules"]), 5)
            self.assertEqual(len({r["id"] for r in result["rules"]}), 5)
            self.assertEqual(
                result["fingerprint"],
                "[pr: injected 5 rules: rule-res-high, rule-res-mid, "
                "rule-dyn-path, rule-dyn-key1, rule-dyn-key3]",
            )

        js_store = Path(self._temp.name) / "retrieval-hybrid-js" / "rules.json"
        self.write_rule_store(js_store, rules)
        config = {"rulesFile": str(js_store)}
        js_results = self.run_dsh_ops(
            [
                {
                    "name": "selectResidentRules",
                    "args": [config, str(self.project_a)],
                },
                {
                    "name": "buildContext",
                    "args": [config, str(self.project_a)],
                },
                {
                    "name": "retrieveInjection",
                    "args": [config, str(self.project_a), context],
                },
            ]
        )
        for item in js_results:
            self.assertTrue(item["ok"], item)
        self.assertEqual(
            [rule["id"] for rule in js_results[0]["result"]],
            ["rule-res-high", "rule-res-mid"],
        )
        self.assertEqual(js_results[1]["result"], resident_text)
        js_retrieved = js_results[2]["result"]
        self.assertEqual(
            [rule["id"] for rule in js_retrieved["resident"]],
            [rule["id"] for rule in result["resident"]],
        )
        self.assertEqual(
            [rule["id"] for rule in js_retrieved["dynamic"]],
            [rule["id"] for rule in result["dynamic"]],
        )
        self.assertEqual(js_retrieved["count"], result["count"])
        self.assertEqual(js_retrieved["fingerprint"], result["fingerprint"])
        self.assertEqual(js_retrieved["text"], result["text"])

    def test_retrieval_bucket_ranking_hard_filters_zero_hit_and_parity(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        other = RR.project_identity(str(self.project_b.resolve()))
        rules = [
            self.make_rule(
                project["id"], project["name"], "r-path", "edit docs",
                file_globs=["tests/**"], reinforce_count=1,
            ),
            self.make_rule(
                project["id"], project["name"], "r-kw-more", "alpha beta gamma",
                reinforce_count=1,
            ),
            self.make_rule(
                project["id"], project["name"], "r-kw-few", "alpha",
                reinforce_count=1,
            ),
            self.make_rule(
                project["id"], project["name"], "r-tie-low", "alpha",
                reinforce_count=1, last_triggered_at="2020-01-01T00:00:00Z",
            ),
            self.make_rule(
                project["id"], project["name"], "r-tie-high", "alpha",
                reinforce_count=5, last_triggered_at="2024-01-01T00:00:00Z",
            ),
            self.make_rule(
                project["id"], project["name"], "r-tag", "unrelated text",
                tags=["docs"], reinforce_count=1,
            ),
            self.make_rule(
                project["id"], project["name"], "r-command", "unrelated git",
                tags=["git"], reinforce_count=1,
            ),
            self.make_rule(
                project["id"], project["name"], "r-zh-test", "提交前必须跑测试",
                reinforce_count=1,
            ),
            self.make_rule(
                project["id"], project["name"], "r-zero", "zzz qqq",
                reinforce_count=99,
            ),
            self.make_rule(
                other["id"], other["name"], "r-other", "alpha",
                reinforce_count=99,
            ),
            self.make_rule(
                project["id"], project["name"], "r-off", "alpha",
                status="off",
            ),
            self.make_rule(
                project["id"], project["name"], "r-suggested", "alpha",
                status="suggested",
            ),
            self.make_rule(
                project["id"], project["name"], "r-dismissed", "alpha",
                status="dismissed",
            ),
        ]
        self.write_rule_store(self.store_path, rules)
        files = [str(self.project_a / "tests" / "test_a.py")]
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            ranked = RR.find_relevant_rules(
                project["id"],
                "alpha beta gamma",
                limit=20,
                allowed_project_ids=RR.project_ids(str(self.project_a)),
                files=files,
                command="git commit",
                tags=["docs"],
                project_start=str(self.project_a),
            )
            ranked_ids = [rule["id"] for rule in ranked]
            self.assertEqual(ranked_ids[0], "r-path")
            self.assertLess(ranked_ids.index("r-kw-more"), ranked_ids.index("r-kw-few"))
            self.assertLess(ranked_ids.index("r-tie-high"), ranked_ids.index("r-tie-low"))
            self.assertIn("r-tag", ranked_ids)
            self.assertIn("r-command", ranked_ids)
            self.assertNotIn("r-zero", ranked_ids)
            self.assertNotIn("r-other", ranked_ids)
            self.assertNotIn("r-off", ranked_ids)
            self.assertNotIn("r-suggested", ranked_ids)
            self.assertNotIn("r-dismissed", ranked_ids)

            capped = RR.find_relevant_rules(
                project["id"],
                "alpha beta gamma",
                allowed_project_ids=RR.project_ids(str(self.project_a)),
                files=files,
                command="git commit",
                tags=["docs"],
                project_start=str(self.project_a),
            )
            self.assertEqual(len(capped), RR.MAX_DYNAMIC_RULES)

            # Zero-hit dynamic slots stay empty instead of padding.
            self.assertEqual(
                RR.find_relevant_rules(
                    project["id"],
                    "kkk",
                    allowed_project_ids=RR.project_ids(str(self.project_a)),
                    project_start=str(self.project_a),
                ),
                [],
            )
            # Exploratory question-only prompts and explicit current-instruction
            # overrides never trigger dynamic rule injection.
            self.assertEqual(
                RR.find_relevant_rules(
                    project["id"],
                    "what is this alpha?",
                    allowed_project_ids=RR.project_ids(str(self.project_a)),
                    project_start=str(self.project_a),
                ),
                [],
            )
            self.assertEqual(
                RR.find_relevant_rules(
                    project["id"],
                    "这次临时跳过测试",
                    allowed_project_ids=RR.project_ids(str(self.project_a)),
                    project_start=str(self.project_a),
                ),
                [],
            )

        js_store = Path(self._temp.name) / "retrieval-rank-js" / "rules.json"
        self.write_rule_store(js_store, rules)
        config = {"rulesFile": str(js_store)}
        js_context = {
            "files": files,
            "command": "git commit",
            "tags": ["docs"],
            "root": str(self.project_a.resolve()),
        }
        js_results = self.run_dsh_ops(
            [
                {
                    "name": "relevantRulesContext",
                    "args": [
                        config,
                        project["id"],
                        "alpha beta gamma",
                        RR.project_ids(str(self.project_a)),
                        js_context,
                    ],
                },
                {
                    "name": "relevantRulesContext",
                    "args": [
                        config,
                        project["id"],
                        "what is this alpha?",
                        RR.project_ids(str(self.project_a)),
                        {},
                    ],
                },
                {
                    "name": "relevantRulesContext",
                    "args": [
                        config,
                        project["id"],
                        "这次临时跳过测试",
                        RR.project_ids(str(self.project_a)),
                        {},
                    ],
                },
            ]
        )
        for item in js_results:
            self.assertTrue(item["ok"], item)
        self.assertEqual(
            [rule["id"] for rule in js_results[0]["result"]],
            [rule["id"] for rule in capped],
        )
        self.assertEqual(js_results[1]["result"], [])
        self.assertEqual(js_results[2]["result"], [])

        # Absolute file paths must be resolved with the root as one unit so a
        # symlink/short-path alias cannot make an in-project tests/** rule miss.
        alias_root = Path(self._temp.name) / "path-alias"
        real_root = Path(self._temp.name) / "path-real"
        real_root.mkdir(parents=True, exist_ok=True)
        alias_file = str(alias_root / "tests" / "test_a.py")
        original_resolve = Path.resolve

        def resolve_alias(value):
            text = str(value)
            if text.startswith(str(alias_root)):
                return original_resolve(real_root) / text[len(str(alias_root)):].lstrip("/\\")
            return original_resolve(value)

        with mock.patch.object(Path, "resolve", new=resolve_alias):
            normalized_alias = RR._normalize_context_path(alias_file, real_root)
        self.assertEqual(normalized_alias, "tests/test_a.py")
        js_alias = self.run_dsh_ops(
            [
                {
                    "name": "normalizeContextPathAlias",
                    "args": [alias_file, str(real_root), str(alias_root), str(real_root)],
                }
            ]
        )[0]
        self.assertTrue(js_alias["ok"], js_alias)
        self.assertEqual(js_alias["result"], normalized_alias)

    def test_retrieval_history_stats_always_add_and_legacy_defaults(self) -> None:
        code, out, err = self.run_main(
            [
                "add",
                "--then",
                "keep the build green",
                "--file-glob",
                "tests/**",
                "--tag",
                "tests",
                "--always",
                "--project",
                str(self.project_a),
            ]
        )
        self.assertEqual(code, 0, err)
        added = json.loads(out)["rule"]
        self.assertIs(added["always"], True)
        self.assertEqual(added["reinforce_count"], 1)
        self.assertEqual(added["hits"], 0)
        self.assertIs(self.read_store()["rules"][0]["always"], True)

        payload = {
            "cwd": str(self.project_a),
            "prompt": "please update the assertions in this test file",
            "files": ["tests/test_a.py"],
        }
        # Resident `--always` rule is NOT re-injected on non-rework prompts and
        # does not self-reinforce `seen_count`/`reinforce_count`/`hits`.
        for _ in (1, 2):
            code, out, err = self.run_main(
                ["hook-user-prompt"], stdin=json.dumps(payload, ensure_ascii=False)
            )
            self.assertEqual(code, 0, err)
            self.assertEqual(out, "")
            stored = self.read_store()["rules"][0]
            self.assertEqual(stored["seen_count"], 1)
            self.assertEqual(stored["reinforce_count"], 1)
            self.assertEqual(stored["hits"], 0)

        # A dynamic (global) rule IS injected on non-rework prompts, incrementing
        # only `hits` while leaving `seen_count`/`reinforce_count` unchanged.
        code, out, err = self.run_main(
            [
                "add",
                "--then",
                "run dynamic test checks",
                "--scope",
                "global",
                "--file-glob",
                "tests/**",
                "--project",
                str(self.project_a),
            ]
        )
        self.assertEqual(code, 0, err)
        dyn_id = json.loads(out)["rule"]["id"]
        for expected in (1, 2):
            code, out, err = self.run_main(
                ["hook-user-prompt"], stdin=json.dumps(payload, ensure_ascii=False)
            )
            self.assertEqual(code, 0, err)
            context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
            self.assertIn("run dynamic test checks", context)
            self.assertNotIn("keep the build green", context)
            self.assertIn(RR.INJECTION_HEADER_ZH, context)
            dyn_stored = next(r for r in self.read_store()["rules"] if r["id"] == dyn_id)
            self.assertEqual(dyn_stored["seen_count"], 1)
            self.assertEqual(dyn_stored["reinforce_count"], 1)
            self.assertEqual(dyn_stored["hits"], expected)

        code, out, err = self.run_main(
            [
                "hook-user-prompt",
            ],
            stdin=json.dumps(
                {"cwd": str(self.project_a), "prompt": "hello"},
                ensure_ascii=False,
            ),
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(out, "")
        dyn_stored = next(r for r in self.read_store()["rules"] if r["id"] == dyn_id)
        self.assertEqual(dyn_stored["hits"], 2)

        # Legacy rules read new metadata with safe defaults without rewriting.
        legacy = self.make_rule(
            RR.project_identity(str(self.project_a.resolve()))["id"],
            self.project_a.name,
            "rule-legacy-retrieval",
            "keep legacy retrieval defaults",
            seen_count=3,
        )
        self.write_rule_store(self.store_path, [legacy])
        before = self.store_path.read_bytes()
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            listed = RR.list_rules(str(self.project_a))["rules"][0]
            self.assertIs(listed["always"], False)
            self.assertEqual(listed["reinforce_count"], 3)
            self.assertEqual(listed["hits"], 0)
        self.assertEqual(self.store_path.read_bytes(), before)

        js_store = Path(self._temp.name) / "retrieval-stats-js" / "rules.json"
        self.write_rule_store(
            js_store,
            [
                self.make_rule(
                    RR.project_identity(str(self.project_a.resolve()))["id"],
                    self.project_a.name,
                    "rule-js-stats",
                    "keep the js build green",
                    file_globs=["tests/**"],
                    scope="global",
                )
            ],
        )
        js_config = {"rulesFile": str(js_store)}
        js_payloads = [
            {
                "agent": {
                    "session": {"id": "retrieval-stats", "header": {"cwd": str(self.project_a)}},
                },
                "messages": [
                    {
                        "role": "user",
                        "id": f"retrieval-stats-{index}",
                        "content": "please update the assertions",
                    }
                ],
                "files": ["tests/test_a.py"],
            }
            for index in (1, 2)
        ]
        js_results = self.run_dsh_ops(
            [
                {
                    "name": "preStepSequence",
                    "args": [js_payloads, js_config],
                }
            ]
        )[0]
        self.assertTrue(js_results["ok"], js_results)
        self.assertEqual([entry["messages"] for entry in js_results["result"]], [1, 1])
        js_rule = json.loads(js_store.read_text(encoding="utf-8"))["rules"][0]
        self.assertEqual(js_rule["seen_count"], 1)
        self.assertEqual(js_rule.get("reinforce_count", js_rule["seen_count"]), 1)
        self.assertEqual(js_rule["hits"], 2)

    def test_retrieval_mute_once_cli_prompt_session_and_dsh_parity(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        rule = self.make_rule(
            project["id"], project["name"], "rule-mute-target",
            "run the test suite before commit", file_globs=["tests/**"],
            scope="global",
        )
        self.write_rule_store(self.store_path, [rule])
        before = self.store_path.read_bytes()
        code, out, err = self.run_main(
            ["mute", rule["id"], "once", "--project", str(self.project_a)]
        )
        self.assertEqual(code, 1, err)
        self.assertEqual(out, "")
        self.assertIn("--session", err)
        self.assertEqual(self.store_path.read_bytes(), before)
        self.assertFalse((self.store_path.parent / "session-mutes.json").exists())

        # Omitting once is an explicit all-sessions mute, not a fallback for
        # accidentally losing the current session id.
        code, out, err = self.run_main(["mute", rule["id"], "--project", str(self.project_a)])
        self.assertEqual(code, 0, err)
        muted = json.loads(out)
        self.assertEqual(muted["action"], "muted")
        self.assertEqual(muted["rule_id"], rule["id"])
        self.assertEqual(muted["duration"], "global")
        self.assertEqual(self.store_path.read_bytes(), before)
        self.assertTrue(
            (self.store_path.parent / "session-mutes.json").exists()
        )

        code, out, err = self.run_main(["context", "--project", str(self.project_a)])
        self.assertEqual(code, 0, err)
        context_result = json.loads(out)
        self.assertEqual(context_result["loaded_count"], 0)
        self.assertNotIn("run the test suite before commit", context_result["context"])
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            self.assertEqual(
                RR.find_relevant_rules(
                    project["id"],
                    "run the test suite before commit",
                    files=["tests/test_a.py"],
                    project_start=str(self.project_a),
                ),
                [],
            )
            retrieved = RR.retrieve_injection(
                str(self.project_a),
                "run the test suite before commit",
                files=["tests/test_a.py"],
            )
            self.assertEqual(retrieved["rules"], [])
            self.assertEqual(retrieved["dynamic"], [])
            self.assertEqual(retrieved["count"], 0)
            self.assertEqual(
                RR.prompt_hook_context(
                    "run the test suite before commit",
                    str(self.project_a),
                    files=["tests/test_a.py"],
                ),
                "",
            )

        # Session-scoped mute only affects that session and can be cleared.
        code, _, err = self.run_main(["unmute", rule["id"], "--project", str(self.project_a)])
        self.assertEqual(code, 0, err)
        code, _, err = self.run_main(
            ["mute", rule["id"], "once", "--session", "s1", "--project", str(self.project_a)]
        )
        self.assertEqual(code, 0, err)
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}
        ):
            self.assertEqual(
                RR.find_relevant_rules(
                    project["id"],
                    "run the test suite before commit",
                    files=["tests/test_a.py"],
                    session_id="s1",
                    project_start=str(self.project_a),
                ),
                [],
            )
            self.assertEqual(
                [r["id"] for r in RR.find_relevant_rules(
                    project["id"],
                    "run the test suite before commit",
                    files=["tests/test_a.py"],
                    session_id="s2",
                    project_start=str(self.project_a),
                )],
                [rule["id"]],
            )
        code, _, err = self.run_main(
            ["unmute", rule["id"], "--session", "s1", "--project", str(self.project_a)]
        )
        self.assertEqual(code, 0, err)

        # Prompt-level one-click mute: `mute <rule-id> once`.
        code, out, err = self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps(
                {
                    "cwd": str(self.project_a),
                    "prompt": f"mute {rule['id']} once",
                    "session_id": "s-prompt",
                }
            ),
        )
        self.assertEqual(code, 0, err)
        mute_feedback = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("muted", mute_feedback.lower())
        self.assertIn(rule["id"], mute_feedback)
        code, out, err = self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps(
                {
                    "cwd": str(self.project_a),
                    "prompt": "run the test suite before commit",
                    "files": ["tests/test_a.py"],
                    "session_id": "s-prompt",
                }
            ),
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(out, "")
        code, out, err = self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps(
                {
                    "cwd": str(self.project_a),
                    "prompt": "run the test suite before commit",
                    "files": ["tests/test_a.py"],
                    "session_id": "s-other",
                }
            ),
        )
        self.assertEqual(code, 0, err)
        self.assertIn(
            "run the test suite before commit",
            json.loads(out)["hookSpecificOutput"]["additionalContext"],
        )

        # DSH shares the same session-mutes.json store and prompt command.
        js_store = Path(self._temp.name) / "retrieval-mute-js" / "rules.json"
        self.write_rule_store(js_store, [rule])
        js_config = {"rulesFile": str(js_store)}
        js_before = js_store.read_bytes()
        js_payloads = [
            {
                "agent": {
                    "session": {"id": "dsh-mute-s1", "header": {"cwd": str(self.project_a)}},
                },
                "messages": [
                    {"role": "user", "id": "mute-msg-0", "content": f"mute {rule['id']} once"}
                ],
            },
            {
                "agent": {
                    "session": {"id": "dsh-mute-s1", "header": {"cwd": str(self.project_a)}},
                },
                "messages": [
                    {
                        "role": "user",
                        "id": "mute-msg-1",
                        "content": "run the test suite before commit",
                    }
                ],
                "files": ["tests/test_a.py"],
            },
            {
                "agent": {
                    "session": {"id": "dsh-mute-s2", "header": {"cwd": str(self.project_a)}},
                },
                "messages": [
                    {
                        "role": "user",
                        "id": "mute-msg-2",
                        "content": "run the test suite before commit",
                    }
                ],
                "files": ["tests/test_a.py"],
            },
        ]
        js_muted = self.run_dsh_ops(
            [
                {
                    "name": "preStepSequence",
                    "args": [js_payloads[:2], js_config],
                }
            ]
        )[0]
        self.assertTrue(js_muted["ok"], js_muted)
        self.assertEqual(
            [entry["messages"] for entry in js_muted["result"]], [1, 0]
        )
        self.assertIn("muted", js_muted["result"][0]["text"].lower())
        self.assertIn(rule["id"], js_muted["result"][0]["text"])
        self.assertEqual(js_store.read_bytes(), js_before)
        js_other = self.run_dsh_ops(
            [
                {
                    "name": "preStepSequence",
                    "args": [[js_payloads[2]], js_config],
                }
            ]
        )[0]
        self.assertTrue(js_other["ok"], js_other)
        self.assertEqual(js_other["result"][0]["messages"], 1)
        self.assertIn("run the test suite before commit", js_other["result"][0]["text"])
        stored = json.loads(js_store.read_text(encoding="utf-8"))["rules"]
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["status"], "on")

    def test_retrieval_injection_log_fingerprint_python_and_js(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        rules = [
            self.make_rule(
                project["id"], project["name"], "rule-log-resident",
                "keep the resident red line", always=True, reinforce_count=9,
            ),
            self.make_rule(
                project["id"], project["name"], "rule-log-dynamic",
                "run tests before commit", file_globs=["tests/**"], scope="global",
            ),
        ]
        self.write_rule_store(self.store_path, rules)
        log_path = self.store_path.parent / "injection.log"
        code, out, err = self.run_main(
            [
                "retrieve",
                "--project",
                str(self.project_a),
                "--prompt",
                "run tests before commit",
                "--file",
                "tests/test_a.py",
            ]
        )
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual(result["fingerprint"], RR.injection_fingerprint(
            [r["id"] for r in result["rules"]]
        ))
        self.assertTrue(result["fingerprint"].startswith("[pr: injected 2 rules: "))
        self.assertEqual(log_path.read_text(encoding="utf-8").strip(), result["fingerprint"])

        # SessionStart writes one fingerprint line for resident rules only.
        log_path.unlink()
        code, out, err = self.run_main(
            ["hook-session-start"], stdin=json.dumps({"cwd": str(self.project_a)})
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(
            log_path.read_text(encoding="utf-8").strip(),
            "[pr: injected 1 rules: rule-log-resident]",
        )

        # Prompt dynamic injection logs the dynamic rule ids; zero-hit prompts
        # log `[pr: injected 0 rules]` for traceability.
        log_path.unlink()
        code, out, err = self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps(
                {
                    "cwd": str(self.project_a),
                    "prompt": "run tests before commit",
                    "files": ["tests/test_a.py"],
                }
            ),
        )
        self.assertEqual(code, 0, err)
        self.assertIn("run tests before commit", json.loads(out)["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(
            log_path.read_text(encoding="utf-8").strip(),
            "[pr: injected 1 rules: rule-log-dynamic]",
        )
        lines_before = log_path.read_text(encoding="utf-8")
        code, out, err = self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps({"cwd": str(self.project_a), "prompt": "hello"}),
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(out, "")
        self.assertEqual(
            log_path.read_text(encoding="utf-8"),
            lines_before + "[pr: injected 0 rules]\n",
        )

        js_store = Path(self._temp.name) / "retrieval-log-js" / "rules.json"
        self.write_rule_store(js_store, rules)
        js_log = js_store.parent / "injection.log"
        js_results = self.run_dsh_ops(
            [
                {
                    "name": "preStepSequence",
                    "args": [
                        [
                            {
                                "agent": {
                                    "session": {
                                        "id": "log-session",
                                        "header": {"cwd": str(self.project_a)},
                                    }
                                },
                                "messages": [
                                    {
                                        "role": "user",
                                        "id": "log-msg-1",
                                        "content": "run tests before commit",
                                    }
                                ],
                                "files": ["tests/test_a.py"],
                            }
                        ],
                        {"rulesFile": str(js_store)},
                    ],
                }
            ]
        )[0]
        self.assertTrue(js_results["ok"], js_results)
        self.assertIn("run tests before commit", js_results["result"][0]["text"])
        self.assertEqual(
            js_log.read_text(encoding="utf-8").strip(),
            "[pr: injected 1 rules: rule-log-dynamic]",
        )

    def test_retrieval_prestep_and_python_hook_use_task_and_tool_context(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        rules = [
            self.make_rule(
                project["id"], project["name"], "rule-tests-path",
                "keep tests focused", file_globs=["tests/**"], tags=["tests"],
                scope="global",
            ),
            self.make_rule(
                project["id"], project["name"], "rule-docs-path",
                "keep docs accurate", file_globs=["docs/**"], tags=["docs"],
                scope="global",
            ),
        ]
        self.write_rule_store(self.store_path, rules)
        code, out, err = self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps(
                {
                    "cwd": str(self.project_a),
                    "prompt": "please update these assertions",
                    "tool_call": {
                        "name": "read_file",
                        "args": {"file_path": "tests/test_a.py"},
                    },
                }
            ),
        )
        self.assertEqual(code, 0, err)
        context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("keep tests focused", context)
        self.assertNotIn("keep docs accurate", context)

        code, out, err = self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps(
                {
                    "cwd": str(self.project_a),
                    "prompt": "please revise the guide",
                    "command": "sed -n 1,20p docs/guide.md",
                    "files": ["docs/guide.md"],
                }
            ),
        )
        self.assertEqual(code, 0, err)
        context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("keep docs accurate", context)

        # A pure question with no action context injects zero dynamic rules.
        code, out, err = self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps(
                {
                    "cwd": str(self.project_a),
                    "prompt": "what is this tests concept?",
                }
            ),
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(out, "")

        js_store = Path(self._temp.name) / "retrieval-context-js" / "rules.json"
        self.write_rule_store(js_store, rules)
        js_config = {"rulesFile": str(js_store)}
        payloads = [
            {
                "agent": {
                    "session": {"id": "ctx-session", "header": {"cwd": str(self.project_a)}},
                },
                "messages": [
                    {
                        "role": "user",
                        "id": "ctx-msg-1",
                        "content": "please update these assertions",
                    }
                ],
                "files": ["tests/test_a.py"],
            },
            {
                "agent": {
                    "session": {"id": "ctx-session", "header": {"cwd": str(self.project_a)}},
                },
                "messages": [
                    {
                        "role": "user",
                        "id": "ctx-msg-1",
                        "content": "please update these assertions",
                    },
                    {
                        "role": "assistant",
                        "content": [
                            {
                                "type": "tool_use",
                                "name": "read_file",
                                "input": {"file_path": "docs/guide.md"},
                            }
                        ],
                    },
                ],
                "files": ["docs/guide.md"],
            },
        ]
        js_results = self.run_dsh_ops(
            [
                {
                    "name": "preStepSequence",
                    "args": [payloads, js_config],
                }
            ]
        )[0]
        self.assertTrue(js_results["ok"], js_results)
        entries = js_results["result"]
        self.assertEqual([entry["messages"] for entry in entries], [1, 1])
        self.assertIn("keep tests focused", entries[0]["text"])
        self.assertIn("keep docs accurate", entries[1]["text"])
        self.assertIn(RR.INJECTION_HEADER_ZH, entries[0]["text"])

    def test_capture_m01_clean_extraction_not_polluted_and_parity(self) -> None:
        cases = {
            "still wrong, keep the API stable, how do I use git tags?": "keep the API stable",
            "还是不对，只改标题颜色，用户反馈的其他问题先放着": "只改标题颜色",
            "还是不对，只改标题颜色。另外用户反馈看不懂这个提示。": "只改标题颜色",
            "错了，这个提示用户看不懂": "",
            "错了，这段引用还是不对": "",
        }
        results = self.run_dsh_ops(
            [{"name": "extractCandidate", "args": [prompt]} for prompt in cases]
        )
        for (prompt, expected), result in zip(cases.items(), results):
            self.assertTrue(result["ok"], result)
            self.assertEqual(RR.extract_candidate_rule(prompt), expected, prompt)
            self.assertEqual(result["result"], expected, prompt)

        code, out, err = self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps(
                {
                    "cwd": str(self.project_a),
                    "prompt": "还是不对，只改标题颜色，用户反馈的其他问题先放着",
                }
            ),
        )
        self.assertEqual(code, 0, err)
        context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("- 只改标题颜色", context)
        self.assertNotIn("用户反馈", context)
        js_store = Path(self._temp.name) / "m01-dsh.json"
        payload = {
            "agent": {
                "session": {"id": "m01-session", "header": {"cwd": str(self.project_a)}}
            },
            "messages": [
                {
                    "role": "user",
                    "id": "m01-message",
                    "content": "still wrong, keep the API stable, how do I use git tags?",
                }
            ],
        }
        js_result = self.run_dsh_ops(
            [
                {
                    "name": "preStepSequence",
                    "args": [[payload], {"rulesFile": str(js_store)}],
                }
            ]
        )[0]
        self.assertTrue(js_result["ok"], js_result)
        js_rules = json.loads(js_store.read_text(encoding="utf-8"))["rules"]
        self.assertEqual([rule["then"] for rule in js_rules], ["keep the API stable"])

    def test_capture_m02_cue_prefix_sync_and_fallback_guidance(self) -> None:
        cases = {
            "That's wrong, change it to blue": "change it to blue",
            "It's wrong, change it to blue": "change it to blue",
            "I wanted blue, not red": "blue, not red",
            "Wrong again — change it to UTF-8 encoding": "change it to UTF-8 encoding",
            "No, you're wrong — simpler output is better": "simpler output is better",
            "This is incorrect, I wanted you to write unit tests, not docs": "write unit tests, not docs",
            "不对，请用摄氏度单位": "请用摄氏度单位",
            "那不对，改成深灰色": "改成深灰色",
            "答案有误，以后用摄氏度单位": "以后用摄氏度单位",
            "不正确，以后日期都写成 ISO 格式": "以后日期都写成 ISO 格式",
            "That is wrong, only capitalize the first letter": "only capitalize the first letter",
            "你搞错了，简洁回答更好": "简洁回答更好",
            "No, that's incorrect — use YYYY-MM-DD for dates from now on": "use YYYY-MM-DD for dates from now on",
            "You misunderstood: never hardcode absolute Windows paths, use relative ones": "never hardcode absolute Windows paths; use relative ones",
        }
        results = self.run_dsh_ops(
            [{"name": "extractCandidate", "args": [prompt]} for prompt in cases]
        )
        for (prompt, expected), result in zip(cases.items(), results):
            self.assertTrue(result["ok"], result)
            self.assertEqual(RR.extract_candidate_rule(prompt), expected, prompt)
            self.assertEqual(result["result"], expected, prompt)

        code, out, err = self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps({"cwd": str(self.project_a), "prompt": "No, you're wrong"}),
        )
        self.assertEqual(code, 0, err)
        context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(context, RR.CAPTURE_GUIDANCE)
        self.assertFalse(self.store_path.exists())

        code, out, err = self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps(
                {
                    "cwd": str(self.project_a),
                    "prompt": "What should be included in the header?",
                }
            ),
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(out, "")

        js_store = Path(self._temp.name) / "m02-dsh.json"
        payloads = [
            {
                "agent": {
                    "session": {"id": "m02-fallback", "header": {"cwd": str(self.project_a)}}
                },
                "messages": [
                    {"role": "user", "id": "m02-msg-1", "content": "No, you're wrong"}
                ],
            },
            {
                "agent": {
                    "session": {"id": "m02-question", "header": {"cwd": str(self.project_a)}}
                },
                "messages": [
                    {
                        "role": "user",
                        "id": "m02-msg-2",
                        "content": "What should be included in the header?",
                    }
                ],
            },
        ]
        js_result = self.run_dsh_ops(
            [
                {
                    "name": "preStepSequence",
                    "args": [payloads, {"rulesFile": str(js_store)}],
                }
            ]
        )[0]
        self.assertTrue(js_result["ok"], js_result)
        self.assertEqual(js_result["result"][0]["messages"], 1)
        self.assertEqual(js_result["result"][0]["text"], RR.CAPTURE_GUIDANCE)
        self.assertEqual(js_result["result"][1]["messages"], 0)
        self.assertFalse(js_store.exists())

    def test_capture_m03_then_quality_and_approve_when_then_override(self) -> None:
        fixture = json.loads(
            (REPO_ROOT / "tests" / "fixtures" / "capture_corpus.json").read_text(
                encoding="utf-8"
            )
        )
        expectations = fixture["quality_expectations"]
        results = self.run_dsh_ops(
            [{"name": "extractCandidate", "args": [prompt]} for prompt in expectations]
        )
        for (prompt, expected), result in zip(expectations.items(), results):
            self.assertTrue(result["ok"], result)
            self.assertEqual(RR.extract_candidate_rule(prompt), expected, prompt)
            self.assertEqual(result["result"], expected, prompt)

        code, out, err = self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps(
                {"cwd": str(self.project_a), "prompt": "你改坏了，恢复原来的样子"}
            ),
        )
        self.assertEqual(code, 0, err)
        rules = self.read_store()["rules"]
        self.assertEqual(len(rules), 1)
        candidate = rules[0]
        self.assertEqual(candidate["status"], "suggested")
        self.assertEqual(candidate["when"], "")
        self.assertEqual(candidate["then"], "恢复原来的样子")
        code, out, err = self.run_main(
            [
                "approve",
                candidate["id"],
                "--when",
                "界面样式偏离预期时",
                "--then",
                "恢复界面原本的配色与版式",
                "--project",
                str(self.project_a),
            ]
        )
        self.assertEqual(code, 0, err)
        approved = json.loads(out)
        self.assertEqual(approved["action"], "approved")
        self.assertEqual(approved["rule"]["when"], "界面样式偏离预期时")
        self.assertEqual(approved["rule"]["then"], "恢复界面原本的配色与版式")
        stored = self.read_store()["rules"][0]
        self.assertEqual(stored["status"], "on")
        self.assertEqual(stored["when"], "界面样式偏离预期时")
        self.assertEqual(stored["then"], "恢复界面原本的配色与版式")
        code, out, err = self.run_main(
            ["hook-session-start"],
            stdin=json.dumps({"cwd": str(self.project_a)}),
        )
        self.assertEqual(code, 0, err)
        context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("- When 界面样式偏离预期时: 恢复界面原本的配色与版式", context)

        js_store = Path(self._temp.name) / "m03-dsh.json"
        js_config = {"rulesFile": str(js_store)}
        payload = {
            "agent": {
                "session": {"id": "m03-session", "header": {"cwd": str(self.project_a)}}
            },
            "messages": [
                {
                    "role": "user",
                    "id": "m03-message",
                    "content": "你改坏了，恢复原来的样子",
                }
            ],
        }
        js_candidate = self.run_dsh_ops(
            [{"name": "preStepSequence", "args": [[payload], js_config]}]
        )[0]
        self.assertTrue(js_candidate["ok"], js_candidate)
        js_rules = json.loads(js_store.read_text(encoding="utf-8"))["rules"]
        js_approve = self.run_dsh_ops(
            [
                {
                    "name": "approveRule",
                    "args": [
                        js_config,
                        js_rules[0]["id"],
                        str(self.project_a),
                        None,
                        {
                            "when": "界面样式偏离预期时",
                            "then": "恢复界面原本的配色与版式",
                        },
                    ],
                }
            ]
        )[0]
        self.assertTrue(js_approve["ok"], js_approve)
        self.assertEqual(js_approve["result"]["rule"]["when"], "界面样式偏离预期时")
        self.assertEqual(js_approve["result"]["rule"]["then"], "恢复界面原本的配色与版式")
        js_stored = json.loads(js_store.read_text(encoding="utf-8"))["rules"][0]
        self.assertEqual(js_stored["when"], "界面样式偏离预期时")
        self.assertEqual(js_stored["then"], "恢复界面原本的配色与版式")

    def test_capture_l01_add_updates_suggested_when_and_keeps_existing_candidates(self) -> None:
        case_b_store = Path(self._temp.name) / "l01-case-b.json"
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(case_b_store)}
        ):
            code, out, err = self.run_main(
                ["hook-user-prompt"],
                stdin=json.dumps(
                    {"cwd": str(self.project_a), "prompt": "你改坏了，恢复原来的样子"}
                ),
            )
            self.assertEqual(code, 0, err)
            rules = json.loads(case_b_store.read_text(encoding="utf-8"))["rules"]
            candidate_id = rules[0]["id"]
            code, out, err = self.run_main(
                [
                    "add",
                    "--when",
                    "界面样式需要回退时",
                    "--then",
                    "恢复原来的样子",
                    "--project",
                    str(self.project_a),
                ]
            )
            self.assertEqual(code, 0, err)
            added = json.loads(out)
            self.assertEqual(added["action"], "approved")
            self.assertEqual(added["rule"]["id"], candidate_id)
            self.assertEqual(added["rule"]["when"], "界面样式需要回退时")
            stored = json.loads(case_b_store.read_text(encoding="utf-8"))["rules"]
            self.assertEqual(len(stored), 1)
            self.assertEqual(stored[0]["status"], "on")
            self.assertEqual(stored[0]["when"], "界面样式需要回退时")

        case_a_store = Path(self._temp.name) / "l01-case-a.json"
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(case_a_store)}
        ):
            code, out, err = self.run_main(
                ["hook-user-prompt"],
                stdin=json.dumps(
                    {"cwd": str(self.project_a), "prompt": "你改坏了，恢复原来的样子"}
                ),
            )
            self.assertEqual(code, 0, err)
            code, out, err = self.run_main(
                [
                    "add",
                    "--when",
                    "界面样式偏离预期时",
                    "--then",
                    "恢复界面原本的配色与版式",
                    "--project",
                    str(self.project_a),
                ]
            )
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)["action"], "added")
            stored = json.loads(case_a_store.read_text(encoding="utf-8"))["rules"]
            self.assertEqual(
                [(rule["status"], rule["then"]) for rule in stored],
                [
                    ("suggested", "恢复原来的样子"),
                    ("on", "恢复界面原本的配色与版式"),
                ],
            )

        self.assertIn("approve <id> --when", RR.CAPTURE_GUIDANCE)
        code, out, err = self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps(
                {"cwd": str(self.project_a), "prompt": "你改坏了，恢复原来的样子"}
            ),
        )
        self.assertEqual(code, 0, err)
        context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("approve <id> --when ... --then ...", context)

        js_b_store = Path(self._temp.name) / "l01-js-b.json"
        js_b_config = {"rulesFile": str(js_b_store)}
        payload = {
            "agent": {
                "session": {"id": "l01-b", "header": {"cwd": str(self.project_a)}}
            },
            "messages": [
                {
                    "role": "user",
                    "id": "l01-b-msg",
                    "content": "你改坏了，恢复原来的样子",
                }
            ],
        }
        js_pre = self.run_dsh_ops(
            [{"name": "preStepSequence", "args": [[payload], js_b_config]}]
        )[0]
        self.assertTrue(js_pre["ok"], js_pre)
        js_add = self.run_dsh_ops(
            [
                {
                    "name": "addRule",
                    "args": [
                        js_b_config,
                        "界面样式需要回退时",
                        "恢复原来的样子",
                        str(self.project_a),
                    ],
                }
            ]
        )[0]
        self.assertTrue(js_add["ok"], js_add)
        self.assertEqual(js_add["result"]["action"], "approved")
        self.assertEqual(js_add["result"]["rule"]["when"], "界面样式需要回退时")

        js_a_store = Path(self._temp.name) / "l01-js-a.json"
        js_a_config = {"rulesFile": str(js_a_store)}
        js_pre_a = self.run_dsh_ops(
            [{"name": "preStepSequence", "args": [[payload], js_a_config]}]
        )[0]
        self.assertTrue(js_pre_a["ok"], js_pre_a)
        js_add_a = self.run_dsh_ops(
            [
                {
                    "name": "addRule",
                    "args": [
                        js_a_config,
                        "界面样式偏离预期时",
                        "恢复界面原本的配色与版式",
                        str(self.project_a),
                    ],
                }
            ]
        )[0]
        self.assertTrue(js_add_a["ok"], js_add_a)
        js_rules_a = json.loads(js_a_store.read_text(encoding="utf-8"))["rules"]
        self.assertEqual(
            [(rule["status"], rule["then"]) for rule in js_rules_a],
            [
                ("suggested", "恢复原来的样子"),
                ("on", "恢复界面原本的配色与版式"),
            ],
        )

    def test_capture_l02_repo_fixture_corpus_and_cross_language_regression(self) -> None:
        fixture_path = REPO_ROOT / "tests" / "fixtures" / "capture_corpus.json"
        self.assertTrue(fixture_path.exists())
        fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
        self.assertEqual(len(fixture["items"]), 28)
        self.assertEqual(len(fixture["negative_daily"]), 65)
        self.assertGreaterEqual(len(fixture["positive_extra"]), 12)
        joined = json.dumps(fixture, ensure_ascii=False)
        for token in ("I prefer", "incorrect", "搞反了", "我要的是", "change it to"):
            self.assertIn(token, joined)
        prompts = (
            [item["text"] for item in fixture["items"]]
            + list(fixture["negative_daily"])
            + list(fixture["positive_extra"])
        )
        results = self.run_dsh_ops(
            [{"name": "extractCandidate", "args": [prompt]} for prompt in prompts]
        )
        for prompt, result in zip(prompts, results):
            self.assertTrue(result["ok"], result)
            self.assertEqual(RR.extract_candidate_rule(prompt), result["result"], prompt)
        for item in fixture["items"]:
            candidate = RR.extract_candidate_rule(item["text"])
            if item["label"] == "negative":
                self.assertEqual(candidate, "", item["text"])
            elif item["id"] in (8, 11, 12, 13, 14, 15, 16, 17):
                self.assertNotEqual(candidate, "", item["text"])

    def test_capture_l03_changelog_capture_entry_matches_implementation(self) -> None:
        en = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        zh = (REPO_ROOT / "CHANGELOG.zh-CN.md").read_text(encoding="utf-8")
        for stale in (
            "Bare `不对` removed",
            "deduplicated to a single definition",
            "up from ~56% recall",
            "`fix it this`",
        ):
            self.assertNotIn(stale, en)
        for stale in (
            "裸 `不对` 从信号正则移除",
            "去重为唯一定义",
            "此前裸测约 56% 召回",
            "`fix it this`",
        ):
            self.assertNotIn(stale, zh)
        for expected in ("16/17", "41.2%", "11/17", "DSH", "approve"):
            self.assertIn(expected, en)
            self.assertIn(expected, zh)

    # --- Capture re-review fixes (R-01..R-05) ---------------------------

    def test_capture_r01_option_question_chunks_filter_all_clauses_and_keep_queue(self) -> None:
        fixture = json.loads(
            (REPO_ROOT / "tests" / "fixtures" / "capture_corpus.json").read_text(
                encoding="utf-8"
            )
        )
        questions = [
            "结果不对，建议用 Redis 做缓存，还是用本地内存？",
            "这个页面不对，我们可以改成红色按钮，或者换一套深色主题？",
            "代码跑得不对，我们先改成异步处理，再换回同步看看？",
            "Is this wrong, we can change it to blue, or leave it as is?",
            "Is the output broken, we should change it to YAML, or keep JSON?",
        ]
        for prompt in questions:
            self.assertIn(prompt, fixture["negative_daily"])
        js_results = self.run_dsh_ops(
            [{"name": "extractCandidate", "args": [prompt]} for prompt in questions]
            + [
                {
                    "name": "extractCandidate",
                    "args": ["still wrong, keep the API stable, how do I use git tags?"],
                }
            ]
        )
        for prompt, result in zip(questions, js_results):
            self.assertTrue(result["ok"], result)
            self.assertEqual(RR.extract_candidate_rule(prompt), "", prompt)
            self.assertEqual(result["result"], "", prompt)
        self.assertEqual(RR.extract_candidate_rule(
            "still wrong, keep the API stable, how do I use git tags?"
        ), "keep the API stable")
        self.assertEqual(js_results[-1]["result"], "keep the API stable")

        for prompt in questions:
            code, out, err = self.run_main(
                ["hook-user-prompt"],
                stdin=json.dumps({"cwd": str(self.project_a), "prompt": prompt}),
            )
            self.assertEqual(code, 0, err)
            self.assertEqual(out, "")
        self.assertFalse(self.store_path.exists())
        code, out, err = self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps(
                {"cwd": str(self.project_a), "prompt": "还是不对，以后注释统一用中文"}
            ),
        )
        self.assertEqual(code, 0, err)
        context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("Candidate rule for user approval", context)
        self.assertNotIn("queue is full", context.lower())
        rules = self.read_store()["rules"]
        self.assertEqual([rule["then"] for rule in rules], ["以后注释统一用中文"])

        js_store = Path(self._temp.name) / "r01-dsh.json"
        js_config = {"rulesFile": str(js_store)}
        payloads = [
            {
                "agent": {
                    "session": {
                        "id": f"r01-session-{index}",
                        "header": {"cwd": str(self.project_a)},
                    }
                },
                "messages": [
                    {
                        "role": "user",
                        "id": f"r01-message-{index}",
                        "content": prompt,
                    }
                ],
            }
            for index, prompt in enumerate(questions)
        ]
        js_questions = self.run_dsh_ops(
            [{"name": "preStepSequence", "args": [payloads, js_config]}]
        )[0]
        self.assertTrue(js_questions["ok"], js_questions)
        self.assertTrue(all(item["messages"] == 0 for item in js_questions["result"]))
        self.assertFalse(js_store.exists())
        js_real_payload = {
            "agent": {
                "session": {"id": "r01-real", "header": {"cwd": str(self.project_a)}}
            },
            "messages": [
                {
                    "role": "user",
                    "id": "r01-real-msg",
                    "content": "还是不对，以后注释统一用中文",
                }
            ],
        }
        js_real = self.run_dsh_ops(
            [{"name": "preStepSequence", "args": [[js_real_payload], js_config]}]
        )[0]
        self.assertTrue(js_real["ok"], js_real)
        js_rules = json.loads(js_store.read_text(encoding="utf-8"))["rules"]
        self.assertEqual([rule["then"] for rule in js_rules], ["以后注释统一用中文"])

    def test_capture_r02_clause_level_filters_preserve_corrections_and_fallback_policy(self) -> None:
        fixture = json.loads(
            (REPO_ROOT / "tests" / "fixtures" / "capture_corpus.json").read_text(
                encoding="utf-8"
            )
        )
        one_off_cases = fixture["one_off_context_positives"]
        relaxed_cases = fixture["relaxed_clause_samples"]
        self.assertEqual(len(one_off_cases), 9)
        self.assertEqual(len(relaxed_cases), 5)
        all_cases = {**one_off_cases, **relaxed_cases}
        results = self.run_dsh_ops(
            [{"name": "extractCandidate", "args": [prompt]} for prompt in all_cases]
        )
        for (prompt, expected), result in zip(all_cases.items(), results):
            self.assertTrue(result["ok"], result)
            self.assertEqual(RR.extract_candidate_rule(prompt), expected, prompt)
            self.assertEqual(result["result"], expected, prompt)

        first_prompt = "还是不对，刚才那个写法完全不对，以后所有时间戳统一用 UTC"
        code, out, err = self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps({"cwd": str(self.project_a), "prompt": first_prompt}),
        )
        self.assertEqual(code, 0, err)
        context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("以后所有时间戳统一用 UTC", context)
        self.assertEqual(
            [rule["then"] for rule in self.read_store()["rules"]],
            ["以后所有时间戳统一用 UTC"],
        )

        js_store = Path(self._temp.name) / "r02-dsh.json"
        js_config = {"rulesFile": str(js_store)}
        payload = {
            "agent": {
                "session": {"id": "r02-session", "header": {"cwd": str(self.project_a)}}
            },
            "messages": [
                {"role": "user", "id": "r02-message", "content": first_prompt}
            ],
        }
        js_result = self.run_dsh_ops(
            [{"name": "preStepSequence", "args": [[payload], js_config]}]
        )[0]
        self.assertTrue(js_result["ok"], js_result)
        self.assertEqual(js_result["result"][0]["messages"], 1)
        js_rules = json.loads(js_store.read_text(encoding="utf-8"))["rules"]
        self.assertEqual([rule["then"] for rule in js_rules], ["以后所有时间戳统一用 UTC"])

        # Fallback policy: pure question and pure one-off stay silent; other
        # strong signals without candidate still surface CAPTURE_GUIDANCE.
        fallback_store = Path(self._temp.name) / "r02-fallback.json"
        with mock.patch.dict(
            os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(fallback_store)}
        ):
            code, out, err = self.run_main(
                ["hook-user-prompt"],
                stdin=json.dumps({"cwd": str(self.project_a), "prompt": "No, you're wrong"}),
            )
            self.assertEqual(code, 0, err)
            self.assertEqual(
                json.loads(out)["hookSpecificOutput"]["additionalContext"],
                RR.CAPTURE_GUIDANCE,
            )
            for prompt in (
                "还是不对，刚才那个写法完全不对",
                "结果不对，建议用 Redis 做缓存，还是用本地内存？",
            ):
                code, out, err = self.run_main(
                    ["hook-user-prompt"],
                    stdin=json.dumps({"cwd": str(self.project_a), "prompt": prompt}),
                )
                self.assertEqual(code, 0, err)
                self.assertEqual(out, "", prompt)
        self.assertFalse(fallback_store.exists())

        js_fallback_store = Path(self._temp.name) / "r02-js-fallback.json"
        js_fallback_config = {"rulesFile": str(js_fallback_store)}
        fallback_payloads = [
            {
                "agent": {
                    "session": {"id": "r02-fb-0", "header": {"cwd": str(self.project_a)}}
                },
                "messages": [
                    {"role": "user", "id": "r02-fb-msg-0", "content": "No, you're wrong"}
                ],
            },
            {
                "agent": {
                    "session": {"id": "r02-fb-1", "header": {"cwd": str(self.project_a)}}
                },
                "messages": [
                    {
                        "role": "user",
                        "id": "r02-fb-msg-1",
                        "content": "还是不对，刚才那个写法完全不对",
                    }
                ],
            },
        ]
        js_fallback = self.run_dsh_ops(
            [{"name": "preStepSequence", "args": [fallback_payloads, js_fallback_config]}]
        )[0]
        self.assertTrue(js_fallback["ok"], js_fallback)
        self.assertEqual(js_fallback["result"][0]["messages"], 1)
        self.assertEqual(js_fallback["result"][0]["text"], RR.CAPTURE_GUIDANCE)
        self.assertEqual(js_fallback["result"][1]["messages"], 0)
        self.assertFalse(js_fallback_store.exists())

    def test_capture_r03_add_never_deletes_or_dismisses_other_suggested_candidates(self) -> None:
        prompts = [
            "不对，以后接口返回统一用驼峰命名",
            "还是不对，以后部署前必须先跑回归测试",
            "错了，不要打印敏感信息到日志",
        ]
        expected_thens = [
            "以后接口返回统一用驼峰命名",
            "以后部署前必须先跑回归测试",
            "不要打印敏感信息到日志",
        ]
        for prompt in prompts:
            code, out, err = self.run_main(
                ["hook-user-prompt"],
                stdin=json.dumps({"cwd": str(self.project_a), "prompt": prompt}),
            )
            self.assertEqual(code, 0, err)
            self.assertIn("Candidate rule for user approval", out)
        before = self.read_store()["rules"]
        self.assertEqual(
            [(rule["status"], rule["then"]) for rule in before],
            [("suggested", then) for then in expected_thens],
        )
        code, out, err = self.run_main(
            [
                "add",
                "--when",
                "提交代码前",
                "--then",
                "以后提交前先跑 ruff 检查",
                "--project",
                str(self.project_a),
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["action"], "added")
        after = self.read_store()["rules"]
        self.assertEqual(
            [(rule["status"], rule["then"]) for rule in after],
            [("suggested", then) for then in expected_thens]
            + [("on", "以后提交前先跑 ruff 检查")],
        )

        js_store = Path(self._temp.name) / "r03-dsh.json"
        js_config = {"rulesFile": str(js_store)}
        payloads = [
            {
                "agent": {
                    "session": {
                        "id": f"r03-session-{index}",
                        "header": {"cwd": str(self.project_a)},
                    }
                },
                "messages": [
                    {
                        "role": "user",
                        "id": f"r03-message-{index}",
                        "content": prompt,
                    }
                ],
            }
            for index, prompt in enumerate(prompts)
        ]
        js_pre = self.run_dsh_ops(
            [{"name": "preStepSequence", "args": [payloads, js_config]}]
        )[0]
        self.assertTrue(js_pre["ok"], js_pre)
        js_before = json.loads(js_store.read_text(encoding="utf-8"))["rules"]
        self.assertEqual(
            [(rule["status"], rule["then"]) for rule in js_before],
            [("suggested", then) for then in expected_thens],
        )
        js_add = self.run_dsh_ops(
            [
                {
                    "name": "addRule",
                    "args": [
                        js_config,
                        "提交代码前",
                        "以后提交前先跑 ruff 检查",
                        str(self.project_a),
                    ],
                }
            ]
        )[0]
        self.assertTrue(js_add["ok"], js_add)
        self.assertEqual(js_add["result"]["action"], "added")
        js_after = json.loads(js_store.read_text(encoding="utf-8"))["rules"]
        self.assertEqual(
            [(rule["status"], rule["then"]) for rule in js_after],
            [(rule["status"], rule["then"]) for rule in after],
        )

    def test_capture_r04_curved_and_straight_apostrophe_parity(self) -> None:
        pairs = {
            "That’s wrong, use camelCase for all JSON keys":
                ("That's wrong, use camelCase for all JSON keys",
                 "use camelCase for all JSON keys",
                 "use camelCase for all JSON keys"),
            "Didn’t fix it — from now on keep the pagination cursor unchanged":
                ("Didn't fix it — from now on keep the pagination cursor unchanged",
                 "from now on keep the pagination cursor unchanged",
                 "from now on keep the pagination cursor unchanged"),
            "You’re wrong — don’t hardcode timeouts":
                ("You're wrong — don't hardcode timeouts",
                 "don’t hardcode timeouts",
                 "don't hardcode timeouts"),
            "You’re wrong, change it to blue":
                ("You're wrong, change it to blue",
                 "change it to blue",
                 "change it to blue"),
        }
        prompts = []
        for curved, (straight, _curved_expected, _straight_expected) in pairs.items():
            prompts.extend([curved, straight])
        results = self.run_dsh_ops(
            [{"name": "extractCandidate", "args": [prompt]} for prompt in prompts]
        )
        expected_list = []
        for curved, (straight, curved_expected, straight_expected) in pairs.items():
            expected_list.extend([curved_expected, straight_expected])
        for prompt, expected, result in zip(prompts, expected_list, results):
            self.assertTrue(result["ok"], result)
            self.assertEqual(RR.extract_candidate_rule(prompt), expected, prompt)
            self.assertEqual(result["result"], expected, prompt)

        code, out, err = self.run_main(
            ["hook-user-prompt"],
            stdin=json.dumps(
                {
                    "cwd": str(self.project_a),
                    "prompt": "You’re wrong — don’t hardcode timeouts",
                }
            ),
        )
        self.assertEqual(code, 0, err)
        context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("don’t hardcode timeouts", context)
        self.assertIn(
            "don’t hardcode timeouts",
            [rule["then"] for rule in self.read_store()["rules"]],
        )
        js_store = Path(self._temp.name) / "r04-dsh.json"
        js_payload = {
            "agent": {
                "session": {"id": "r04", "header": {"cwd": str(self.project_a)}}
            },
            "messages": [
                {
                    "role": "user",
                    "id": "r04-msg",
                    "content": "That’s wrong, use camelCase for all JSON keys",
                }
            ],
        }
        js_result = self.run_dsh_ops(
            [
                {
                    "name": "preStepSequence",
                    "args": [[js_payload], {"rulesFile": str(js_store)}],
                }
            ]
        )[0]
        self.assertTrue(js_result["ok"], js_result)
        self.assertEqual(
            [rule["then"] for rule in json.loads(js_store.read_text(encoding="utf-8"))["rules"]],
            ["use camelCase for all JSON keys"],
        )

    def test_capture_r05_docs_match_add_and_fallback_behavior(self) -> None:
        contract_en = (REPO_ROOT / "docs" / "1.0-contract.md").read_text(encoding="utf-8")
        contract_zh = (REPO_ROOT / "docs" / "1.0-contract.zh-CN.md").read_text(encoding="utf-8")
        readme_en = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        readme_zh = (REPO_ROOT / "README.zh-CN.md").read_text(encoding="utf-8")
        changelog_en = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        changelog_zh = (REPO_ROOT / "CHANGELOG.zh-CN.md").read_text(encoding="utf-8")
        for stale in (
            "removes a similar stale hook-suggested candidate",
            "cleans up stale candidates",
        ):
            self.assertNotIn(stale, contract_en)
        for stale in (
            "清理相似的过期候选",
            "移除相似的过期候选",
            "清理相似的旧候选",
        ):
            self.assertNotIn(stale, contract_zh)
        self.assertIn("never deletes or dismisses other suggested candidates", contract_en)
        self.assertIn("不会删除或忽略其它 suggested 候选", contract_zh)
        self.assertIn("question-only or pure one-off", contract_en)
        self.assertIn("纯疑问或纯一次性", contract_zh)
        self.assertIn("question-only or pure one-off", readme_en)
        self.assertIn("纯疑问或纯一次性", readme_zh)
        self.assertIn("never deletes", changelog_en)
        self.assertIn("不会删除", changelog_zh)
        self.assertIn("(152 tests)", changelog_en)
        self.assertIn("（152 个测试）", changelog_zh)

        # Runtime check for the corrected add contract on off/dismissed/on:
        # explicit metadata applies, status/scope/when/then stay untouched.
        code, out, err = self.run_main(
            [
                "add", "--when", "old trigger", "--then", "run lint before commit",
                "--project", str(self.project_a),
            ]
        )
        self.assertEqual(code, 0, err)
        rule_id = json.loads(out)["rule"]["id"]
        code, _, err = self.run_main(
            ["disable", rule_id, "--project", str(self.project_a)]
        )
        self.assertEqual(code, 0, err)
        code, out, err = self.run_main(
            [
                "add", "--when", "new trigger", "--then", "run lint before commit",
                "--scope", "global", "--tag", "qa", "--project", str(self.project_a),
            ]
        )
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual(result["action"], "unchanged")
        stored = self.read_store()["rules"][0]
        self.assertEqual(stored["status"], "off")
        self.assertEqual(stored["when"], "old trigger")
        self.assertEqual(stored["then"], "run lint before commit")
        self.assertEqual(stored["scope"], "project")
        self.assertEqual(stored["tags"], ["qa"])


    # --- Capture second re-review fixes (R-01/R-02/N-01..N-03) ----------

    def _py_hook_in_store(self, prompt: str, store: Path) -> tuple[str, list[dict]]:
        with mock.patch.dict(os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(store)}):
            code, out, err = self.run_main(
                ["hook-user-prompt"],
                stdin=json.dumps({"cwd": str(self.project_a), "prompt": prompt}),
            )
        self.assertEqual(code, 0, err)
        context = ""
        if out.strip():
            context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        rules = (
            json.loads(store.read_text(encoding="utf-8"))["rules"]
            if store.exists()
            else []
        )
        return context, rules

    def _dsh_hook_sequence(
        self, prompts: list[str], store: Path, session_prefix: str = "fix3"
    ) -> list[dict]:
        payloads = [
            {
                "agent": {
                    "session": {
                        "id": f"{session_prefix}-session-{index}",
                        "header": {"cwd": str(self.project_a)},
                    }
                },
                "messages": [
                    {
                        "role": "user",
                        "id": f"{session_prefix}-message-{index}",
                        "content": prompt,
                    }
                ],
            }
            for index, prompt in enumerate(prompts)
        ]
        result = self.run_dsh_ops(
            [
                {
                    "name": "preStepSequence",
                    "args": [payloads, {"rulesFile": str(store)}],
                }
            ]
        )[0]
        self.assertTrue(result["ok"], result)
        return result["result"]

    def test_capture_fix3_r01_confirmation_tail_questions_never_fill_queue(self) -> None:
        fixture = json.loads(
            (REPO_ROOT / "tests" / "fixtures" / "capture_corpus.json").read_text(
                encoding="utf-8"
            )
        )
        leaks = [
            "结果不对，改成 YAML 格式，好吗？",
            "代码不对，换用深色模式，行不行？",
            "wrong again, change it to blue, what do you think?",
            "still wrong, use camelCase instead, does that sound good?",
            "Wrong again, change it to UTF-8, should we do that?",
        ]
        for prompt in leaks:
            self.assertIn(prompt, fixture["negative_daily"])
        observed = [
            "还是不对，用 Redis 缓存，你觉得怎么样？",
            "还是不对，改成深色主题，你看行不行？",
            "还是不对，改一下默认超时时间，你看呢？",
        ]
        keep_prompt = "still wrong, keep the API stable, how do I use git tags?"
        js_results = self.run_dsh_ops(
            [{"name": "extractCandidate", "args": [prompt]} for prompt in leaks + observed + [keep_prompt]]
        )
        for prompt, result in zip(leaks + observed, js_results[: len(leaks) + len(observed)]):
            self.assertTrue(result["ok"], result)
            self.assertEqual(RR.extract_candidate_rule(prompt), "", prompt)
            self.assertEqual(result["result"], "", prompt)
            self.assertTrue(RR._is_question_only_prompt(prompt), prompt)
        self.assertEqual(RR.extract_candidate_rule(keep_prompt), "keep the API stable")
        self.assertEqual(js_results[-1]["result"], "keep the API stable")

        py_store = Path(self._temp.name) / "fix3-r01.py.json"
        for prompt in leaks:
            context, rules = self._py_hook_in_store(prompt, py_store)
            self.assertEqual(context, "", prompt)
            self.assertEqual(rules, [], prompt)
        self.assertFalse(py_store.exists())
        context, rules = self._py_hook_in_store("还是不对，以后注释统一用中文", py_store)
        self.assertIn("以后注释统一用中文", context)
        self.assertNotIn("queue is full", context.lower())
        self.assertEqual([rule["then"] for rule in rules], ["以后注释统一用中文"])

        js_store = Path(self._temp.name) / "fix3-r01.js.json"
        steps = self._dsh_hook_sequence(leaks, js_store, "fix3-r01")
        self.assertTrue(all(item["messages"] == 0 for item in steps))
        self.assertFalse(js_store.exists())
        after = self._dsh_hook_sequence(
            ["还是不对，以后注释统一用中文"], js_store, "fix3-r01-real"
        )
        self.assertEqual(after[0]["messages"], 1)
        self.assertNotIn("queue is full", after[0]["text"].lower())
        js_rules = json.loads(js_store.read_text(encoding="utf-8"))["rules"]
        self.assertEqual([rule["then"] for rule in js_rules], ["以后注释统一用中文"])

    def test_capture_fix3_r02_one_off_directive_candidates_saved_both_ends(self) -> None:
        fixture = json.loads(
            (REPO_ROOT / "tests" / "fixtures" / "capture_corpus.json").read_text(
                encoding="utf-8"
            )
        )
        cases = fixture["one_off_directive_samples"]
        self.assertEqual(len(cases), 8)
        js_results = self.run_dsh_ops(
            [{"name": "extractCandidate", "args": [prompt]} for prompt in cases]
        )
        py_store = Path(self._temp.name) / "fix3-r02.py.json"
        for index, ((prompt, expected), result) in enumerate(zip(cases.items(), js_results)):
            self.assertTrue(result["ok"], result)
            self.assertEqual(RR.extract_candidate_rule(prompt), expected, prompt)
            self.assertEqual(result["result"], expected, prompt)
            context, rules = self._py_hook_in_store(
                prompt, Path(self._temp.name) / f"fix3-r02-py-{index}.json"
            )
            self.assertIn(expected, context, prompt)
            self.assertEqual([rule["then"] for rule in rules], [expected], prompt)

        for index, (prompt, expected) in enumerate(cases.items()):
            store = Path(self._temp.name) / f"fix3-r02-js-{index}.json"
            steps = self._dsh_hook_sequence([prompt], store, f"fix3-r02-{index}")
            self.assertEqual(steps[0]["messages"], 1, prompt)
            self.assertIn(expected, steps[0]["text"], prompt)
            rules = json.loads(store.read_text(encoding="utf-8"))["rules"]
            self.assertEqual([rule["then"] for rule in rules], [expected], prompt)

        # Specific-object one-off edits and preference fragments still stay out.
        guard_store = Path(self._temp.name) / "fix3-r02-guard.json"
        for guard in (
            "重做这份表格的第3行，把合计换成 SUM",
            "我理解错了你的意思，我想要蓝色，你能改一下吗？",
        ):
            self.assertEqual(RR.extract_candidate_rule(guard), "", guard)
            context, rules = self._py_hook_in_store(guard, guard_store)
            self.assertNotIn("Candidate rule for user approval", context, guard)
            self.assertEqual(rules, [], guard)
        self.assertFalse(guard_store.exists())
        guard_js = self._dsh_hook_sequence(
            [
                "重做这份表格的第3行，把合计换成 SUM",
                "我理解错了你的意思，我想要蓝色，你能改一下吗？",
            ],
            guard_store,
            "fix3-r02-guard",
        )
        self.assertTrue(
            all("Candidate rule for user approval" not in item["text"] for item in guard_js)
        )
        self.assertFalse(guard_store.exists())

    def test_capture_fix3_n01_future_rule_next_time_and_paired_one_off_parity(self) -> None:
        fixture = json.loads(
            (REPO_ROOT / "tests" / "fixtures" / "capture_corpus.json").read_text(
                encoding="utf-8"
            )
        )
        cases = fixture["future_rule_samples"]
        self.assertEqual(len(cases), 3)
        control = ("错了，下次写代码用单引号", "下次写代码用单引号")
        paired_one_off = "错了，这次先把标题改成蓝色，下次再恢复成黑色"
        prompts = list(cases) + [control[0], paired_one_off]
        results = self.run_dsh_ops(
            [{"name": "extractCandidate", "args": [prompt]} for prompt in prompts]
        )
        expected_list = list(cases.values()) + [control[1], ""]
        for index, ((prompt, expected), result) in enumerate(zip(cases.items(), results)):
            self.assertTrue(result["ok"], result)
            self.assertEqual(RR.extract_candidate_rule(prompt), expected, prompt)
            self.assertEqual(result["result"], expected, prompt)
        self.assertEqual(RR.extract_candidate_rule(control[0]), control[1])
        self.assertEqual(results[-2]["result"], control[1])
        self.assertEqual(RR.extract_candidate_rule(paired_one_off), "")
        self.assertEqual(results[-1]["result"], "")
        self.assertEqual(
            RR._split_prompt_clauses(paired_one_off) and RR._is_pure_one_off_prompt(paired_one_off),
            True,
        )

        for index, (prompt, expected) in enumerate(cases.items()):
            py_store = Path(self._temp.name) / f"fix3-n01-py-{index}.json"
            context, rules = self._py_hook_in_store(prompt, py_store)
            self.assertIn(expected, context, prompt)
            self.assertEqual([rule["then"] for rule in rules], [expected], prompt)
            js_store = Path(self._temp.name) / f"fix3-n01-js-{index}.json"
            steps = self._dsh_hook_sequence([prompt], js_store, f"fix3-n01-{index}")
            self.assertEqual(steps[0]["messages"], 1, prompt)
            self.assertIn(expected, steps[0]["text"], prompt)
            js_rules = json.loads(js_store.read_text(encoding="utf-8"))["rules"]
            self.assertEqual([rule["then"] for rule in js_rules], [expected], prompt)

        py_control_store = Path(self._temp.name) / "fix3-n01-control.py.json"
        context, rules = self._py_hook_in_store(control[0], py_control_store)
        self.assertIn(control[1], context)
        self.assertEqual([rule["then"] for rule in rules], [control[1]])
        js_control_store = Path(self._temp.name) / "fix3-n01-control.js.json"
        steps = self._dsh_hook_sequence([control[0]], js_control_store, "fix3-n01-control")
        self.assertEqual(steps[0]["messages"], 1)
        self.assertIn(control[1], steps[0]["text"])

        py_off_store = Path(self._temp.name) / "fix3-n01-off.py.json"
        context, rules = self._py_hook_in_store(paired_one_off, py_off_store)
        self.assertEqual(context, "")
        self.assertEqual(rules, [])
        self.assertFalse(py_off_store.exists())
        js_off_store = Path(self._temp.name) / "fix3-n01-off.js.json"
        steps = self._dsh_hook_sequence([paired_one_off], js_off_store, "fix3-n01-off")
        self.assertEqual(steps[0]["messages"], 0)
        self.assertFalse(js_off_store.exists())

    def test_capture_fix3_n02_id_like_prefix_stripped_parity(self) -> None:
        cases = {
            "Wrong again, I’d like blue instead": "blue instead",
            "Wrong again, I'd like blue instead": "blue instead",
            "Wrong again, I wanted blue instead": "blue instead",
        }
        results = self.run_dsh_ops(
            [{"name": "extractCandidate", "args": [prompt]} for prompt in cases]
        )
        for index, ((prompt, expected), result) in enumerate(zip(cases.items(), results)):
            self.assertTrue(result["ok"], result)
            self.assertEqual(RR.extract_candidate_rule(prompt), expected, prompt)
            self.assertEqual(result["result"], expected, prompt)
            py_store = Path(self._temp.name) / f"fix3-n02-py-{index}.json"
            context, rules = self._py_hook_in_store(prompt, py_store)
            self.assertIn(expected, context, prompt)
            self.assertEqual([rule["then"] for rule in rules], [expected], prompt)
            js_store = Path(self._temp.name) / f"fix3-n02-js-{index}.json"
            steps = self._dsh_hook_sequence([prompt], js_store, f"fix3-n02-{index}")
            self.assertEqual(steps[0]["messages"], 1, prompt)
            self.assertIn(expected, steps[0]["text"], prompt)
            js_rules = json.loads(js_store.read_text(encoding="utf-8"))["rules"]
            self.assertEqual([rule["then"] for rule in js_rules], [expected], prompt)

    def test_capture_fix3_n03_multiclause_extract_matches_stored_both_ends(self) -> None:
        fixture = json.loads(
            (REPO_ROOT / "tests" / "fixtures" / "capture_corpus.json").read_text(
                encoding="utf-8"
            )
        )
        prompt = "还是不对，这个接口不要返回 null，改成返回空对象"
        expected = "接口不要返回 null; 改成返回空对象"
        self.assertEqual(RR.extract_candidate_rule(prompt), expected)
        self.assertNotIn("；", RR.extract_candidate_rule(prompt))
        self.assertEqual(
            RR.extract_candidate_rule(prompt), RR._normalize_text(RR.extract_candidate_rule(prompt))
        )
        js_result = self.run_dsh_ops(
            [{"name": "extractCandidate", "args": [prompt]}]
        )[0]
        self.assertTrue(js_result["ok"], js_result)
        self.assertEqual(js_result["result"], expected)

        py_store = Path(self._temp.name) / "fix3-n03-py.json"
        context, rules = self._py_hook_in_store(prompt, py_store)
        self.assertIn(expected, context)
        self.assertEqual([rule["then"] for rule in rules], [expected])
        js_store = Path(self._temp.name) / "fix3-n03-js.json"
        steps = self._dsh_hook_sequence([prompt], js_store, "fix3-n03")
        self.assertEqual(steps[0]["messages"], 1)
        js_rules = json.loads(js_store.read_text(encoding="utf-8"))["rules"]
        self.assertEqual([rule["then"] for rule in js_rules], [expected])

        all_cases = {
            **fixture["one_off_context_positives"],
            **fixture["relaxed_clause_samples"],
            **fixture["one_off_directive_samples"],
            **fixture["future_rule_samples"],
        }
        js_ops = []
        py_paths = []
        for index, (sample, want) in enumerate(all_cases.items()):
            self.assertEqual(RR.extract_candidate_rule(sample), want, sample)
            py_path = Path(self._temp.name) / f"fix3-n03-all-py-{index}.json"
            py_paths.append(py_path)
            context, rules = self._py_hook_in_store(sample, py_path)
            self.assertEqual([rule["then"] for rule in rules], [want], sample)
            self.assertIn(want, context, sample)
            js_path = Path(self._temp.name) / f"fix3-n03-all-js-{index}.json"
            payload = {
                "agent": {
                    "session": {
                        "id": f"fix3-n03-all-{index}",
                        "header": {"cwd": str(self.project_a)},
                    }
                },
                "messages": [
                    {
                        "role": "user",
                        "id": f"fix3-n03-all-msg-{index}",
                        "content": sample,
                    }
                ],
            }
            js_ops.append(
                {
                    "name": "preStepSequence",
                    "args": [[payload], {"rulesFile": str(js_path)}],
                }
            )
        js_batch = self.run_dsh_ops(js_ops)
        for index, ((sample, want), result) in enumerate(zip(all_cases.items(), js_batch)):
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["result"][0]["messages"], 1, sample)
            js_path = Path(self._temp.name) / f"fix3-n03-all-js-{index}.json"
            js_rules = json.loads(js_path.read_text(encoding="utf-8"))["rules"]
            self.assertEqual([rule["then"] for rule in js_rules], [want], sample)


    def test_capture_fix4_rare_confirmation_tails_do_not_write_both_ends(self) -> None:
        fixture = json.loads(
            (REPO_ROOT / "tests" / "fixtures" / "capture_corpus.json").read_text(
                encoding="utf-8"
            )
        )
        cases = [
            "结果不对，改成 YAML 格式，中不中？",
            "代码不对，换用深色模式，妥不妥？",
            "wrong again, change it to blue, yeah?",
            "还是不对，换成 JSON 吧，eh?",
            "代码不对，换用深色模式，中吗？",
        ]
        for prompt in cases:
            self.assertIn(prompt, fixture["negative_daily"])
        keep_prompt = "still wrong, keep the API stable, how do I use git tags?"
        results = self.run_dsh_ops(
            [{"name": "extractCandidate", "args": [prompt]} for prompt in cases + [keep_prompt]]
        )
        for prompt, result in zip(cases, results[: len(cases)]):
            self.assertTrue(result["ok"], result)
            self.assertEqual(RR.extract_candidate_rule(prompt), "", prompt)
            self.assertEqual(result["result"], "", prompt)
            self.assertTrue(RR._is_question_only_prompt(prompt), prompt)
        self.assertEqual(RR.extract_candidate_rule(keep_prompt), "keep the API stable")
        self.assertEqual(results[-1]["result"], "keep the API stable")

        py_store = Path(self._temp.name) / "fix4-py.json"
        for prompt in cases:
            context, rules = self._py_hook_in_store(prompt, py_store)
            self.assertEqual(context, "", prompt)
            self.assertEqual(rules, [], prompt)
        self.assertFalse(py_store.exists())
        context, rules = self._py_hook_in_store("还是不对，以后注释统一用中文", py_store)
        self.assertIn("以后注释统一用中文", context)
        self.assertNotIn("queue is full", context.lower())
        self.assertEqual([rule["then"] for rule in rules], ["以后注释统一用中文"])

        js_store = Path(self._temp.name) / "fix4-js.json"
        steps = self._dsh_hook_sequence(cases, js_store, "fix4")
        self.assertTrue(all(item["messages"] == 0 for item in steps))
        self.assertFalse(js_store.exists())
        after = self._dsh_hook_sequence(
            ["还是不对，以后注释统一用中文"], js_store, "fix4-real"
        )
        self.assertEqual(after[0]["messages"], 1)
        self.assertNotIn("queue is full", after[0]["text"].lower())
        js_rules = json.loads(js_store.read_text(encoding="utf-8"))["rules"]
        self.assertEqual([rule["then"] for rule in js_rules], ["以后注释统一用中文"])


    def test_capture_fix4_reusable_directives_survive_confirmation_tails(self) -> None:
        cases = {
            "还是不对，以后注释统一用中文，懂吗？": "以后注释统一用中文",
            "wrong again, keep the API stable, correct?": "keep the API stable",
            "结果不对，必须改成 YAML 格式，好吗？": "必须改成 YAML 格式",
        }
        silent = [
            "结果不对，改成 YAML 格式，好吗？",
            "wrong again, change it to blue, yeah?",
        ]
        samples = list(cases) + silent
        results = self.run_dsh_ops(
            [{"name": "extractCandidate", "args": [sample]} for sample in samples]
        )
        for index, (sample, want) in enumerate(cases.items()):
            self.assertEqual(RR.extract_candidate_rule(sample), want, sample)
            self.assertEqual(results[index]["result"], want, sample)
            self.assertFalse(RR._is_question_only_prompt(sample), sample)
        for offset, sample in enumerate(silent, start=len(cases)):
            self.assertEqual(RR.extract_candidate_rule(sample), "", sample)
            self.assertEqual(results[offset]["result"], "", sample)
            self.assertTrue(RR._is_question_only_prompt(sample), sample)

        for index, (sample, want) in enumerate(cases.items()):
            py_path = Path(self._temp.name) / f"fix4-keep-py-{index}.json"
            context, rules = self._py_hook_in_store(sample, py_path)
            self.assertIn(want, context, sample)
            self.assertEqual([rule["then"] for rule in rules], [want], sample)

            js_path = Path(self._temp.name) / f"fix4-keep-js-{index}.json"
            steps = self._dsh_hook_sequence([sample], js_path, f"fix4-keep-{index}")
            self.assertEqual(steps[0]["messages"], 1, sample)
            self.assertIn(want, steps[0]["text"], sample)
            stored = json.loads(js_path.read_text(encoding="utf-8"))
            self.assertEqual([rule["then"] for rule in stored["rules"]], [want], sample)

    def test_review084_hooks_unify_retrieve_exclude_resident_and_fix_counts(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        rules = [
            self.make_rule(
                project["id"], project["name"], "rule-res-0",
                "run pytest before merging PR", always=True, reinforce_count=10, hits=0,
            ),
            self.make_rule(
                project["id"], project["name"], "rule-res-1",
                "keep pytest output concise", always=True, reinforce_count=9, hits=0,
            ),
            self.make_rule(
                project["id"], project["name"], "rule-dyn-0",
                "use pytest fixtures instead of globals", file_globs=["tests/**"], scope="global",
                seen_count=1, reinforce_count=1, hits=0,
            ),
            self.make_rule(
                project["id"], project["name"], "rule-dyn-1",
                "mock network calls in pytest runs", file_globs=["tests/**"],
                seen_count=1, reinforce_count=1, hits=0,
            ),
            self.make_rule(
                project["id"], project["name"], "rule-dyn-2",
                "clean pytest fixture cache after run", file_globs=["tests/**"],
                seen_count=1, reinforce_count=1, hits=0,
            ),
        ]
        self.write_rule_store(self.store_path, rules)
        log_path = self.store_path.parent / "injection.log"

        with mock.patch.dict(os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}):
            ctx_py = RR.prompt_hook_context(
                "run pytest fixture cache cleanup",
                str(self.project_a),
                files=["tests/test_app.py"],
                session_id="s-unified",
            )
        self.assertIn("Relevant approved rules:", ctx_py)
        self.assertNotIn("Relevant approved project rules:", ctx_py)
        self.assertNotIn("run pytest before merging PR", ctx_py)
        self.assertNotIn("keep pytest output concise", ctx_py)
        self.assertIn("use pytest fixtures instead of globals", ctx_py)
        self.assertIn("mock network calls in pytest runs", ctx_py)
        self.assertIn("clean pytest fixture cache after run", ctx_py)
        stored = {r["id"]: r for r in self.read_store()["rules"]}
        for rid in ("rule-res-0", "rule-res-1"):
            self.assertEqual(stored[rid]["hits"], 0)
            self.assertEqual(stored[rid]["seen_count"], 1)
        for rid in ("rule-dyn-0", "rule-dyn-1", "rule-dyn-2"):
            self.assertEqual(stored[rid]["hits"], 1)
            self.assertEqual(stored[rid]["seen_count"], 1)
            self.assertEqual(stored[rid]["reinforce_count"], 1)
        log_lines = log_path.read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(log_lines), 1)
        self.assertIn("rule-dyn-0", log_lines[0])
        self.assertNotIn("rule-res-0", log_lines[0])

        with mock.patch.dict(os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}):
            rework_ctx = RR.prompt_hook_context(
                "still wrong, run pytest fixture cache cleanup",
                str(self.project_a),
                files=["tests/test_app.py"],
                session_id="s-unified",
            )
        self.assertIn("Relevant approved rules:", rework_ctx)
        stored = {r["id"]: r for r in self.read_store()["rules"]}
        # Matching resident rule counts rework evidence (seen/reinforce) but
        # never increments dynamic `hits` or duplicates into dynamic text.
        self.assertEqual(stored["rule-res-0"]["hits"], 0)
        self.assertEqual(stored["rule-res-0"]["seen_count"], 2)
        self.assertEqual(stored["rule-res-0"]["reinforce_count"], 11)
        for rid in ("rule-dyn-0", "rule-dyn-1", "rule-dyn-2"):
            self.assertEqual(stored[rid]["hits"], 2)
            self.assertEqual(stored[rid]["seen_count"], 2)
            self.assertEqual(stored[rid]["reinforce_count"], 2)
        self.assertEqual(len(log_path.read_text(encoding="utf-8").strip().splitlines()), 2)

        js_store = Path(self._temp.name) / "review084-unified-js" / "rules.json"
        self.write_rule_store(js_store, rules)
        js_log = js_store.parent / "injection.log"
        js_res = self.run_dsh_ops([
            {
                "name": "preStepSequence",
                "args": [
                    [
                        {
                            "agent": {"session": {"id": "s-js", "header": {"cwd": str(self.project_a)}}},
                            "messages": [{"role": "user", "id": "u1", "content": "run pytest fixture cache cleanup"}],
                            "files": ["tests/test_app.py"],
                        },
                        {
                            "agent": {"session": {"id": "s-js", "header": {"cwd": str(self.project_a)}}},
                            "messages": [{"role": "user", "id": "u2", "content": "still wrong, run pytest fixture cache cleanup"}],
                            "files": ["tests/test_app.py"],
                        },
                    ],
                    {"rulesFile": str(js_store)},
                ],
            }
        ])[0]
        self.assertTrue(js_res["ok"], js_res)
        first_text = js_res["result"][0]["text"]
        self.assertIn("Relevant approved rules:", first_text)
        self.assertNotIn("run pytest before merging PR", first_text)
        self.assertNotIn("keep pytest output concise", first_text)
        self.assertIn("use pytest fixtures instead of globals", first_text)
        self.assertIn("mock network calls in pytest runs", first_text)
        self.assertIn("clean pytest fixture cache after run", first_text)
        js_stored = {r["id"]: r for r in json.loads(js_store.read_text(encoding="utf-8"))["rules"]}
        self.assertEqual(js_stored["rule-res-0"]["hits"], 0)
        self.assertEqual(js_stored["rule-res-0"]["seen_count"], 2)
        self.assertEqual(js_stored["rule-res-0"]["reinforce_count"], 11)
        self.assertEqual(js_stored["rule-dyn-0"]["hits"], 2)
        self.assertEqual(js_stored["rule-dyn-0"]["seen_count"], 2)
        self.assertEqual(js_stored["rule-dyn-0"]["reinforce_count"], 2)
        self.assertEqual(len(js_log.read_text(encoding="utf-8").strip().splitlines()), 2)

    def test_review084_mute_unmute_contract_alignment_and_bounds(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        rule = self.make_rule(
            project["id"], project["name"], "rule-mute-align", "keep tests deterministic"
        )
        self.write_rule_store(self.store_path, [rule])
        mutes_file = self.store_path.parent / "session-mutes.json"

        with mock.patch.dict(os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}):
            msg = RR.prompt_hook_context(f"mute {rule['id']} once", str(self.project_a), session_id=None)
        self.assertIn("could not mute", msg.lower())
        self.assertFalse(mutes_file.exists())

        code, out, err = self.run_main(
            ["mute", rule["id"], "--session", "S1", "--project", str(self.project_a)]
        )
        self.assertEqual(code, 1, err)
        self.assertIn("once", err.lower())
        self.assertFalse(mutes_file.exists())

        with mock.patch.dict(os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}):
            msg = RR.prompt_hook_context(f"mute {rule['id']}", str(self.project_a), session_id="S9")
        self.assertIn("globally", msg.lower())
        data = json.loads(mutes_file.read_text(encoding="utf-8"))["mutes"]
        self.assertEqual(list(data.keys()), ["*"])

        with mock.patch.dict(os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}):
            RR.mute_rule_once(rule["id"], str(self.project_a), session_id="S2", once=True)
            unmuted = RR.unmute_rule(rule["id"], str(self.project_a), session_id="S2")
        self.assertEqual(unmuted["action"], "unmuted")
        self.assertTrue(unmuted["still_muted_globally"])
        self.assertIn("globally", unmuted["hint"].lower())

        with mock.patch.dict(os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}):
            RR.mute_rule_once(rule["id"], str(self.project_a), session_id="S3", once=True)
            cleared = RR.unmute_rule(rule["id"], str(self.project_a), session_id=None)
        self.assertEqual(cleared["action"], "unmuted")
        self.assertIn("*", cleared["removed_sessions"])
        self.assertIn("S3", cleared["removed_sessions"])
        self.assertEqual(json.loads(mutes_file.read_text(encoding="utf-8"))["mutes"], {})

        with mock.patch.dict(os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}):
            RR.mute_rule_once(rule["id"], str(self.project_a), session_id="S4", once=True)
            unmute_msg = RR.prompt_hook_context(f"unmute {rule['id']}", str(self.project_a))
            err_msg = RR.prompt_hook_context("mute rule-does-not-exist once", str(self.project_a), session_id="S4")
        self.assertIn("unmuted", unmute_msg.lower())
        self.assertIn("could not mute", err_msg.lower())

        mutes = {"*": [rule["id"]]}
        for idx in range(205):
            mutes[f"sess-{idx}"] = [rule["id"]]
        with mock.patch.dict(os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}):
            RR._write_session_mutes(mutes, mutes_file)
        pruned = json.loads(mutes_file.read_text(encoding="utf-8"))["mutes"]
        self.assertIn("*", pruned)
        self.assertEqual(len([k for k in pruned if k != "*"]), 200)
        self.assertNotIn("sess-0", pruned)
        self.assertIn("sess-204", pruned)

        js_store = Path(self._temp.name) / "review084-mute-js" / "rules.json"
        self.write_rule_store(js_store, [rule])
        js_cfg = {"rulesFile": str(js_store)}
        js_mutes_file = js_store.parent / "session-mutes.json"
        js_ops = self.run_dsh_ops([
            {"name": "preStepSequence", "args": [[
                {"agent": {"session": {"header": {"cwd": str(self.project_a)}}},
                 "messages": [{"role": "user", "id": "m0", "content": f"mute {rule['id']} once"}]},
            ], js_cfg]},
            {"name": "muteRuleOnce", "args": [js_cfg, rule["id"], str(self.project_a), None, False]},
            {"name": "muteRuleOnce", "args": [js_cfg, rule["id"], str(self.project_a), "S2", True]},
            {"name": "unmuteRule", "args": [js_cfg, rule["id"], str(self.project_a), "S2"]},
            {"name": "unmuteRule", "args": [js_cfg, rule["id"], str(self.project_a), None]},
        ])
        self.assertTrue(js_ops[0]["ok"], js_ops[0])
        self.assertIn("could not mute", js_ops[0]["result"][0]["text"].lower())
        self.assertTrue(js_ops[1]["ok"], js_ops[1])
        self.assertTrue(js_ops[2]["ok"], js_ops[2])
        self.assertTrue(js_ops[3]["ok"], js_ops[3])
        self.assertTrue(js_ops[3]["result"]["still_muted_globally"])
        self.assertTrue(js_ops[4]["ok"], js_ops[4])
        self.assertEqual(js_ops[4]["result"]["action"], "unmuted")
        self.assertEqual(json.loads(js_mutes_file.read_text(encoding="utf-8"))["mutes"], {})

    def test_review084_whitespace_normalization_parity(self) -> None:
        samples = ["测试\x1c条件", "规则A\ufeff条件", "a\x85b"]
        py_results = []
        js_store = Path(self._temp.name) / "review084-ws-js" / "rules.json"
        with mock.patch.dict(os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}):
            for text in samples:
                res = RR.add_rule(text, f"then {text}", str(self.project_a))["rule"]
                py_results.append((res["when"], res["id"]))
        js_ops = self.run_dsh_ops([
            {"name": "addRule", "args": [{"rulesFile": str(js_store)}, text, f"then {text}", str(self.project_a)]}
            for text in samples
        ])
        for sample, (py_when, py_id), js_op in zip(samples, py_results, js_ops):
            self.assertTrue(js_op["ok"], f"{sample!r}: {js_op}")
            js_rule = js_op["result"]["rule"]
            self.assertEqual(js_rule["when"], py_when, sample)
            self.assertEqual(js_rule["id"], py_id, sample)
        self.assertEqual(py_results[0][0], "测试 条件")
        self.assertEqual(py_results[1][0], "规则A\ufeff条件")
        self.assertEqual(py_results[2][0], "a b")

    def test_review084_antigravity_and_core_python_version_guard(self) -> None:
        fake_310 = mock.Mock(major=3, minor=10, micro=12, releaselevel="final", serial=0)
        with mock.patch.object(sys, "version_info", fake_310):
            with self.assertRaises(RR.RuleError) as ctx:
                RR._require_supported_python()
            self.assertIn("Python 3.12+ is required", str(ctx.exception))
            with self.assertRaises(RR.RuleError):
                RR.add_rule("w", "t", str(self.project_a))
            with self.assertRaises(RR.RuleError):
                RR.build_context(str(self.project_a))
            with self.assertRaises(RR.RuleError):
                RR.prompt_hook_context("hello", str(self.project_a))

        import importlib.util
        hook_path = REPO_ROOT / "adapters" / "antigravity" / "hooks" / "pr_hook.py"
        spec = importlib.util.spec_from_file_location("agy_pr_hook_guard_test", hook_path)
        hook_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hook_mod)
        stdout = io.StringIO()
        stderr = io.StringIO()
        with (
            mock.patch.object(sys, "version_info", fake_310),
            mock.patch.object(sys, "stdin", io.StringIO(json.dumps({"cwd": str(self.project_a)}))),
            mock.patch.object(sys, "stdout", stdout),
            mock.patch.object(sys, "stderr", stderr),
        ):
            rc = hook_mod.main(["pr_hook.py", "SessionStart"])
        self.assertEqual(rc, 0)
        self.assertEqual(stdout.getvalue().strip(), "{}")
        self.assertIn("Python 3.12+ is required", stderr.getvalue())

    def test_review084_sync_reuses_retrieval_tag_and_file_matching_parity(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        rules = [
            self.make_rule(
                project["id"], project["name"], "rule-sync-spec",
                "follow spec naming", tags=["spec"], seen_count=1,
            ),
            self.make_rule(
                project["id"], project["name"], "rule-sync-glob",
                "keep tests focused", file_globs=["tests/**"], seen_count=1,
            ),
            self.make_rule(
                project["id"], project["name"], "rule-sync-py",
                "use type hints in py", file_globs=["*.py"], seen_count=1,
            ),
        ]
        for idx in range(5):
            rules.append(
                self.make_rule(
                    project["id"], project["name"], f"rule-sync-bg-{idx}",
                    f"background preference {idx}", seen_count=20 + idx,
                )
            )
        self.write_rule_store(self.store_path, rules)
        abs_test_file = str((self.project_a / "tests" / "test_a.py").resolve())
        with mock.patch.dict(os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}):
            sync_tag = RR.sync_project(str(self.project_a), tags=["test"], dry_run=True)
            sync_abs = RR.sync_project(str(self.project_a), files=[abs_test_file], dry_run=True)
            sync_dot = RR.sync_project(str(self.project_a), files=["./tests/test_a.py"], dry_run=True)
        self.assertIn("rule-sync-spec", sync_tag["rules"])
        self.assertIn("rule-sync-glob", sync_abs["rules"])
        self.assertIn("rule-sync-py", sync_abs["rules"])
        self.assertIn("rule-sync-glob", sync_dot["rules"])
        self.assertIn("rule-sync-py", sync_dot["rules"])

        js_ops = self.run_dsh_ops([
            {"name": "syncProject", "args": [{"rulesFile": str(self.store_path)}, str(self.project_a), {"tags": ["test"], "dryRun": True}]},
            {"name": "syncProject", "args": [{"rulesFile": str(self.store_path)}, str(self.project_a), {"files": [abs_test_file], "dryRun": True}]},
            {"name": "syncProject", "args": [{"rulesFile": str(self.store_path)}, str(self.project_a), {"files": ["./tests/test_a.py"], "dryRun": True}]},
        ])
        for op, expected in zip(js_ops, (sync_tag, sync_abs, sync_dot)):
            self.assertTrue(op["ok"], op)
            self.assertEqual(op["result"]["rules"], expected["rules"])

    def test_review084_add_off_global_cross_project_scope_check_parity(self) -> None:
        with mock.patch.dict(os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}):
            created = RR.add_rule("", "keep off global scope safe", str(self.project_a), scope="global")["rule"]
            RR.change_status(created["id"], "off", str(self.project_a))
            with self.assertRaises(RR.RuleError) as ctx:
                RR.add_rule("", "keep off global scope safe", str(self.project_b), scope="project")
            self.assertIn("different project", str(ctx.exception).lower())
            owner_res = RR.add_rule("", "keep off global scope safe", str(self.project_a), scope="project")
            self.assertEqual(owner_res["action"], "unchanged")
            self.assertEqual(owner_res["rule"]["scope"], "global")
            self.assertIn("scope unchanged", owner_res["hint"].lower())
            self.assertIn("keeps scope", owner_res["hint"].lower())

        js_ops = self.run_dsh_ops([
            {"name": "addRule", "args": [{"rulesFile": str(self.store_path)}, "", "keep off global scope safe", str(self.project_b), "project"]},
            {"name": "addRule", "args": [{"rulesFile": str(self.store_path)}, "", "keep off global scope safe", str(self.project_a), "project"]},
        ])
        self.assertFalse(js_ops[0]["ok"], js_ops[0])
        self.assertIn("different project", js_ops[0]["error"].lower())
        self.assertTrue(js_ops[1]["ok"], js_ops[1])
        self.assertEqual(js_ops[1]["result"]["action"], "unchanged")
        self.assertEqual(js_ops[1]["result"]["rule"]["scope"], "global")
        self.assertIn("scope unchanged", js_ops[1]["result"]["hint"].lower())
        self.assertIn("keeps scope", js_ops[1]["result"]["hint"].lower())

    def test_review63b7fbd_unmute_once_when_only_globally_muted_parity(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        rule = self.make_rule(
            project["id"], project["name"], "rule-global-only-mute",
            "keep global mute warning clear", scope="global",
        )
        self.write_rule_store(self.store_path, [rule])
        prompts = [
            f"unmute {rule['id']} once",      # never muted -> is not currently muted
            f"mute {rule['id']}",             # global mute (*)
            f"unmute {rule['id']} once",      # unchanged + still muted globally
            f"unmute {rule['id']} once",      # unchanged + still muted globally (repeat)
            f"mute {rule['id']} once",        # session mute S2 on top of global *
            f"unmute {rule['id']} once",      # removed S2, still muted globally
            f"unmute {rule['id']}",           # clears global * across all sessions
        ]
        mutes_file = self.store_path.parent / "session-mutes.json"
        with mock.patch.dict(os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}):
            py_texts = []
            for idx, prompt in enumerate(prompts):
                py_texts.append(
                    RR.prompt_hook_context(prompt, str(self.project_a), session_id="S2")
                )
                if idx == 3:
                    mutes_now = json.loads(mutes_file.read_text(encoding="utf-8"))["mutes"]
                    self.assertEqual(mutes_now, {"*": [rule["id"]]})
                if idx == 5:
                    mutes_now = json.loads(mutes_file.read_text(encoding="utf-8"))["mutes"]
                    self.assertEqual(mutes_now, {"*": [rule["id"]]})
        after_mutes = json.loads(mutes_file.read_text(encoding="utf-8"))["mutes"]
        self.assertNotIn(rule["id"], after_mutes.get("*", []))
        self.assertFalse(RR._muted_rule_ids("S2"))

        expected = [
            f"Pressure Repair: {rule['id']} is not currently muted.",
            f"Pressure Repair: muted {rule['id']} globally (all sessions).",
            (
                f"Pressure Repair: {rule['id']} is still muted globally "
                f"(not session-muted in this session). Run `unmute {rule['id']}` "
                "without 'once' to clear the global mute."
            ),
            (
                f"Pressure Repair: {rule['id']} is still muted globally "
                f"(not session-muted in this session). Run `unmute {rule['id']}` "
                "without 'once' to clear the global mute."
            ),
            f'Pressure Repair: muted {rule["id"]} for session "S2".',
            (
                f'Pressure Repair: unmuted {rule["id"]} for session "S2", '
                f"but it is still muted globally. Run `unmute {rule['id']}` to clear the global mute."
            ),
            f"Pressure Repair: unmuted {rule['id']} across all sessions.",
        ]
        self.assertEqual(py_texts, expected)

        js_store = Path(self._temp.name) / "review63-unmute-js" / "rules.json"
        self.write_rule_store(js_store, [rule])
        js_cfg = {"rulesFile": str(js_store)}
        payloads = [
            {
                "agent": {"session": {"id": "S2", "header": {"cwd": str(self.project_a)}}},
                "messages": [{"role": "user", "id": f"u{idx + 1}", "content": prompt}],
            }
            for idx, prompt in enumerate(prompts)
        ]
        js_ops = self.run_dsh_ops([
            {"name": "preStepSequence", "args": [payloads, js_cfg]},
        ])
        self.assertTrue(js_ops[0]["ok"], js_ops[0])
        self.assertEqual([entry["text"] for entry in js_ops[0]["result"]], py_texts)
        self.assertEqual([entry["messages"] for entry in js_ops[0]["result"]], [1] * len(prompts))
        js_mutes = json.loads(
            (js_store.parent / "session-mutes.json").read_text(encoding="utf-8")
        )["mutes"]
        self.assertNotIn(rule["id"], js_mutes.get("*", []))

    def test_review63b7fbd_mute_command_feff_prefix_parity(self) -> None:
        project = RR.project_identity(str(self.project_a.resolve()))
        rule = self.make_rule(
            project["id"], project["name"], "rule-feff-mute",
            "do not mute on BOM prefix", scope="global",
        )
        self.write_rule_store(self.store_path, [rule])
        mutes_file = self.store_path.parent / "session-mutes.json"
        bom_prompts = [
            f"\ufeffmute {rule['id']}",
            f" \ufeffmute {rule['id']}",
            f"\ufeffunmute {rule['id']}",
            f"\ufeffmute {rule['id']} once",
            f"\ufeff unmute {rule['id']}",
        ]
        for prompt in bom_prompts:
            self.assertIsNone(RR._parse_mute_command(prompt), repr(prompt))
        self.assertEqual(RR._parse_mute_command(f" \tMUTE\u3000{rule['id']}\n"), ("mute", rule["id"], False))
        self.assertEqual(
            RR._parse_mute_command(f"\u00a0unmute {rule['id']} once\u00a0"),
            ("unmute", rule["id"], True),
        )

        mute_feedback_prefixes = (
            "Pressure Repair: muted ",
            "Pressure Repair: unmuted ",
            "Pressure Repair: could not mute ",
            "Pressure Repair: could not unmute ",
            "Pressure Repair: cannot unmute ",
        )
        with mock.patch.dict(os.environ, {"PRESSURE_REPAIR_RULES_FILE": str(self.store_path)}):
            for prompt in bom_prompts:
                text = RR.prompt_hook_context(prompt, str(self.project_a), session_id="S1")
                self.assertFalse(text.startswith(mute_feedback_prefixes), (prompt, text))
                self.assertFalse(mutes_file.exists(), repr(prompt))
            # Positive controls: shared non-ASCII whitespace still matches; plain commands still mute/unmute.
            self.assertEqual(
                RR.prompt_hook_context(f"\u3000mute\t{rule['id']}\u00a0", str(self.project_a), session_id="S1"),
                f"Pressure Repair: muted {rule['id']} globally (all sessions).",
            )
            self.assertIn(rule["id"], RR._muted_rule_ids("S1"))
            self.assertEqual(
                RR.prompt_hook_context(f"unmute {rule['id']}", str(self.project_a), session_id="S1"),
                f"Pressure Repair: unmuted {rule['id']} across all sessions.",
            )
            self.assertFalse(RR._muted_rule_ids("S1"))

        js_store = Path(self._temp.name) / "review63-feff-js" / "rules.json"
        self.write_rule_store(js_store, [rule])
        js_mutes = js_store.parent / "session-mutes.json"
        js_prompts = bom_prompts + [
            f"\u3000mute\t{rule['id']}\u00a0",
            f"unmute {rule['id']}",
        ]
        payloads = [
            {
                "agent": {"session": {"id": "S1", "header": {"cwd": str(self.project_a)}}},
                "messages": [{"role": "user", "id": f"b{idx + 1}", "content": prompt}],
            }
            for idx, prompt in enumerate(js_prompts)
        ]
        js_ops = self.run_dsh_ops([
            {"name": "preStepSequence", "args": [payloads, {"rulesFile": str(js_store)}]},
        ])
        self.assertTrue(js_ops[0]["ok"], js_ops[0])
        results = js_ops[0]["result"]
        for idx, entry in enumerate(results[: len(bom_prompts)]):
            self.assertFalse(entry["text"].startswith(mute_feedback_prefixes), (js_prompts[idx], entry))
        self.assertEqual(
            results[len(bom_prompts)]["text"],
            f"Pressure Repair: muted {rule['id']} globally (all sessions).",
        )
        self.assertEqual(
            results[-1]["text"],
            f"Pressure Repair: unmuted {rule['id']} across all sessions.",
        )
        self.assertFalse(js_mutes.exists() and any(json.loads(js_mutes.read_text(encoding="utf-8"))["mutes"].values()))


if __name__ == "__main__":
    unittest.main()
