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

const REWORK_SIGNAL_RE = /还是不对|又不对|又跑偏|跑偏了|又错了|你?改坏了?|又改坏|重做|返工|重来|根本没修|根本没改|\b(?:still wrong|wrong again|redo|rework|you broke|didn't fix|did not fix|not fixed|again)\b/i;
const RULE_CUE_RE = /不要|不能|不准|不许|保留|保持|只修|只改|只调整|必须|应该|以后|下次|别再|不要再|别改|别动|别把|别让|别用|别加|别删|避免|\b(?:do not|don't|never|keep|preserve|only|must|should|next time|from now on|avoid|stop)\b/i;
const META_CLAUSE_RE = /^(?:请)?(?:别|不要)?(?:解释|说明|废话|道歉)|^直接给|^直接告诉|^只回复|^不要说太多|^(?:no explanation|don't explain|do not explain|just give|reply only|say only)\b/i;
const REWORK_PREFIX_ZH_RE = /^(?:(?:还是不对|又不对|又错了|又跑偏了?|跑偏了?|你?改坏了?|重做|返工|重来)[，,：:\s-]*)/;
const REWORK_PREFIX_EN_RE = /^(?:(?:still wrong|wrong again|redo|rework|you broke it|it broke)[\s,:;-]*)/i;
const CJK_RUN_RE = /[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]+/g;
const LATIN_WORD_RE = /[a-z0-9]+/g;
const CJK_STOP = new Set('的了是在和与及要不把给用按只先再从对为到也都有就这那会让时中里上下来去并或而被将很更最');
const LATIN_STOP = new Set(['the','a','an','to','of','in','on','for','with','by','is','are','be','it','this','that','when','then','and','or','not','do','always','never','use','make']);

function normalizeText(value) {
  return String(value ?? '').normalize('NFKC').replace(/\s+/g, ' ').trim();
}

function storePath(config) {
  const fromConfig = config && typeof config.rulesFile === 'string' && config.rulesFile.trim();
  if (fromConfig) return fromConfig;
  if (process.env.PRESSURE_REPAIR_RULES_FILE) return process.env.PRESSURE_REPAIR_RULES_FILE;
  return path.join(os.homedir(), '.pressure-repair', 'rules.json');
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

function readStore(file) {
  if (!fs.existsSync(file)) return { version: 1, rules: [] };
  const data = JSON.parse(fs.readFileSync(file, 'utf8'));
  if (!data || !Array.isArray(data.rules)) throw new Error('invalid rule store shape');
  return { version: 1, rules: data.rules };
}

function writeStore(file, data) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const tmp = path.join(path.dirname(file), `.${path.basename(file)}.${process.pid}.tmp`);
  fs.writeFileSync(tmp, JSON.stringify(data, null, 2) + '\n', 'utf8');
  fs.renameSync(tmp, file);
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
  const separator = selected.some((c) => /[\u3400-\u4dbf\u4e00-\u9fff]/.test(c)) ? '；' : '. ';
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

function suggestCandidate(config, then, cwd) {
  const project = projectIdentity(cwd);
  const file = storePath(config);
  const store = readStore(file);
  const shape = { when: '', then };
  for (const existing of store.rules) {
    if (existing.project_id !== project.id) continue;
    const similar = sameRuleText(existing, shape)
      || weightedSimilarity(featureWeights(formatRule(existing)), featureWeights(then)) >= 0.9;
    if (!similar) continue;
    if (existing.status === 'suggested') {
      existing.seen_count = Number(existing.seen_count ?? 1) + 1;
      existing.updated_at = utcNow();
      writeStore(file, store);
      return { action: 'updated', rule: existing, project };
    }
    if (existing.status === 'dismissed') return { action: 'suppressed', rule: existing, project };
    return { action: 'existing', rule: existing, project };
  }
  const suggestedCount = store.rules.filter(
    (r) => r.project_id === project.id && r.status === 'suggested',
  ).length;
  if (suggestedCount >= MAX_SUGGESTED_RULES) return { action: 'capped', rule: null, project };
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
  writeStore(file, store);
  return { action: 'created', rule, project };
}

function relevantRules(config, projectId, prompt) {
  const store = readStore(storePath(config));
  const promptFeatures = featureWeights(prompt);
  return store.rules
    .filter((r) => r.project_id === projectId && r.status === 'on')
    .map((r) => ({ score: weightedSimilarity(featureWeights(formatRule(r)), promptFeatures), rule: r }))
    .filter((x) => x.score >= RELEVANCE_THRESHOLD)
    .sort((a, b) => b.score - a.score)
    .slice(0, MAX_RELEVANT_RULES)
    .map((x) => x.rule);
}

function logEvent(config, event, detail) {
  try {
    const file = path.join(path.dirname(storePath(config)), 'dsh-hook-log.jsonl');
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
