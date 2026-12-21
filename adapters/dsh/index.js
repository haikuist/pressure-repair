// dsh-pressure-repair — host bundle.
//
// Two mechanisms, mirroring the Codex/Claude hooks and the WorkBuddy adapter:
//   1. A system-prompt section whose provider reads the shared rule store
//      (~/.pressure-repair/rules.json) and injects up to 5 user-approved
//      rules for the session's project at assembly time.
//   2. An agent/pre-step listener that watches user prompts for rework
//      signals, stores a `suggested` candidate rule (never active until
//      the user approves), and appends relevant approved rules plus a
//      one-time approve/dismiss ask instruction to that step.
//
// Rule-store logic is a JS port of repair_rules.py (same store shape,
// project identity, candidate extraction, similarity and caps) so DSH
// shares one store with the other adapters without shelling out to Python.
// approve/dismiss/list stay on repair_rules.py via the skill appendix.
//
// Nothing leaves the machine. Every failure path is swallowed: a broken
// store must never block a session or a step.

import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';

export const name = 'pressure-repair';
export const inject = ['systemPrompt', 'agents'];

const MAX_LOAD_RULES = 5;
const MAX_SUGGESTED_RULES = 5;
const MAX_RELEVANT_RULES = 3;
const RELEVANCE_THRESHOLD = 0.12;
const MAX_THEN_CHARS = 500;
const SECTION_NAME = 'pressure-repair:approved-rules';
const STORE_VERSION = 1;
const LOCK_TIMEOUT_MS = 2000;
const LOCK_STALE_MS = 30000;
const REQUIRED_RULE_FIELDS = [
  'id', 'project_id', 'project_name', 'when', 'then',
  'status', 'created_at', 'updated_at',
];
const STATUSES = new Set(['on', 'off', 'suggested', 'dismissed']);
const INTEGER_LITERAL_RE = /^-?(?:0|[1-9]\d*)$/;

const REWORK_SIGNAL_RE = /还是不对|又不对|又跑偏|跑偏了|又错了|你?改坏了?|又改坏|重做|返工|重来|根本没修|根本没改|\b(?:still wrong|wrong again|redo|rework|you broke|didn't fix|did not fix|not fixed|again)\b/i;
const RULE_CUE_RE = /不要|不能|不准|不许|保留|保持|只修|只改|只调整|必须|应该|以后|下次|别再|不要再|别改|别动|别把|别让|别用|别加|别删|避免|\b(?:do not|don't|never|keep|preserve|only|must|should|next time|from now on|avoid|stop)\b/i;
const META_CLAUSE_RE = /^(?:请)?(?:别|不要)?(?:解释|说明|废话|道歉)|^直接给|^直接告诉|^只回复|^不要说太多|^(?:no explanation|don't explain|do not explain|just give|reply only|say only)\b/i;
const REWORK_PREFIX_ZH_RE = /^(?:(?:还是不对|又不对|又错了|又跑偏了?|跑偏了?|你?改坏了?|重做|返工|重来)[，,：:\s-]*)/;
const REWORK_PREFIX_EN_RE = /^(?:(?:still wrong|wrong again|redo|rework|you broke it|it broke)[\s,:;-]*)/i;
const CJK_RUN_RE = /[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]+/g;
const CJK_ANY_RE = /[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]/;
const LATIN_WORD_RE = /[a-z0-9]+/g;
const CJK_STOP = new Set('的了是在和与及要不把给用按只先再从对为到也都有就这那会让时中里上下来去并或而被将很更最');
const LATIN_STOP = new Set(['the','a','an','to','of','in','on','for','with','by','is','are','be','it','this','that','when','then','and','or','not','do','always','never','use','make']);
const QUANTITY_RE = /\d+(?:\.\d+)?%?|\b(?:once|twice)\b|\b(?:one|two|three|four|five|six|seven|eight|nine|ten)(?=\s+(?:times?|attempts?|retries|seconds?|minutes?|hours?|days?|steps?|lines?)\b)|(?<!哪|每|这|那|第)[一两二三四五六七八九十](?=次|遍|轮|步|行|秒|分钟|小时|天)/g;
const NEGATIVE_RE = /不要|不得|不许|禁止|不能|不准|切勿|避免|无需|不必|别|不|勿|严禁|\b(?:no|not|never|without|avoid|forbid|skip)\b|n['’]t/gi;
const DIRECTION_RE = /启用|禁用|关闭|开启|允许|拒绝|删除|保留|增加|减少|\b(?:enable|disable|allow|deny|remove|keep|delete|before|after|increase|decrease)\b/gi;
const NAME_RE = /[\p{L}\p{N}_.-]+(?:\/[\p{L}\p{N}_.-]+)+|[\p{L}\p{N}_-]+\.[a-zA-Z]+|\b[A-Z][A-Z0-9_]{1,}\b/gu;
const COUNT_WORDS = {
  once: '1', twice: '2', one: '1', two: '2', three: '3', four: '4',
  five: '5', six: '6', seven: '7', eight: '8', nine: '9', ten: '10',
  一: '1', 两: '2', 二: '2', 三: '3', 四: '4', 五: '5', 六: '6',
  七: '7', 八: '8', 九: '9', 十: '10',
};

function normalizeText(value) {
  return String(value ?? '').normalize('NFKC').replace(/\s+/g, ' ').trim();
}

function resolveStoreLocation(config) {
  const fromConfig = config && typeof config.rulesFile === 'string' && config.rulesFile.trim();
  if (fromConfig) return { file: fromConfig, defaultStore: false };
  if (process.env.PRESSURE_REPAIR_RULES_FILE) {
    return { file: process.env.PRESSURE_REPAIR_RULES_FILE, defaultStore: false };
  }
  const homeFile = path.join(os.homedir(), '.pressure-repair', 'rules.json');
  return { file: homeFile, defaultStore: true };
}

function storePath(config) {
  const location = resolveStoreLocation(config);
  if (location.defaultStore) migrateLegacyStore(location.file);
  return location.file;
}

function projectIdentity(start) {
  let current = start ? path.resolve(start) : process.cwd();
  try {
    if (fs.existsSync(current) && fs.statSync(current).isFile()) current = path.dirname(current);
  } catch { /* keep as-is */ }
  let root = current;
  let probe = current;
  for (;;) {
    if (fs.existsSync(path.join(probe, '.git'))) { root = probe; break; }
    const parent = path.dirname(probe);
    if (parent === probe) break;
    probe = parent;
  }
  let canonical = root.replace(/\\/g, '/').replace(/\/+$/, '');
  if (process.platform === 'win32') canonical = canonical.toLowerCase();
  const digest = crypto.createHash('sha256').update(canonical, 'utf8').digest('hex').slice(0, 12);
  return { id: `proj-${digest}`, name: path.basename(root) || 'project', root };
}

function parseStoreText(rawText) {
  const data = JSON.parse(rawText);
  if (!data || typeof data !== 'object' || Array.isArray(data) || !Array.isArray(data.rules)) {
    throw new Error('invalid rule store shape');
  }
  if (Object.prototype.hasOwnProperty.call(data, 'version')) {
    const version = data.version;
    const rawVersion = topLevelRawVersionToken(rawText);
    if (rawVersion === null || !INTEGER_LITERAL_RE.test(rawVersion)) {
      throw new Error(`Unsupported rule store version ${rawVersion ?? JSON.stringify(version)}; this build supports version ${STORE_VERSION}. The store was not modified.`);
    }
    if (typeof version === 'number' && Number.isInteger(version) && version > STORE_VERSION) {
      throw new Error(`Rule store version ${version} is newer than supported version ${STORE_VERSION}; refusing to read or modify it. The store was not modified.`);
    }
    if (typeof version !== 'number' || !Number.isInteger(version) || version !== STORE_VERSION) {
      throw new Error(`Unsupported rule store version ${JSON.stringify(version)}; this build supports version ${STORE_VERSION}. The store was not modified.`);
    }
  }
  for (const item of data.rules) {
    if (!item || typeof item !== 'object' || Array.isArray(item)) {
      throw new Error('invalid rule record');
    }
    for (const field of REQUIRED_RULE_FIELDS) {
      if (!(field in item)) throw new Error('invalid rule record');
    }
    if (!STATUSES.has(item.status)) {
      throw new Error(`unsupported status: ${item.status}`);
    }
  }
  return { ...data, version: STORE_VERSION };
}

function readStore(file) {
  if (!fs.existsSync(file)) return { version: STORE_VERSION, rules: [] };
  return parseStoreText(String(fs.readFileSync(file, 'utf8')));
}

function readStoreSnapshot(file) {
  if (!fs.existsSync(file)) {
    return { store: { version: STORE_VERSION, rules: [] }, raw: null };
  }
  const raw = String(fs.readFileSync(file, 'utf8'));
  return { store: parseStoreText(raw), raw };
}

function _skipJsonWhitespace(text, index) {
  let i = index;
  while (i < text.length && /\s/.test(text[i])) i += 1;
  return i;
}

function _scanJsonString(text, index) {
  if (text[index] !== '"') throw new Error('invalid JSON string');
  let i = index + 1;
  let raw = '"';
  while (i < text.length) {
    const ch = text[i];
    raw += ch;
    if (ch === '\\') {
      i += 1;
      if (i >= text.length) throw new Error('invalid JSON string');
      raw += text[i];
      i += 1;
      continue;
    }
    if (ch === '"') return { value: JSON.parse(raw), end: i + 1 };
    i += 1;
  }
  throw new Error('invalid JSON string');
}

function _skipJsonValue(text, index) {
  let i = _skipJsonWhitespace(text, index);
  if (i >= text.length) throw new Error('invalid JSON value');
  const ch = text[i];
  if (ch === '"') return _scanJsonString(text, i).end;
  if (ch === '{' || ch === '[') {
    const open = ch;
    const close = ch === '{' ? '}' : ']';
    let depth = 0;
    while (i < text.length) {
      const current = text[i];
      if (current === '"') {
        i = _scanJsonString(text, i).end;
        continue;
      }
      if (current === open) depth += 1;
      else if (current === close) {
        depth -= 1;
        if (depth === 0) return i + 1;
      }
      i += 1;
    }
    throw new Error('invalid JSON value');
  }
  const start = i;
  while (i < text.length && !/[\s,}\]]/.test(text[i])) i += 1;
  return i;
}

function topLevelRawVersionToken(text) {
  let i = _skipJsonWhitespace(text, 0);
  if (text[i] !== '{') return null;
  i += 1;
  let found = null;
  while (i < text.length) {
    i = _skipJsonWhitespace(text, i);
    if (text[i] === '}') break;
    if (text[i] !== '"') throw new Error('invalid JSON object');
    const keyMatch = _scanJsonString(text, i);
    i = _skipJsonWhitespace(text, keyMatch.end);
    if (text[i] !== ':') throw new Error('invalid JSON object');
    i = _skipJsonWhitespace(text, i + 1);
    const valueStart = i;
    const valueEnd = _skipJsonValue(text, i);
    if (keyMatch.value === 'version') found = text.slice(valueStart, valueEnd).trim();
    i = _skipJsonWhitespace(text, valueEnd);
    if (text[i] === ',') { i += 1; continue; }
    if (text[i] === '}') break;
    throw new Error('invalid JSON object');
  }
  return found;
}

function hasUnsafeNumberLiteral(text) {
  const maxSafe = BigInt(Number.MAX_SAFE_INTEGER);
  let i = 0;
  while (i < text.length) {
    const ch = text[i];
    if (ch === '"') {
      i = _scanJsonString(text, i).end;
      continue;
    }
    if (ch === '-' || (ch >= '0' && ch <= '9')) {
      const match = /^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?/.exec(text.slice(i));
      if (!match) {
        i += 1;
        continue;
      }
      const literal = match[0];
      if (/^-?(?:0|[1-9]\d*)$/.test(literal)) {
        const value = BigInt(literal);
        if (value > maxSafe || value < -maxSafe) return true;
      }
      i += literal.length;
      continue;
    }
    i += 1;
  }
  return false;
}

function currentRawStoreText(file) {
  if (!fs.existsSync(file)) return null;
  return String(fs.readFileSync(file, 'utf8'));
}

function storeConflictError() {
  const error = new Error('Rule store changed concurrently; retrying.');
  error.code = 'ECONFLICT';
  return error;
}

function writeStore(file, data, options = {}) {
  const exclusive = Boolean(options && options.exclusive);
  const checkExpected = Boolean(
    options && Object.prototype.hasOwnProperty.call(options, 'expectedRaw'),
  );
  const expectedRaw = checkExpected ? options.expectedRaw : null;
  if (exclusive) {
    if (fs.existsSync(file)) {
      const error = new Error(`Rule store already exists: ${file}`);
      error.code = 'EEXIST';
      throw error;
    }
  } else if (checkExpected) {
    if (currentRawStoreText(file) !== expectedRaw) throw storeConflictError();
  } else if (fs.existsSync(file)) {
    readStore(file);
  }
  if (!data || typeof data !== 'object' || !Array.isArray(data.rules)) {
    throw new Error('refusing to write an invalid rule store');
  }
  if (Object.prototype.hasOwnProperty.call(data, 'version')) {
    const version = data.version;
    if (typeof version !== 'number' || !Number.isInteger(version) || version !== STORE_VERSION) {
      throw new Error(`Unsupported rule store version ${JSON.stringify(version)}; refusing to write it.`);
    }
  }
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const payload = JSON.stringify({ ...data, version: STORE_VERSION }, null, 2) + '\n';
  if (exclusive) {
    // Exclusive create: fails with EEXIST if another writer created the file
    // after our lock/check, so an existing home store is never overwritten.
    fs.writeFileSync(file, payload, { encoding: 'utf8', flag: 'wx', mode: 0o600 });
    return;
  }
  if (checkExpected && expectedRaw === null) {
    // Creating a store that was absent when read: use an exclusive create so a
    // file created concurrently can never be replaced by this stale snapshot.
    try {
      fs.writeFileSync(file, payload, { encoding: 'utf8', flag: 'wx', mode: 0o600 });
    } catch (error) {
      if (error && error.code === 'EEXIST') throw storeConflictError();
      throw error;
    }
    return;
  }
  const tmp = path.join(
    path.dirname(file),
    `.${path.basename(file)}.${process.pid}.${crypto.randomBytes(4).toString('hex')}.tmp`,
  );
  fs.writeFileSync(tmp, payload, 'utf8');
  try {
    if (checkExpected && currentRawStoreText(file) !== expectedRaw) {
      throw storeConflictError();
    }
    fs.renameSync(tmp, file);
  } catch (error) {
    try { fs.unlinkSync(tmp); } catch { /* best effort */ }
    throw error;
  }
}

function sleepSync(ms) {
  Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms);
}

function withStoreLock(file, fn) {
  const lockFile = `${file}.lock`;
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const token = `${process.pid}:${process.hrtime.bigint()}:${crypto.randomBytes(4).toString('hex')}`;
  const deadline = Date.now() + LOCK_TIMEOUT_MS;
  for (;;) {
    try {
      fs.writeFileSync(lockFile, `${token}\n`, { encoding: 'utf8', flag: 'wx', mode: 0o600 });
    } catch (error) {
      if (!error || error.code !== 'EEXIST') throw error;
      let ageMs;
      try {
        ageMs = Date.now() - fs.statSync(lockFile).mtimeMs;
      } catch (statError) {
        if (statError && statError.code === 'ENOENT') continue;
        throw statError;
      }
      if (ageMs > LOCK_STALE_MS) {
        try {
          fs.unlinkSync(lockFile);
        } catch (unlinkError) {
          if (unlinkError && unlinkError.code !== 'ENOENT') throw unlinkError;
        }
        continue;
      }
      if (Date.now() >= deadline) throw new Error('Rule store is busy; try again.');
      sleepSync(50);
      continue;
    }
    break;
  }
  try {
    return fn();
  } finally {
    try {
      const owner = fs.readFileSync(lockFile, 'utf8').trim();
      if (owner === token) fs.unlinkSync(lockFile);
    } catch { /* best effort */ }
  }
}

function samePath(left, right) {
  try { return path.resolve(left) === path.resolve(right); } catch { return left === right; }
}

function compareCodePoints(left, right) {
  const a = Array.from(left, (ch) => ch.codePointAt(0));
  const b = Array.from(right, (ch) => ch.codePointAt(0));
  const length = Math.min(a.length, b.length);
  for (let i = 0; i < length; i += 1) {
    if (a[i] !== b[i]) return a[i] - b[i];
  }
  return a.length - b.length;
}

function canonicalJson(value) {
  if (value === null || value === undefined) return 'null';
  if (Array.isArray(value)) {
    return `[${value.map((item) => canonicalJson(item)).join(',')}]`;
  }
  if (typeof value === 'object') {
    const keys = Object.keys(value).sort(compareCodePoints);
    return `{${keys.map((key) => `${JSON.stringify(key)}:${canonicalJson(value[key])}`).join(',')}}`;
  }
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) throw new Error('invalid non-finite number');
    return JSON.stringify(value);
  }
  return JSON.stringify(value);
}

function legacyStoreCandidates() {
  const raw = [];
  for (const key of ['PLUGIN_DATA', 'CLAUDE_PLUGIN_DATA']) {
    const value = process.env[key];
    if (value) raw.push({ file: path.join(value, 'rules.json'), source: key });
  }
  if (process.env.CODEX_HOME) {
    raw.push({
      file: path.join(process.env.CODEX_HOME, 'pressure-repair', 'rules.json'),
      source: 'CODEX_HOME',
    });
  }
  const candidates = [];
  const seen = new Set();
  for (const item of raw) {
    let key;
    try { key = path.resolve(item.file); } catch { key = item.file; }
    if (seen.has(key)) continue;
    seen.add(key);
    try {
      if (fs.statSync(item.file).isFile()) candidates.push(item);
    } catch { /* missing or unreadable */ }
  }
  return candidates;
}

function migrateLegacyStoreLocked(homeFile) {
  if (fs.existsSync(homeFile)) return;
  const candidates = legacyStoreCandidates().filter((item) => !samePath(item.file, homeFile));
  if (!candidates.length) return;
  const valid = [];
  let hasUnsafe = false;
  for (const item of candidates) {
    try {
      const rawText = String(fs.readFileSync(item.file, 'utf8'));
      if (hasUnsafeNumberLiteral(rawText)) {
        // Intentional safety limit: JS Number cannot round-trip integers outside
        // the safe range, so refuse automatic migration instead of guessing.
        hasUnsafe = true;
        continue;
      }
      const data = parseStoreText(rawText);
      valid.push({ ...item, data, digest: canonicalJson(data) });
    } catch { /* skip unreadable or unsupported legacy stores */ }
  }
  if (hasUnsafe || !valid.length) return;
  if (new Set(valid.map((item) => item.digest)).size > 1) return;
  try {
    writeStore(homeFile, valid[0].data, { exclusive: true });
  } catch (error) {
    // Another writer created the home store after our check: keep its file.
    if (!error || error.code !== 'EEXIST') throw error;
  }
}

function migrateLegacyStore(homeFile) {
  try {
    if (fs.existsSync(homeFile)) return;
    withStoreLock(homeFile, () => migrateLegacyStoreLocked(homeFile));
  } catch { /* migration is best-effort and must never break the host */ }
}

function utcNow() {
  return new Date().toISOString().replace(/\.\d{3}Z$/, 'Z');
}

function ruleId(projectId, when, then) {
  const payload = [projectId, when.toLowerCase(), then.toLowerCase()].join('\n');
  return 'rule-' + crypto.createHash('sha256').update(payload, 'utf8').digest('hex').slice(0, 12);
}

function featureWeights(text) {
  const normalized = normalizeText(text).toLowerCase();
  const weights = new Map();
  const add = (key, weight) => { if (weight > (weights.get(key) ?? 0)) weights.set(key, weight); };
  for (const match of normalized.matchAll(CJK_RUN_RE)) {
    const run = match[0];
    for (let i = 0; i < run.length; i += 1) {
      if (!CJK_STOP.has(run[i])) add(`c1:${run[i]}`, 0.35);
      if (i + 1 < run.length) add(`c2:${run.slice(i, i + 2)}`, 1.0);
    }
  }
  for (const match of normalized.matchAll(LATIN_WORD_RE)) {
    const word = match[0];
    if (word.length < 2 || LATIN_STOP.has(word)) continue;
    add(`w:${word}`, 1.0);
    if (word.length >= 5) for (let i = 0; i < word.length - 2; i += 1) add(`l3:${word.slice(i, i + 3)}`, 0.3);
  }
  let sum = 0;
  for (const w of weights.values()) sum += w;
  return { weights, sum };
}

function weightedSimilarity(left, right) {
  if (!left.sum || !right.sum) return 0;
  const [smaller, larger] = left.weights.size <= right.weights.size
    ? [left.weights, right.weights] : [right.weights, left.weights];
  let overlap = 0;
  for (const [key, weight] of smaller) {
    if (larger.has(key)) overlap += Math.min(weight, larger.get(key));
  }
  if (!overlap) return 0;
  const dice = (2 * overlap) / (left.sum + right.sum);
  const containment = overlap / Math.min(left.sum, right.sum);
  const lengthRatio = Math.min(left.sum, right.sum) / Math.max(left.sum, right.sum);
  return lengthRatio >= 0.45 ? 0.55 * dice + 0.45 * containment : dice;
}

function constraintSignature(when, then) {
  const raw = `${when ?? ''} ${then ?? ''}`;
  const value = normalizeText(raw).toLowerCase();
  const negative = [...value.matchAll(NEGATIVE_RE)].map((m) => m[0]);
  const direction = [...value.matchAll(DIRECTION_RE)].map((m) => m[0]);
  const numbers = [...value.matchAll(QUANTITY_RE)].map((m) => COUNT_WORDS[m[0]] ?? m[0]);
  const names = [...raw.matchAll(NAME_RE)].map((m) => m[0]);
  return JSON.stringify([negative.sort(), direction.sort(), numbers.sort(), names.sort()]);
}

function ruleSimilarity(left, right) {
  const leftWhen = normalizeText(left?.when);
  const rightWhen = normalizeText(right?.when);
  const leftThen = normalizeText(left?.then);
  const rightThen = normalizeText(right?.then);
  if (!leftThen || !rightThen) return 0;
  if (
    leftWhen.toLowerCase() === rightWhen.toLowerCase()
    && leftThen.toLowerCase() === rightThen.toLowerCase()
  ) {
    return 1;
  }
  const leftFull = `${leftWhen} ${leftThen}`.trim();
  const rightFull = `${rightWhen} ${rightThen}`.trim();
  const fullScore = weightedSimilarity(featureWeights(leftFull), featureWeights(rightFull));
  let thenScore = 0;
  if (leftWhen !== leftThen || rightWhen !== rightThen) {
    thenScore = 0.96 * weightedSimilarity(featureWeights(leftThen), featureWeights(rightThen));
  }
  return Math.min(1, Math.max(fullScore, thenScore));
}

function sameRuleKind(left, right) {
  return constraintSignature(left?.when, left?.then) === constraintSignature(right?.when, right?.then)
    && ruleSimilarity(left, right) >= 0.9;
}

function formatRule(rule) {
  const when = String(rule.when ?? '').trim();
  const then = String(rule.then ?? '').trim();
  return when ? `When ${when}: ${then}` : then;
}

function buildContext(config, cwd) {
  const project = projectIdentity(cwd);
  const store = readStore(storePath(config));
  const active = store.rules
    .filter((r) => r.project_id === project.id && r.status === 'on')
    .sort((a, b) => (a.updated_at < b.updated_at ? 1 : a.updated_at > b.updated_at ? -1 : (a.id < b.id ? 1 : -1)));
  const selected = active.slice(0, MAX_LOAD_RULES);
  if (!selected.length) return '';
  const lines = [
    `Approved Pressure Repair rules for project "${project.name}" (prior user-approved defaults; the current user instruction always overrides them. If a stored rule conflicts with the current instruction, you MUST explicitly disclose the conflict and ask whether to disable the old rule. Otherwise apply these rules silently unless the user asks about them):`,
  ];
  for (const rule of selected) lines.push(`- ${formatRule(rule)}`);
  if (active.length > selected.length) {
    lines.push(`(${active.length - selected.length} older active rule(s) are not loaded in this session.)`);
  }
  return lines.join('\n');
}

function splitClauses(prompt) {
  const clauses = [];
  for (const chunk of normalizeText(prompt).split(/[。！？!?；;\n]+|(?<!\d)\.(?!\d)/)) {
    for (const piece of chunk.split(/[，,]+/)) {
      const cleaned = piece.replace(/^[\s：:\-"'“”‘’]+|[\s：:\-"'“”‘’]+$/g, '');
      if (cleaned) clauses.push(cleaned);
    }
  }
  return clauses;
}

function stripReworkPrefix(clause) {
  let current = clause.replace(/^[\s：:\-"'“”‘’]+|[\s：:\-"'“”‘’]+$/g, '');
  let previous = null;
  while (current && current !== previous) {
    previous = current;
    current = current.replace(REWORK_PREFIX_ZH_RE, '').replace(/^[\s：:\-"'“”‘’]+|[\s：:\-"'“”‘’]+$/g, '');
    current = current.replace(REWORK_PREFIX_EN_RE, '').replace(/^[\s：:\-"'“”‘’]+|[\s：:\-"'“”‘’]+$/g, '');
  }
  return current;
}

function extractCandidate(prompt) {
  const normalized = normalizeText(prompt);
  if (!normalized || !REWORK_SIGNAL_RE.test(normalized)) return '';
  const selected = [];
  const seen = new Set();
  for (const raw of splitClauses(prompt)) {
    const clause = stripReworkPrefix(raw);
    if (!clause || META_CLAUSE_RE.test(clause) || !RULE_CUE_RE.test(clause)) continue;
    const key = clause.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    selected.push(clause);
    if (selected.length >= 3) break;
  }
  if (!selected.length) return '';
  const separator = selected.some((c) => CJK_ANY_RE.test(c)) ? '；' : '. ';
  let candidate = '';
  for (const clause of selected) {
    const trial = candidate ? `${candidate}${separator}${clause}` : clause;
    if (trial.length > MAX_THEN_CHARS) break;
    candidate = trial;
  }
  return candidate || selected[0].slice(0, MAX_THEN_CHARS).trimEnd();
}

function sameRuleText(a, b) {
  return normalizeText(a.then).toLowerCase() === normalizeText(b.then).toLowerCase()
    && normalizeText(a.when).toLowerCase() === normalizeText(b.when).toLowerCase();
}

function suggestCandidateInStore(project, store, then) {
  const shape = { when: '', then };
  for (const existing of store.rules) {
    if (existing.project_id !== project.id) continue;
    if (!sameRuleKind(existing, shape)) continue;
    if (existing.status === 'suggested') {
      existing.seen_count = Number(existing.seen_count ?? 1) + 1;
      existing.updated_at = utcNow();
      return { write: true, result: { action: 'updated', rule: existing, project } };
    }
    if (existing.status === 'dismissed') {
      return { write: false, result: { action: 'suppressed', rule: existing, project } };
    }
    return { write: false, result: { action: 'existing', rule: existing, project } };
  }
  const suggestedCount = store.rules.filter(
    (r) => r.project_id === project.id && r.status === 'suggested',
  ).length;
  if (suggestedCount >= MAX_SUGGESTED_RULES) {
    return { write: false, result: { action: 'capped', rule: null, project } };
  }
  const now = utcNow();
  const rule = {
    id: ruleId(project.id, '', then),
    project_id: project.id,
    project_name: project.name,
    when: '',
    then,
    status: 'suggested',
    created_at: now,
    updated_at: now,
    origin: 'hook-candidate',
    seen_count: 1,
  };
  store.rules.push(rule);
  return { write: true, result: { action: 'created', rule, project } };
}

function suggestCandidate(config, then, cwd) {
  const project = projectIdentity(cwd);
  const location = resolveStoreLocation(config);
  const file = location.file;
  return withStoreLock(file, () => {
    for (let attempt = 0; ; attempt += 1) {
      if (location.defaultStore) migrateLegacyStoreLocked(file);
      const snapshot = readStoreSnapshot(file);
      const outcome = suggestCandidateInStore(project, snapshot.store, then);
      if (!outcome.write) return outcome.result;
      try {
        writeStore(file, snapshot.store, { expectedRaw: snapshot.raw });
      } catch (error) {
        if (error && error.code === 'ECONFLICT' && attempt < 2) continue;
        throw error;
      }
      return outcome.result;
    }
  });
}

function relevantRules(config, projectId, prompt) {
  const store = readStore(storePath(config));
  const promptFeatures = featureWeights(prompt);
  return store.rules
    .filter((r) => r.project_id === projectId && r.status === 'on')
    .map((r) => ({ score: weightedSimilarity(featureWeights(formatRule(r)), promptFeatures), rule: r }))
    .filter((x) => x.score >= RELEVANCE_THRESHOLD)
    .sort((a, b) => (
      b.score - a.score
      || (a.rule.updated_at < b.rule.updated_at ? 1 : a.rule.updated_at > b.rule.updated_at ? -1 : 0)
      || (a.rule.id < b.rule.id ? 1 : a.rule.id > b.rule.id ? -1 : 0)
    ))
    .slice(0, MAX_RELEVANT_RULES)
    .map((x) => x.rule);
}

function logEvent(config, event, detail) {
  try {
    const storeFile = resolveStoreLocation(config).file;
    const file = path.join(path.dirname(storeFile), 'dsh-hook-log.jsonl');
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.appendFileSync(file, JSON.stringify({ ts: new Date().toISOString(), event, ...detail }) + '\n', 'utf8');
  } catch { /* logging must never break the host */ }
}

function userTextOf(messages) {
  const parts = [];
  for (const message of messages ?? []) {
    if (!message || message.role !== 'user') continue;
    if (message.source && message.source.kind !== 'user') continue;
    for (const block of message.content ?? []) {
      if (block && block.type === 'text' && typeof block.text === 'string') parts.push(block.text);
    }
  }
  return parts.join('\n');
}

export function apply(ctx, config = {}) {
  ctx.systemPrompt.section({
    name: SECTION_NAME,
    order: 950,
    interpolate: false,
    text: (context) => {
      try {
        const cwd = context && context.session && context.session.header
          ? context.session.header.cwd : undefined;
        const text = buildContext(config, cwd);
        logEvent(config, 'section', { cwd: cwd ?? null, chars: text.length });
        return text;
      } catch (error) {
        logEvent(config, 'section-error', { error: String(error && error.message || error) });
        return '';
      }
    },
  });

  ctx.on('agent/created', (payload) => {
    try {
      const cwd = payload && payload.agent && payload.agent.session
        && payload.agent.session.header ? payload.agent.session.header.cwd : undefined;
      logEvent(config, 'agent/created', { source: payload?.source ?? null, cwd: cwd ?? null });
    } catch { /* never block session creation */ }
  });

  ctx.on('agent/pre-step', async (payload, next) => {
    const decision = await next();
    try {
      if (!decision || decision.kind === 'reject') return decision;
      const prompt = userTextOf(payload.messages);
      if (!prompt || !REWORK_SIGNAL_RE.test(normalizeText(prompt))) return decision;
      const cwd = payload.agent && payload.agent.session && payload.agent.session.header
        ? payload.agent.session.header.cwd : undefined;
      const project = projectIdentity(cwd);
      let candidate = null;
      const candidateText = extractCandidate(prompt);
      if (candidateText) {
        const outcome = suggestCandidate(config, candidateText, cwd);
        if (outcome.action === 'created' || outcome.action === 'updated') candidate = outcome.rule;
        logEvent(config, 'candidate', { action: outcome.action, id: outcome.rule?.id ?? null, project: project.name });
      }
      const relevant = relevantRules(config, project.id, prompt);
      if (!candidate && !relevant.length) return decision;
      const lines = [
        `Pressure Repair rework prompt detected for project "${project.name}". The current user instruction always overrides stored rules.`,
      ];
      if (relevant.length) {
        lines.push('Relevant approved project rules:');
        for (const rule of relevant) lines.push(`- ${formatRule(rule)}`);
        lines.push('If a stored rule conflicts with the current user instruction, you MUST explicitly disclose the conflict and ask whether to disable the old rule.');
      }
      if (candidate) {
        lines.push('Candidate rule for user approval (status: suggested; NOT active):');
        lines.push(`- ${formatRule(candidate)} [id: ${candidate.id}]`);
        lines.push('Do not treat this candidate as active or interrupt the current repair for it. After completing the repair, ask once whether the user wants to approve or dismiss it; if the wording needs changes, ask for the corrected wording before saving it.');
      }
      const text = lines.join('\n');
      const message = Object.freeze({
        id: crypto.randomUUID(),
        role: 'user',
        content: Object.freeze([Object.freeze({ type: 'text', text })]),
        source: Object.freeze({
          kind: 'pressure-repair',
          form: 'snapshot',
          sections: Object.freeze([Object.freeze({ name: 'pressure-repair', text })]),
        }),
      });
      logEvent(config, 'pre-step-inject', { chars: text.length, candidate: candidate?.id ?? null, relevant: relevant.length });
      return { ...decision, messages: [...decision.messages, message] };
    } catch (error) {
      logEvent(config, 'pre-step-error', { error: String(error && error.message || error) });
      return decision;
    }
  });

  logEvent(config, 'apply', {});
}
