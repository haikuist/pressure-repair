// dsh-pressure-repair — host bundle.
//
// Two mechanisms, mirroring the Codex/Claude hooks and the WorkBuddy adapter:
//   1. A system-prompt section whose provider reads the shared rule store
//      (~/.pressure-repair/rules.json) and injects up to 2 resident project
//      rules at assembly time, plus up to 3 dynamic rules per task turn.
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

const MAX_INJECTION_RULES = 5;
const MAX_RESIDENT_RULES = 2;
const MAX_DYNAMIC_RULES = 3;
// Backwards-compatible name: session start now fills resident slots only.
const MAX_LOAD_RULES = MAX_RESIDENT_RULES;
const MAX_SUGGESTED_RULES = 5;
const MAX_RELEVANT_RULES = MAX_DYNAMIC_RULES;
const RELEVANCE_THRESHOLD = 0.12;
const MAX_WHEN_CHARS = 240;
const MAX_THEN_CHARS = 500;
const SECTION_NAME = 'pressure-repair:approved-rules';
const STORE_VERSION = 1;
const LOCK_TIMEOUT_MS = 2000;
const LOCK_STALE_MS = 30000;
const MAX_LOG_BYTES = 1024 * 1024;
const REQUIRED_RULE_FIELDS = [
  'id', 'project_id', 'project_name', 'when', 'then',
  'status', 'created_at', 'updated_at',
];
const STATUSES = new Set(['on', 'off', 'suggested', 'dismissed']);
const SCOPES = ['project', 'global'];
const DEFAULT_SCOPE = 'project';
const DEFAULT_SOURCE = 'user';
const SOURCES = ['user', 'hook-candidate'];
const MAX_SAFE_SEEN_COUNT = Number.MAX_SAFE_INTEGER;
const MAX_SYNC_RULES = 5;
const SYNC_TARGETS = ['CLAUDE.md', 'AGENTS.md', '.cursorrules', '.pressure-repair/RULES.md'];
const SYNC_START_PREFIX = '<!-- pressure-repair:start';
const SYNC_END_MARKER = '<!-- pressure-repair:end -->';
const SYNC_BODY_HEADER = '## Pressure Repair rules';
const SYNC_START_RE = /^<!--[ \t]*pressure-repair:start[ \t]+count=([0-9]{1,16})[ \t]+sha256=([0-9a-f]{8})[ \t]*-->$/;
const SYNC_MAX_COUNT = MAX_SAFE_SEEN_COUNT;
const MIN_SYNC_TIMESTAMP_MS = -Number.MAX_SAFE_INTEGER;
const MAX_PROJECT_ID_ALIASES = 500;
const projectIdAliases = new Map();
const INTEGER_LITERAL_RE = /^-?(?:0|[1-9]\d*)$/;
const INJECTION_HEADER_ZH = '若与用户当前显式指令冲突，以当前指令为准。';
const INJECTION_LOG_NAME = 'injection.log';
const SESSION_MUTES_NAME = 'session-mutes.json';
const MAX_MUTED_SESSIONS = 200;
const LATIN_TOKEN_RE = /[a-z0-9]+/g;
const SHARED_WHITESPACE_CHARS = '\\t\\n\\v\\f\\r \\u001c-\\u001f\\u0085\\u00a0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000';
const MUTE_COMMAND_RE = new RegExp(
  `^[${SHARED_WHITESPACE_CHARS}]*(mute|unmute)[${SHARED_WHITESPACE_CHARS}]+([A-Za-z0-9_.:-]+)(?:[${SHARED_WHITESPACE_CHARS}]+(once))?[${SHARED_WHITESPACE_CHARS}]*$`,
  'i',
);
const EXPLICIT_OVERRIDE_RE = /这次(?:临时|先不|不用|跳过|忽略|就别)|临时跳过|这次用.+?(?:不用|别用)|跳过(?:测试|检查|校验)|不用(?:跑|执行|运行)(?:测试|检查)?|(?<![A-Za-z0-9_])(?:this time|for this one)\s+(?:skip|ignore|use\b|don['’]t\b)|ignore\s+(?:the\s+)?(?:stored\s+)?rules?|temporarily\s+skip/i;
const CHAT_PROMPT_RE = /^\s*(?:hi|hello|hey|thanks|thank\s+you|ok(?:ay)?|cool|sure|你好|您好|谢谢|好的|嗯+|哈哈+|嗨)[\s!,.，。!?？~～]*$/i;
const READ_ONLY_EXPLAIN_RE = /^\s*(?:please\s+)?(?:explain|describe|tell\s+me\s+about|what\s+(?:is|are|does)|why\b|how\s+(?:does|do)\b)|^\s*(?:请)?(?:解释一下|解释|介绍一下|说明一下|什么是|为什么|如何理解)/i;
const EDIT_ACTION_CUE_RE = /改|修|写|创建|删除|新增|运行|执行|提交|测试|重构|部署|回滚|撤销|替换|调整|(?<![A-Za-z0-9_])(?:fix|edit|write|change|update|run|commit|refactor|add|remove|create|delete|deploy|revert|test|migrate|build)(?![A-Za-z0-9_])/i;
const TASK_TYPE_TAG_SYNONYMS = {
  test: 'test', tests: 'test', testing: 'test', spec: 'test', specs: 'test', tdd: 'test',
  doc: 'doc', docs: 'doc', documentation: 'doc', readme: 'doc', markdown: 'doc',
  code: 'code', coding: 'code', dev: 'code', development: 'code',
  git: 'git', vcs: 'git', commit: 'git',
  infra: 'infra', devops: 'infra', ops: 'infra', deploy: 'infra', ci: 'infra', config: 'infra',
};

const CAPTURE_GUIDANCE = "Pressure Repair rule capture is ready: if the user corrects your work in a way that reveals a reusable preference (not a one-off edit), after completing the repair, propose it as a When/Then rule and ask whether to save it with `repair_rules.py add --when ... --then ...`. To correct a suggested candidate, use `repair_rules.py approve <id> --when ... --then ...`; otherwise dismiss it. Only propose genuinely reusable ones; the current user instruction always overrides stored rules.";
const REWORK_SIGNAL_RE = /还是不对|又不对|又跑偏|跑偏了|又错了|你改坏了?|又改坏|重做|返工|重来|根本没修|根本没改|不对(?=[，,])|(?<![写算看听搞弄])错了(?=[，,])|答案有误|不正确(?=[，,])|你错了|你?搞错了?|你?弄错了?|你?理解错了?|搞反了|(?<![A-Za-z0-9_])(?:still wrong|wrong again|try again|do (?:it|that) again|redo|rework|you broke|didn['’]t fix|did not fix|not fixed|broken again|fail(?:s|ed)? again|that['’]s not what|not what I|you misunderstood|I meant|I wanted|change it to|incorrect|fix (?:it )?this|that['’]s wrong|that is wrong|you['’]re wrong|wrong approach|not what I (?:asked|meant|want))(?![A-Za-z0-9_])/i;
const RULE_CUE_RE = /不要|不能|不准|不许|保留|保持|只修|只改|只调整|必须|应该|以后|下次|别再|不要再|别改|别动|别把|别让|别用|别加|别删|避免|改成|换成|恢复|还原|回退|撤销|我要的是|我是要|我想要|我希望|我喜欢|请用|改用|使用|(?<![引费信通作日使不用])用(?!户|途|法|心|力|于|品|量)|更好|更(?:简洁|短|清楚|清晰|简单|准确|稳定|安全)|互换|交换|对调|(?<![A-Za-z0-9_])(?:do not|don['’]t|never|keep|preserve|only|must|should|next time|from now on|avoid|stop|change (?:it )?to|change to|use|restore|revert|undo|I want(?:ed)?|I need|I['’]d like|would like|make it|set it|prefer|better)(?![A-Za-z0-9_])/i;
const META_CLAUSE_RE = /^(?:请)?(?:别|不要)?(?:解释|说明|废话|道歉)|^直接给|^直接告诉|^只回复|^不要说太多|^(?:no explanation|don['’]t explain|do not explain|just give|reply only|say only)(?![A-Za-z0-9_])/i;
const REWORK_PREFIX_ZH_RE = /^(?:(?:还是不对|又不对|不对|又错了|错了|又跑偏了?|跑偏了?|你?改坏了?|重做|返工|重来|搞反了|你?搞错了?|你?弄错了?|你?理解错了?|不是这样|答案有误|不正确)[，,：:\s\-—–]*)/;
const REWORK_PREFIX_EN_RE = /^(?:(?:no(?=[\s,:;\-—–])|still wrong|wrong again|try again|do (?:it|that) again|redo|rework|you broke(?: it)?|it broke|broken again|fail(?:s|ed)? again|did(?:n['’]t| not) fix(?: it)?|that['’]s not what(?: I)?(?: asked| meant| want)?|not what I(?: asked| meant| want)?|you misunderstood(?:\s+the question)?|that['’]s wrong|that is wrong|you['’]re wrong|wrong approach|this is incorrect|that['’]s incorrect|incorrect|fix (?:it )?this)[\s,:;\-—–]*)+/i;
const CAPTURE_QUESTION_START_RE = /^(?:(?:and|but|so)\s+)?(?:what\s+(?:is|are|was|were|do|does|did|should|can|could|would|will|has|have)\b|why\b|how\s+(?:do|does|did|can|could|should|would|is|are|to)\b|when\s+(?:do|does|did|is|are|should|can|will)\b|where\b|which\b|who\b|(?:is|are|was|were|am|do|does|did|can|could|should|would|will|shall|may|might|have|has)\s+(?:you|we|i|they|he|she|it|this|that|these|those|the|a|an|there|my|your|our|his|her|its|any)\b)/i;
const CAPTURE_CJK_QUESTION_RE = /怎么|为什么|为何|如何|什么|哪(?:个|些|里|儿|种|边)?|谁|多少|是否|能不能|可不可以|要不要|该不该|是不是|对不对|行不行|好不好|有没有|吗\s*$|呢\s*$/;
const ONE_OFF_CLAUSE_RE = /这次|这回|刚才|刚刚|这份|那份|这条|那条|这张|那张|第\s*[0-9]+\s*[张行页条个段]|还是按原样|\b(?:just asked|this file|that file|this commit|that commit|this edit|that edit|this one|that one|only in this|table header|old header|old topics|for now|this time|just now)\b/i;
const SELF_ERROR_CLAUSE_RE = /(?<!不是)我(?:理解|搞|弄|记|看)错|我刚才/;
const FRAGMENT_CLAUSE_RE = /^(?:it|this|that|these|those|they|he|she)\s+(?:is|are|was|were|should|would|could|can|must|has|have|had|will|shall|may|might)\b|^(?:这个|那个|这种|那种|这样|那样|这里|那里)(?:提示|问题|现象|情况|东西|地方|部分|片段|引用)|^(?:这|那)(?:段|条|张|份)(?:引用|内容|代码|文字|说明)?/i;
const PERSISTENT_RULE_CUE_RE = /以后|往后|今后|下次|每次|永远|始终|一律|统一|\b(?:from now on|always|never|every|each time|next time)\b/i;
const REUSABLE_CUE_RE = /以后|往后|今后|下次|每次|永远|始终|一律|统一|所有|全部|必须|应该|不要|不能|不准|不许|禁止|别再|别把|别让|别用|别改|别动|保留|保持|避免|\b(?:from now on|always|never|every|each time|next time|must|should|do not|don['’]t|avoid|keep|preserve|all)\b/i;
const OPTION_QUESTION_MARKER_RE = /还是(?!不对)|或者|或是|抑或|(?:^|\s)or(?:\s|$)/i;
const QUESTION_PROPOSAL_RE = /^(?:建议|可以|不如|要不要|(?:我们|咱们|大家)(?:可以|能|应该|要|先|再)?|(?:we|i|you)\s+(?:can|could|should|would|might|may|will)\b|maybe\b|perhaps\b|or\b|and\b|but\b)/i;
const QUESTION_CONFIRMATION_TAIL_RE = /^(?:好(?:吗|不好|不)|行(?:吗|不行|不)|成(?:吗|不)|对(?:吗|不|吧|么)|可以(?:吗|么)|中(?:不中|不|吗|么)|妥(?:不妥|不|吗|么)|[\u4e00-\u9fff]不[\u4e00-\u9fff]|[\u4e00-\u9fff](?:吗|么)|(?:你|您)?(?:看|觉得|说)(?:呢|怎么样|如何|行不行|行吗|好吗|对不对|可不可以|咋样|咋办)?|怎么样|如何|咋样|咋办|是吧|对吧|对不|对么|呢|what do you think|what do you say|how does that sound|(?:does|would|will) (?:that|this) (?:sound|work)(?: (?:good|ok|okay|fine|right|alright))?|should (?:we|i|you) do (?:that|this)|should (?:we|i)|shall (?:we|i)|(?:is|would) (?:that|this) (?:ok|okay|fine|good|right|alright)(?: with you)?|(?:isn['’]t|aren['’]t|doesn['’]t|don['’]t|won['’]t)\s+(?:it|that|this|we|you|they)|(?:does|would|will) (?:that|this) work(?: for you)?|works for you|sound good|sounds good|does that make sense|do you agree|don['’]t you think|you know|you see|any thoughts|thoughts|yeah|yea|yep|yup|ya|eh|huh|hmm+|uh-huh|innit|sure|cool|deal|fair|agreed|correct|true|right|okay|ok|alright|all right)\??$/i;
const DIRECTIVE_CUE_RE = /改成|换成|改用|请用|使用|恢复|还原|回退|撤销|保留|保持|互换|交换|对调|(?<![引费信通作日使不用])用(?!户|途|法|心|力|于|品|量)|(?<![A-Za-z0-9_])(?:change (?:it )?to|change to|use|restore|revert|undo|keep|preserve|make it|set it)(?![A-Za-z0-9_])/i;
const SPECIFIC_OBJECT_CLAUSE_RE = /^把/;
const PAIRED_THIS_TIME_RE = /这次|这回|this time/i;
const PAIRED_NEXT_RE = /^下次(?:再|还是)/;
const CONTINUATION_CLAUSE_RE = /^(?:not\b|but not\b|rather than\b|instead of\b|而不是|不是)/i;
const CANDIDATE_PREFIX_ZH_RE = /^(?:我要的是|我是要|我想要|我希望|我喜欢|我是说)\s*/;
const CANDIDATE_PREFIX_EN_RE = /^(?:what\s+I\s+wanted\s+(?:was|is)\s+|I(?:['’]d like|\s+(?:want|wanted|need|prefer|would like))\s+(?:you\s+to\s+)?)/i;
const CANDIDATE_DEMONSTRATIVE_ZH_RE = /^(?:这个|那个|这些|那些|这|那)(?=[\u4e00-\u9fffA-Za-z0-9_])/;
const CANDIDATE_DEMONSTRATIVE_EN_RE = /^(?:this|that)\s+(?=[A-Za-z0-9_])/i;
const CJK_RUN_RE = /[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]+/g;
const CJK_ANY_RE = /[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]/;
const LATIN_WORD_RE = /[a-z0-9]+/g;
const CJK_STOP = new Set('的了是在和与及要不把给用按只先再从对为到也都有就这那会让时中里上下来去并或而被将很更最');
const LATIN_STOP = new Set(['the','a','an','to','of','in','on','for','with','by','is','are','be','it','this','that','when','then','and','or','not','do','always','never','use','make']);
const QUANTITY_RE = /\d+(?:\.\d+)?%?|(?<![A-Za-z0-9_])(?:once|twice)(?![A-Za-z0-9_])|(?<![A-Za-z0-9_])(?:one|two|three|four|five|six|seven|eight|nine|ten)(?=\s+(?:times?|attempts?|retries|seconds?|minutes?|hours?|days?|steps?|lines?)(?![A-Za-z0-9_]))|(?<!哪|每|这|那|第)[一两二三四五六七八九十](?=次|遍|轮|步|行|秒|分钟|小时|天)/g;
const NEGATIVE_RE = /不要|不得|不许|禁止|不能|不准|切勿|避免|无需|不必|别|不|勿|严禁|(?<![A-Za-z0-9_])(?:no|not|never|without|avoid|forbid|skip)(?![A-Za-z0-9_])|n['’]t/gi;
const DIRECTION_RE = /启用|禁用|关闭|开启|允许|拒绝|删除|保留|增加|减少|(?<![A-Za-z0-9_])(?:enable|disable|allow|deny|remove|keep|delete|before|after|increase|decrease)(?![A-Za-z0-9_])/gi;
const NAME_RE = /[\p{L}\p{N}_.-]+(?:\/[\p{L}\p{N}_.-]+)+|[\p{L}\p{N}_-]+\.[a-zA-Z]+|(?<![A-Za-z0-9_])[A-Z][A-Z0-9_]{1,}(?![A-Za-z0-9_])/gu;
const COUNT_WORDS = {
  once: '1', twice: '2', one: '1', two: '2', three: '3', four: '4',
  five: '5', six: '6', seven: '7', eight: '8', nine: '9', ten: '10',
  一: '1', 两: '2', 二: '2', 三: '3', 四: '4', 五: '5', 六: '6',
  七: '7', 八: '8', 九: '9', 十: '10',
};

// Code points whose compatibility decomposition changed after Unicode 15.
// Node may know newer Unicode NFKC mappings than Python 3.12; keep these
// code points untouched so NFKC matches Python 3.12 / Unicode 15 exactly.
const NFKC_PYTHON15_EXCEPTIONS = new Set([
  0xA7F1,
  ...Array.from({ length: 36 }, (_, index) => 0x1CCD6 + index),
]);

function normalizeNFKC(value) {
  const text = String(value ?? '');
  let output = '';
  let segment = '';
  for (const ch of text) {
    if (NFKC_PYTHON15_EXCEPTIONS.has(ch.codePointAt(0))) {
      if (segment) {
        output += segment.normalize('NFKC');
        segment = '';
      }
      output += ch;
    } else {
      segment += ch;
    }
  }
  if (segment) output += segment.normalize('NFKC');
  return output;
}

const SHARED_WHITESPACE_RUN_RE = /[\t\n\v\f\r \u001c-\u001f\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+/g;

function normalizeText(value) {
  // Explicitly exclude U+FEFF (matches SOURCE_TRIM_RE / Python _SOURCE_TRIM_CHARS).
  return trimSharedText(normalizeNFKC(value).replace(SHARED_WHITESPACE_RUN_RE, ' '));
}

// Full case-fold table derived from Python 3.12 str.casefold() (Unicode 15).
const CASE_FOLD_MAP = new Map([
  ['A', 'a'],
  ['B', 'b'],
  ['C', 'c'],
  ['D', 'd'],
  ['E', 'e'],
  ['F', 'f'],
  ['G', 'g'],
  ['H', 'h'],
  ['I', 'i'],
  ['J', 'j'],
  ['K', 'k'],
  ['L', 'l'],
  ['M', 'm'],
  ['N', 'n'],
  ['O', 'o'],
  ['P', 'p'],
  ['Q', 'q'],
  ['R', 'r'],
  ['S', 's'],
  ['T', 't'],
  ['U', 'u'],
  ['V', 'v'],
  ['W', 'w'],
  ['X', 'x'],
  ['Y', 'y'],
  ['Z', 'z'],
  ['\u{B5}', '\u{3BC}'],
  ['\u{C0}', '\u{E0}'],
  ['\u{C1}', '\u{E1}'],
  ['\u{C2}', '\u{E2}'],
  ['\u{C3}', '\u{E3}'],
  ['\u{C4}', '\u{E4}'],
  ['\u{C5}', '\u{E5}'],
  ['\u{C6}', '\u{E6}'],
  ['\u{C7}', '\u{E7}'],
  ['\u{C8}', '\u{E8}'],
  ['\u{C9}', '\u{E9}'],
  ['\u{CA}', '\u{EA}'],
  ['\u{CB}', '\u{EB}'],
  ['\u{CC}', '\u{EC}'],
  ['\u{CD}', '\u{ED}'],
  ['\u{CE}', '\u{EE}'],
  ['\u{CF}', '\u{EF}'],
  ['\u{D0}', '\u{F0}'],
  ['\u{D1}', '\u{F1}'],
  ['\u{D2}', '\u{F2}'],
  ['\u{D3}', '\u{F3}'],
  ['\u{D4}', '\u{F4}'],
  ['\u{D5}', '\u{F5}'],
  ['\u{D6}', '\u{F6}'],
  ['\u{D8}', '\u{F8}'],
  ['\u{D9}', '\u{F9}'],
  ['\u{DA}', '\u{FA}'],
  ['\u{DB}', '\u{FB}'],
  ['\u{DC}', '\u{FC}'],
  ['\u{DD}', '\u{FD}'],
  ['\u{DE}', '\u{FE}'],
  ['\u{DF}', 'ss'],
  ['\u{100}', '\u{101}'],
  ['\u{102}', '\u{103}'],
  ['\u{104}', '\u{105}'],
  ['\u{106}', '\u{107}'],
  ['\u{108}', '\u{109}'],
  ['\u{10A}', '\u{10B}'],
  ['\u{10C}', '\u{10D}'],
  ['\u{10E}', '\u{10F}'],
  ['\u{110}', '\u{111}'],
  ['\u{112}', '\u{113}'],
  ['\u{114}', '\u{115}'],
  ['\u{116}', '\u{117}'],
  ['\u{118}', '\u{119}'],
  ['\u{11A}', '\u{11B}'],
  ['\u{11C}', '\u{11D}'],
  ['\u{11E}', '\u{11F}'],
  ['\u{120}', '\u{121}'],
  ['\u{122}', '\u{123}'],
  ['\u{124}', '\u{125}'],
  ['\u{126}', '\u{127}'],
  ['\u{128}', '\u{129}'],
  ['\u{12A}', '\u{12B}'],
  ['\u{12C}', '\u{12D}'],
  ['\u{12E}', '\u{12F}'],
  ['\u{130}', 'i\u{307}'],
  ['\u{132}', '\u{133}'],
  ['\u{134}', '\u{135}'],
  ['\u{136}', '\u{137}'],
  ['\u{139}', '\u{13A}'],
  ['\u{13B}', '\u{13C}'],
  ['\u{13D}', '\u{13E}'],
  ['\u{13F}', '\u{140}'],
  ['\u{141}', '\u{142}'],
  ['\u{143}', '\u{144}'],
  ['\u{145}', '\u{146}'],
  ['\u{147}', '\u{148}'],
  ['\u{149}', '\u{2BC}n'],
  ['\u{14A}', '\u{14B}'],
  ['\u{14C}', '\u{14D}'],
  ['\u{14E}', '\u{14F}'],
  ['\u{150}', '\u{151}'],
  ['\u{152}', '\u{153}'],
  ['\u{154}', '\u{155}'],
  ['\u{156}', '\u{157}'],
  ['\u{158}', '\u{159}'],
  ['\u{15A}', '\u{15B}'],
  ['\u{15C}', '\u{15D}'],
  ['\u{15E}', '\u{15F}'],
  ['\u{160}', '\u{161}'],
  ['\u{162}', '\u{163}'],
  ['\u{164}', '\u{165}'],
  ['\u{166}', '\u{167}'],
  ['\u{168}', '\u{169}'],
  ['\u{16A}', '\u{16B}'],
  ['\u{16C}', '\u{16D}'],
  ['\u{16E}', '\u{16F}'],
  ['\u{170}', '\u{171}'],
  ['\u{172}', '\u{173}'],
  ['\u{174}', '\u{175}'],
  ['\u{176}', '\u{177}'],
  ['\u{178}', '\u{FF}'],
  ['\u{179}', '\u{17A}'],
  ['\u{17B}', '\u{17C}'],
  ['\u{17D}', '\u{17E}'],
  ['\u{17F}', 's'],
  ['\u{181}', '\u{253}'],
  ['\u{182}', '\u{183}'],
  ['\u{184}', '\u{185}'],
  ['\u{186}', '\u{254}'],
  ['\u{187}', '\u{188}'],
  ['\u{189}', '\u{256}'],
  ['\u{18A}', '\u{257}'],
  ['\u{18B}', '\u{18C}'],
  ['\u{18E}', '\u{1DD}'],
  ['\u{18F}', '\u{259}'],
  ['\u{190}', '\u{25B}'],
  ['\u{191}', '\u{192}'],
  ['\u{193}', '\u{260}'],
  ['\u{194}', '\u{263}'],
  ['\u{196}', '\u{269}'],
  ['\u{197}', '\u{268}'],
  ['\u{198}', '\u{199}'],
  ['\u{19C}', '\u{26F}'],
  ['\u{19D}', '\u{272}'],
  ['\u{19F}', '\u{275}'],
  ['\u{1A0}', '\u{1A1}'],
  ['\u{1A2}', '\u{1A3}'],
  ['\u{1A4}', '\u{1A5}'],
  ['\u{1A6}', '\u{280}'],
  ['\u{1A7}', '\u{1A8}'],
  ['\u{1A9}', '\u{283}'],
  ['\u{1AC}', '\u{1AD}'],
  ['\u{1AE}', '\u{288}'],
  ['\u{1AF}', '\u{1B0}'],
  ['\u{1B1}', '\u{28A}'],
  ['\u{1B2}', '\u{28B}'],
  ['\u{1B3}', '\u{1B4}'],
  ['\u{1B5}', '\u{1B6}'],
  ['\u{1B7}', '\u{292}'],
  ['\u{1B8}', '\u{1B9}'],
  ['\u{1BC}', '\u{1BD}'],
  ['\u{1C4}', '\u{1C6}'],
  ['\u{1C5}', '\u{1C6}'],
  ['\u{1C7}', '\u{1C9}'],
  ['\u{1C8}', '\u{1C9}'],
  ['\u{1CA}', '\u{1CC}'],
  ['\u{1CB}', '\u{1CC}'],
  ['\u{1CD}', '\u{1CE}'],
  ['\u{1CF}', '\u{1D0}'],
  ['\u{1D1}', '\u{1D2}'],
  ['\u{1D3}', '\u{1D4}'],
  ['\u{1D5}', '\u{1D6}'],
  ['\u{1D7}', '\u{1D8}'],
  ['\u{1D9}', '\u{1DA}'],
  ['\u{1DB}', '\u{1DC}'],
  ['\u{1DE}', '\u{1DF}'],
  ['\u{1E0}', '\u{1E1}'],
  ['\u{1E2}', '\u{1E3}'],
  ['\u{1E4}', '\u{1E5}'],
  ['\u{1E6}', '\u{1E7}'],
  ['\u{1E8}', '\u{1E9}'],
  ['\u{1EA}', '\u{1EB}'],
  ['\u{1EC}', '\u{1ED}'],
  ['\u{1EE}', '\u{1EF}'],
  ['\u{1F0}', 'j\u{30C}'],
  ['\u{1F1}', '\u{1F3}'],
  ['\u{1F2}', '\u{1F3}'],
  ['\u{1F4}', '\u{1F5}'],
  ['\u{1F6}', '\u{195}'],
  ['\u{1F7}', '\u{1BF}'],
  ['\u{1F8}', '\u{1F9}'],
  ['\u{1FA}', '\u{1FB}'],
  ['\u{1FC}', '\u{1FD}'],
  ['\u{1FE}', '\u{1FF}'],
  ['\u{200}', '\u{201}'],
  ['\u{202}', '\u{203}'],
  ['\u{204}', '\u{205}'],
  ['\u{206}', '\u{207}'],
  ['\u{208}', '\u{209}'],
  ['\u{20A}', '\u{20B}'],
  ['\u{20C}', '\u{20D}'],
  ['\u{20E}', '\u{20F}'],
  ['\u{210}', '\u{211}'],
  ['\u{212}', '\u{213}'],
  ['\u{214}', '\u{215}'],
  ['\u{216}', '\u{217}'],
  ['\u{218}', '\u{219}'],
  ['\u{21A}', '\u{21B}'],
  ['\u{21C}', '\u{21D}'],
  ['\u{21E}', '\u{21F}'],
  ['\u{220}', '\u{19E}'],
  ['\u{222}', '\u{223}'],
  ['\u{224}', '\u{225}'],
  ['\u{226}', '\u{227}'],
  ['\u{228}', '\u{229}'],
  ['\u{22A}', '\u{22B}'],
  ['\u{22C}', '\u{22D}'],
  ['\u{22E}', '\u{22F}'],
  ['\u{230}', '\u{231}'],
  ['\u{232}', '\u{233}'],
  ['\u{23A}', '\u{2C65}'],
  ['\u{23B}', '\u{23C}'],
  ['\u{23D}', '\u{19A}'],
  ['\u{23E}', '\u{2C66}'],
  ['\u{241}', '\u{242}'],
  ['\u{243}', '\u{180}'],
  ['\u{244}', '\u{289}'],
  ['\u{245}', '\u{28C}'],
  ['\u{246}', '\u{247}'],
  ['\u{248}', '\u{249}'],
  ['\u{24A}', '\u{24B}'],
  ['\u{24C}', '\u{24D}'],
  ['\u{24E}', '\u{24F}'],
  ['\u{345}', '\u{3B9}'],
  ['\u{370}', '\u{371}'],
  ['\u{372}', '\u{373}'],
  ['\u{376}', '\u{377}'],
  ['\u{37F}', '\u{3F3}'],
  ['\u{386}', '\u{3AC}'],
  ['\u{388}', '\u{3AD}'],
  ['\u{389}', '\u{3AE}'],
  ['\u{38A}', '\u{3AF}'],
  ['\u{38C}', '\u{3CC}'],
  ['\u{38E}', '\u{3CD}'],
  ['\u{38F}', '\u{3CE}'],
  ['\u{390}', '\u{3B9}\u{308}\u{301}'],
  ['\u{391}', '\u{3B1}'],
  ['\u{392}', '\u{3B2}'],
  ['\u{393}', '\u{3B3}'],
  ['\u{394}', '\u{3B4}'],
  ['\u{395}', '\u{3B5}'],
  ['\u{396}', '\u{3B6}'],
  ['\u{397}', '\u{3B7}'],
  ['\u{398}', '\u{3B8}'],
  ['\u{399}', '\u{3B9}'],
  ['\u{39A}', '\u{3BA}'],
  ['\u{39B}', '\u{3BB}'],
  ['\u{39C}', '\u{3BC}'],
  ['\u{39D}', '\u{3BD}'],
  ['\u{39E}', '\u{3BE}'],
  ['\u{39F}', '\u{3BF}'],
  ['\u{3A0}', '\u{3C0}'],
  ['\u{3A1}', '\u{3C1}'],
  ['\u{3A3}', '\u{3C3}'],
  ['\u{3A4}', '\u{3C4}'],
  ['\u{3A5}', '\u{3C5}'],
  ['\u{3A6}', '\u{3C6}'],
  ['\u{3A7}', '\u{3C7}'],
  ['\u{3A8}', '\u{3C8}'],
  ['\u{3A9}', '\u{3C9}'],
  ['\u{3AA}', '\u{3CA}'],
  ['\u{3AB}', '\u{3CB}'],
  ['\u{3B0}', '\u{3C5}\u{308}\u{301}'],
  ['\u{3C2}', '\u{3C3}'],
  ['\u{3CF}', '\u{3D7}'],
  ['\u{3D0}', '\u{3B2}'],
  ['\u{3D1}', '\u{3B8}'],
  ['\u{3D5}', '\u{3C6}'],
  ['\u{3D6}', '\u{3C0}'],
  ['\u{3D8}', '\u{3D9}'],
  ['\u{3DA}', '\u{3DB}'],
  ['\u{3DC}', '\u{3DD}'],
  ['\u{3DE}', '\u{3DF}'],
  ['\u{3E0}', '\u{3E1}'],
  ['\u{3E2}', '\u{3E3}'],
  ['\u{3E4}', '\u{3E5}'],
  ['\u{3E6}', '\u{3E7}'],
  ['\u{3E8}', '\u{3E9}'],
  ['\u{3EA}', '\u{3EB}'],
  ['\u{3EC}', '\u{3ED}'],
  ['\u{3EE}', '\u{3EF}'],
  ['\u{3F0}', '\u{3BA}'],
  ['\u{3F1}', '\u{3C1}'],
  ['\u{3F4}', '\u{3B8}'],
  ['\u{3F5}', '\u{3B5}'],
  ['\u{3F7}', '\u{3F8}'],
  ['\u{3F9}', '\u{3F2}'],
  ['\u{3FA}', '\u{3FB}'],
  ['\u{3FD}', '\u{37B}'],
  ['\u{3FE}', '\u{37C}'],
  ['\u{3FF}', '\u{37D}'],
  ['\u{400}', '\u{450}'],
  ['\u{401}', '\u{451}'],
  ['\u{402}', '\u{452}'],
  ['\u{403}', '\u{453}'],
  ['\u{404}', '\u{454}'],
  ['\u{405}', '\u{455}'],
  ['\u{406}', '\u{456}'],
  ['\u{407}', '\u{457}'],
  ['\u{408}', '\u{458}'],
  ['\u{409}', '\u{459}'],
  ['\u{40A}', '\u{45A}'],
  ['\u{40B}', '\u{45B}'],
  ['\u{40C}', '\u{45C}'],
  ['\u{40D}', '\u{45D}'],
  ['\u{40E}', '\u{45E}'],
  ['\u{40F}', '\u{45F}'],
  ['\u{410}', '\u{430}'],
  ['\u{411}', '\u{431}'],
  ['\u{412}', '\u{432}'],
  ['\u{413}', '\u{433}'],
  ['\u{414}', '\u{434}'],
  ['\u{415}', '\u{435}'],
  ['\u{416}', '\u{436}'],
  ['\u{417}', '\u{437}'],
  ['\u{418}', '\u{438}'],
  ['\u{419}', '\u{439}'],
  ['\u{41A}', '\u{43A}'],
  ['\u{41B}', '\u{43B}'],
  ['\u{41C}', '\u{43C}'],
  ['\u{41D}', '\u{43D}'],
  ['\u{41E}', '\u{43E}'],
  ['\u{41F}', '\u{43F}'],
  ['\u{420}', '\u{440}'],
  ['\u{421}', '\u{441}'],
  ['\u{422}', '\u{442}'],
  ['\u{423}', '\u{443}'],
  ['\u{424}', '\u{444}'],
  ['\u{425}', '\u{445}'],
  ['\u{426}', '\u{446}'],
  ['\u{427}', '\u{447}'],
  ['\u{428}', '\u{448}'],
  ['\u{429}', '\u{449}'],
  ['\u{42A}', '\u{44A}'],
  ['\u{42B}', '\u{44B}'],
  ['\u{42C}', '\u{44C}'],
  ['\u{42D}', '\u{44D}'],
  ['\u{42E}', '\u{44E}'],
  ['\u{42F}', '\u{44F}'],
  ['\u{460}', '\u{461}'],
  ['\u{462}', '\u{463}'],
  ['\u{464}', '\u{465}'],
  ['\u{466}', '\u{467}'],
  ['\u{468}', '\u{469}'],
  ['\u{46A}', '\u{46B}'],
  ['\u{46C}', '\u{46D}'],
  ['\u{46E}', '\u{46F}'],
  ['\u{470}', '\u{471}'],
  ['\u{472}', '\u{473}'],
  ['\u{474}', '\u{475}'],
  ['\u{476}', '\u{477}'],
  ['\u{478}', '\u{479}'],
  ['\u{47A}', '\u{47B}'],
  ['\u{47C}', '\u{47D}'],
  ['\u{47E}', '\u{47F}'],
  ['\u{480}', '\u{481}'],
  ['\u{48A}', '\u{48B}'],
  ['\u{48C}', '\u{48D}'],
  ['\u{48E}', '\u{48F}'],
  ['\u{490}', '\u{491}'],
  ['\u{492}', '\u{493}'],
  ['\u{494}', '\u{495}'],
  ['\u{496}', '\u{497}'],
  ['\u{498}', '\u{499}'],
  ['\u{49A}', '\u{49B}'],
  ['\u{49C}', '\u{49D}'],
  ['\u{49E}', '\u{49F}'],
  ['\u{4A0}', '\u{4A1}'],
  ['\u{4A2}', '\u{4A3}'],
  ['\u{4A4}', '\u{4A5}'],
  ['\u{4A6}', '\u{4A7}'],
  ['\u{4A8}', '\u{4A9}'],
  ['\u{4AA}', '\u{4AB}'],
  ['\u{4AC}', '\u{4AD}'],
  ['\u{4AE}', '\u{4AF}'],
  ['\u{4B0}', '\u{4B1}'],
  ['\u{4B2}', '\u{4B3}'],
  ['\u{4B4}', '\u{4B5}'],
  ['\u{4B6}', '\u{4B7}'],
  ['\u{4B8}', '\u{4B9}'],
  ['\u{4BA}', '\u{4BB}'],
  ['\u{4BC}', '\u{4BD}'],
  ['\u{4BE}', '\u{4BF}'],
  ['\u{4C0}', '\u{4CF}'],
  ['\u{4C1}', '\u{4C2}'],
  ['\u{4C3}', '\u{4C4}'],
  ['\u{4C5}', '\u{4C6}'],
  ['\u{4C7}', '\u{4C8}'],
  ['\u{4C9}', '\u{4CA}'],
  ['\u{4CB}', '\u{4CC}'],
  ['\u{4CD}', '\u{4CE}'],
  ['\u{4D0}', '\u{4D1}'],
  ['\u{4D2}', '\u{4D3}'],
  ['\u{4D4}', '\u{4D5}'],
  ['\u{4D6}', '\u{4D7}'],
  ['\u{4D8}', '\u{4D9}'],
  ['\u{4DA}', '\u{4DB}'],
  ['\u{4DC}', '\u{4DD}'],
  ['\u{4DE}', '\u{4DF}'],
  ['\u{4E0}', '\u{4E1}'],
  ['\u{4E2}', '\u{4E3}'],
  ['\u{4E4}', '\u{4E5}'],
  ['\u{4E6}', '\u{4E7}'],
  ['\u{4E8}', '\u{4E9}'],
  ['\u{4EA}', '\u{4EB}'],
  ['\u{4EC}', '\u{4ED}'],
  ['\u{4EE}', '\u{4EF}'],
  ['\u{4F0}', '\u{4F1}'],
  ['\u{4F2}', '\u{4F3}'],
  ['\u{4F4}', '\u{4F5}'],
  ['\u{4F6}', '\u{4F7}'],
  ['\u{4F8}', '\u{4F9}'],
  ['\u{4FA}', '\u{4FB}'],
  ['\u{4FC}', '\u{4FD}'],
  ['\u{4FE}', '\u{4FF}'],
  ['\u{500}', '\u{501}'],
  ['\u{502}', '\u{503}'],
  ['\u{504}', '\u{505}'],
  ['\u{506}', '\u{507}'],
  ['\u{508}', '\u{509}'],
  ['\u{50A}', '\u{50B}'],
  ['\u{50C}', '\u{50D}'],
  ['\u{50E}', '\u{50F}'],
  ['\u{510}', '\u{511}'],
  ['\u{512}', '\u{513}'],
  ['\u{514}', '\u{515}'],
  ['\u{516}', '\u{517}'],
  ['\u{518}', '\u{519}'],
  ['\u{51A}', '\u{51B}'],
  ['\u{51C}', '\u{51D}'],
  ['\u{51E}', '\u{51F}'],
  ['\u{520}', '\u{521}'],
  ['\u{522}', '\u{523}'],
  ['\u{524}', '\u{525}'],
  ['\u{526}', '\u{527}'],
  ['\u{528}', '\u{529}'],
  ['\u{52A}', '\u{52B}'],
  ['\u{52C}', '\u{52D}'],
  ['\u{52E}', '\u{52F}'],
  ['\u{531}', '\u{561}'],
  ['\u{532}', '\u{562}'],
  ['\u{533}', '\u{563}'],
  ['\u{534}', '\u{564}'],
  ['\u{535}', '\u{565}'],
  ['\u{536}', '\u{566}'],
  ['\u{537}', '\u{567}'],
  ['\u{538}', '\u{568}'],
  ['\u{539}', '\u{569}'],
  ['\u{53A}', '\u{56A}'],
  ['\u{53B}', '\u{56B}'],
  ['\u{53C}', '\u{56C}'],
  ['\u{53D}', '\u{56D}'],
  ['\u{53E}', '\u{56E}'],
  ['\u{53F}', '\u{56F}'],
  ['\u{540}', '\u{570}'],
  ['\u{541}', '\u{571}'],
  ['\u{542}', '\u{572}'],
  ['\u{543}', '\u{573}'],
  ['\u{544}', '\u{574}'],
  ['\u{545}', '\u{575}'],
  ['\u{546}', '\u{576}'],
  ['\u{547}', '\u{577}'],
  ['\u{548}', '\u{578}'],
  ['\u{549}', '\u{579}'],
  ['\u{54A}', '\u{57A}'],
  ['\u{54B}', '\u{57B}'],
  ['\u{54C}', '\u{57C}'],
  ['\u{54D}', '\u{57D}'],
  ['\u{54E}', '\u{57E}'],
  ['\u{54F}', '\u{57F}'],
  ['\u{550}', '\u{580}'],
  ['\u{551}', '\u{581}'],
  ['\u{552}', '\u{582}'],
  ['\u{553}', '\u{583}'],
  ['\u{554}', '\u{584}'],
  ['\u{555}', '\u{585}'],
  ['\u{556}', '\u{586}'],
  ['\u{587}', '\u{565}\u{582}'],
  ['\u{10A0}', '\u{2D00}'],
  ['\u{10A1}', '\u{2D01}'],
  ['\u{10A2}', '\u{2D02}'],
  ['\u{10A3}', '\u{2D03}'],
  ['\u{10A4}', '\u{2D04}'],
  ['\u{10A5}', '\u{2D05}'],
  ['\u{10A6}', '\u{2D06}'],
  ['\u{10A7}', '\u{2D07}'],
  ['\u{10A8}', '\u{2D08}'],
  ['\u{10A9}', '\u{2D09}'],
  ['\u{10AA}', '\u{2D0A}'],
  ['\u{10AB}', '\u{2D0B}'],
  ['\u{10AC}', '\u{2D0C}'],
  ['\u{10AD}', '\u{2D0D}'],
  ['\u{10AE}', '\u{2D0E}'],
  ['\u{10AF}', '\u{2D0F}'],
  ['\u{10B0}', '\u{2D10}'],
  ['\u{10B1}', '\u{2D11}'],
  ['\u{10B2}', '\u{2D12}'],
  ['\u{10B3}', '\u{2D13}'],
  ['\u{10B4}', '\u{2D14}'],
  ['\u{10B5}', '\u{2D15}'],
  ['\u{10B6}', '\u{2D16}'],
  ['\u{10B7}', '\u{2D17}'],
  ['\u{10B8}', '\u{2D18}'],
  ['\u{10B9}', '\u{2D19}'],
  ['\u{10BA}', '\u{2D1A}'],
  ['\u{10BB}', '\u{2D1B}'],
  ['\u{10BC}', '\u{2D1C}'],
  ['\u{10BD}', '\u{2D1D}'],
  ['\u{10BE}', '\u{2D1E}'],
  ['\u{10BF}', '\u{2D1F}'],
  ['\u{10C0}', '\u{2D20}'],
  ['\u{10C1}', '\u{2D21}'],
  ['\u{10C2}', '\u{2D22}'],
  ['\u{10C3}', '\u{2D23}'],
  ['\u{10C4}', '\u{2D24}'],
  ['\u{10C5}', '\u{2D25}'],
  ['\u{10C7}', '\u{2D27}'],
  ['\u{10CD}', '\u{2D2D}'],
  ['\u{13F8}', '\u{13F0}'],
  ['\u{13F9}', '\u{13F1}'],
  ['\u{13FA}', '\u{13F2}'],
  ['\u{13FB}', '\u{13F3}'],
  ['\u{13FC}', '\u{13F4}'],
  ['\u{13FD}', '\u{13F5}'],
  ['\u{1C80}', '\u{432}'],
  ['\u{1C81}', '\u{434}'],
  ['\u{1C82}', '\u{43E}'],
  ['\u{1C83}', '\u{441}'],
  ['\u{1C84}', '\u{442}'],
  ['\u{1C85}', '\u{442}'],
  ['\u{1C86}', '\u{44A}'],
  ['\u{1C87}', '\u{463}'],
  ['\u{1C88}', '\u{A64B}'],
  ['\u{1C90}', '\u{10D0}'],
  ['\u{1C91}', '\u{10D1}'],
  ['\u{1C92}', '\u{10D2}'],
  ['\u{1C93}', '\u{10D3}'],
  ['\u{1C94}', '\u{10D4}'],
  ['\u{1C95}', '\u{10D5}'],
  ['\u{1C96}', '\u{10D6}'],
  ['\u{1C97}', '\u{10D7}'],
  ['\u{1C98}', '\u{10D8}'],
  ['\u{1C99}', '\u{10D9}'],
  ['\u{1C9A}', '\u{10DA}'],
  ['\u{1C9B}', '\u{10DB}'],
  ['\u{1C9C}', '\u{10DC}'],
  ['\u{1C9D}', '\u{10DD}'],
  ['\u{1C9E}', '\u{10DE}'],
  ['\u{1C9F}', '\u{10DF}'],
  ['\u{1CA0}', '\u{10E0}'],
  ['\u{1CA1}', '\u{10E1}'],
  ['\u{1CA2}', '\u{10E2}'],
  ['\u{1CA3}', '\u{10E3}'],
  ['\u{1CA4}', '\u{10E4}'],
  ['\u{1CA5}', '\u{10E5}'],
  ['\u{1CA6}', '\u{10E6}'],
  ['\u{1CA7}', '\u{10E7}'],
  ['\u{1CA8}', '\u{10E8}'],
  ['\u{1CA9}', '\u{10E9}'],
  ['\u{1CAA}', '\u{10EA}'],
  ['\u{1CAB}', '\u{10EB}'],
  ['\u{1CAC}', '\u{10EC}'],
  ['\u{1CAD}', '\u{10ED}'],
  ['\u{1CAE}', '\u{10EE}'],
  ['\u{1CAF}', '\u{10EF}'],
  ['\u{1CB0}', '\u{10F0}'],
  ['\u{1CB1}', '\u{10F1}'],
  ['\u{1CB2}', '\u{10F2}'],
  ['\u{1CB3}', '\u{10F3}'],
  ['\u{1CB4}', '\u{10F4}'],
  ['\u{1CB5}', '\u{10F5}'],
  ['\u{1CB6}', '\u{10F6}'],
  ['\u{1CB7}', '\u{10F7}'],
  ['\u{1CB8}', '\u{10F8}'],
  ['\u{1CB9}', '\u{10F9}'],
  ['\u{1CBA}', '\u{10FA}'],
  ['\u{1CBD}', '\u{10FD}'],
  ['\u{1CBE}', '\u{10FE}'],
  ['\u{1CBF}', '\u{10FF}'],
  ['\u{1E00}', '\u{1E01}'],
  ['\u{1E02}', '\u{1E03}'],
  ['\u{1E04}', '\u{1E05}'],
  ['\u{1E06}', '\u{1E07}'],
  ['\u{1E08}', '\u{1E09}'],
  ['\u{1E0A}', '\u{1E0B}'],
  ['\u{1E0C}', '\u{1E0D}'],
  ['\u{1E0E}', '\u{1E0F}'],
  ['\u{1E10}', '\u{1E11}'],
  ['\u{1E12}', '\u{1E13}'],
  ['\u{1E14}', '\u{1E15}'],
  ['\u{1E16}', '\u{1E17}'],
  ['\u{1E18}', '\u{1E19}'],
  ['\u{1E1A}', '\u{1E1B}'],
  ['\u{1E1C}', '\u{1E1D}'],
  ['\u{1E1E}', '\u{1E1F}'],
  ['\u{1E20}', '\u{1E21}'],
  ['\u{1E22}', '\u{1E23}'],
  ['\u{1E24}', '\u{1E25}'],
  ['\u{1E26}', '\u{1E27}'],
  ['\u{1E28}', '\u{1E29}'],
  ['\u{1E2A}', '\u{1E2B}'],
  ['\u{1E2C}', '\u{1E2D}'],
  ['\u{1E2E}', '\u{1E2F}'],
  ['\u{1E30}', '\u{1E31}'],
  ['\u{1E32}', '\u{1E33}'],
  ['\u{1E34}', '\u{1E35}'],
  ['\u{1E36}', '\u{1E37}'],
  ['\u{1E38}', '\u{1E39}'],
  ['\u{1E3A}', '\u{1E3B}'],
  ['\u{1E3C}', '\u{1E3D}'],
  ['\u{1E3E}', '\u{1E3F}'],
  ['\u{1E40}', '\u{1E41}'],
  ['\u{1E42}', '\u{1E43}'],
  ['\u{1E44}', '\u{1E45}'],
  ['\u{1E46}', '\u{1E47}'],
  ['\u{1E48}', '\u{1E49}'],
  ['\u{1E4A}', '\u{1E4B}'],
  ['\u{1E4C}', '\u{1E4D}'],
  ['\u{1E4E}', '\u{1E4F}'],
  ['\u{1E50}', '\u{1E51}'],
  ['\u{1E52}', '\u{1E53}'],
  ['\u{1E54}', '\u{1E55}'],
  ['\u{1E56}', '\u{1E57}'],
  ['\u{1E58}', '\u{1E59}'],
  ['\u{1E5A}', '\u{1E5B}'],
  ['\u{1E5C}', '\u{1E5D}'],
  ['\u{1E5E}', '\u{1E5F}'],
  ['\u{1E60}', '\u{1E61}'],
  ['\u{1E62}', '\u{1E63}'],
  ['\u{1E64}', '\u{1E65}'],
  ['\u{1E66}', '\u{1E67}'],
  ['\u{1E68}', '\u{1E69}'],
  ['\u{1E6A}', '\u{1E6B}'],
  ['\u{1E6C}', '\u{1E6D}'],
  ['\u{1E6E}', '\u{1E6F}'],
  ['\u{1E70}', '\u{1E71}'],
  ['\u{1E72}', '\u{1E73}'],
  ['\u{1E74}', '\u{1E75}'],
  ['\u{1E76}', '\u{1E77}'],
  ['\u{1E78}', '\u{1E79}'],
  ['\u{1E7A}', '\u{1E7B}'],
  ['\u{1E7C}', '\u{1E7D}'],
  ['\u{1E7E}', '\u{1E7F}'],
  ['\u{1E80}', '\u{1E81}'],
  ['\u{1E82}', '\u{1E83}'],
  ['\u{1E84}', '\u{1E85}'],
  ['\u{1E86}', '\u{1E87}'],
  ['\u{1E88}', '\u{1E89}'],
  ['\u{1E8A}', '\u{1E8B}'],
  ['\u{1E8C}', '\u{1E8D}'],
  ['\u{1E8E}', '\u{1E8F}'],
  ['\u{1E90}', '\u{1E91}'],
  ['\u{1E92}', '\u{1E93}'],
  ['\u{1E94}', '\u{1E95}'],
  ['\u{1E96}', 'h\u{331}'],
  ['\u{1E97}', 't\u{308}'],
  ['\u{1E98}', 'w\u{30A}'],
  ['\u{1E99}', 'y\u{30A}'],
  ['\u{1E9A}', 'a\u{2BE}'],
  ['\u{1E9B}', '\u{1E61}'],
  ['\u{1E9E}', 'ss'],
  ['\u{1EA0}', '\u{1EA1}'],
  ['\u{1EA2}', '\u{1EA3}'],
  ['\u{1EA4}', '\u{1EA5}'],
  ['\u{1EA6}', '\u{1EA7}'],
  ['\u{1EA8}', '\u{1EA9}'],
  ['\u{1EAA}', '\u{1EAB}'],
  ['\u{1EAC}', '\u{1EAD}'],
  ['\u{1EAE}', '\u{1EAF}'],
  ['\u{1EB0}', '\u{1EB1}'],
  ['\u{1EB2}', '\u{1EB3}'],
  ['\u{1EB4}', '\u{1EB5}'],
  ['\u{1EB6}', '\u{1EB7}'],
  ['\u{1EB8}', '\u{1EB9}'],
  ['\u{1EBA}', '\u{1EBB}'],
  ['\u{1EBC}', '\u{1EBD}'],
  ['\u{1EBE}', '\u{1EBF}'],
  ['\u{1EC0}', '\u{1EC1}'],
  ['\u{1EC2}', '\u{1EC3}'],
  ['\u{1EC4}', '\u{1EC5}'],
  ['\u{1EC6}', '\u{1EC7}'],
  ['\u{1EC8}', '\u{1EC9}'],
  ['\u{1ECA}', '\u{1ECB}'],
  ['\u{1ECC}', '\u{1ECD}'],
  ['\u{1ECE}', '\u{1ECF}'],
  ['\u{1ED0}', '\u{1ED1}'],
  ['\u{1ED2}', '\u{1ED3}'],
  ['\u{1ED4}', '\u{1ED5}'],
  ['\u{1ED6}', '\u{1ED7}'],
  ['\u{1ED8}', '\u{1ED9}'],
  ['\u{1EDA}', '\u{1EDB}'],
  ['\u{1EDC}', '\u{1EDD}'],
  ['\u{1EDE}', '\u{1EDF}'],
  ['\u{1EE0}', '\u{1EE1}'],
  ['\u{1EE2}', '\u{1EE3}'],
  ['\u{1EE4}', '\u{1EE5}'],
  ['\u{1EE6}', '\u{1EE7}'],
  ['\u{1EE8}', '\u{1EE9}'],
  ['\u{1EEA}', '\u{1EEB}'],
  ['\u{1EEC}', '\u{1EED}'],
  ['\u{1EEE}', '\u{1EEF}'],
  ['\u{1EF0}', '\u{1EF1}'],
  ['\u{1EF2}', '\u{1EF3}'],
  ['\u{1EF4}', '\u{1EF5}'],
  ['\u{1EF6}', '\u{1EF7}'],
  ['\u{1EF8}', '\u{1EF9}'],
  ['\u{1EFA}', '\u{1EFB}'],
  ['\u{1EFC}', '\u{1EFD}'],
  ['\u{1EFE}', '\u{1EFF}'],
  ['\u{1F08}', '\u{1F00}'],
  ['\u{1F09}', '\u{1F01}'],
  ['\u{1F0A}', '\u{1F02}'],
  ['\u{1F0B}', '\u{1F03}'],
  ['\u{1F0C}', '\u{1F04}'],
  ['\u{1F0D}', '\u{1F05}'],
  ['\u{1F0E}', '\u{1F06}'],
  ['\u{1F0F}', '\u{1F07}'],
  ['\u{1F18}', '\u{1F10}'],
  ['\u{1F19}', '\u{1F11}'],
  ['\u{1F1A}', '\u{1F12}'],
  ['\u{1F1B}', '\u{1F13}'],
  ['\u{1F1C}', '\u{1F14}'],
  ['\u{1F1D}', '\u{1F15}'],
  ['\u{1F28}', '\u{1F20}'],
  ['\u{1F29}', '\u{1F21}'],
  ['\u{1F2A}', '\u{1F22}'],
  ['\u{1F2B}', '\u{1F23}'],
  ['\u{1F2C}', '\u{1F24}'],
  ['\u{1F2D}', '\u{1F25}'],
  ['\u{1F2E}', '\u{1F26}'],
  ['\u{1F2F}', '\u{1F27}'],
  ['\u{1F38}', '\u{1F30}'],
  ['\u{1F39}', '\u{1F31}'],
  ['\u{1F3A}', '\u{1F32}'],
  ['\u{1F3B}', '\u{1F33}'],
  ['\u{1F3C}', '\u{1F34}'],
  ['\u{1F3D}', '\u{1F35}'],
  ['\u{1F3E}', '\u{1F36}'],
  ['\u{1F3F}', '\u{1F37}'],
  ['\u{1F48}', '\u{1F40}'],
  ['\u{1F49}', '\u{1F41}'],
  ['\u{1F4A}', '\u{1F42}'],
  ['\u{1F4B}', '\u{1F43}'],
  ['\u{1F4C}', '\u{1F44}'],
  ['\u{1F4D}', '\u{1F45}'],
  ['\u{1F50}', '\u{3C5}\u{313}'],
  ['\u{1F52}', '\u{3C5}\u{313}\u{300}'],
  ['\u{1F54}', '\u{3C5}\u{313}\u{301}'],
  ['\u{1F56}', '\u{3C5}\u{313}\u{342}'],
  ['\u{1F59}', '\u{1F51}'],
  ['\u{1F5B}', '\u{1F53}'],
  ['\u{1F5D}', '\u{1F55}'],
  ['\u{1F5F}', '\u{1F57}'],
  ['\u{1F68}', '\u{1F60}'],
  ['\u{1F69}', '\u{1F61}'],
  ['\u{1F6A}', '\u{1F62}'],
  ['\u{1F6B}', '\u{1F63}'],
  ['\u{1F6C}', '\u{1F64}'],
  ['\u{1F6D}', '\u{1F65}'],
  ['\u{1F6E}', '\u{1F66}'],
  ['\u{1F6F}', '\u{1F67}'],
  ['\u{1F80}', '\u{1F00}\u{3B9}'],
  ['\u{1F81}', '\u{1F01}\u{3B9}'],
  ['\u{1F82}', '\u{1F02}\u{3B9}'],
  ['\u{1F83}', '\u{1F03}\u{3B9}'],
  ['\u{1F84}', '\u{1F04}\u{3B9}'],
  ['\u{1F85}', '\u{1F05}\u{3B9}'],
  ['\u{1F86}', '\u{1F06}\u{3B9}'],
  ['\u{1F87}', '\u{1F07}\u{3B9}'],
  ['\u{1F88}', '\u{1F00}\u{3B9}'],
  ['\u{1F89}', '\u{1F01}\u{3B9}'],
  ['\u{1F8A}', '\u{1F02}\u{3B9}'],
  ['\u{1F8B}', '\u{1F03}\u{3B9}'],
  ['\u{1F8C}', '\u{1F04}\u{3B9}'],
  ['\u{1F8D}', '\u{1F05}\u{3B9}'],
  ['\u{1F8E}', '\u{1F06}\u{3B9}'],
  ['\u{1F8F}', '\u{1F07}\u{3B9}'],
  ['\u{1F90}', '\u{1F20}\u{3B9}'],
  ['\u{1F91}', '\u{1F21}\u{3B9}'],
  ['\u{1F92}', '\u{1F22}\u{3B9}'],
  ['\u{1F93}', '\u{1F23}\u{3B9}'],
  ['\u{1F94}', '\u{1F24}\u{3B9}'],
  ['\u{1F95}', '\u{1F25}\u{3B9}'],
  ['\u{1F96}', '\u{1F26}\u{3B9}'],
  ['\u{1F97}', '\u{1F27}\u{3B9}'],
  ['\u{1F98}', '\u{1F20}\u{3B9}'],
  ['\u{1F99}', '\u{1F21}\u{3B9}'],
  ['\u{1F9A}', '\u{1F22}\u{3B9}'],
  ['\u{1F9B}', '\u{1F23}\u{3B9}'],
  ['\u{1F9C}', '\u{1F24}\u{3B9}'],
  ['\u{1F9D}', '\u{1F25}\u{3B9}'],
  ['\u{1F9E}', '\u{1F26}\u{3B9}'],
  ['\u{1F9F}', '\u{1F27}\u{3B9}'],
  ['\u{1FA0}', '\u{1F60}\u{3B9}'],
  ['\u{1FA1}', '\u{1F61}\u{3B9}'],
  ['\u{1FA2}', '\u{1F62}\u{3B9}'],
  ['\u{1FA3}', '\u{1F63}\u{3B9}'],
  ['\u{1FA4}', '\u{1F64}\u{3B9}'],
  ['\u{1FA5}', '\u{1F65}\u{3B9}'],
  ['\u{1FA6}', '\u{1F66}\u{3B9}'],
  ['\u{1FA7}', '\u{1F67}\u{3B9}'],
  ['\u{1FA8}', '\u{1F60}\u{3B9}'],
  ['\u{1FA9}', '\u{1F61}\u{3B9}'],
  ['\u{1FAA}', '\u{1F62}\u{3B9}'],
  ['\u{1FAB}', '\u{1F63}\u{3B9}'],
  ['\u{1FAC}', '\u{1F64}\u{3B9}'],
  ['\u{1FAD}', '\u{1F65}\u{3B9}'],
  ['\u{1FAE}', '\u{1F66}\u{3B9}'],
  ['\u{1FAF}', '\u{1F67}\u{3B9}'],
  ['\u{1FB2}', '\u{1F70}\u{3B9}'],
  ['\u{1FB3}', '\u{3B1}\u{3B9}'],
  ['\u{1FB4}', '\u{3AC}\u{3B9}'],
  ['\u{1FB6}', '\u{3B1}\u{342}'],
  ['\u{1FB7}', '\u{3B1}\u{342}\u{3B9}'],
  ['\u{1FB8}', '\u{1FB0}'],
  ['\u{1FB9}', '\u{1FB1}'],
  ['\u{1FBA}', '\u{1F70}'],
  ['\u{1FBB}', '\u{1F71}'],
  ['\u{1FBC}', '\u{3B1}\u{3B9}'],
  ['\u{1FBE}', '\u{3B9}'],
  ['\u{1FC2}', '\u{1F74}\u{3B9}'],
  ['\u{1FC3}', '\u{3B7}\u{3B9}'],
  ['\u{1FC4}', '\u{3AE}\u{3B9}'],
  ['\u{1FC6}', '\u{3B7}\u{342}'],
  ['\u{1FC7}', '\u{3B7}\u{342}\u{3B9}'],
  ['\u{1FC8}', '\u{1F72}'],
  ['\u{1FC9}', '\u{1F73}'],
  ['\u{1FCA}', '\u{1F74}'],
  ['\u{1FCB}', '\u{1F75}'],
  ['\u{1FCC}', '\u{3B7}\u{3B9}'],
  ['\u{1FD2}', '\u{3B9}\u{308}\u{300}'],
  ['\u{1FD3}', '\u{3B9}\u{308}\u{301}'],
  ['\u{1FD6}', '\u{3B9}\u{342}'],
  ['\u{1FD7}', '\u{3B9}\u{308}\u{342}'],
  ['\u{1FD8}', '\u{1FD0}'],
  ['\u{1FD9}', '\u{1FD1}'],
  ['\u{1FDA}', '\u{1F76}'],
  ['\u{1FDB}', '\u{1F77}'],
  ['\u{1FE2}', '\u{3C5}\u{308}\u{300}'],
  ['\u{1FE3}', '\u{3C5}\u{308}\u{301}'],
  ['\u{1FE4}', '\u{3C1}\u{313}'],
  ['\u{1FE6}', '\u{3C5}\u{342}'],
  ['\u{1FE7}', '\u{3C5}\u{308}\u{342}'],
  ['\u{1FE8}', '\u{1FE0}'],
  ['\u{1FE9}', '\u{1FE1}'],
  ['\u{1FEA}', '\u{1F7A}'],
  ['\u{1FEB}', '\u{1F7B}'],
  ['\u{1FEC}', '\u{1FE5}'],
  ['\u{1FF2}', '\u{1F7C}\u{3B9}'],
  ['\u{1FF3}', '\u{3C9}\u{3B9}'],
  ['\u{1FF4}', '\u{3CE}\u{3B9}'],
  ['\u{1FF6}', '\u{3C9}\u{342}'],
  ['\u{1FF7}', '\u{3C9}\u{342}\u{3B9}'],
  ['\u{1FF8}', '\u{1F78}'],
  ['\u{1FF9}', '\u{1F79}'],
  ['\u{1FFA}', '\u{1F7C}'],
  ['\u{1FFB}', '\u{1F7D}'],
  ['\u{1FFC}', '\u{3C9}\u{3B9}'],
  ['\u{2126}', '\u{3C9}'],
  ['\u{212A}', 'k'],
  ['\u{212B}', '\u{E5}'],
  ['\u{2132}', '\u{214E}'],
  ['\u{2160}', '\u{2170}'],
  ['\u{2161}', '\u{2171}'],
  ['\u{2162}', '\u{2172}'],
  ['\u{2163}', '\u{2173}'],
  ['\u{2164}', '\u{2174}'],
  ['\u{2165}', '\u{2175}'],
  ['\u{2166}', '\u{2176}'],
  ['\u{2167}', '\u{2177}'],
  ['\u{2168}', '\u{2178}'],
  ['\u{2169}', '\u{2179}'],
  ['\u{216A}', '\u{217A}'],
  ['\u{216B}', '\u{217B}'],
  ['\u{216C}', '\u{217C}'],
  ['\u{216D}', '\u{217D}'],
  ['\u{216E}', '\u{217E}'],
  ['\u{216F}', '\u{217F}'],
  ['\u{2183}', '\u{2184}'],
  ['\u{24B6}', '\u{24D0}'],
  ['\u{24B7}', '\u{24D1}'],
  ['\u{24B8}', '\u{24D2}'],
  ['\u{24B9}', '\u{24D3}'],
  ['\u{24BA}', '\u{24D4}'],
  ['\u{24BB}', '\u{24D5}'],
  ['\u{24BC}', '\u{24D6}'],
  ['\u{24BD}', '\u{24D7}'],
  ['\u{24BE}', '\u{24D8}'],
  ['\u{24BF}', '\u{24D9}'],
  ['\u{24C0}', '\u{24DA}'],
  ['\u{24C1}', '\u{24DB}'],
  ['\u{24C2}', '\u{24DC}'],
  ['\u{24C3}', '\u{24DD}'],
  ['\u{24C4}', '\u{24DE}'],
  ['\u{24C5}', '\u{24DF}'],
  ['\u{24C6}', '\u{24E0}'],
  ['\u{24C7}', '\u{24E1}'],
  ['\u{24C8}', '\u{24E2}'],
  ['\u{24C9}', '\u{24E3}'],
  ['\u{24CA}', '\u{24E4}'],
  ['\u{24CB}', '\u{24E5}'],
  ['\u{24CC}', '\u{24E6}'],
  ['\u{24CD}', '\u{24E7}'],
  ['\u{24CE}', '\u{24E8}'],
  ['\u{24CF}', '\u{24E9}'],
  ['\u{2C00}', '\u{2C30}'],
  ['\u{2C01}', '\u{2C31}'],
  ['\u{2C02}', '\u{2C32}'],
  ['\u{2C03}', '\u{2C33}'],
  ['\u{2C04}', '\u{2C34}'],
  ['\u{2C05}', '\u{2C35}'],
  ['\u{2C06}', '\u{2C36}'],
  ['\u{2C07}', '\u{2C37}'],
  ['\u{2C08}', '\u{2C38}'],
  ['\u{2C09}', '\u{2C39}'],
  ['\u{2C0A}', '\u{2C3A}'],
  ['\u{2C0B}', '\u{2C3B}'],
  ['\u{2C0C}', '\u{2C3C}'],
  ['\u{2C0D}', '\u{2C3D}'],
  ['\u{2C0E}', '\u{2C3E}'],
  ['\u{2C0F}', '\u{2C3F}'],
  ['\u{2C10}', '\u{2C40}'],
  ['\u{2C11}', '\u{2C41}'],
  ['\u{2C12}', '\u{2C42}'],
  ['\u{2C13}', '\u{2C43}'],
  ['\u{2C14}', '\u{2C44}'],
  ['\u{2C15}', '\u{2C45}'],
  ['\u{2C16}', '\u{2C46}'],
  ['\u{2C17}', '\u{2C47}'],
  ['\u{2C18}', '\u{2C48}'],
  ['\u{2C19}', '\u{2C49}'],
  ['\u{2C1A}', '\u{2C4A}'],
  ['\u{2C1B}', '\u{2C4B}'],
  ['\u{2C1C}', '\u{2C4C}'],
  ['\u{2C1D}', '\u{2C4D}'],
  ['\u{2C1E}', '\u{2C4E}'],
  ['\u{2C1F}', '\u{2C4F}'],
  ['\u{2C20}', '\u{2C50}'],
  ['\u{2C21}', '\u{2C51}'],
  ['\u{2C22}', '\u{2C52}'],
  ['\u{2C23}', '\u{2C53}'],
  ['\u{2C24}', '\u{2C54}'],
  ['\u{2C25}', '\u{2C55}'],
  ['\u{2C26}', '\u{2C56}'],
  ['\u{2C27}', '\u{2C57}'],
  ['\u{2C28}', '\u{2C58}'],
  ['\u{2C29}', '\u{2C59}'],
  ['\u{2C2A}', '\u{2C5A}'],
  ['\u{2C2B}', '\u{2C5B}'],
  ['\u{2C2C}', '\u{2C5C}'],
  ['\u{2C2D}', '\u{2C5D}'],
  ['\u{2C2E}', '\u{2C5E}'],
  ['\u{2C2F}', '\u{2C5F}'],
  ['\u{2C60}', '\u{2C61}'],
  ['\u{2C62}', '\u{26B}'],
  ['\u{2C63}', '\u{1D7D}'],
  ['\u{2C64}', '\u{27D}'],
  ['\u{2C67}', '\u{2C68}'],
  ['\u{2C69}', '\u{2C6A}'],
  ['\u{2C6B}', '\u{2C6C}'],
  ['\u{2C6D}', '\u{251}'],
  ['\u{2C6E}', '\u{271}'],
  ['\u{2C6F}', '\u{250}'],
  ['\u{2C70}', '\u{252}'],
  ['\u{2C72}', '\u{2C73}'],
  ['\u{2C75}', '\u{2C76}'],
  ['\u{2C7E}', '\u{23F}'],
  ['\u{2C7F}', '\u{240}'],
  ['\u{2C80}', '\u{2C81}'],
  ['\u{2C82}', '\u{2C83}'],
  ['\u{2C84}', '\u{2C85}'],
  ['\u{2C86}', '\u{2C87}'],
  ['\u{2C88}', '\u{2C89}'],
  ['\u{2C8A}', '\u{2C8B}'],
  ['\u{2C8C}', '\u{2C8D}'],
  ['\u{2C8E}', '\u{2C8F}'],
  ['\u{2C90}', '\u{2C91}'],
  ['\u{2C92}', '\u{2C93}'],
  ['\u{2C94}', '\u{2C95}'],
  ['\u{2C96}', '\u{2C97}'],
  ['\u{2C98}', '\u{2C99}'],
  ['\u{2C9A}', '\u{2C9B}'],
  ['\u{2C9C}', '\u{2C9D}'],
  ['\u{2C9E}', '\u{2C9F}'],
  ['\u{2CA0}', '\u{2CA1}'],
  ['\u{2CA2}', '\u{2CA3}'],
  ['\u{2CA4}', '\u{2CA5}'],
  ['\u{2CA6}', '\u{2CA7}'],
  ['\u{2CA8}', '\u{2CA9}'],
  ['\u{2CAA}', '\u{2CAB}'],
  ['\u{2CAC}', '\u{2CAD}'],
  ['\u{2CAE}', '\u{2CAF}'],
  ['\u{2CB0}', '\u{2CB1}'],
  ['\u{2CB2}', '\u{2CB3}'],
  ['\u{2CB4}', '\u{2CB5}'],
  ['\u{2CB6}', '\u{2CB7}'],
  ['\u{2CB8}', '\u{2CB9}'],
  ['\u{2CBA}', '\u{2CBB}'],
  ['\u{2CBC}', '\u{2CBD}'],
  ['\u{2CBE}', '\u{2CBF}'],
  ['\u{2CC0}', '\u{2CC1}'],
  ['\u{2CC2}', '\u{2CC3}'],
  ['\u{2CC4}', '\u{2CC5}'],
  ['\u{2CC6}', '\u{2CC7}'],
  ['\u{2CC8}', '\u{2CC9}'],
  ['\u{2CCA}', '\u{2CCB}'],
  ['\u{2CCC}', '\u{2CCD}'],
  ['\u{2CCE}', '\u{2CCF}'],
  ['\u{2CD0}', '\u{2CD1}'],
  ['\u{2CD2}', '\u{2CD3}'],
  ['\u{2CD4}', '\u{2CD5}'],
  ['\u{2CD6}', '\u{2CD7}'],
  ['\u{2CD8}', '\u{2CD9}'],
  ['\u{2CDA}', '\u{2CDB}'],
  ['\u{2CDC}', '\u{2CDD}'],
  ['\u{2CDE}', '\u{2CDF}'],
  ['\u{2CE0}', '\u{2CE1}'],
  ['\u{2CE2}', '\u{2CE3}'],
  ['\u{2CEB}', '\u{2CEC}'],
  ['\u{2CED}', '\u{2CEE}'],
  ['\u{2CF2}', '\u{2CF3}'],
  ['\u{A640}', '\u{A641}'],
  ['\u{A642}', '\u{A643}'],
  ['\u{A644}', '\u{A645}'],
  ['\u{A646}', '\u{A647}'],
  ['\u{A648}', '\u{A649}'],
  ['\u{A64A}', '\u{A64B}'],
  ['\u{A64C}', '\u{A64D}'],
  ['\u{A64E}', '\u{A64F}'],
  ['\u{A650}', '\u{A651}'],
  ['\u{A652}', '\u{A653}'],
  ['\u{A654}', '\u{A655}'],
  ['\u{A656}', '\u{A657}'],
  ['\u{A658}', '\u{A659}'],
  ['\u{A65A}', '\u{A65B}'],
  ['\u{A65C}', '\u{A65D}'],
  ['\u{A65E}', '\u{A65F}'],
  ['\u{A660}', '\u{A661}'],
  ['\u{A662}', '\u{A663}'],
  ['\u{A664}', '\u{A665}'],
  ['\u{A666}', '\u{A667}'],
  ['\u{A668}', '\u{A669}'],
  ['\u{A66A}', '\u{A66B}'],
  ['\u{A66C}', '\u{A66D}'],
  ['\u{A680}', '\u{A681}'],
  ['\u{A682}', '\u{A683}'],
  ['\u{A684}', '\u{A685}'],
  ['\u{A686}', '\u{A687}'],
  ['\u{A688}', '\u{A689}'],
  ['\u{A68A}', '\u{A68B}'],
  ['\u{A68C}', '\u{A68D}'],
  ['\u{A68E}', '\u{A68F}'],
  ['\u{A690}', '\u{A691}'],
  ['\u{A692}', '\u{A693}'],
  ['\u{A694}', '\u{A695}'],
  ['\u{A696}', '\u{A697}'],
  ['\u{A698}', '\u{A699}'],
  ['\u{A69A}', '\u{A69B}'],
  ['\u{A722}', '\u{A723}'],
  ['\u{A724}', '\u{A725}'],
  ['\u{A726}', '\u{A727}'],
  ['\u{A728}', '\u{A729}'],
  ['\u{A72A}', '\u{A72B}'],
  ['\u{A72C}', '\u{A72D}'],
  ['\u{A72E}', '\u{A72F}'],
  ['\u{A732}', '\u{A733}'],
  ['\u{A734}', '\u{A735}'],
  ['\u{A736}', '\u{A737}'],
  ['\u{A738}', '\u{A739}'],
  ['\u{A73A}', '\u{A73B}'],
  ['\u{A73C}', '\u{A73D}'],
  ['\u{A73E}', '\u{A73F}'],
  ['\u{A740}', '\u{A741}'],
  ['\u{A742}', '\u{A743}'],
  ['\u{A744}', '\u{A745}'],
  ['\u{A746}', '\u{A747}'],
  ['\u{A748}', '\u{A749}'],
  ['\u{A74A}', '\u{A74B}'],
  ['\u{A74C}', '\u{A74D}'],
  ['\u{A74E}', '\u{A74F}'],
  ['\u{A750}', '\u{A751}'],
  ['\u{A752}', '\u{A753}'],
  ['\u{A754}', '\u{A755}'],
  ['\u{A756}', '\u{A757}'],
  ['\u{A758}', '\u{A759}'],
  ['\u{A75A}', '\u{A75B}'],
  ['\u{A75C}', '\u{A75D}'],
  ['\u{A75E}', '\u{A75F}'],
  ['\u{A760}', '\u{A761}'],
  ['\u{A762}', '\u{A763}'],
  ['\u{A764}', '\u{A765}'],
  ['\u{A766}', '\u{A767}'],
  ['\u{A768}', '\u{A769}'],
  ['\u{A76A}', '\u{A76B}'],
  ['\u{A76C}', '\u{A76D}'],
  ['\u{A76E}', '\u{A76F}'],
  ['\u{A779}', '\u{A77A}'],
  ['\u{A77B}', '\u{A77C}'],
  ['\u{A77D}', '\u{1D79}'],
  ['\u{A77E}', '\u{A77F}'],
  ['\u{A780}', '\u{A781}'],
  ['\u{A782}', '\u{A783}'],
  ['\u{A784}', '\u{A785}'],
  ['\u{A786}', '\u{A787}'],
  ['\u{A78B}', '\u{A78C}'],
  ['\u{A78D}', '\u{265}'],
  ['\u{A790}', '\u{A791}'],
  ['\u{A792}', '\u{A793}'],
  ['\u{A796}', '\u{A797}'],
  ['\u{A798}', '\u{A799}'],
  ['\u{A79A}', '\u{A79B}'],
  ['\u{A79C}', '\u{A79D}'],
  ['\u{A79E}', '\u{A79F}'],
  ['\u{A7A0}', '\u{A7A1}'],
  ['\u{A7A2}', '\u{A7A3}'],
  ['\u{A7A4}', '\u{A7A5}'],
  ['\u{A7A6}', '\u{A7A7}'],
  ['\u{A7A8}', '\u{A7A9}'],
  ['\u{A7AA}', '\u{266}'],
  ['\u{A7AB}', '\u{25C}'],
  ['\u{A7AC}', '\u{261}'],
  ['\u{A7AD}', '\u{26C}'],
  ['\u{A7AE}', '\u{26A}'],
  ['\u{A7B0}', '\u{29E}'],
  ['\u{A7B1}', '\u{287}'],
  ['\u{A7B2}', '\u{29D}'],
  ['\u{A7B3}', '\u{AB53}'],
  ['\u{A7B4}', '\u{A7B5}'],
  ['\u{A7B6}', '\u{A7B7}'],
  ['\u{A7B8}', '\u{A7B9}'],
  ['\u{A7BA}', '\u{A7BB}'],
  ['\u{A7BC}', '\u{A7BD}'],
  ['\u{A7BE}', '\u{A7BF}'],
  ['\u{A7C0}', '\u{A7C1}'],
  ['\u{A7C2}', '\u{A7C3}'],
  ['\u{A7C4}', '\u{A794}'],
  ['\u{A7C5}', '\u{282}'],
  ['\u{A7C6}', '\u{1D8E}'],
  ['\u{A7C7}', '\u{A7C8}'],
  ['\u{A7C9}', '\u{A7CA}'],
  ['\u{A7D0}', '\u{A7D1}'],
  ['\u{A7D6}', '\u{A7D7}'],
  ['\u{A7D8}', '\u{A7D9}'],
  ['\u{A7F5}', '\u{A7F6}'],
  ['\u{AB70}', '\u{13A0}'],
  ['\u{AB71}', '\u{13A1}'],
  ['\u{AB72}', '\u{13A2}'],
  ['\u{AB73}', '\u{13A3}'],
  ['\u{AB74}', '\u{13A4}'],
  ['\u{AB75}', '\u{13A5}'],
  ['\u{AB76}', '\u{13A6}'],
  ['\u{AB77}', '\u{13A7}'],
  ['\u{AB78}', '\u{13A8}'],
  ['\u{AB79}', '\u{13A9}'],
  ['\u{AB7A}', '\u{13AA}'],
  ['\u{AB7B}', '\u{13AB}'],
  ['\u{AB7C}', '\u{13AC}'],
  ['\u{AB7D}', '\u{13AD}'],
  ['\u{AB7E}', '\u{13AE}'],
  ['\u{AB7F}', '\u{13AF}'],
  ['\u{AB80}', '\u{13B0}'],
  ['\u{AB81}', '\u{13B1}'],
  ['\u{AB82}', '\u{13B2}'],
  ['\u{AB83}', '\u{13B3}'],
  ['\u{AB84}', '\u{13B4}'],
  ['\u{AB85}', '\u{13B5}'],
  ['\u{AB86}', '\u{13B6}'],
  ['\u{AB87}', '\u{13B7}'],
  ['\u{AB88}', '\u{13B8}'],
  ['\u{AB89}', '\u{13B9}'],
  ['\u{AB8A}', '\u{13BA}'],
  ['\u{AB8B}', '\u{13BB}'],
  ['\u{AB8C}', '\u{13BC}'],
  ['\u{AB8D}', '\u{13BD}'],
  ['\u{AB8E}', '\u{13BE}'],
  ['\u{AB8F}', '\u{13BF}'],
  ['\u{AB90}', '\u{13C0}'],
  ['\u{AB91}', '\u{13C1}'],
  ['\u{AB92}', '\u{13C2}'],
  ['\u{AB93}', '\u{13C3}'],
  ['\u{AB94}', '\u{13C4}'],
  ['\u{AB95}', '\u{13C5}'],
  ['\u{AB96}', '\u{13C6}'],
  ['\u{AB97}', '\u{13C7}'],
  ['\u{AB98}', '\u{13C8}'],
  ['\u{AB99}', '\u{13C9}'],
  ['\u{AB9A}', '\u{13CA}'],
  ['\u{AB9B}', '\u{13CB}'],
  ['\u{AB9C}', '\u{13CC}'],
  ['\u{AB9D}', '\u{13CD}'],
  ['\u{AB9E}', '\u{13CE}'],
  ['\u{AB9F}', '\u{13CF}'],
  ['\u{ABA0}', '\u{13D0}'],
  ['\u{ABA1}', '\u{13D1}'],
  ['\u{ABA2}', '\u{13D2}'],
  ['\u{ABA3}', '\u{13D3}'],
  ['\u{ABA4}', '\u{13D4}'],
  ['\u{ABA5}', '\u{13D5}'],
  ['\u{ABA6}', '\u{13D6}'],
  ['\u{ABA7}', '\u{13D7}'],
  ['\u{ABA8}', '\u{13D8}'],
  ['\u{ABA9}', '\u{13D9}'],
  ['\u{ABAA}', '\u{13DA}'],
  ['\u{ABAB}', '\u{13DB}'],
  ['\u{ABAC}', '\u{13DC}'],
  ['\u{ABAD}', '\u{13DD}'],
  ['\u{ABAE}', '\u{13DE}'],
  ['\u{ABAF}', '\u{13DF}'],
  ['\u{ABB0}', '\u{13E0}'],
  ['\u{ABB1}', '\u{13E1}'],
  ['\u{ABB2}', '\u{13E2}'],
  ['\u{ABB3}', '\u{13E3}'],
  ['\u{ABB4}', '\u{13E4}'],
  ['\u{ABB5}', '\u{13E5}'],
  ['\u{ABB6}', '\u{13E6}'],
  ['\u{ABB7}', '\u{13E7}'],
  ['\u{ABB8}', '\u{13E8}'],
  ['\u{ABB9}', '\u{13E9}'],
  ['\u{ABBA}', '\u{13EA}'],
  ['\u{ABBB}', '\u{13EB}'],
  ['\u{ABBC}', '\u{13EC}'],
  ['\u{ABBD}', '\u{13ED}'],
  ['\u{ABBE}', '\u{13EE}'],
  ['\u{ABBF}', '\u{13EF}'],
  ['\u{FB00}', 'ff'],
  ['\u{FB01}', 'fi'],
  ['\u{FB02}', 'fl'],
  ['\u{FB03}', 'ffi'],
  ['\u{FB04}', 'ffl'],
  ['\u{FB05}', 'st'],
  ['\u{FB06}', 'st'],
  ['\u{FB13}', '\u{574}\u{576}'],
  ['\u{FB14}', '\u{574}\u{565}'],
  ['\u{FB15}', '\u{574}\u{56B}'],
  ['\u{FB16}', '\u{57E}\u{576}'],
  ['\u{FB17}', '\u{574}\u{56D}'],
  ['\u{FF21}', '\u{FF41}'],
  ['\u{FF22}', '\u{FF42}'],
  ['\u{FF23}', '\u{FF43}'],
  ['\u{FF24}', '\u{FF44}'],
  ['\u{FF25}', '\u{FF45}'],
  ['\u{FF26}', '\u{FF46}'],
  ['\u{FF27}', '\u{FF47}'],
  ['\u{FF28}', '\u{FF48}'],
  ['\u{FF29}', '\u{FF49}'],
  ['\u{FF2A}', '\u{FF4A}'],
  ['\u{FF2B}', '\u{FF4B}'],
  ['\u{FF2C}', '\u{FF4C}'],
  ['\u{FF2D}', '\u{FF4D}'],
  ['\u{FF2E}', '\u{FF4E}'],
  ['\u{FF2F}', '\u{FF4F}'],
  ['\u{FF30}', '\u{FF50}'],
  ['\u{FF31}', '\u{FF51}'],
  ['\u{FF32}', '\u{FF52}'],
  ['\u{FF33}', '\u{FF53}'],
  ['\u{FF34}', '\u{FF54}'],
  ['\u{FF35}', '\u{FF55}'],
  ['\u{FF36}', '\u{FF56}'],
  ['\u{FF37}', '\u{FF57}'],
  ['\u{FF38}', '\u{FF58}'],
  ['\u{FF39}', '\u{FF59}'],
  ['\u{FF3A}', '\u{FF5A}'],
  ['\u{10400}', '\u{10428}'],
  ['\u{10401}', '\u{10429}'],
  ['\u{10402}', '\u{1042A}'],
  ['\u{10403}', '\u{1042B}'],
  ['\u{10404}', '\u{1042C}'],
  ['\u{10405}', '\u{1042D}'],
  ['\u{10406}', '\u{1042E}'],
  ['\u{10407}', '\u{1042F}'],
  ['\u{10408}', '\u{10430}'],
  ['\u{10409}', '\u{10431}'],
  ['\u{1040A}', '\u{10432}'],
  ['\u{1040B}', '\u{10433}'],
  ['\u{1040C}', '\u{10434}'],
  ['\u{1040D}', '\u{10435}'],
  ['\u{1040E}', '\u{10436}'],
  ['\u{1040F}', '\u{10437}'],
  ['\u{10410}', '\u{10438}'],
  ['\u{10411}', '\u{10439}'],
  ['\u{10412}', '\u{1043A}'],
  ['\u{10413}', '\u{1043B}'],
  ['\u{10414}', '\u{1043C}'],
  ['\u{10415}', '\u{1043D}'],
  ['\u{10416}', '\u{1043E}'],
  ['\u{10417}', '\u{1043F}'],
  ['\u{10418}', '\u{10440}'],
  ['\u{10419}', '\u{10441}'],
  ['\u{1041A}', '\u{10442}'],
  ['\u{1041B}', '\u{10443}'],
  ['\u{1041C}', '\u{10444}'],
  ['\u{1041D}', '\u{10445}'],
  ['\u{1041E}', '\u{10446}'],
  ['\u{1041F}', '\u{10447}'],
  ['\u{10420}', '\u{10448}'],
  ['\u{10421}', '\u{10449}'],
  ['\u{10422}', '\u{1044A}'],
  ['\u{10423}', '\u{1044B}'],
  ['\u{10424}', '\u{1044C}'],
  ['\u{10425}', '\u{1044D}'],
  ['\u{10426}', '\u{1044E}'],
  ['\u{10427}', '\u{1044F}'],
  ['\u{104B0}', '\u{104D8}'],
  ['\u{104B1}', '\u{104D9}'],
  ['\u{104B2}', '\u{104DA}'],
  ['\u{104B3}', '\u{104DB}'],
  ['\u{104B4}', '\u{104DC}'],
  ['\u{104B5}', '\u{104DD}'],
  ['\u{104B6}', '\u{104DE}'],
  ['\u{104B7}', '\u{104DF}'],
  ['\u{104B8}', '\u{104E0}'],
  ['\u{104B9}', '\u{104E1}'],
  ['\u{104BA}', '\u{104E2}'],
  ['\u{104BB}', '\u{104E3}'],
  ['\u{104BC}', '\u{104E4}'],
  ['\u{104BD}', '\u{104E5}'],
  ['\u{104BE}', '\u{104E6}'],
  ['\u{104BF}', '\u{104E7}'],
  ['\u{104C0}', '\u{104E8}'],
  ['\u{104C1}', '\u{104E9}'],
  ['\u{104C2}', '\u{104EA}'],
  ['\u{104C3}', '\u{104EB}'],
  ['\u{104C4}', '\u{104EC}'],
  ['\u{104C5}', '\u{104ED}'],
  ['\u{104C6}', '\u{104EE}'],
  ['\u{104C7}', '\u{104EF}'],
  ['\u{104C8}', '\u{104F0}'],
  ['\u{104C9}', '\u{104F1}'],
  ['\u{104CA}', '\u{104F2}'],
  ['\u{104CB}', '\u{104F3}'],
  ['\u{104CC}', '\u{104F4}'],
  ['\u{104CD}', '\u{104F5}'],
  ['\u{104CE}', '\u{104F6}'],
  ['\u{104CF}', '\u{104F7}'],
  ['\u{104D0}', '\u{104F8}'],
  ['\u{104D1}', '\u{104F9}'],
  ['\u{104D2}', '\u{104FA}'],
  ['\u{104D3}', '\u{104FB}'],
  ['\u{10570}', '\u{10597}'],
  ['\u{10571}', '\u{10598}'],
  ['\u{10572}', '\u{10599}'],
  ['\u{10573}', '\u{1059A}'],
  ['\u{10574}', '\u{1059B}'],
  ['\u{10575}', '\u{1059C}'],
  ['\u{10576}', '\u{1059D}'],
  ['\u{10577}', '\u{1059E}'],
  ['\u{10578}', '\u{1059F}'],
  ['\u{10579}', '\u{105A0}'],
  ['\u{1057A}', '\u{105A1}'],
  ['\u{1057C}', '\u{105A3}'],
  ['\u{1057D}', '\u{105A4}'],
  ['\u{1057E}', '\u{105A5}'],
  ['\u{1057F}', '\u{105A6}'],
  ['\u{10580}', '\u{105A7}'],
  ['\u{10581}', '\u{105A8}'],
  ['\u{10582}', '\u{105A9}'],
  ['\u{10583}', '\u{105AA}'],
  ['\u{10584}', '\u{105AB}'],
  ['\u{10585}', '\u{105AC}'],
  ['\u{10586}', '\u{105AD}'],
  ['\u{10587}', '\u{105AE}'],
  ['\u{10588}', '\u{105AF}'],
  ['\u{10589}', '\u{105B0}'],
  ['\u{1058A}', '\u{105B1}'],
  ['\u{1058C}', '\u{105B3}'],
  ['\u{1058D}', '\u{105B4}'],
  ['\u{1058E}', '\u{105B5}'],
  ['\u{1058F}', '\u{105B6}'],
  ['\u{10590}', '\u{105B7}'],
  ['\u{10591}', '\u{105B8}'],
  ['\u{10592}', '\u{105B9}'],
  ['\u{10594}', '\u{105BB}'],
  ['\u{10595}', '\u{105BC}'],
  ['\u{10C80}', '\u{10CC0}'],
  ['\u{10C81}', '\u{10CC1}'],
  ['\u{10C82}', '\u{10CC2}'],
  ['\u{10C83}', '\u{10CC3}'],
  ['\u{10C84}', '\u{10CC4}'],
  ['\u{10C85}', '\u{10CC5}'],
  ['\u{10C86}', '\u{10CC6}'],
  ['\u{10C87}', '\u{10CC7}'],
  ['\u{10C88}', '\u{10CC8}'],
  ['\u{10C89}', '\u{10CC9}'],
  ['\u{10C8A}', '\u{10CCA}'],
  ['\u{10C8B}', '\u{10CCB}'],
  ['\u{10C8C}', '\u{10CCC}'],
  ['\u{10C8D}', '\u{10CCD}'],
  ['\u{10C8E}', '\u{10CCE}'],
  ['\u{10C8F}', '\u{10CCF}'],
  ['\u{10C90}', '\u{10CD0}'],
  ['\u{10C91}', '\u{10CD1}'],
  ['\u{10C92}', '\u{10CD2}'],
  ['\u{10C93}', '\u{10CD3}'],
  ['\u{10C94}', '\u{10CD4}'],
  ['\u{10C95}', '\u{10CD5}'],
  ['\u{10C96}', '\u{10CD6}'],
  ['\u{10C97}', '\u{10CD7}'],
  ['\u{10C98}', '\u{10CD8}'],
  ['\u{10C99}', '\u{10CD9}'],
  ['\u{10C9A}', '\u{10CDA}'],
  ['\u{10C9B}', '\u{10CDB}'],
  ['\u{10C9C}', '\u{10CDC}'],
  ['\u{10C9D}', '\u{10CDD}'],
  ['\u{10C9E}', '\u{10CDE}'],
  ['\u{10C9F}', '\u{10CDF}'],
  ['\u{10CA0}', '\u{10CE0}'],
  ['\u{10CA1}', '\u{10CE1}'],
  ['\u{10CA2}', '\u{10CE2}'],
  ['\u{10CA3}', '\u{10CE3}'],
  ['\u{10CA4}', '\u{10CE4}'],
  ['\u{10CA5}', '\u{10CE5}'],
  ['\u{10CA6}', '\u{10CE6}'],
  ['\u{10CA7}', '\u{10CE7}'],
  ['\u{10CA8}', '\u{10CE8}'],
  ['\u{10CA9}', '\u{10CE9}'],
  ['\u{10CAA}', '\u{10CEA}'],
  ['\u{10CAB}', '\u{10CEB}'],
  ['\u{10CAC}', '\u{10CEC}'],
  ['\u{10CAD}', '\u{10CED}'],
  ['\u{10CAE}', '\u{10CEE}'],
  ['\u{10CAF}', '\u{10CEF}'],
  ['\u{10CB0}', '\u{10CF0}'],
  ['\u{10CB1}', '\u{10CF1}'],
  ['\u{10CB2}', '\u{10CF2}'],
  ['\u{118A0}', '\u{118C0}'],
  ['\u{118A1}', '\u{118C1}'],
  ['\u{118A2}', '\u{118C2}'],
  ['\u{118A3}', '\u{118C3}'],
  ['\u{118A4}', '\u{118C4}'],
  ['\u{118A5}', '\u{118C5}'],
  ['\u{118A6}', '\u{118C6}'],
  ['\u{118A7}', '\u{118C7}'],
  ['\u{118A8}', '\u{118C8}'],
  ['\u{118A9}', '\u{118C9}'],
  ['\u{118AA}', '\u{118CA}'],
  ['\u{118AB}', '\u{118CB}'],
  ['\u{118AC}', '\u{118CC}'],
  ['\u{118AD}', '\u{118CD}'],
  ['\u{118AE}', '\u{118CE}'],
  ['\u{118AF}', '\u{118CF}'],
  ['\u{118B0}', '\u{118D0}'],
  ['\u{118B1}', '\u{118D1}'],
  ['\u{118B2}', '\u{118D2}'],
  ['\u{118B3}', '\u{118D3}'],
  ['\u{118B4}', '\u{118D4}'],
  ['\u{118B5}', '\u{118D5}'],
  ['\u{118B6}', '\u{118D6}'],
  ['\u{118B7}', '\u{118D7}'],
  ['\u{118B8}', '\u{118D8}'],
  ['\u{118B9}', '\u{118D9}'],
  ['\u{118BA}', '\u{118DA}'],
  ['\u{118BB}', '\u{118DB}'],
  ['\u{118BC}', '\u{118DC}'],
  ['\u{118BD}', '\u{118DD}'],
  ['\u{118BE}', '\u{118DE}'],
  ['\u{118BF}', '\u{118DF}'],
  ['\u{16E40}', '\u{16E60}'],
  ['\u{16E41}', '\u{16E61}'],
  ['\u{16E42}', '\u{16E62}'],
  ['\u{16E43}', '\u{16E63}'],
  ['\u{16E44}', '\u{16E64}'],
  ['\u{16E45}', '\u{16E65}'],
  ['\u{16E46}', '\u{16E66}'],
  ['\u{16E47}', '\u{16E67}'],
  ['\u{16E48}', '\u{16E68}'],
  ['\u{16E49}', '\u{16E69}'],
  ['\u{16E4A}', '\u{16E6A}'],
  ['\u{16E4B}', '\u{16E6B}'],
  ['\u{16E4C}', '\u{16E6C}'],
  ['\u{16E4D}', '\u{16E6D}'],
  ['\u{16E4E}', '\u{16E6E}'],
  ['\u{16E4F}', '\u{16E6F}'],
  ['\u{16E50}', '\u{16E70}'],
  ['\u{16E51}', '\u{16E71}'],
  ['\u{16E52}', '\u{16E72}'],
  ['\u{16E53}', '\u{16E73}'],
  ['\u{16E54}', '\u{16E74}'],
  ['\u{16E55}', '\u{16E75}'],
  ['\u{16E56}', '\u{16E76}'],
  ['\u{16E57}', '\u{16E77}'],
  ['\u{16E58}', '\u{16E78}'],
  ['\u{16E59}', '\u{16E79}'],
  ['\u{16E5A}', '\u{16E7A}'],
  ['\u{16E5B}', '\u{16E7B}'],
  ['\u{16E5C}', '\u{16E7C}'],
  ['\u{16E5D}', '\u{16E7D}'],
  ['\u{16E5E}', '\u{16E7E}'],
  ['\u{16E5F}', '\u{16E7F}'],
  ['\u{1E900}', '\u{1E922}'],
  ['\u{1E901}', '\u{1E923}'],
  ['\u{1E902}', '\u{1E924}'],
  ['\u{1E903}', '\u{1E925}'],
  ['\u{1E904}', '\u{1E926}'],
  ['\u{1E905}', '\u{1E927}'],
  ['\u{1E906}', '\u{1E928}'],
  ['\u{1E907}', '\u{1E929}'],
  ['\u{1E908}', '\u{1E92A}'],
  ['\u{1E909}', '\u{1E92B}'],
  ['\u{1E90A}', '\u{1E92C}'],
  ['\u{1E90B}', '\u{1E92D}'],
  ['\u{1E90C}', '\u{1E92E}'],
  ['\u{1E90D}', '\u{1E92F}'],
  ['\u{1E90E}', '\u{1E930}'],
  ['\u{1E90F}', '\u{1E931}'],
  ['\u{1E910}', '\u{1E932}'],
  ['\u{1E911}', '\u{1E933}'],
  ['\u{1E912}', '\u{1E934}'],
  ['\u{1E913}', '\u{1E935}'],
  ['\u{1E914}', '\u{1E936}'],
  ['\u{1E915}', '\u{1E937}'],
  ['\u{1E916}', '\u{1E938}'],
  ['\u{1E917}', '\u{1E939}'],
  ['\u{1E918}', '\u{1E93A}'],
  ['\u{1E919}', '\u{1E93B}'],
  ['\u{1E91A}', '\u{1E93C}'],
  ['\u{1E91B}', '\u{1E93D}'],
  ['\u{1E91C}', '\u{1E93E}'],
  ['\u{1E91D}', '\u{1E93F}'],
  ['\u{1E91E}', '\u{1E940}'],
  ['\u{1E91F}', '\u{1E941}'],
  ['\u{1E920}', '\u{1E942}'],
  ['\u{1E921}', '\u{1E943}'],
]);

function casefoldText(value) {
  let folded = '';
  for (const ch of String(value ?? '')) {
    folded += CASE_FOLD_MAP.get(ch) ?? ch;
  }
  return folded;
}

function expandHome(value) {
  const text = String(value ?? '').trim();
  if (!text) return '';
  if (text === '~') return os.homedir();
  if (text.startsWith('~/') || text.startsWith('~\\')) {
    return path.join(os.homedir(), text.slice(2));
  }
  return text;
}

function resolveRealPathLoose(value) {
  const resolved = path.resolve(value);
  const realpath = typeof fs.realpathSync.native === 'function'
    ? fs.realpathSync.native
    : fs.realpathSync;
  try {
    return realpath(resolved);
  } catch { /* path may not exist yet; resolve existing ancestors below */ }
  const suffix = [];
  let probe = resolved;
  for (;;) {
    const parent = path.dirname(probe);
    if (parent === probe) break;
    suffix.unshift(path.basename(probe));
    probe = parent;
    try {
      const realParent = realpath(probe);
      return path.join(realParent, ...suffix);
    } catch { /* keep walking up */ }
  }
  return resolved;
}

function resolveStoreLocation(config) {
  const fromConfig = config && typeof config.rulesFile === 'string'
    ? expandHome(config.rulesFile) : '';
  if (fromConfig) return { file: fromConfig, defaultStore: false };
  const envOverride = expandHome(process.env.PRESSURE_REPAIR_RULES_FILE);
  if (envOverride) {
    return { file: envOverride, defaultStore: false };
  }
  const homeFile = path.join(os.homedir(), '.pressure-repair', 'rules.json');
  return { file: homeFile, defaultStore: true };
}

function storePath(config) {
  const location = resolveStoreLocation(config);
  if (location.defaultStore) migrateLegacyStore(location.file);
  return location.file;
}

function canonicalizeProjectPath(root, platform = process.platform) {
  let canonical = root.replace(/\\/g, '/').replace(/\/+$/, '');
  if (platform === 'win32' || platform === 'darwin') canonical = casefoldText(canonical);
  return canonical;
}

function projectIdFromCanonical(canonical) {
  const digest = crypto.createHash('sha256').update(canonical, 'utf8').digest('hex').slice(0, 12);
  return `proj-${digest}`;
}

function projectIdsForRoot(root, platform = process.platform) {
  const folded = canonicalizeProjectPath(root, platform);
  const ids = [projectIdFromCanonical(folded)];
  if (platform === 'darwin') {
    const base = String(root).replace(/\\/g, '/').replace(/\/+$/, '');
    if (base !== folded) {
      const legacy = projectIdFromCanonical(base);
      if (!ids.includes(legacy)) ids.push(legacy);
    }
  }
  return ids;
}

function rememberProjectIds(ids) {
  if (!ids || !ids.length) return;
  const normalized = ids.map((id) => String(id));
  const primary = normalized[0];
  projectIdAliases.delete(primary);
  projectIdAliases.set(primary, normalized);
  while (projectIdAliases.size > MAX_PROJECT_ID_ALIASES) {
    const oldest = projectIdAliases.keys().next().value;
    projectIdAliases.delete(oldest);
  }
}

function acceptedProjectIds(project, platform = process.platform) {
  let ids;
  if (project && typeof project.root === 'string' && project.root) {
    ids = projectIdsForRoot(project.root, platform);
    const ownId = project.id ? String(project.id) : '';
    if (ownId && !ids.includes(ownId)) ids.unshift(ownId);
  } else {
    ids = project && project.id ? [String(project.id)] : [];
  }
  rememberProjectIds(ids);
  return ids;
}

function ruleScope(rule) {
  const value = rule && Object.prototype.hasOwnProperty.call(rule, 'scope')
    ? rule.scope
    : undefined;
  return typeof value === 'string' && SCOPES.includes(value) ? value : DEFAULT_SCOPE;
}

const SOURCE_TRIM_RE = /^[\t\n\v\f\r \u001c-\u001f\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+|[\t\n\v\f\r \u001c-\u001f\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+$/g;

function normalizeSourceValue(value) {
  if (typeof value !== 'string') return null;
  const text = casefoldText(value.replace(SOURCE_TRIM_RE, ''));
  if (text === 'hook') return 'hook-candidate';
  if (SOURCES.includes(text)) return text;
  return null;
}

function ruleSource(rule) {
  for (const key of ['source', 'origin']) {
    if (!rule || !Object.prototype.hasOwnProperty.call(rule, key)) continue;
    const value = normalizeSourceValue(rule[key]);
    if (value !== null) return value;
  }
  return DEFAULT_SOURCE;
}

function ruleAppliesToProject(rule, accepted) {
  return ruleScope(rule) === 'global' || accepted.has(rule.project_id);
}

function trimSharedText(value) {
  return String(value ?? '').replace(SOURCE_TRIM_RE, '');
}

function sameStringList(left, right) {
  return left.length === right.length && left.every((item, index) => item === right[index]);
}

function normalizeStringList(value) {
  if (!Array.isArray(value)) return [];
  const result = [];
  for (const item of value) {
    if (typeof item === 'string') {
      const text = trimSharedText(item);
      if (text && !result.includes(text)) result.push(text);
    }
  }
  return result;
}

function ruleTags(rule) {
  return normalizeStringList(rule && rule.tags);
}

function ruleFileGlobs(rule) {
  return normalizeStringList(rule && rule.file_globs);
}

function ruleSupersedes(rule) {
  const value = rule && rule.supersedes;
  if (typeof value !== 'string') return null;
  const text = trimSharedText(value);
  return text || null;
}

function ruleLastTriggeredAt(rule) {
  const value = rule && rule.last_triggered_at;
  if (typeof value !== 'string') return null;
  const text = trimSharedText(value);
  return text || null;
}

function nonnegCountOf(value) {
  if (value === null || value === undefined || typeof value === 'boolean') return null;
  let number;
  if (typeof value === 'string') {
    const trimmed = trimSharedText(value);
    if (!/^[+-]?[0-9]+(?:_[0-9]+)*$/.test(trimmed)) return null;
    number = Number(trimmed.replace(/_/g, ''));
  } else if (typeof value === 'number') {
    number = value;
  } else {
    return null;
  }
  if (!Number.isFinite(number)) return null;
  const count = Math.trunc(number);
  return count >= 0 && count <= MAX_SAFE_SEEN_COUNT ? count : null;
}

function ruleAlways(rule) {
  if (!rule || typeof rule !== 'object' || !Object.prototype.hasOwnProperty.call(rule, 'always')) {
    return false;
  }
  const value = rule.always;
  if (typeof value === 'boolean') return value;
  if (typeof value === 'number') return value !== 0;
  if (typeof value === 'string') {
    return ['1', 'true', 'yes', 'on'].includes(casefoldText(trimSharedText(value)));
  }
  return false;
}

function ruleReinforceCount(rule) {
  if (rule && typeof rule === 'object' && Object.prototype.hasOwnProperty.call(rule, 'reinforce_count')) {
    const value = nonnegCountOf(rule.reinforce_count);
    if (value !== null) return value;
  }
  return rule && typeof rule === 'object' ? seenCountOf(rule) : 1;
}

function ruleHits(rule) {
  if (!rule || typeof rule !== 'object' || !Object.prototype.hasOwnProperty.call(rule, 'hits')) {
    return 0;
  }
  const value = nonnegCountOf(rule.hits);
  return value === null ? 0 : value;
}

function ensureProjectScopeChangeAllowed(rule, targetScope, accepted) {
  if (targetScope === 'project' && !accepted.has(rule.project_id)) {
    throw new Error('Rule belongs to a different project; run this command from that project.');
  }
}

function projectIdentity(start) {
  let current = resolveRealPathLoose(start ? expandHome(start) : process.cwd());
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
  const ids = projectIdsForRoot(root);
  rememberProjectIds(ids);
  return { id: ids[0], name: path.basename(root) || 'project', root };
}

function parseStoreText(rawText) {
  if (typeof rawText === 'string' && rawText.charCodeAt(0) === 0xFEFF) {
    rawText = rawText.slice(1);
  }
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
      if (typeof item[field] !== 'string') throw new Error('invalid rule record');
    }
    if (!STATUSES.has(item.status)) {
      throw new Error(`unsupported status: ${item.status}`);
    }
    if (Object.prototype.hasOwnProperty.call(item, 'scope')
        && (typeof item.scope !== 'string' || !SCOPES.includes(item.scope))) {
      throw new Error(`Rule store contains unsupported scope: ${JSON.stringify(item.scope)}`);
    }
  }
  if (hasUnsafeNumberLiteral(rawText)) throw unsafeNumberError();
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

function unsafeNumberError() {
  const error = new Error('Rule store contains a number that cannot be represented safely by JavaScript; refusing to read or modify it.');
  error.code = 'EUNSAFE';
  return error;
}

function isUnsafeNumberLiteral(literal) {
  // Scientific notation can hide out-of-safe-range values or silently change
  // scale/precision in JSON.stringify; reject all exponent literals.
  if (/[eE]/.test(literal)) return true;
  if (/^-?(?:0|[1-9]\d*)$/.test(literal)) {
    let value;
    try {
      value = BigInt(literal);
    } catch {
      return true;
    }
    const maxSafe = BigInt(Number.MAX_SAFE_INTEGER);
    if (value > maxSafe || value < -maxSafe) return true;
  }
  const parsed = Number(literal);
  if (!Number.isFinite(parsed)) return true;
  if (Object.is(parsed, -0)) return true;
  return JSON.stringify(parsed) !== literal;
}

function isSeenCountNumberAt(text, position) {
  let i = position - 1;
  while (i >= 0 && /\s/.test(text[i])) i -= 1;
  if (text[i] !== ':') return false;
  i -= 1;
  while (i >= 0 && /\s/.test(text[i])) i -= 1;
  if (text[i] !== '"') return false;
  return text.slice(i - 11, i + 1) === '"seen_count"';
}

function hasUnsafeNumberLiteral(text) {
  const numberRe = /-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?/y;
  let i = 0;
  while (i < text.length) {
    const code = text.charCodeAt(i);
    if (code === 34) {
      i = _scanJsonString(text, i).end;
      continue;
    }
    if (code === 45 || (code >= 48 && code <= 57)) {
      numberRe.lastIndex = i;
      const match = numberRe.exec(text);
      if (!match) {
        i += 1;
        continue;
      }
      // `seen_count` is coerced with a shared fallback rule on both hosts, so
      // legacy numeric spellings there must not make the whole store unreadable
      // to JS; seenCountOf bounds/truncates the parsed value identically.
      if (!isSeenCountNumberAt(text, i) && isUnsafeNumberLiteral(match[0])) return true;
      i = numberRe.lastIndex;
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

function ensurePrivateDir(dir) {
  fs.mkdirSync(dir, { recursive: true, mode: 0o700 });
  try {
    fs.chmodSync(dir, 0o700);
  } catch { /* unsupported on Windows */ }
}

function writeFileDurableSync(file, payload, options = {}) {
  const flag = options.flag || 'w';
  const mode = options.mode === undefined ? 0o600 : options.mode;
  const fd = fs.openSync(file, flag, mode);
  try {
    const buffer = Buffer.from(payload, 'utf8');
    let offset = 0;
    while (offset < buffer.length) {
      const written = fs.writeSync(fd, buffer, offset, buffer.length - offset, null);
      if (!written) throw new Error('short write while saving rule store');
      offset += written;
    }
    fs.fsyncSync(fd);
  } finally {
    fs.closeSync(fd);
  }
}

function fsyncDirectory(dir, platform = process.platform) {
  if (platform === 'win32') return;
  let fd;
  try {
    fd = fs.openSync(dir, 'r');
    fs.fsyncSync(fd);
  } catch { /* best effort: not all filesystems allow directory fsync */ } finally {
    if (fd !== undefined) {
      try { fs.closeSync(fd); } catch { /* ignore */ }
    }
  }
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
  ensurePrivateDir(path.dirname(file));
  const writeData = {
    ...data,
    version: STORE_VERSION,
    rules: data.rules.map((rule) => {
      if (!rule || typeof rule !== 'object' || Array.isArray(rule)) return rule;
      const out = { ...rule };
      if (Object.prototype.hasOwnProperty.call(rule, 'seen_count')) {
        out.seen_count = seenCountOf(rule);
      }
      if (Object.prototype.hasOwnProperty.call(rule, 'reinforce_count')) {
        const value = nonnegCountOf(rule.reinforce_count);
        out.reinforce_count = value === null ? seenCountOf(rule) : value;
      }
      if (Object.prototype.hasOwnProperty.call(rule, 'hits')) {
        const value = nonnegCountOf(rule.hits);
        out.hits = value === null ? 0 : value;
      }
      if (Object.prototype.hasOwnProperty.call(rule, 'always')) {
        out.always = ruleAlways(rule);
      }
      return out;
    }),
  };
  let payload;
  try {
    payload = JSON.stringify(
      writeData,
      (key, value) => {
        if (typeof value === 'number' && !Number.isFinite(value)) {
          throw new Error('non-finite number in rule store');
        }
        return value;
      },
      2,
    ) + '\n';
  } catch (error) {
    throw new Error(`Refusing to write rule store: ${(error && error.message) || error}`);
  }
  if (exclusive) {
    // Exclusive create: fails with EEXIST if another writer created the file
    // after our lock/check, so an existing home store is never overwritten.
    writeFileDurableSync(file, payload, { flag: 'wx', mode: 0o600 });
    fsyncDirectory(path.dirname(file));
    return;
  }
  if (checkExpected && expectedRaw === null) {
    // Creating a store that was absent when read: use an exclusive create so a
    // file created concurrently can never be replaced by this stale snapshot.
    try {
      writeFileDurableSync(file, payload, { flag: 'wx', mode: 0o600 });
    } catch (error) {
      if (error && error.code === 'EEXIST') throw storeConflictError();
      throw error;
    }
    fsyncDirectory(path.dirname(file));
    return;
  }
  const tmp = path.join(
    path.dirname(file),
    `.${path.basename(file)}.${process.pid}.${crypto.randomBytes(4).toString('hex')}.tmp`,
  );
  writeFileDurableSync(tmp, payload, { flag: 'wx', mode: 0o600 });
  try {
    if (checkExpected && currentRawStoreText(file) !== expectedRaw) {
      throw storeConflictError();
    }
    fs.renameSync(tmp, file);
    fsyncDirectory(path.dirname(file));
  } catch (error) {
    try { fs.unlinkSync(tmp); } catch { /* best effort */ }
    throw error;
  }
}

function lockToken() {
  return `${process.pid}:${process.hrtime.bigint()}:${crypto.randomBytes(4).toString('hex')}`;
}

function tryAcquireStoreLock(lockFile) {
  const token = lockToken();
  try {
    fs.writeFileSync(lockFile, `${token}\n`, { encoding: 'utf8', flag: 'wx', mode: 0o600 });
    return token;
  } catch (error) {
    if (error && error.code === 'EEXIST') return null;
    throw error;
  }
}

function releaseStoreLock(lockFile, token) {
  try {
    const owner = fs.readFileSync(lockFile, 'utf8').trim();
    if (owner === token) fs.unlinkSync(lockFile);
  } catch { /* best effort */ }
}

function observeLock(lockFile) {
  try {
    return {
      owner: fs.readFileSync(lockFile, 'utf8').trim(),
      ageMs: Date.now() - fs.statSync(lockFile).mtimeMs,
    };
  } catch (error) {
    if (error && error.code === 'ENOENT') return null;
    throw error;
  }
}

function reclaimStaleLock(lockFile, observedOwner) {
  const reclaimFile = `${lockFile}.reclaim`;
  const token = lockToken();
  try {
    fs.writeFileSync(reclaimFile, `${token}\n`, { encoding: 'utf8', flag: 'wx', mode: 0o600 });
  } catch (error) {
    if (error && error.code === 'EEXIST') {
      try {
        const firstOwner = fs.readFileSync(reclaimFile, 'utf8').trim();
        const firstAge = Date.now() - fs.statSync(reclaimFile).mtimeMs;
        if (firstAge > LOCK_STALE_MS) {
          const secondOwner = fs.readFileSync(reclaimFile, 'utf8').trim();
          const secondAge = Date.now() - fs.statSync(reclaimFile).mtimeMs;
          if (secondOwner === firstOwner && secondAge > LOCK_STALE_MS) {
            fs.unlinkSync(reclaimFile);
          }
        }
      } catch { /* ignore */ }
    }
    return false;
  }
  try {
    let currentOwner;
    let ageMs;
    try {
      currentOwner = fs.readFileSync(lockFile, 'utf8').trim();
      ageMs = Date.now() - fs.statSync(lockFile).mtimeMs;
    } catch {
      return false;
    }
    if (ageMs > LOCK_STALE_MS && currentOwner === observedOwner) {
      try {
        fs.unlinkSync(lockFile);
        return true;
      } catch {
        return false;
      }
    }
    return false;
  } finally {
    try {
      const owner = fs.readFileSync(reclaimFile, 'utf8').trim();
      if (owner === token) fs.unlinkSync(reclaimFile);
    } catch { /* ignore */ }
  }
}

function tryWithStoreLock(file, fn) {
  const lockFile = `${file}.lock`;
  ensurePrivateDir(path.dirname(file));
  for (let attempt = 0; attempt < 3; attempt += 1) {
    const token = tryAcquireStoreLock(lockFile);
    if (token) {
      try {
        return { acquired: true, result: fn() };
      } finally {
        releaseStoreLock(lockFile, token);
      }
    }
    const observed = observeLock(lockFile);
    if (!observed) continue;
    if (observed.ageMs > LOCK_STALE_MS && reclaimStaleLock(lockFile, observed.owner)) {
      continue;
    }
    return { acquired: false, result: undefined };
  }
  return { acquired: false, result: undefined };
}

function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function withStoreLockAsync(file, fn) {
  const lockFile = `${file}.lock`;
  ensurePrivateDir(path.dirname(file));
  const deadline = Date.now() + LOCK_TIMEOUT_MS;
  for (;;) {
    const token = tryAcquireStoreLock(lockFile);
    if (token) {
      try {
        return await fn();
      } finally {
        releaseStoreLock(lockFile, token);
      }
    }
    const observed = observeLock(lockFile);
    if (!observed) continue;
    if (observed.ageMs > LOCK_STALE_MS && reclaimStaleLock(lockFile, observed.owner)) {
      continue;
    }
    if (Date.now() >= deadline) throw new Error('Rule store is busy; try again.');
    await delay(50);
  }
}

function samePath(left, right) {
  return pathKey(left) === pathKey(right);
}

function pathKey(value) {
  let resolved;
  try {
    resolved = resolveRealPathLoose(value);
  } catch {
    resolved = path.resolve(value);
  }
  return canonicalizeProjectPath(resolved);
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
    const value = expandHome(process.env[key]);
    if (value) raw.push({ file: path.join(value, 'rules.json'), source: key });
  }
  const codexHome = expandHome(process.env.CODEX_HOME);
  if (codexHome) {
    raw.push({
      file: path.join(codexHome, 'pressure-repair', 'rules.json'),
      source: 'CODEX_HOME',
    });
  }
  const candidates = [];
  const seen = new Set();
  for (const item of raw) {
    const key = pathKey(item.file);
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
      const data = parseStoreText(rawText);
      valid.push({ ...item, data, digest: canonicalJson(data) });
    } catch (error) {
      if (error && error.code === 'EUNSAFE') hasUnsafe = true;
    }
  }
  if (hasUnsafe || !valid.length) return;
  if (new Set(valid.map((item) => item.digest)).size > 1) return;
  try {
    writeStore(homeFile, valid[0].data, { exclusive: true });
    for (const item of valid) {
      try { fs.renameSync(item.file, `${item.file}.migrated`); } catch { /* best-effort marker */ }
    }
  } catch (error) {
    // Another writer created the home store after our check: keep its file.
    if (!error || error.code !== 'EEXIST') throw error;
  }
}

function migrateLegacyStore(homeFile) {
  try {
    if (fs.existsSync(homeFile)) return;
    tryWithStoreLock(homeFile, () => migrateLegacyStoreLocked(homeFile));
  } catch { /* migration is best-effort and must never break the host */ }
}

function utcNow() {
  return new Date().toISOString().replace(/\.\d{3}Z$/, 'Z');
}

function ruleId(projectId, when, then) {
  const payload = [projectId, casefoldText(when), casefoldText(then)].join('\n');
  return 'rule-' + crypto.createHash('sha256').update(payload, 'utf8').digest('hex').slice(0, 12);
}

function featureWeights(text) {
  const normalized = casefoldText(normalizeText(text));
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
  const value = casefoldText(normalizeNFKC(raw));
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
    casefoldText(leftWhen) === casefoldText(rightWhen)
    && casefoldText(leftThen) === casefoldText(rightThen)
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

function sessionMutesFile(config) {
  return path.join(path.dirname(resolveStoreLocation(config).file), SESSION_MUTES_NAME);
}

function readSessionMutesFile(file) {
  let data;
  try {
    data = JSON.parse(fs.readFileSync(file, 'utf8').replace(/^\uFEFF/, ''));
  } catch {
    return {};
  }
  if (!data || typeof data !== 'object' || Array.isArray(data)) return {};
  const raw = data.mutes;
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {};
  const mutes = {};
  for (const [session, ruleIds] of Object.entries(raw)) {
    if (typeof session !== 'string' || !Array.isArray(ruleIds)) continue;
    const normalized = [];
    for (const ruleId of ruleIds) {
      if (typeof ruleId !== 'string') continue;
      const text = trimSharedText(ruleId);
      if (text && !normalized.includes(text)) normalized.push(text);
    }
    if (normalized.length) mutes[session] = normalized;
  }
  return mutes;
}

function writeJsonDurableAtomic(file, data) {
  ensurePrivateDir(path.dirname(file));
  const payload = `${JSON.stringify(data, null, 2)}\n`;
  const tmp = path.join(
    path.dirname(file),
    `.${path.basename(file)}.${process.pid}.${crypto.randomBytes(4).toString('hex')}.tmp`,
  );
  writeFileDurableSync(tmp, payload, { flag: 'wx', mode: 0o600 });
  try {
    fs.renameSync(tmp, file);
    fsyncDirectory(path.dirname(file));
  } catch (error) {
    try { fs.unlinkSync(tmp); } catch { /* ignore */ }
    throw error;
  }
}

function pruneSessionMutes(mutes) {
  const cleaned = {};
  if (Array.isArray(mutes['*']) && mutes['*'].length) {
    cleaned['*'] = mutes['*'].slice();
  }
  const sessions = Object.entries(mutes).filter(
    ([key, ids]) => key !== '*' && Array.isArray(ids) && ids.length,
  );
  const kept = sessions.length > MAX_MUTED_SESSIONS
    ? sessions.slice(sessions.length - MAX_MUTED_SESSIONS)
    : sessions;
  for (const [key, ids] of kept) cleaned[key] = ids.slice();
  return cleaned;
}

function writeSessionMutesFile(file, mutes) {
  writeJsonDurableAtomic(file, { version: 1, mutes: pruneSessionMutes(mutes) });
}

function normalizeSessionKey(sessionId) {
  if (typeof sessionId === 'string') {
    const text = trimSharedText(sessionId);
    if (text) return text;
  }
  return '*';
}

function readSessionMutes(config) {
  return readSessionMutesFile(sessionMutesFile(config));
}

function mutedRuleIds(config, sessionId = null) {
  const mutes = readSessionMutes(config);
  const ids = new Set(mutes['*'] || []);
  const key = normalizeSessionKey(sessionId);
  if (key !== '*') {
    for (const id of mutes[key] || []) ids.add(id);
  }
  return ids;
}

async function muteRuleOnce(config, ruleIdValue, cwd, sessionId = null, once = true) {
  const ruleId = String(ruleIdValue ?? '');
  const rawSession = typeof sessionId === 'string' ? trimSharedText(sessionId) : '';
  if (once && !rawSession) {
    throw new Error("One-session mute requires an explicit session id; omit 'once' to mute all sessions.");
  }
  const project = projectIdentity(cwd);
  const accepted = new Set(acceptedProjectIds(project));
  const store = readStore(storePath(config));
  const match = (store.rules || []).find((rule) => rule.id === ruleId);
  if (!match) throw new Error(`Rule not found: ${ruleId}`);
  if (!ruleAppliesToProject(match, accepted)) {
    throw new Error('Rule belongs to a different project; run this command from that project.');
  }
  const file = sessionMutesFile(config);
  const key = once ? rawSession : '*';
  await withStoreLockAsync(file, () => {
    const mutes = readSessionMutesFile(file);
    const current = Array.isArray(mutes[key]) ? mutes[key].slice() : [];
    delete mutes[key];
    if (!current.includes(ruleId)) current.push(ruleId);
    mutes[key] = current;
    writeSessionMutesFile(file, mutes);
  });
  return {
    action: 'muted',
    rule_id: ruleId,
    rule: publicRule(match),
    session: key,
    duration: once ? 'once' : 'global',
    scope: once ? 'session' : 'global',
  };
}

export async function unmuteRule(config, ruleIdValue, cwd, sessionId = null) {
  const ruleId = String(ruleIdValue ?? '');
  const project = projectIdentity(cwd);
  const accepted = new Set(acceptedProjectIds(project));
  const store = readStore(storePath(config));
  const match = (store.rules || []).find((rule) => rule.id === ruleId);
  if (!match) throw new Error(`Rule not found: ${ruleId}`);
  if (!ruleAppliesToProject(match, accepted)) {
    throw new Error('Rule belongs to a different project; run this command from that project.');
  }
  const file = sessionMutesFile(config);
  const rawSession = typeof sessionId === 'string' ? trimSharedText(sessionId) : '';
  let removed = false;
  const removedSessions = [];
  let stillMutedGlobally = false;
  await withStoreLockAsync(file, () => {
    const mutes = readSessionMutesFile(file);
    if (!rawSession) {
      for (const existingKey of Object.keys(mutes)) {
        let current = Array.isArray(mutes[existingKey]) ? mutes[existingKey].slice() : [];
        if (current.includes(ruleId)) {
          current = current.filter((item) => item !== ruleId);
          removed = true;
          removedSessions.push(existingKey);
        }
        if (current.length) mutes[existingKey] = current;
        else delete mutes[existingKey];
      }
      if (removed) writeSessionMutesFile(file, mutes);
    } else {
      let current = Array.isArray(mutes[rawSession]) ? mutes[rawSession].slice() : [];
      if (current.includes(ruleId)) {
        current = current.filter((item) => item !== ruleId);
        removed = true;
        removedSessions.push(rawSession);
      }
      if (current.length) mutes[rawSession] = current;
      else delete mutes[rawSession];
      if (removed) writeSessionMutesFile(file, mutes);
      stillMutedGlobally = rawSession !== '*' && Array.isArray(mutes['*']) && mutes['*'].includes(ruleId);
    }
  });
  const response = {
    action: removed ? 'unmuted' : 'unchanged',
    rule_id: ruleId,
    rule: publicRule(match),
    session: rawSession || '*',
    removed_sessions: removedSessions,
    still_muted_globally: stillMutedGlobally,
  };
  if (stillMutedGlobally) {
    response.hint = `Rule ${ruleId} is still muted globally; run \`unmute ${ruleId}\` without --session to clear the global mute.`;
  }
  return response;
}

function parseMuteCommand(prompt) {
  const match = MUTE_COMMAND_RE.exec(normalizeText(String(prompt ?? '')));
  if (!match) return null;
  return {
    action: match[1].toLowerCase(),
    ruleId: match[2],
    once: Boolean(match[3]),
  };
}

function injectionFingerprint(ruleIds) {
  if (typeof ruleIds === 'string') ruleIds = [ruleIds];
  const ids = [];
  for (const ruleId of ruleIds || []) {
    if (typeof ruleId === 'string' && ruleId && !ids.includes(ruleId)) ids.push(ruleId);
  }
  if (!ids.length) return '[pr: injected 0 rules]';
  return `[pr: injected ${ids.length} rules: ${ids.join(', ')}]`;
}

function logInjectionFingerprint(config, ruleIds) {
  if (typeof ruleIds === 'string') ruleIds = [ruleIds];
  const fingerprint = injectionFingerprint(ruleIds);
  try {
    const location = resolveStoreLocation(config);
    const target = path.join(path.dirname(location.file), INJECTION_LOG_NAME);
    ensurePrivateDir(path.dirname(target));
    try {
      if (fs.existsSync(target) && fs.statSync(target).size >= MAX_LOG_BYTES) {
        const rotated = `${target}.1`;
        fs.renameSync(target, rotated);
        try { fs.chmodSync(rotated, 0o600); } catch { /* ignore */ }
      }
    } catch { /* ignore */ }
    fs.appendFileSync(target, `${fingerprint}\n`, { encoding: 'utf8', mode: 0o600 });
    try { fs.chmodSync(target, 0o600); } catch { /* ignore */ }
  } catch { /* logging must never break injection */ }
  return fingerprint;
}

function canonicalTag(value) {
  const text = casefoldText(normalizeText(value));
  if (!text) return '';
  return Object.prototype.hasOwnProperty.call(TASK_TYPE_TAG_SYNONYMS, text)
    ? TASK_TYPE_TAG_SYNONYMS[text]
    : text;
}

function canonicalTags(values) {
  let list = values;
  if (typeof list === 'string') list = [list];
  const result = new Set();
  if (!Array.isArray(list)) return result;
  for (const value of list) {
    if (typeof value === 'string') {
      const tag = canonicalTag(value);
      if (tag) result.add(tag);
    }
  }
  return result;
}

function normalizeContextFiles(files) {
  let list = files;
  if (typeof list === 'string') list = [list];
  if (!Array.isArray(list)) return [];
  const result = [];
  for (const item of list) {
    if (typeof item === 'string') {
      const text = trimSharedText(item);
      if (text && !result.includes(text)) result.push(text);
    }
  }
  return result;
}

function normalizeContextTags(tags) {
  let list = tags;
  if (typeof list === 'string') list = [list];
  if (!Array.isArray(list)) return [];
  const result = [];
  for (const item of list) {
    if (typeof item === 'string') {
      const text = trimSharedText(item);
      if (text && !result.includes(text)) result.push(text);
    }
  }
  return result;
}

function normalizeContextPath(raw, root) {
  let text = String(raw ?? '').trim().replace(/\\/g, '/');
  if (!text) return '';
  if (root) {
    const rootText = String(root).replace(/\\/g, '/').replace(/\/+$/, '');
    if (path.isAbsolute(String(raw))) {
      try {
        const rel = path.relative(resolveRealPathLoose(String(root)), resolveRealPathLoose(String(raw)))
          .replace(/\\/g, '/');
        if (rel && rel !== '..' && !rel.startsWith('../')) text = rel;
      } catch { /* keep raw */ }
    } else if (casefoldText(text).startsWith(`${casefoldText(rootText)}/`)) {
      text = text.slice(rootText.length + 1);
    }
  }
  while (text.startsWith('./')) text = text.slice(2);
  return text;
}

function taskTypesForContext(files, command, tool = '') {
  const types = new Set();
  for (const raw of files) {
    const filePath = casefoldText(String(raw).replace(/\\/g, '/'));
    const name = filePath.slice(filePath.lastIndexOf('/') + 1);
    const segments = filePath.split('/').filter(Boolean);
    const dot = name.lastIndexOf('.');
    const suffix = dot >= 0 ? name.slice(dot) : '';
    if (
      segments.some((part) => ['test', 'tests', '__tests__', 'spec', 'specs'].includes(part))
      || name.startsWith('test_')
      || name.endsWith('_test.py')
      || name.includes('.test.')
      || name.includes('.spec.')
    ) types.add('test');
    if (
      ['.md', '.mdx', '.rst', '.txt', '.adoc', '.org'].includes(suffix)
      || segments.some((part) => ['doc', 'docs', 'documentation'].includes(part))
    ) types.add('doc');
    if (
      segments.some((part) => [
        '.github', 'infra', 'deploy', 'deployment', 'ops', 'k8s',
        'terraform', 'ansible', 'helm', 'migrations',
      ].includes(part))
      || ['dockerfile', 'containerfile', 'makefile'].includes(name)
      || name.startsWith('docker-compose')
      || ['.tf', '.tfvars'].includes(suffix)
    ) types.add('infra');
    if ([
      '.py', '.pyi', '.js', '.jsx', '.ts', '.tsx', '.mjs', '.cjs',
      '.go', '.rs', '.java', '.kt', '.kts', '.c', '.cc', '.cpp', '.h',
      '.hpp', '.cs', '.rb', '.php', '.swift', '.scala', '.sh', '.sql',
    ].includes(suffix)) types.add('code');
  }
  const cmd = casefoldText(normalizeText(command));
  if (cmd) {
    if (/(?<![A-Za-z0-9_])git(?![A-Za-z0-9_])/.test(cmd)) types.add('git');
    if (/(?<![A-Za-z0-9_])(?:pytest|py\.test|jest|vitest|mocha|npm\s+(?:run\s+)?test|yarn\s+test|pnpm\s+test|go\s+test|cargo\s+test|mvn\s+test|gradle\s+test|unittest)(?![A-Za-z0-9_])/.test(cmd)) {
      types.add('test');
    }
    if (/(?<![A-Za-z0-9_])(?:docker|podman|kubectl|helm|terraform|ansible|systemctl|nginx|make|deploy|migrate)(?![A-Za-z0-9_])/.test(cmd)) {
      types.add('infra');
    }
    if (/(?<![A-Za-z0-9_])(?:python|node|npm|pnpm|yarn|go|cargo|mvn|gradle|gcc|clang|rustc|tsc)(?![A-Za-z0-9_])/.test(cmd)) {
      types.add('code');
    }
  }
  const toolCanonical = canonicalTag(tool);
  if (toolCanonical && ['test', 'doc', 'code', 'git', 'infra'].includes(toolCanonical)) {
    types.add(toolCanonical);
  }
  return types;
}

function contextTokens(text) {
  const normalized = casefoldText(normalizeText(text));
  const tokens = new Set();
  const cjkRe = new RegExp(CJK_RUN_RE.source, 'g');
  let cjkMatch;
  while ((cjkMatch = cjkRe.exec(normalized)) !== null) {
    const run = cjkMatch[0];
    if (run.length === 1) {
      if (!CJK_STOP.has(run)) tokens.add(run);
      continue;
    }
    for (let index = 0; index < run.length - 1; index += 1) {
      const left = run[index];
      const right = run[index + 1];
      if (CJK_STOP.has(left) && CJK_STOP.has(right)) continue;
      tokens.add(left + right);
    }
  }
  for (const match of normalized.matchAll(LATIN_TOKEN_RE)) {
    const word = match[0];
    if (LATIN_STOP.has(word)) continue;
    if (word.length < 2 && !/^[0-9]+$/.test(word)) continue;
    tokens.add(word);
  }
  return tokens;
}

function ruleTagsTokens(rule) {
  const tokens = new Set();
  for (const tag of ruleTags(rule)) {
    const normalized = casefoldText(normalizeText(tag));
    if (normalized) {
      tokens.add(normalized);
      for (const token of contextTokens(normalized)) tokens.add(token);
    }
  }
  return tokens;
}

function ruleTextTokens(rule) {
  return contextTokens(`${rule && rule.when ? rule.when : ''} ${rule && rule.then ? rule.then : ''}`);
}

function matchFileGlobs(patterns, files, root) {
  let pathHits = 0;
  if (!patterns.length || !files.length) return pathHits;
  for (const raw of files) {
    const normalized = normalizeContextPath(raw, root);
    if (!normalized) continue;
    let matched = false;
    const basename = normalized.slice(normalized.lastIndexOf('/') + 1);
    for (const pattern of patterns) {
      const normalizedPattern = String(pattern).replace(/\\/g, '/');
      if (globMatch(normalizedPattern, normalized)) {
        matched = true;
        break;
      }
      if (!normalizedPattern.includes('/') && globMatch(normalizedPattern, basename)) {
        matched = true;
        break;
      }
    }
    if (matched) pathHits += 1;
  }
  return pathHits;
}

function tagHitCount(tagValues, contextTagSet) {
  if (!contextTagSet.size) return 0;
  let hits = 0;
  for (const tag of tagValues) {
    if (contextTagSet.has(canonicalTag(tag))) hits += 1;
  }
  return hits;
}

function matchRuleSignals(rule, options) {
  const pathHits = matchFileGlobs(ruleFileGlobs(rule), options.files, options.root);
  const tagValues = ruleTags(rule);
  const tagTokens = ruleTagsTokens(rule);
  const canonicalRuleTags = canonicalTags(tagValues);
  const contextTagSet = new Set([...options.explicitTags, ...options.taskTypes]);
  let tagHits = tagHitCount(tagValues, contextTagSet);
  for (const token of options.queryTokens) {
    if (tagTokens.has(token)) tagHits += 1;
  }
  let toolHits = 0;
  if (options.tool) {
    const toolCanonical = canonicalTag(options.tool);
    if (
      toolCanonical
      && (
        canonicalRuleTags.has(toolCanonical)
        || tagTokens.has(toolCanonical)
        || tagTokens.has(casefoldText(normalizeText(options.tool)))
      )
    ) toolHits = 1;
  }
  const textTokens = ruleTextTokens(rule);
  const ruleText = casefoldText(normalizeText(
    `${rule && rule.when ? rule.when : ''} ${rule && rule.then ? rule.then : ''}`,
  ));
  let keywordHits = 0;
  for (const token of options.queryTokens) {
    if (textTokens.has(token) || tagTokens.has(token)) {
      keywordHits += 1;
    } else if (
      /^[a-z]+$/.test(token)
      && token.length >= 3
      && ruleText.includes(token)
    ) {
      keywordHits += 1;
    } else if (/^[a-z]+$/.test(token) && token.length >= 3) {
      for (const candidate of textTokens) {
        if (/^[a-z]+$/.test(candidate) && candidate.length >= 3 && token.includes(candidate)) {
          keywordHits += 1;
          break;
        }
      }
    }
  }
  return {
    path_hits: pathHits,
    tag_hits: tagHits,
    tool_hits: toolHits,
    keyword_hits: keywordHits,
  };
}

function isExploratoryRequest(prompt, files, command, tags, tool) {
  const normalized = normalizeText(prompt);
  if (normalized && EXPLICIT_OVERRIDE_RE.test(normalized)) return true;
  if (normalized && CHAT_PROMPT_RE.test(normalized)) return true;
  if (!normalized) return !(files.length || command || tags.length || tool);
  if (
    isQuestionOnlyPrompt(normalized)
    && !command
    && !EDIT_ACTION_CUE_RE.test(normalized)
    && !REWORK_SIGNAL_RE.test(normalized)
  ) return true;
  if (
    READ_ONLY_EXPLAIN_RE.test(normalized)
    && !command
    && !EDIT_ACTION_CUE_RE.test(normalized)
    && !REWORK_SIGNAL_RE.test(normalized)
  ) return true;
  return false;
}

function supersededRuleIds(rules) {
  const ids = new Set();
  for (const rule of rules) {
    const value = ruleSupersedes(rule);
    if (value) ids.add(value);
  }
  return ids;
}

function activeRetrievableRules(store, accepted, mutedIds) {
  const effectiveMuted = new Set(mutedIds || []);
  for (const key of ['muted_rules', 'blocked_rules']) {
    const value = store && store[key];
    if (Array.isArray(value)) {
      for (const item of value) {
        if (typeof item === 'string' && item) effectiveMuted.add(item);
      }
    }
  }
  const applicable = [];
  for (const rule of (store && store.rules) || []) {
    if (!rule || rule.status !== 'on') continue;
    if (!ruleAppliesToProject(rule, accepted)) continue;
    if (effectiveMuted.has(rule.id)) continue;
    if (ruleBlockedForRetrieval(rule)) continue;
    applicable.push(rule);
  }
  const superseded = supersededRuleIds(applicable);
  return applicable.filter((rule) => !superseded.has(rule.id));
}

function ruleBlockedForRetrieval(rule) {
  if (!rule || typeof rule !== 'object') return false;
  if (Object.prototype.hasOwnProperty.call(rule, 'approved') && rule.approved === false) {
    return true;
  }
  for (const key of ['muted', 'blocked']) {
    if (Object.prototype.hasOwnProperty.call(rule, key)
      && ruleAlways({ always: rule[key] })) return true;
  }
  if (typeof rule.cooldown_until === 'string' && rule.cooldown_until.trim()) {
    const ts = parseIsoTimestampMs(rule.cooldown_until);
    if (ts !== null && ts > Date.now()) return true;
  }
  return false;
}

function residentTimestampMs(rule) {
  const last = parseIsoTimestampMs(ruleLastTriggeredAt(rule));
  if (last !== null) return last;
  const updated = parseIsoTimestampMs(rule && rule.updated_at);
  return updated !== null ? updated : MIN_SYNC_TIMESTAMP_MS;
}

function residentSortKey(rule) {
  return {
    always: ruleAlways(rule) ? 1 : 0,
    reinforce: ruleReinforceCount(rule),
    seen: seenCountOf(rule),
    hits: ruleHits(rule),
    ts: residentTimestampMs(rule),
    updated: String(rule && rule.updated_at ? rule.updated_at : ''),
    id: String(rule && rule.id ? rule.id : ''),
  };
}

function compareKeysDescending(left, right, fields) {
  for (const field of fields) {
    if (left[field] === right[field]) continue;
    return left[field] < right[field] ? 1 : -1;
  }
  return 0;
}

function selectResidentRecords(store, accepted, mutedIds, limit = MAX_RESIDENT_RULES) {
  const candidates = activeRetrievableRules(store, accepted, mutedIds)
    .filter((rule) => ruleScope(rule) === 'project');
  candidates.sort((a, b) => compareKeysDescending(
    residentSortKey(a),
    residentSortKey(b),
    ['always', 'reinforce', 'seen', 'hits', 'ts', 'updated', 'id'],
  ));
  return candidates.slice(0, Math.max(0, limit));
}

function selectResidentRules(config, cwd, sessionId = null) {
  const project = projectIdentity(cwd);
  const accepted = new Set(acceptedProjectIds(project));
  const store = readStore(storePath(config));
  return selectResidentRecords(store, accepted, mutedRuleIds(config, sessionId))
    .map((rule) => publicRule(rule));
}

function rankRetrievalEntries(rules, options) {
  const queryTokens = contextTokens(`${options.prompt || ''} ${options.command || ''} ${options.tool || ''}`);
  const queryText = casefoldText(normalizeText(
    `${options.prompt || ''} ${options.command || ''} ${options.tool || ''}`,
  ));
  const explicitTags = canonicalTags(options.tags);
  const taskTypes = taskTypesForContext(options.files, options.command || '', options.tool || '');
  const excluded = options.excludeIds || new Set();
  const scored = [];
  for (const rule of rules) {
    if (excluded.has(rule.id)) continue;
    const signals = matchRuleSignals(rule, {
      queryTokens,
      queryText,
      files: options.files,
      root: options.root,
      explicitTags,
      taskTypes,
      tool: options.tool || '',
    });
    const primaryHits = signals.path_hits + signals.tool_hits;
    if (primaryHits <= 0 && signals.tag_hits <= 0 && signals.keyword_hits <= 0) continue;
    const rank = {
      primary: primaryHits > 0 ? 1 : 0,
      primaryHits,
      keywordHits: signals.keyword_hits,
      tagHits: signals.tag_hits,
      reinforce: ruleReinforceCount(rule),
      ts: residentTimestampMs(rule),
      hits: ruleHits(rule),
      updated: String(rule && rule.updated_at ? rule.updated_at : ''),
      id: String(rule && rule.id ? rule.id : ''),
    };
    scored.push({ rule, signals, rank });
  }
  scored.sort((a, b) => compareKeysDescending(
    a.rank,
    b.rank,
    ['primary', 'primaryHits', 'keywordHits', 'tagHits', 'reinforce', 'ts', 'hits', 'updated', 'id'],
  ));
  return scored.slice(0, Math.max(0, options.limit));
}

function residentContextLines(project, selected, activeCount) {
  const lines = [
    `Approved Pressure Repair rules for project "${project.name}" (prior user-approved defaults; the current user instruction always overrides them. If a stored rule conflicts with the current instruction, you MUST explicitly disclose the conflict and ask whether to disable the old rule. Otherwise apply these rules silently unless the user asks about them):`,
    INJECTION_HEADER_ZH,
  ];
  for (const rule of selected) lines.push(`- ${formatRule(rule)}`);
  if (activeCount > selected.length) {
    lines.push(`(${activeCount - selected.length} active rule(s) are not loaded in this session.)`);
  }
  return lines;
}

function buildContextDetailed(config, cwd, sessionId = null) {
  const project = projectIdentity(cwd);
  const accepted = new Set(acceptedProjectIds(project));
  const store = readStore(storePath(config));
  const mutedIds = mutedRuleIds(config, sessionId);
  const active = store.rules.filter(
    (r) => ruleAppliesToProject(r, accepted) && r.status === 'on' && !mutedIds.has(r.id),
  );
  const selected = selectResidentRecords(store, accepted, mutedIds);
  if (!active.length && !selected.length) {
    return { project, loaded: 0, active: 0, text: CAPTURE_GUIDANCE, ids: [] };
  }
  if (!selected.length) {
    return { project, loaded: 0, active: active.length, text: '', ids: [] };
  }
  return {
    project,
    loaded: selected.length,
    active: active.length,
    text: residentContextLines(project, selected, active.length).join('\n'),
    ids: selected.map((rule) => rule.id),
  };
}

function buildContext(config, cwd, sessionId = null) {
  return buildContextDetailed(config, cwd, sessionId).text;
}

function splitClauses(prompt) {
  const normalized = normalizeText(prompt);
  const parts = normalized.split(/([。！？!?；;\n]+|(?<!\d)\.(?!\d))/);
  const clauses = [];
  for (let i = 0; i < parts.length; i += 2) {
    const chunk = parts[i] || '';
    const delimiter = parts[i + 1] || '';
    const endsQuestion = delimiter.includes('?') || delimiter.includes('？');
    const pieces = [];
    for (const piece of chunk.split(/[，,]+/)) {
      const cleaned = piece.replace(/^[ \t\r\n：:\-"'“”‘’—–]+|[ \t\r\n：:\-"'“”‘’—–]+$/g, '');
      if (cleaned) pieces.push(cleaned);
    }
    const questionFlags = pieces.map((piece) => (
      CAPTURE_QUESTION_START_RE.test(piece) || CAPTURE_CJK_QUESTION_RE.test(piece)
    ));
    const optionMarker = pieces.some((piece) => OPTION_QUESTION_MARKER_RE.test(piece));
    const optionQuestion = Boolean(
      endsQuestion
      && pieces.length
      && (
        optionMarker
        || pieces.some((piece) => QUESTION_PROPOSAL_RE.test(piece))
        || QUESTION_CONFIRMATION_TAIL_RE.test(pieces[pieces.length - 1])
      ),
    );
    pieces.forEach((piece, index) => {
      const isLast = index === pieces.length - 1;
      const isQuestion = Boolean(
        questionFlags[index]
                || (endsQuestion && ((
          optionQuestion && !(
            (optionMarker ? PERSISTENT_RULE_CUE_RE.test(piece) : REUSABLE_CUE_RE.test(piece))
            && !QUESTION_PROPOSAL_RE.test(piece)
            && !OPTION_QUESTION_MARKER_RE.test(piece)
          )
        ) || isLast)),
      );
      clauses.push({ text: piece, isQuestion });
    });
  }
  return clauses;
}

function stripReworkPrefix(clause) {
  let current = clause.replace(/^[ \t\r\n：:\-"'“”‘’—–]+|[ \t\r\n：:\-"'“”‘’—–]+$/g, '');
  let previous = null;
  while (current && current !== previous) {
    previous = current;
    current = current.replace(REWORK_PREFIX_ZH_RE, '').replace(/^[ \t\r\n：:\-"'“”‘’—–]+|[ \t\r\n：:\-"'“”‘’—–]+$/g, '');
    current = current.replace(REWORK_PREFIX_EN_RE, '').replace(/^[ \t\r\n：:\-"'“”‘’—–]+|[ \t\r\n：:\-"'“”‘’—–]+$/g, '');
  }
  return current;
}

function isQuestionOnlyPrompt(prompt) {
  const clauses = splitClauses(prompt);
  return clauses.length > 0 && clauses.every((clause) => clause.isQuestion);
}

function clauseAllowsReusableCandidate(clause) {
  if (REUSABLE_CUE_RE.test(clause)) return true;
  if (SPECIFIC_OBJECT_CLAUSE_RE.test(clause)) return false;
  return DIRECTIVE_CUE_RE.test(clause);
}

function oneOffPairedNext(clauses) {
  return clauses.some((entry) => PAIRED_THIS_TIME_RE.test(entry.text));
}

function isOneOffClause(clause, pairedNext) {
  if (ONE_OFF_CLAUSE_RE.test(clause)) return true;
  return Boolean(pairedNext && PAIRED_NEXT_RE.test(clause));
}

function isPureOneOffPrompt(prompt) {
  const clauses = splitClauses(prompt);
  if (!clauses.some((clause) => ONE_OFF_CLAUSE_RE.test(clause.text))) return false;
  const pairedNext = oneOffPairedNext(clauses);
  for (const entry of clauses) {
    if (entry.isQuestion) continue;
    const clause = stripReworkPrefix(entry.text);
    if (!clause) continue;
    if (isOneOffClause(clause, pairedNext)) continue;
    if (clauseAllowsReusableCandidate(clause)) return false;
  }
  return true;
}

function normalizeCandidateClause(clause) {
  let text = clause.replace(CANDIDATE_PREFIX_ZH_RE, '');
  text = text.replace(CANDIDATE_PREFIX_EN_RE, '');
  text = text.replace(CANDIDATE_DEMONSTRATIVE_ZH_RE, '');
  text = text.replace(CANDIDATE_DEMONSTRATIVE_EN_RE, '');
  return text.replace(/^[ \t\r\n：:\-"'“”‘’—–]+|[ \t\r\n：:\-"'“”‘’—–]+$/g, '');
}

function extractCandidate(prompt) {
  const normalized = normalizeText(prompt);
  if (!normalized || !REWORK_SIGNAL_RE.test(normalized)) return '';
  const rawClauses = splitClauses(prompt);
  const hasOneOffContext = rawClauses.some((entry) => ONE_OFF_CLAUSE_RE.test(entry.text));
  const hasSelfErrorContext = rawClauses.some((entry) => SELF_ERROR_CLAUSE_RE.test(entry.text));
  const pairedNext = oneOffPairedNext(rawClauses);
  const requireReusable = hasOneOffContext || hasSelfErrorContext;
  const selected = [];
  const seen = new Set();
  for (const entry of rawClauses) {
    if (entry.isQuestion) continue;
    const clause = stripReworkPrefix(entry.text);
    if (!clause || META_CLAUSE_RE.test(clause)) continue;
    if (isOneOffClause(clause, pairedNext) || SELF_ERROR_CLAUSE_RE.test(clause)) continue;
    if (FRAGMENT_CLAUSE_RE.test(clause)) continue;
    if (requireReusable && !clauseAllowsReusableCandidate(clause)) continue;
    const isContinuation = Boolean(selected.length && CONTINUATION_CLAUSE_RE.test(clause));
    if (!isContinuation && !RULE_CUE_RE.test(clause)) continue;
    const normalizedClause = normalizeCandidateClause(clause);
    if (!normalizedClause) continue;
    const key = casefoldText(normalizedClause);
    if (seen.has(key)) continue;
    seen.add(key);
    selected.push(normalizedClause);
    if (selected.length >= 3) break;
  }
  if (!selected.length) return '';
  let candidate = '';
  for (let i = 0; i < selected.length; i += 1) {
    const clause = selected[i];
    let trial;
    if (!candidate) {
      trial = clause;
    } else {
      const separator = CONTINUATION_CLAUSE_RE.test(clause) ? ', ' : '; ';
      trial = `${candidate}${separator}${clause}`;
    }
    if (Array.from(trial).length > MAX_THEN_CHARS) break;
    candidate = trial;
  }
  return candidate || Array.from(selected[0]).slice(0, MAX_THEN_CHARS).join('').trimEnd();
}

function seenCountOf(rule) {
  const value = rule && rule.seen_count;
  if (value === null || value === undefined || typeof value === 'boolean') return 1;
  let number;
  if (typeof value === 'string') {
    const trimmed = trimSharedText(value);
    // Match Python int(str): decimal integer with optional sign/underscores.
    if (!/^[+-]?[0-9]+(?:_[0-9]+)*$/.test(trimmed)) return 1;
    number = Number(trimmed.replace(/_/g, ''));
  } else if (typeof value === 'number') {
    number = value;
  } else {
    return 1;
  }
  if (!Number.isFinite(number)) return 1;
  const count = Math.trunc(number);
  return count >= 1 && count <= MAX_SAFE_SEEN_COUNT ? count : 1;
}

function publicRule(rule) {
  return {
    id: rule.id,
    project_id: rule.project_id,
    project_name: rule.project_name,
    when: rule.when,
    then: rule.then,
    status: rule.status,
    scope: ruleScope(rule),
    created_at: rule.created_at,
    updated_at: rule.updated_at,
    origin: ruleSource(rule),
    source: ruleSource(rule),
    seen_count: seenCountOf(rule),
    always: ruleAlways(rule),
    reinforce_count: ruleReinforceCount(rule),
    hits: ruleHits(rule),
    tags: ruleTags(rule),
    file_globs: ruleFileGlobs(rule),
    supersedes: ruleSupersedes(rule),
    last_triggered_at: ruleLastTriggeredAt(rule),
  };
}

function normalizeScope(raw) {
  if (raw === null || raw === undefined) return DEFAULT_SCOPE;
  if (typeof raw !== 'string') throw new Error("scope must be 'project' or 'global'.");
  const value = raw.trim().toLowerCase();
  if (!SCOPES.includes(value)) throw new Error("scope must be 'project' or 'global'.");
  return value;
}

function cleanRuleField(raw, field, maxLength, required) {
  const text = normalizeText(raw);
  if (!text) {
    if (required) throw new Error(`${field} is required.`);
    return '';
  }
  if (Array.from(text).length > maxLength) {
    throw new Error(`${field} is too long (maximum ${maxLength} characters).`);
  }
  for (const ch of text) {
    if (ch.codePointAt(0) < 32) throw new Error(`${field} contains control characters.`);
  }
  return text;
}

function cleanCandidateThen(raw) {
  return cleanRuleField(raw, 'then', MAX_THEN_CHARS, true);
}

async function mutateStoreAsync(location, mutator) {
  return withStoreLockAsync(location.file, () => {
    for (let attempt = 0; ; attempt += 1) {
      if (location.defaultStore) migrateLegacyStoreLocked(location.file);
      const snapshot = readStoreSnapshot(location.file);
      const outcome = mutator(snapshot.store);
      if (!outcome.write) return outcome.result;
      try {
        writeStore(location.file, snapshot.store, { expectedRaw: snapshot.raw });
      } catch (error) {
        if (error && error.code === 'ECONFLICT' && attempt < 2) continue;
        throw error;
      }
      return outcome.result;
    }
  });
}

export async function addRule(config, whenRaw, thenRaw, cwd, scope = null, extras = null) {
  const when = cleanRuleField(whenRaw, 'when', MAX_WHEN_CHARS, false);
  const then = cleanRuleField(thenRaw, 'then', MAX_THEN_CHARS, true);
  const requestedScope = scope === null || scope === undefined ? null : normalizeScope(scope);
  const newScope = requestedScope === null ? DEFAULT_SCOPE : requestedScope;
  const extrasProvided = {
    tags: Boolean(
      extras && Object.prototype.hasOwnProperty.call(extras, 'tags')
      && extras.tags != null,
    ),
    file_globs: Boolean(
      extras && (
        (Object.prototype.hasOwnProperty.call(extras, 'fileGlobs') && extras.fileGlobs != null)
        || (Object.prototype.hasOwnProperty.call(extras, 'file_globs') && extras.file_globs != null)
      ),
    ),
    supersedes: Boolean(
      extras && Object.prototype.hasOwnProperty.call(extras, 'supersedes')
      && extras.supersedes != null,
    ),
    always: Boolean(
      extras && Object.prototype.hasOwnProperty.call(extras, 'always')
      && extras.always != null,
    ),
  };
  const extraTags = normalizeStringList(extras && extras.tags);
  const extraGlobs = normalizeStringList(
    extras && (extras.fileGlobs ?? extras.file_globs),
  );
  const extraSupersedes = extras && typeof extras.supersedes === 'string'
    ? (trimSharedText(extras.supersedes) || null)
    : null;
  const extraAlways = extras && Object.prototype.hasOwnProperty.call(extras, 'always')
    && extras.always != null
    ? Boolean(extras.always)
    : null;
  const setExtras = (rule) => {
    let changed = false;
    if (extrasProvided.tags) {
      if (!sameStringList(ruleTags(rule), extraTags)) {
        if (extraTags.length) rule.tags = extraTags.slice();
        else delete rule.tags;
        changed = true;
      }
    }
    if (extrasProvided.file_globs) {
      if (!sameStringList(ruleFileGlobs(rule), extraGlobs)) {
        if (extraGlobs.length) rule.file_globs = extraGlobs.slice();
        else delete rule.file_globs;
        changed = true;
      }
    }
    if (extrasProvided.supersedes) {
      if (ruleSupersedes(rule) !== extraSupersedes) {
        if (extraSupersedes) rule.supersedes = extraSupersedes;
        else delete rule.supersedes;
        changed = true;
      }
    }
    if (extrasProvided.always) {
      if (ruleAlways(rule) !== extraAlways) {
        rule.always = extraAlways;
        changed = true;
      }
    }
    return changed;
  };
  const project = projectIdentity(cwd);
  const accepted = new Set(acceptedProjectIds(project));
  const location = resolveStoreLocation(config);
  return mutateStoreAsync(location, (store) => {
    for (const existing of store.rules) {
      if (!ruleAppliesToProject(existing, accepted)) continue;
      const sameText = casefoldText(existing.when) === casefoldText(when)
        && casefoldText(existing.then) === casefoldText(then);
      if (sameText || sameRuleKind(existing, { when, then })) {
        if (existing.status === 'suggested') {
          const targetScope = requestedScope !== null ? requestedScope : ruleScope(existing);
          ensureProjectScopeChangeAllowed(existing, targetScope, accepted);
          existing.status = 'on';
          existing.scope = targetScope;
          if (existing.when !== when) existing.when = when;
          if (existing.then !== then) existing.then = then;
          setExtras(existing);
          existing.updated_at = utcNow();
          return { write: true, result: { action: 'approved', rule: publicRule(existing) } };
        }
        if (existing.status === 'off' || existing.status === 'dismissed') {
          const action = existing.status === 'off' ? 'enable' : 'approve';
          const currentScope = ruleScope(existing);
          let scopeNote = '';
          if (requestedScope !== null && requestedScope !== currentScope) {
            ensureProjectScopeChangeAllowed(existing, requestedScope, accepted);
            scopeNote = ` Scope unchanged (${currentScope}); run '${action} ${existing.id}' first (keeps scope), then re-run add with --scope ${requestedScope} to change it.`;
          }
          const extrasChanged = setExtras(existing);
          if (extrasChanged) existing.updated_at = utcNow();
          return {
            write: extrasChanged,
            result: {
              action: 'unchanged',
              reason: 'matching rule already exists',
              rule: publicRule(existing),
              hint: `Matching rule is ${existing.status}; use ${action} ${existing.id} to reactivate it.${scopeNote}`,
            },
          };
        }
        if (requestedScope !== null && requestedScope !== ruleScope(existing)) {
          ensureProjectScopeChangeAllowed(existing, requestedScope, accepted);
          existing.scope = requestedScope;
          setExtras(existing);
          existing.updated_at = utcNow();
          return { write: true, result: { action: 'updated', rule: publicRule(existing) } };
        }
        const extrasChanged = setExtras(existing);
        if (extrasChanged) {
          existing.updated_at = utcNow();
          return { write: true, result: { action: 'updated', rule: publicRule(existing) } };
        }
        return {
          write: false,
          result: {
            action: 'unchanged',
            reason: 'matching rule already exists',
            rule: publicRule(existing),
          },
        };
      }
    }
    const now = utcNow();
    const rule = {
      id: ruleId(project.id, when, then),
      project_id: project.id,
      project_name: project.name,
      when,
      then,
      status: 'on',
      scope: newScope,
      created_at: now,
      updated_at: now,
      origin: 'user',
      source: 'user',
      seen_count: 1,
      always: extraAlways !== null ? extraAlways : false,
      reinforce_count: 1,
      hits: 0,
    };
    if (extraTags.length) rule.tags = extraTags;
    if (extraGlobs.length) rule.file_globs = extraGlobs;
    if (extraSupersedes) rule.supersedes = extraSupersedes;
    store.rules.push(rule);
    return { write: true, result: { action: 'added', rule: publicRule(rule) } };
  });
}

export async function approveRule(config, ruleIdValue, cwd, scope = null, extras = null) {
  const requestedScope = scope === null || scope === undefined ? null : normalizeScope(scope);
  const requestedWhen = extras && extras.when != null
    ? cleanRuleField(extras.when, 'when', MAX_WHEN_CHARS, false)
    : null;
  const requestedThen = extras && extras.then != null
    ? cleanRuleField(extras.then, 'then', MAX_THEN_CHARS, true)
    : null;
  const requestedAlways = extras && Object.prototype.hasOwnProperty.call(extras, 'always')
    && extras.always != null
    ? Boolean(extras.always)
    : null;
  const project = projectIdentity(cwd);
  const accepted = new Set(acceptedProjectIds(project));
  const location = resolveStoreLocation(config);
  return mutateStoreAsync(location, (store) => {
    const match = store.rules.find((rule) => rule.id === ruleIdValue);
    if (!match) throw new Error(`Rule not found: ${ruleIdValue}`);
    if (!accepted.has(match.project_id)) {
      throw new Error('Rule belongs to a different project; run this command from that project.');
    }
    if (match.status === 'on') {
      let changed = false;
      if (requestedScope !== null && requestedScope !== ruleScope(match)) {
        match.scope = requestedScope;
        changed = true;
      }
      if (requestedWhen !== null && match.when !== requestedWhen) {
        match.when = requestedWhen;
        changed = true;
      }
      if (requestedThen !== null && match.then !== requestedThen) {
        match.then = requestedThen;
        changed = true;
      }
      if (requestedAlways !== null && ruleAlways(match) !== requestedAlways) {
        match.always = requestedAlways;
        changed = true;
      }
      if (!changed) {
        return { write: false, result: { action: 'unchanged', rule: publicRule(match) } };
      }
      match.updated_at = utcNow();
      return { write: true, result: { action: 'approved', rule: publicRule(match) } };
    }
    match.status = 'on';
    match.scope = requestedScope !== null ? requestedScope : ruleScope(match);
    if (requestedWhen !== null) match.when = requestedWhen;
    if (requestedThen !== null) match.then = requestedThen;
    if (requestedAlways !== null) match.always = requestedAlways;
    match.updated_at = utcNow();
    return { write: true, result: { action: 'approved', rule: publicRule(match) } };
  });
}

function suggestCandidateInStore(project, store, then) {
  const shape = { when: '', then };
  const accepted = new Set(acceptedProjectIds(project));
  for (const existing of store.rules) {
    if (!ruleAppliesToProject(existing, accepted)) continue;
    if (!sameRuleKind(existing, shape)) continue;
    if (existing.status === 'suggested') {
      const seenCount = seenCountOf(existing);
      const reinforceCount = ruleReinforceCount(existing);
      existing.seen_count = seenCount + 1;
      existing.reinforce_count = reinforceCount + 1;
      existing.updated_at = utcNow();
      existing.last_triggered_at = existing.updated_at;
      return { write: true, result: { action: 'updated', rule: publicRule(existing), project } };
    }
    if (existing.status === 'dismissed') {
      return { write: false, result: { action: 'suppressed', rule: publicRule(existing), project } };
    }
    return { write: false, result: { action: 'existing', rule: publicRule(existing), project } };
  }
  const suggestedCount = store.rules.filter(
    (r) => ruleAppliesToProject(r, accepted) && r.status === 'suggested',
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
    scope: DEFAULT_SCOPE,
    created_at: now,
    updated_at: now,
    origin: 'hook-candidate',
    source: 'hook-candidate',
    seen_count: 1,
    always: false,
    reinforce_count: 1,
    hits: 0,
    last_triggered_at: now,
  };
  store.rules.push(rule);
  return { write: true, result: { action: 'created', rule: publicRule(rule), project } };
}

async function suggestCandidate(config, then, cwd) {
  const cleanedThen = cleanCandidateThen(then);
  const project = projectIdentity(cwd);
  const location = resolveStoreLocation(config);
  const file = location.file;
  return withStoreLockAsync(file, () => {
    for (let attempt = 0; ; attempt += 1) {
      if (location.defaultStore) migrateLegacyStoreLocked(file);
      const snapshot = readStoreSnapshot(file);
      const outcome = suggestCandidateInStore(project, snapshot.store, cleanedThen);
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

async function recordRuleTriggers(config, ruleIds) {
  const wanted = new Set((ruleIds || []).filter(Boolean).map((id) => String(id)));
  if (!wanted.size) return 0;
  const location = resolveStoreLocation(config);
  const result = await mutateStoreAsync(location, (store) => {
    const now = utcNow();
    let changed = 0;
    for (const rule of store.rules) {
      if (wanted.has(String(rule.id)) && rule.status === 'on') {
        const seenCount = seenCountOf(rule);
        const reinforceCount = ruleReinforceCount(rule);
        const hits = ruleHits(rule);
        rule.seen_count = seenCount + 1;
        rule.reinforce_count = reinforceCount + 1;
        rule.updated_at = now;
        rule.last_triggered_at = now;
        changed += 1;
      }
    }
    if (!changed) return { write: false, result: 0 };
    return { write: true, result: changed };
  });
  return result;
}

async function recordInjectedRules(config, ruleIds) {
  const wanted = new Set((ruleIds || []).filter(Boolean).map((id) => String(id)));
  if (!wanted.size) return 0;
  const location = resolveStoreLocation(config);
  return mutateStoreAsync(location, (store) => {
    let changed = 0;
    for (const rule of store.rules) {
      if (wanted.has(String(rule.id)) && rule.status === 'on') {
        rule.hits = ruleHits(rule) + 1;
        changed += 1;
      }
    }
    if (!changed) return { write: false, result: 0 };
    return { write: true, result: changed };
  });
}

function relevantRules(config, projectId, prompt, allowedProjectIds = null, context = null) {
  if (prompt && typeof prompt === 'object' && !Array.isArray(prompt)) {
    context = prompt;
    prompt = context.prompt || '';
  }
  const options = context && typeof context === 'object' ? context : {};
  const projectObject = projectId && typeof projectId === 'object' ? projectId : null;
  const primaryId = String(projectObject ? (projectObject.id ?? '') : (projectId ?? ''));
  let defaultIds;
  if (projectObject) defaultIds = acceptedProjectIds(projectObject);
  else defaultIds = projectIdAliases.get(primaryId) || [primaryId];
  const accepted = new Set(
    allowedProjectIds && allowedProjectIds.length ? allowedProjectIds : defaultIds,
  );
  accepted.add(primaryId);
  const files = normalizeContextFiles(
    options.files ?? options.file_paths ?? options.changed_files
    ?? options.filePaths ?? options.changedFiles ?? options.open_files,
  );
  const tags = normalizeContextTags(options.tags ?? options.labels);
  const rawCommand = options.command ?? options.shell_command ?? options.cmd ?? '';
  const rawTool = options.tool ?? options.tool_name ?? options.toolName ?? '';
  const command = typeof rawCommand === 'string' ? rawCommand : '';
  const tool = typeof rawTool === 'string' ? rawTool : '';
  if (isExploratoryRequest(prompt || '', files, command, tags, tool)) return [];
  const store = readStore(storePath(config));
  const mutedIds = mutedRuleIds(config, options.session_id ?? options.sessionId ?? null);
  const rules = activeRetrievableRules(store, accepted, mutedIds);
  const root = options.root
    ? path.resolve(String(options.root))
    : (projectObject && projectObject.root ? path.resolve(projectObject.root) : null);
  const limit = Number.isInteger(options.limit) && options.limit >= 0
    ? options.limit : MAX_RELEVANT_RULES;
  const ranked = rankRetrievalEntries(rules, {
    prompt: prompt || '',
    files,
    command,
    tags,
    tool,
    root,
    limit,
  });
  return ranked.map((item) => publicRule(item.rule));
}

async function retrieveInjection(config, cwd, context = {}) {
  const project = projectIdentity(cwd);
  const accepted = new Set(acceptedProjectIds(project));
  const store = readStore(storePath(config));
  const sessionId = context.session_id ?? context.sessionId ?? null;
  const mutedIds = mutedRuleIds(config, sessionId);
  const active = (store.rules || []).filter(
    (rule) => rule.status === 'on'
      && ruleAppliesToProject(rule, accepted)
      && !mutedIds.has(rule.id),
  );
  const residentRecords = selectResidentRecords(store, accepted, mutedIds);
  const residentIds = new Set(residentRecords.map((rule) => rule.id));
  const files = normalizeContextFiles(
    context.files ?? context.file_paths ?? context.changed_files
    ?? context.filePaths ?? context.changedFiles ?? context.open_files,
  );
  const tags = normalizeContextTags(context.tags ?? context.labels);
  const rawCommand = context.command ?? context.shell_command ?? context.cmd ?? '';
  const rawTool = context.tool ?? context.tool_name ?? context.toolName ?? '';
  const command = typeof rawCommand === 'string' ? rawCommand : '';
  const tool = typeof rawTool === 'string' ? rawTool : '';
  const prompt = typeof context.prompt === 'string' ? context.prompt : '';
  let dynamicRecords = [];
  let matchedResidentRecords = [];
  if (!isExploratoryRequest(prompt, files, command, tags, tool)) {
    const retrievable = activeRetrievableRules(store, accepted, mutedIds);
    dynamicRecords = rankRetrievalEntries(retrievable, {
      prompt,
      files,
      command,
      tags,
      tool,
      root: path.resolve(project.root),
      limit: MAX_DYNAMIC_RULES,
      excludeIds: residentIds,
    });
    if (residentRecords.length) {
      matchedResidentRecords = rankRetrievalEntries(residentRecords, {
        prompt,
        files,
        command,
        tags,
        tool,
        root: path.resolve(project.root),
        limit: residentRecords.length,
      });
    }
  }
  const resident = residentRecords.map((rule) => publicRule(rule));
  const matchedResident = matchedResidentRecords.map((item) => publicRule(item.rule));
  const dynamic = dynamicRecords.map((item) => publicRule(item.rule));
  const combined = resident.concat(dynamic);
  const allIds = combined.map((rule) => rule.id);
  let text = '';
  if (combined.length) {
    const lines = [];
    if (resident.length) lines.push(...residentContextLines(project, residentRecords, active.length));
    if (dynamic.length) {
      if (lines.length) lines.push('');
      lines.push('Relevant approved rules:');
      for (const rule of dynamic) lines.push(`- ${formatRule(rule)}`);
      lines.push(
        'If a stored rule conflicts with the current user instruction, you MUST explicitly '
        + 'disclose the conflict and ask whether to disable the old rule.',
      );
    }
    text = lines.join('\n');
  }
  const dynamicIds = dynamic.map((rule) => rule.id);
  const recordScope = context.recordScope || context.record_scope || 'all';
  const logScope = context.logScope || context.log_scope || 'all';
  const recordIds = recordScope === 'dynamic' ? dynamicIds : allIds;
  const logIds = logScope === 'dynamic' ? dynamicIds : allIds;
  const fingerprint = injectionFingerprint(allIds);
  const dynamicFingerprint = injectionFingerprint(dynamicIds);
  if (context.record && recordIds.length) await recordInjectedRules(config, recordIds);
  if (context.log) logInjectionFingerprint(config, logIds);
  const matches = {};
  for (const item of dynamicRecords) matches[item.rule.id] = item.signals;
  return {
    project: { id: project.id, name: project.name },
    active_count: active.length,
    resident,
    resident_rules: resident,
    matched_resident: matchedResident,
    dynamic,
    dynamic_rules: dynamic,
    rules: combined,
    count: combined.length,
    text,
    fingerprint,
    dynamic_fingerprint: dynamicFingerprint,
    matches,
  };
}

const buildInjectionContext = retrieveInjection;
const retrieveRules = relevantRules;

// --- sync: project approved rules into managed blocks ----------------------

const SYNC_REDACTIONS = [
  ['private-key', /-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----(?:[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----|[\s\S]*)/g, '[REDACTED:PRIVATE_KEY]'],
  ['github-token', /(?<![A-Za-z0-9_])(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})(?![A-Za-z0-9_])/g, '[REDACTED:GITHUB_TOKEN]'],
  ['api-key', /(?<![A-Za-z0-9_-])sk-[A-Za-z0-9_-]{16,}/g, '[REDACTED:API_KEY]'],
  ['aws-key', /(?<![A-Za-z0-9_])AKIA[0-9A-Z]{16}(?![A-Za-z0-9_])/g, '[REDACTED:AWS_KEY]'],
  ['jwt', /(?<![A-Za-z0-9_])eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}(?![A-Za-z0-9_])/g, '[REDACTED:JWT]'],
  ['slack-token', /(?<![A-Za-z0-9_])(?:xox[baprs]-[A-Za-z0-9-]{10,}|xapp-[A-Za-z0-9-]{10,})(?![A-Za-z0-9_])/g, '[REDACTED:SLACK_TOKEN]'],
  ['email', /[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g, '[REDACTED:EMAIL]'],
  ['home-path', /(?:[A-Za-z]:[\\/][Uu][Ss][Ee][Rr][Ss][\\/][^\\/ \t\r\n\f\v]+|\/home\/[^\/ \t\r\n\f\v]+|\/Users\/[^\/ \t\r\n\f\v]+|(?<![A-Za-z0-9_])\/root(?=\/|[ \t\r\n\f\v]|$))/g, '[REDACTED:HOME_PATH]'],
  ['ipv4', /(?<![0-9.])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?![0-9.])/g, '[REDACTED:IPV4]'],
];

function globMatch(pattern, filePath) {
  const normalizedPattern = String(pattern).replace(/\\/g, '/');
  const normalizedPath = String(filePath).replace(/\\/g, '/');
  let regex = '';
  for (let i = 0; i < normalizedPattern.length; i += 1) {
    const ch = normalizedPattern[i];
    if (ch === '*') {
      if (normalizedPattern[i + 1] === '*') {
        if (normalizedPattern[i + 2] === '/') {
          regex += '(?:[\\s\\S]*/)?';
          i += 2;
        } else {
          regex += '[\\s\\S]*';
          i += 1;
        }
      } else {
        regex += '[^/]*';
      }
    } else if (ch === '?') {
      regex += '[^/]';
    } else {
      regex += ch.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    }
  }
  return new RegExp(`^${regex}$`, 'u').test(normalizedPath);
}

function redactSyncText(text) {
  let result = String(text ?? '');
  for (const [, pattern, placeholder] of SYNC_REDACTIONS) {
    result = result.replace(pattern, placeholder);
  }
  return result;
}

function sanitizeSyncText(text, ruleId, field, warnings) {
  let result = String(text ?? '');
  for (const [kind, pattern, placeholder] of SYNC_REDACTIONS) {
    result = result.replace(pattern, () => {
      warnings.push({ rule_id: ruleId, field, kind, placeholder });
      return placeholder;
    });
  }
  return result;
}

function collapseSyncField(text) {
  return trimSharedText(String(text ?? '').replace(/(?:\r\n|\r|\n)+/g, ' '));
}

function toWellFormedText(text) {
  const str = String(text ?? '');
  if (typeof str.toWellFormed === 'function') return str.toWellFormed();
  let out = '';
  for (let i = 0; i < str.length; i += 1) {
    const code = str.charCodeAt(i);
    if (code >= 0xD800 && code <= 0xDBFF) {
      const next = str.charCodeAt(i + 1);
      if (next >= 0xDC00 && next <= 0xDFFF) {
        out += str[i] + str[i + 1];
        i += 1;
      } else {
        out += '\uFFFD';
      }
    } else if (code >= 0xDC00 && code <= 0xDFFF) {
      out += '\uFFFD';
    } else {
      out += str[i];
    }
  }
  return out;
}

function renderSyncBody(rules) {
  const warnings = [];
  const lines = [SYNC_BODY_HEADER];
  if (rules.length) lines.push('');
  for (const rule of rules) {
    const ruleId = String(rule.id ?? '');
    const when = sanitizeSyncText(collapseSyncField(rule.when), ruleId, 'when', warnings);
    const then = sanitizeSyncText(collapseSyncField(rule.then), ruleId, 'then', warnings);
    lines.push(when ? `- When ${when}: ${then}` : `- ${then}`);
  }
  const body = toWellFormedText(`${lines.join('\n')}\n`);
  const seen = new Set();
  const deduped = [];
  for (const item of warnings) {
    const key = `${item.rule_id}\u0000${item.field}\u0000${item.kind}`;
    if (seen.has(key)) continue;
    seen.add(key);
    deduped.push(item);
  }
  return { body, warnings: deduped };
}

function syncSha256(body) {
  return crypto.createHash('sha256').update(body, 'utf8').digest('hex').slice(0, 8);
}

function renderSyncBlock(body, count, sha, newline = '\n') {
  const start = `<!-- pressure-repair:start count=${count} sha256=${sha} -->`;
  const bodyLines = body.trim() ? body.replace(/\n$/, '').split('\n') : [];
  return `${[start, ...bodyLines, SYNC_END_MARKER].join(newline)}${newline}`;
}

function splitLinesKeepEnds(text) {
  const lines = [];
  let start = 0;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (ch === '\n') {
      lines.push(text.slice(start, i + 1));
      start = i + 1;
    } else if (ch === '\r') {
      if (text[i + 1] === '\n') i += 1;
      lines.push(text.slice(start, i + 1));
      start = i + 1;
    }
  }
  if (start < text.length) lines.push(text.slice(start));
  return lines;
}

function splitLinesNoEnds(text) {
  return splitLinesKeepEnds(String(text ?? '')).map(
    (line) => line.replace(/\r\n$/, '').replace(/\n$/, '').replace(/\r$/, ''),
  );
}

function isMarkerLine(line, prefix) {
  const trimmed = trimSharedText(line);
  return trimmed.replace(/^\uFEFF+/, '').startsWith(prefix);
}

function parseSyncBlock(text) {
  const lines = splitLinesNoEnds(text);
  const starts = [];
  const ends = [];
  lines.forEach((line, index) => {
    if (isMarkerLine(line, SYNC_START_PREFIX)) starts.push(index);
    if (isMarkerLine(line, '<!-- pressure-repair:end')) ends.push(index);
  });
  if (!starts.length && !ends.length) return { status: 'none' };
  if (starts.length > 1) {
    return { status: 'corrupt', line: starts[1] + 1, message: `duplicate start marker at line ${starts[1] + 1}` };
  }
  if (starts.length && !ends.length) {
    return { status: 'corrupt', line: starts[0] + 1, message: `start marker at line ${starts[0] + 1} has no matching end marker` };
  }
  if (ends.length && !starts.length) {
    return { status: 'corrupt', line: ends[0] + 1, message: `end marker at line ${ends[0] + 1} has no matching start marker` };
  }
  if (ends.length > 1) {
    return { status: 'corrupt', line: ends[1] + 1, message: `duplicate end marker at line ${ends[1] + 1}` };
  }
  const startIdx = starts[0];
  const endIdx = ends[0];
  if (endIdx < startIdx) {
    return {
      status: 'corrupt',
      line: endIdx + 1,
      message: `end marker at line ${endIdx + 1} appears before start marker at line ${startIdx + 1}`,
    };
  }
  const startText = trimSharedText(lines[startIdx]);
  const match = SYNC_START_RE.exec(startText);
  if (!match) {
    return { status: 'corrupt', line: startIdx + 1, message: `malformed start marker at line ${startIdx + 1}` };
  }
  const count = Number(match[1]);
  if (!Number.isSafeInteger(count) || count > SYNC_MAX_COUNT) {
    return { status: 'corrupt', line: startIdx + 1, message: `malformed start marker at line ${startIdx + 1}` };
  }
  if (trimSharedText(lines[endIdx]) !== SYNC_END_MARKER) {
    return { status: 'corrupt', line: endIdx + 1, message: `malformed end marker at line ${endIdx + 1}` };
  }
  const bodyLines = lines.slice(startIdx + 1, endIdx);
  const body = bodyLines.length ? `${bodyLines.join('\n')}\n` : '';
  return {
    status: 'ok',
    start: startIdx,
    end: endIdx,
    count,
    sha256: match[2],
    body,
  };
}

function syncNewlineStyle(text) {
  if (text.includes('\r\n')) return '\r\n';
  if (text.includes('\n')) return '\n';
  if (text.includes('\r')) return '\r';
  return '\n';
}

function applySyncBlock(existing, body, count, sha) {
  if (existing === null || existing === undefined) {
    return { text: renderSyncBlock(body, count, sha, '\n'), status: 'created' };
  }
  const newline = syncNewlineStyle(existing);
  const parsed = parseSyncBlock(existing);
  if (parsed.status === 'corrupt') throw new Error(parsed.message);
  const blockText = renderSyncBlock(body, count, sha, newline);
  if (parsed.status === 'ok') {
    if (parsed.body === body && parsed.sha256 === sha && parsed.count === count) {
      return { text: existing, status: 'unchanged' };
    }
    const lines = splitLinesKeepEnds(existing);
    const newText = lines.slice(0, parsed.start).join('') + blockText + lines.slice(parsed.end + 1).join('');
    return { text: newText, status: 'replaced' };
  }
  if (trimSharedText(existing)) {
    let base = existing;
    if (!base.endsWith('\n') && !base.endsWith('\r')) base += newline;
    if (!base.endsWith(newline + newline)) base += newline;
    return { text: base + blockText, status: 'appended' };
  }
  return { text: blockText, status: 'appended' };
}

function simpleSyncDiff(oldText, newText) {
  const oldLines = splitLinesNoEnds(redactSyncText(oldText));
  const newLines = splitLinesNoEnds(redactSyncText(newText));
  let prefix = 0;
  while (prefix < oldLines.length && prefix < newLines.length && oldLines[prefix] === newLines[prefix]) prefix += 1;
  let suffix = 0;
  while (
    suffix < oldLines.length - prefix
    && suffix < newLines.length - prefix
    && oldLines[oldLines.length - 1 - suffix] === newLines[newLines.length - 1 - suffix]
  ) suffix += 1;
  const out = [];
  for (const line of oldLines.slice(prefix, oldLines.length - suffix)) out.push(`-${line}`);
  for (const line of newLines.slice(prefix, newLines.length - suffix)) out.push(`+${line}`);
  return out.join('\n');
}

const ISO_TIMESTAMP_RE = /^([0-9]{4})-([0-9]{2})-([0-9]{2})[T ]([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\.([0-9]+))?(Z|[+-][0-9]{2}:?[0-9]{2})?$/;

function parseIsoTimestampMs(value) {
  if (typeof value !== 'string') return null;
  const text = trimSharedText(value);
  const match = ISO_TIMESTAMP_RE.exec(text);
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const hour = Number(match[4]);
  const minute = Number(match[5]);
  const second = Number(match[6]);
  if (year < 1 || month < 1 || month > 12 || day < 1 || day > 31) return null;
  if (hour > 23 || minute > 59 || second > 59) return null;
  const fraction = match[7] || '';
  const millis = fraction ? Number(`${fraction}000`.slice(0, 3)) : 0;
  const zone = match[8];
  let offsetMinutes = 0;
  if (zone && zone !== 'Z') {
    const sign = zone[0] === '+' ? 1 : -1;
    const digits = zone.slice(1).replace(':', '');
    const offsetHours = Number(digits.slice(0, 2));
    const offsetMins = Number(digits.slice(2));
    if (offsetHours > 23 || offsetMins > 59) return null;
    offsetMinutes = sign * (offsetHours * 60 + offsetMins);
  }
  const date = new Date(0);
  date.setUTCFullYear(year, month - 1, day);
  date.setUTCHours(hour, minute, second, millis);
  if (
    date.getUTCFullYear() !== year
    || date.getUTCMonth() !== month - 1
    || date.getUTCDate() !== day
    || date.getUTCHours() !== hour
    || date.getUTCMinutes() !== minute
    || date.getUTCSeconds() !== second
  ) return null;
  const result = date.getTime() - offsetMinutes * 60000;
  return Number.isSafeInteger(result) ? result : null;
}

function ruleSortTimestampMs(rule) {
  const last = parseIsoTimestampMs(ruleLastTriggeredAt(rule));
  if (last !== null) return last;
  const updated = parseIsoTimestampMs(rule && rule.updated_at);
  if (updated !== null) return updated;
  return MIN_SYNC_TIMESTAMP_MS;
}

function selectSyncRules(store, accepted, options = {}) {
  const projectOnly = Boolean(options.projectOnly);
  const tagSet = canonicalTags(options.tags || []);
  const files = normalizeContextFiles(options.files || []);
  const root = options.root ? path.resolve(String(options.root)) : null;
  const rules = (store && store.rules) || [];
  const isHit = (rule) => (
    tagHitCount(ruleTags(rule), tagSet) > 0
    || matchFileGlobs(ruleFileGlobs(rule), files, root) > 0
  );
  const applicable = [];
  for (const rule of rules) {
    if (!rule || rule.status !== 'on') continue;
    const scope = ruleScope(rule);
    if (scope === 'global') {
      if (projectOnly) continue;
    } else if (!accepted.has(rule.project_id)) {
      continue;
    }
    applicable.push(rule);
  }
  const superseded = new Set();
  for (const rule of applicable) {
    const sup = ruleSupersedes(rule);
    if (sup) superseded.add(sup);
  }
  const candidates = applicable.filter((rule) => !superseded.has(rule.id));
  const keyOf = (rule) => [
    isHit(rule) ? 1 : 0,
    seenCountOf(rule),
    ruleSortTimestampMs(rule),
    String(rule.id ?? ''),
  ];
  candidates.sort((a, b) => {
    const ka = keyOf(a);
    const kb = keyOf(b);
    for (let i = 0; i < 4; i += 1) {
      if (ka[i] < kb[i]) return 1;
      if (ka[i] > kb[i]) return -1;
    }
    return 0;
  });
  return candidates.slice(0, MAX_SYNC_RULES);
}

function resolveSyncTargets(targets) {
  if (!targets || !targets.length) return SYNC_TARGETS.map((name) => [name, false]);
  const resolved = [];
  const indexByName = new Map();
  for (const raw of targets) {
    for (const part of String(raw).split(',')) {
      const name = trimSharedText(part).replace(/\\/g, '/');
      if (!name) continue;
      if (name === 'auto') {
        for (const target of SYNC_TARGETS) {
          if (!indexByName.has(target)) {
            indexByName.set(target, resolved.length);
            resolved.push([target, false]);
          }
        }
        continue;
      }
      if (!SYNC_TARGETS.includes(name)) throw new Error(`Unsupported sync target: ${trimSharedText(part)}`);
      if (indexByName.has(name)) {
        resolved[indexByName.get(name)][1] = true;
      } else {
        indexByName.set(name, resolved.length);
        resolved.push([name, true]);
      }
    }
  }
  if (!resolved.length) return SYNC_TARGETS.map((name) => [name, false]);
  return resolved;
}

function removeSyncTmp(tmp) {
  if (!tmp) return;
  try { fs.chmodSync(tmp, 0o600); } catch { /* ignore */ }
  try { fs.unlinkSync(tmp); } catch { /* ignore */ }
}

function prepareSyncTarget(filePath, text, bom) {
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  const tmp = path.join(
    path.dirname(filePath),
    `.${path.basename(filePath)}.${process.pid}.${crypto.randomBytes(4).toString('hex')}.tmp`,
  );
  const payload = Buffer.concat([
    bom ? Buffer.from([0xEF, 0xBB, 0xBF]) : Buffer.alloc(0),
    Buffer.from(text, 'utf8'),
  ]);
  let mode = 0o644;
  try {
    mode = fs.statSync(filePath).mode & 0o777;
  } catch { /* new target keeps default mode */ }
  try {
    writeFileDurableSync(tmp, payload, { flag: 'wx', mode: 0o600 });
  } catch (error) {
    removeSyncTmp(tmp);
    throw error;
  }
  return { tmp, filePath, mode };
}

function restoreSyncTarget(filePath, originalBytes) {
  if (originalBytes === null || originalBytes === undefined) {
    try { fs.chmodSync(filePath, 0o600); } catch { /* ignore */ }
    try { fs.unlinkSync(filePath); } catch { /* ignore */ }
    return;
  }
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  const tmp = path.join(
    path.dirname(filePath),
    `.${path.basename(filePath)}.${process.pid}.${crypto.randomBytes(4).toString('hex')}.tmp`,
  );
  try {
    writeFileDurableSync(tmp, originalBytes, { flag: 'wx', mode: 0o600 });
  } catch (error) {
    removeSyncTmp(tmp);
    throw error;
  }
  try {
    fs.renameSync(tmp, filePath);
  } catch (error) {
    removeSyncTmp(tmp);
    throw error;
  }
  fsyncDirectory(path.dirname(filePath));
}

function writeSyncTarget(filePath, text, bom) {
  const prepared = prepareSyncTarget(filePath, text, bom);
  try {
    fs.renameSync(prepared.tmp, filePath);
    try { fs.chmodSync(filePath, prepared.mode); } catch { /* ignore */ }
  } catch (error) {
    removeSyncTmp(prepared.tmp);
    throw error;
  }
  fsyncDirectory(path.dirname(filePath));
}

function commitSyncItems(items) {
  const prepared = [];
  for (const [item] of items) {
    try {
      prepared.push({ ...prepareSyncTarget(item.path, item.newText, item.bom), item });
    } catch (error) {
      for (const entry of prepared) removeSyncTmp(entry.tmp);
      throw new Error(`Sync target write failed for ${item.target}: ${(error && error.message) || error}`);
    }
  }
  const committed = [];
  try {
    for (const entry of prepared) {
      try {
        fs.renameSync(entry.tmp, entry.filePath);
        entry.tmp = null;
        try { fs.chmodSync(entry.filePath, entry.mode); } catch { /* ignore */ }
        fsyncDirectory(path.dirname(entry.filePath));
      } catch (error) {
        throw new Error(`Sync target write failed for ${entry.item.target}: ${(error && error.message) || error}`);
      }
      committed.push(entry);
    }
  } catch (error) {
    for (const entry of prepared) {
      if (entry.tmp) removeSyncTmp(entry.tmp);
    }
    let rollbackFailed = false;
    for (const entry of committed.reverse()) {
      try {
        restoreSyncTarget(entry.filePath, entry.item.rawBytes);
      } catch {
        rollbackFailed = true;
      }
    }
    if (rollbackFailed) {
      throw new Error(`${error.message}; rollback was incomplete`);
    }
    throw error;
  }
}

export async function syncProject(config, cwd, options = {}) {
  const project = projectIdentity(cwd);
  const root = project.root;
  const store = readStore(resolveStoreLocation(config).file);
  const accepted = new Set(acceptedProjectIds(project));
  const rules = selectSyncRules(store, accepted, { ...options, root });
  const rendered = renderSyncBody(rules);
  const sha = syncSha256(rendered.body);
  const count = rules.length;
  const resolved = resolveSyncTargets(options.targets);
  const dryRun = Boolean(options.dryRun);
  const planned = [];
  for (const [name, explicit] of resolved) {
    const filePath = path.join(root, name);
    const exists = fs.existsSync(filePath);
    if (!exists && !explicit) {
      planned.push({ target: name, path: filePath, status: 'skipped' });
      continue;
    }
    let existing = null;
    let bom = false;
    let rawBytes = null;
    if (exists) {
      try {
        rawBytes = fs.readFileSync(filePath);
      } catch (error) {
        throw new Error(`Cannot read sync target ${name}: ${(error && error.message) || error}`);
      }
      bom = rawBytes.length >= 3 && rawBytes[0] === 0xEF && rawBytes[1] === 0xBB && rawBytes[2] === 0xBF;
      try {
        existing = new TextDecoder('utf-8', { fatal: true }).decode(rawBytes);
      } catch {
        throw new Error(`Cannot read sync target ${name}: invalid UTF-8`);
      }
      // TextDecoder consumes exactly one leading BOM when ignoreBOM is false;
      // any second U+FEFF is real content and must be preserved.
    }
    let applied;
    try {
      applied = applySyncBlock(existing, rendered.body, count, sha);
    } catch (error) {
      throw new Error(`Corrupt managed block in ${name}: ${error.message}`);
    }
    planned.push({
      target: name,
      path: filePath,
      existing,
      rawBytes,
      newText: applied.text,
      status: applied.status,
      bom,
    });
  }
  const results = [];
  const writeItems = [];
  for (const item of planned) {
    const entry = { target: item.target, path: item.path, status: item.status };
    if (item.existing === undefined) {
      results.push(entry);
      continue;
    }
    if (dryRun) {
      if (item.status === 'unchanged') {
        entry.status = 'unchanged';
      } else if (item.existing === null) {
        entry.status = 'would-create';
        entry.diff = simpleSyncDiff('', item.newText);
      } else {
        entry.status = 'would-write';
        entry.diff = simpleSyncDiff(item.existing, item.newText);
      }
      results.push(entry);
      continue;
    }
    if (item.status !== 'unchanged') {
      entry.status = item.existing === null ? 'created' : 'written';
      writeItems.push([item, entry]);
    }
    results.push(entry);
  }
  if (!dryRun && writeItems.length) commitSyncItems(writeItems);
  return {
    ok: true,
    project: { id: project.id, name: project.name, path: root },
    dry_run: dryRun,
    project_only: Boolean(options.projectOnly),
    count,
    sha256: sha,
    rules: rules.map((rule) => toWellFormedText(String(rule.id ?? ''))),
    warnings: rendered.warnings.map((warning) => ({
      rule_id: toWellFormedText(warning.rule_id),
      field: toWellFormedText(warning.field),
      kind: toWellFormedText(warning.kind),
      placeholder: toWellFormedText(warning.placeholder),
    })),
    targets: results,
  };
}

function logEvent(config, event, detail) {
  const debug = String(process.env.PRESSURE_REPAIR_DEBUG ?? '').trim().toLowerCase();
  if (!['1', 'true', 'yes', 'on'].includes(debug)) return;
  try {
    const storeFile = resolveStoreLocation(config).file;
    const dir = path.dirname(storeFile);
    const file = path.join(dir, 'dsh-hook-log.jsonl');
    ensurePrivateDir(dir);
    try {
      if (fs.statSync(file).size >= MAX_LOG_BYTES) {
        const rotated = `${file}.1`;
        fs.renameSync(file, rotated);
        try { fs.chmodSync(rotated, 0o600); } catch { /* ignore */ }
      }
    } catch { /* log may not exist yet */ }
    fs.appendFileSync(
      file,
      JSON.stringify({ ts: new Date().toISOString(), event, ...detail }) + '\n',
      { encoding: 'utf8', mode: 0o600 },
    );
    try { fs.chmodSync(file, 0o600); } catch { /* ignore */ }
  } catch { /* logging must never break the host */ }
}

function messageText(message) {
  if (!message) return '';
  if (typeof message.content === 'string') return message.content;
  if (!Array.isArray(message.content)) return '';
  const parts = [];
  for (const block of message.content) {
    if (block && block.type === 'text' && typeof block.text === 'string') parts.push(block.text);
  }
  return parts.join('\n');
}

function lastUserMessage(messages) {
  const list = Array.isArray(messages) ? messages : [];
  for (let i = list.length - 1; i >= 0; i -= 1) {
    const message = list[i];
    if (!message || message.role !== 'user') continue;
    if (message.source && message.source.kind !== 'user') continue;
    return { index: i, id: message.id, text: messageText(message) };
  }
  return null;
}

function userTextOf(messages) {
  const message = lastUserMessage(messages);
  return message ? message.text : '';
}

function firstStringField(source, keys) {
  if (!source || typeof source !== 'object') return '';
  for (const key of keys) {
    const value = source[key];
    if (typeof value === 'string' && value.trim()) return value.trim();
  }
  return '';
}

function extractSessionId(payload) {
  if (!payload || typeof payload !== 'object') return null;
  const session = payload.agent && payload.agent.session ? payload.agent.session : null;
  const header = session && session.header ? session.header : null;
  const candidates = [
    session && (session.id || session.sessionId),
    header && (header.id || header.sessionId),
    payload.session_id,
    payload.sessionId,
    payload.conversation_id,
    payload.conversationId,
    payload.session,
  ];
  for (const value of candidates) {
    if (typeof value === 'string' && value.trim()) return value.trim();
  }
  return null;
}

function extractRetrievalContext(payload, messages) {
  const files = [];
  const tags = [];
  let command = '';
  let toolName = '';
  const addString = (target, value) => {
    if (typeof value === 'string' && value.trim()) {
      const text = value.trim();
      if (!target.includes(text)) target.push(text);
    } else if (Array.isArray(value)) {
      for (const item of value) addString(target, item);
    }
  };
  if (payload && typeof payload === 'object') {
    for (const key of [
      'files', 'file_paths', 'changed_files', 'open_files', 'filePaths',
      'changedFiles', 'openFiles', 'git_diff_files', 'paths',
    ]) addString(files, payload[key]);
    for (const key of [
      'file', 'file_path', 'filePath', 'target_file', 'targetFile',
      'open_file', 'openFile', 'current_file', 'currentFile',
    ]) {
      addString(files, payload[key]);
    }
    for (const key of ['tags', 'labels', 'task_types', 'taskTypes']) addString(tags, payload[key]);
    command = firstStringField(payload, [
      'command', 'shell_command', 'shellCommand', 'cmd', 'command_line',
    ]);
    const diffText = payload.git_diff || payload.gitDiff || payload.diff;
    if (typeof diffText === 'string' && diffText) {
      for (const line of diffText.split(/\r?\n|\r/)) {
        let match = /^\+\+\+\s+(?:b\/)?(.+?)\s*$/.exec(line);
        if (match && match[1] !== '/dev/null') addString(files, match[1].trim());
        match = /^diff --git a\/\S+ b\/(\S+)\s*$/.exec(line);
        if (match) addString(files, match[1].trim());
      }
    }
    toolName = firstStringField(payload, ['tool', 'tool_name', 'toolName']);
  }
  const toolCandidates = [];
  if (payload && typeof payload === 'object') {
    for (const key of ['tool_call', 'toolCall', 'tool_calls', 'toolCalls']) {
      const value = payload[key];
      if (value && typeof value === 'object' && !Array.isArray(value)) toolCandidates.push(value);
      else if (Array.isArray(value)) {
        for (const item of value) if (item && typeof item === 'object') toolCandidates.push(item);
      }
    }
    if (payload.tool && typeof payload.tool === 'object') toolCandidates.push(payload.tool);
  }
  const scanTool = (call) => {
    if (!call || typeof call !== 'object') return;
    const name = call.name || call.tool || call.tool_name;
    if (typeof name === 'string' && name.trim() && !toolName) toolName = name.trim();
    let args = call;
    for (const key of ['args', 'arguments', 'input', 'params', 'arguments_json']) {
      if (call[key] && typeof call[key] === 'object' && !Array.isArray(call[key])) {
        args = call[key];
        break;
      }
      if (typeof call[key] === 'string' && call[key].trim()) {
        try {
          const parsed = JSON.parse(call[key]);
          if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
            args = parsed;
            break;
          }
        } catch { /* not JSON */ }
      }
    }
    if (!args || typeof args !== 'object') return;
    for (const key of [
      'path', 'file', 'file_path', 'filePath', 'target_file', 'targetFile',
      'filename', 'paths', 'files',
    ]) addString(files, args[key]);
    for (const key of ['command', 'shell_command', 'cmd', 'command_line']) {
      const value = args[key];
      if (typeof value === 'string' && value.trim() && !command) command = value.trim();
    }
    for (const key of ['tags', 'labels']) addString(tags, args[key]);
  };
  for (const call of toolCandidates) scanTool(call);
  for (const message of Array.isArray(messages) ? messages : []) {
    if (!message || typeof message !== 'object') continue;
    if (Array.isArray(message.tool_calls)) {
      for (const call of message.tool_calls) scanTool(call);
    }
    if (Array.isArray(message.content)) {
      for (const block of message.content) {
        if (!block || typeof block !== 'object') continue;
        const type = block.type;
        if (type === 'tool_use' || type === 'tool_call' || type === 'toolCall') {
          scanTool(block.tool_use || block.toolCall || block);
        }
      }
    }
  }
  return { files, command, tags, tool: toolName };
}

export function apply(ctx, config = {}) {
  const seenPreSteps = new Set();
  ctx.systemPrompt.section({
    name: SECTION_NAME,
    order: 950,
    interpolate: false,
    text: (context) => {
      try {
        const cwd = context && context.session && context.session.header
          ? context.session.header.cwd : undefined;
        const sectionSession = context && context.session ? context.session : null;
        const sectionSessionId = sectionSession
          ? (sectionSession.id || sectionSession.sessionId || null)
          : null;
        const detail = buildContextDetailed(config, cwd, sectionSessionId);
        logInjectionFingerprint(config, detail.ids);
        const text = detail.text;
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
      const userMessage = lastUserMessage(payload.messages);
      const prompt = userMessage ? userMessage.text : '';
      const session = payload.agent && payload.agent.session;
      const header = session && session.header;
      const cwd = header ? header.cwd : undefined;
      const sessionId = extractSessionId(payload);
      const retrievalContext = extractRetrievalContext(payload, payload.messages);
      if (
        !prompt
        && !retrievalContext.files.length
        && !retrievalContext.command
        && !retrievalContext.tags.length
        && !retrievalContext.tool
      ) return decision;
      const sessionKey = String(
        (session && (session.id || session.sessionId))
        || (header && (header.id || header.sessionId))
        || (header && header.cwd)
        || '',
      );
      const contextSignature = JSON.stringify({
        files: retrievalContext.files,
        command: retrievalContext.command,
        tags: retrievalContext.tags,
        tool: retrievalContext.tool,
      });
      const promptHash = crypto.createHash('sha256')
        .update(`${prompt}\u0000${contextSignature}`, 'utf8').digest('hex');
      // Dedupe by the last real user message identity (id when the host
      // provides one, otherwise its index in this messages array) instead of
      // prompt text alone, so a new user message repeating the same wording is
      // still processed and counted.
      const hasMessageId = Boolean(
        userMessage
        && userMessage.id !== undefined
        && userMessage.id !== null
        && String(userMessage.id) !== '',
      );
      const messageIdentity = hasMessageId
        ? `id:${String(userMessage.id)}`
        : `idx:${userMessage ? userMessage.index : -1}`;
      const seenKey = `${sessionKey}\u0000${messageIdentity}\u0000${promptHash}`;
      if (seenPreSteps.has(seenKey)) return decision;
      seenPreSteps.add(seenKey);
      if (seenPreSteps.size > 200) {
        const oldest = seenPreSteps.values().next().value;
        seenPreSteps.delete(oldest);
      }
      const muteCmd = parseMuteCommand(prompt);
      if (muteCmd) {
        const rawSession = typeof sessionId === 'string' ? trimSharedText(sessionId) : '';
        let muteText;
        try {
          if (muteCmd.action === 'mute') {
            const result = await muteRuleOnce(
              config,
              muteCmd.ruleId,
              cwd,
              rawSession || null,
              muteCmd.once,
            );
            muteText = muteCmd.once
              ? `Pressure Repair: muted ${muteCmd.ruleId} for session "${result.session}".`
              : `Pressure Repair: muted ${muteCmd.ruleId} globally (all sessions).`;
            logEvent(config, 'mute', { rule_id: muteCmd.ruleId, session: result.session, once: muteCmd.once });
          } else if (muteCmd.once && !rawSession) {
            muteText = `Pressure Repair: cannot unmute ${muteCmd.ruleId} once without a session id; run \`unmute ${muteCmd.ruleId}\` to clear all sessions.`;
          } else {
            const result = await unmuteRule(
              config,
              muteCmd.ruleId,
              cwd,
              muteCmd.once ? rawSession : null,
            );
            if (result.still_muted_globally) {
              if (result.action === 'unchanged') {
                muteText = `Pressure Repair: ${muteCmd.ruleId} is still muted globally (not session-muted in this session). Run \`unmute ${muteCmd.ruleId}\` without 'once' to clear the global mute.`;
              } else {
                muteText = `Pressure Repair: unmuted ${muteCmd.ruleId} for session "${result.session}", but it is still muted globally. Run \`unmute ${muteCmd.ruleId}\` to clear the global mute.`;
              }
            } else if (result.action === 'unchanged') {
              muteText = `Pressure Repair: ${muteCmd.ruleId} is not currently muted.`;
            } else if (muteCmd.once) {
              muteText = `Pressure Repair: unmuted ${muteCmd.ruleId} for session "${result.session}".`;
            } else {
              muteText = `Pressure Repair: unmuted ${muteCmd.ruleId} across all sessions.`;
            }
            logEvent(config, 'unmute', { rule_id: muteCmd.ruleId, session: result.session, action: result.action });
          }
        } catch (error) {
          const messageText = String(error && error.message || error);
          muteText = `Pressure Repair: could not ${muteCmd.action} ${muteCmd.ruleId}: ${messageText}`;
          logEvent(config, 'mute-error', { error: messageText, action: muteCmd.action });
        }
        const muteMessage = Object.freeze({
          id: crypto.randomUUID(),
          role: 'user',
          content: Object.freeze([Object.freeze({ type: 'text', text: muteText })]),
          source: Object.freeze({
            kind: 'pressure-repair',
            form: 'snapshot',
            sections: Object.freeze([Object.freeze({ name: 'pressure-repair', text: muteText })]),
          }),
        });
        return { ...decision, messages: [...decision.messages, muteMessage] };
      }
      const hasRework = Boolean(prompt && REWORK_SIGNAL_RE.test(normalizeText(prompt)));
      const project = projectIdentity(cwd);
      const acceptedProjectIdsForProject = acceptedProjectIds(project);
      let candidate = null;
      let candidateCapped = false;
      const candidateText = hasRework ? extractCandidate(prompt) : '';
      if (candidateText) {
        const outcome = await suggestCandidate(config, candidateText, cwd);
        if (outcome.action === 'created' || outcome.action === 'updated') candidate = outcome.rule;
        else if (outcome.action === 'capped') candidateCapped = true;
        logEvent(config, 'candidate', { action: outcome.action, id: outcome.rule?.id ?? null, project: project.name });
      }
      const injection = await retrieveInjection(config, cwd, {
        prompt,
        files: retrievalContext.files,
        command: retrievalContext.command,
        tags: retrievalContext.tags,
        tool: retrievalContext.tool,
        session_id: sessionId,
        record: true,
        log: true,
        recordScope: 'dynamic',
        logScope: 'dynamic',
      });
      const relevant = injection.dynamic;
      const matchedResident = injection.matched_resident || [];
      const triggerIds = relevant.concat(matchedResident).map((rule) => rule.id);
      if (hasRework && triggerIds.length) {
        await recordRuleTriggers(config, triggerIds);
      }
      const fallbackGuidance = hasRework && !candidate && !relevant.length && !candidateCapped
        && !matchedResident.length
        && !candidateText
        && !isQuestionOnlyPrompt(prompt)
        && !isPureOneOffPrompt(prompt);
      if (!candidate && !relevant.length && !candidateCapped && !fallbackGuidance) return decision;
      let lines;
      if (fallbackGuidance) {
        lines = [CAPTURE_GUIDANCE];
      } else {
        lines = [
          hasRework
            ? `Pressure Repair rework prompt detected for project "${project.name}". The current user instruction always overrides stored rules.`
            : `Pressure Repair retrieved rules for project "${project.name}". The current user instruction always overrides stored rules.`,
          INJECTION_HEADER_ZH,
        ];
        if (relevant.length) {
          lines.push('Relevant approved rules:');
          for (const rule of relevant) lines.push(`- ${formatRule(rule)}`);
          lines.push('If a stored rule conflicts with the current user instruction, you MUST explicitly disclose the conflict and ask whether to disable the old rule.');
        }
        if (candidate) {
          lines.push('Candidate rule for user approval (status: suggested; NOT active):');
          lines.push(`- ${formatRule(candidate)} [id: ${candidate.id}]`);
          lines.push('Do not treat this candidate as active or interrupt the current repair for it. After completing the repair, ask once whether the user wants to approve or dismiss it; if the wording needs changes or needs a when condition, use `repair_rules.py approve <id> --when ... --then ...` or dismiss it.');
        }
        if (candidateCapped) {
          lines.push(`Candidate rule queue is full (${MAX_SUGGESTED_RULES}/${MAX_SUGGESTED_RULES}). Tell the user to approve or dismiss existing candidates before saving new ones.`);
        }
      }
      const text = lines.join('\n');
      const injectedIds = relevant.map((rule) => rule.id);
      const fingerprint = injection.dynamic_fingerprint;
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
      logEvent(config, 'pre-step-inject', {
        chars: text.length,
        candidate: candidate?.id ?? null,
        relevant: relevant.length,
        fingerprint: injectedIds.length ? fingerprint : null,
      });
      return { ...decision, messages: [...decision.messages, message] };
    } catch (error) {
      logEvent(config, 'pre-step-error', { error: String(error && error.message || error) });
      return decision;
    }
  });

  logEvent(config, 'apply', {});
}
