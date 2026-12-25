#!/usr/bin/env python3
"""Approved project rework rules for Pressure Repair.

Storage is local, scoped to a project or global, and limited to user-approved
one-line rules.
No network calls or third-party packages are used.

The rule model (if-then rules, statuses, bilingual similarity, and constraint
guards) is adapted from claude-mem's src/services/work-view/my-rules.mjs
(Apache-2.0, Copyright 2026 Alex Newman). Atomic replacement and lock-file
behavior are adapted from modelcontextprotocol/servers/src/memory/index.ts.
See THIRD_PARTY_NOTICES.md and licenses/ for attribution and license texts.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as _dt
import hashlib
import json
import math
import os
import re
import sys
import tempfile
import time
import unicodedata
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple


MIN_PYTHON_VERSION = (3, 12)
MAX_TESTED_PYTHON_VERSION = (3, 13)
PYTHON_VERSION_RANGE = "3.12-3.13"
MAX_INJECTION_RULES = 5
MAX_RESIDENT_RULES = 2
MAX_DYNAMIC_RULES = 3
# Backwards-compatible name: session start now fills the resident slots only.
MAX_LOAD_RULES = MAX_RESIDENT_RULES
MAX_SUGGESTED_RULES = 5
MAX_RELEVANT_RULES = MAX_DYNAMIC_RULES
RELEVANCE_THRESHOLD = 0.12
MAX_WHEN_CHARS = 240
MAX_THEN_CHARS = 500
CAPTURE_GUIDANCE = (
    "Pressure Repair rule capture is ready: if the user corrects your work in a "
    "way that reveals a reusable preference (not a one-off edit), after completing "
    "the repair, propose it as a When/Then rule and ask whether to save it with "
    "`repair_rules.py add --when ... --then ...`. To correct a suggested candidate, "
    "use `repair_rules.py approve <id> --when ... --then ...`; otherwise dismiss it. "
    "Only propose genuinely reusable ones; the current user instruction always "
    "overrides stored rules."
)
LOCK_TIMEOUT_SECONDS = 2.0
LOCK_STALE_SECONDS = 30.0
STATUSES = ("on", "off", "suggested", "dismissed")
STATUS_ORDER = {"on": 0, "suggested": 1, "off": 2, "dismissed": 3}
STORE_VERSION = 1
SCOPES = ("project", "global")
DEFAULT_SCOPE = "project"
DEFAULT_SOURCE = "user"
SOURCES = ("user", "hook-candidate")
MAX_SAFE_SEEN_COUNT = (1 << 53) - 1
_SEEN_COUNT_STRING_RE = re.compile(r"^[+-]?[0-9]+(?:_[0-9]+)*$")
MAX_SYNC_RULES = 5
SYNC_TARGETS = ("CLAUDE.md", "AGENTS.md", ".cursorrules", ".pressure-repair/RULES.md")
SYNC_START_PREFIX = "<!-- pressure-repair:start"
SYNC_END_MARKER = "<!-- pressure-repair:end -->"
SYNC_BODY_HEADER = "## Pressure Repair rules"
SYNC_START_RE = re.compile(
    r"^<!--[ \t]*pressure-repair:start[ \t]+count=([0-9]{1,16})[ \t]+sha256=([0-9a-f]{8})[ \t]*-->$"
)
SYNC_MAX_COUNT = MAX_SAFE_SEEN_COUNT
_MIN_SYNC_TIMESTAMP_MS = -(1 << 60)
INJECTION_HEADER_ZH = "若与用户当前显式指令冲突，以当前指令为准。"
INJECTION_LOG_NAME = "injection.log"
SESSION_MUTES_NAME = "session-mutes.json"
STRING_RULE_FIELDS = (
    "id", "project_id", "project_name", "when", "then",
    "status", "created_at", "updated_at",
)

_CJK_RUN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]+")
_LATIN_WORD_RE = re.compile(r"[a-z0-9]+")
_CJK_STOP_CHARS = set("的了是在和与及要不把给用按只先再从对为到也都有就这那会让时中里上下来去并或而被将很更最")
_LATIN_STOP_WORDS = {
    "the", "a", "an", "to", "of", "in", "on", "for", "with", "by", "is",
    "are", "be", "it", "this", "that", "when", "then", "and", "or", "not",
    "do", "always", "never", "use", "make",
}
_COUNT_WORDS = {
    "once": "1", "twice": "2", "one": "1", "two": "2", "three": "3",
    "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8",
    "nine": "9", "ten": "10", "一": "1", "两": "2", "二": "2", "三": "3",
    "四": "4", "五": "5", "六": "6", "七": "7", "八": "8", "九": "9",
    "十": "10",
}
_QUANTITY_RE = re.compile(
    r"\d+(?:\.\d+)?%?|(?<![A-Za-z0-9_])(?:once|twice)(?![A-Za-z0-9_])|"
    r"(?<![A-Za-z0-9_])(?:one|two|three|four|five|six|seven|eight|nine|ten)"
    r"(?=\s+(?:times?|attempts?|retries|seconds?|minutes?|hours?|days?|steps?|lines?)(?![A-Za-z0-9_]))|"
    r"(?<!哪|每|这|那|第)[一两二三四五六七八九十](?=次|遍|轮|步|行|秒|分钟|小时|天)"
)
_NEGATIVE_RE = re.compile(
    r"不要|不得|不许|禁止|不能|不准|切勿|避免|无需|不必|别|不|勿|严禁|"
    r"(?<![A-Za-z0-9_])(?:no|not|never|without|avoid|forbid|skip)(?![A-Za-z0-9_])|n['’]t",
    re.IGNORECASE,
)
_DIRECTION_RE = re.compile(
    r"启用|禁用|关闭|开启|允许|拒绝|删除|保留|增加|减少|"
    r"(?<![A-Za-z0-9_])(?:enable|disable|allow|deny|remove|keep|delete|before|after|increase|decrease)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_NAME_RE = re.compile(
    r"[\w.-]+(?:/[\w.-]+)+|[\w-]+\.[a-zA-Z]+|(?<![A-Za-z0-9_])[A-Z][A-Z0-9_]{1,}(?![A-Za-z0-9_])"
)
_LATIN_TOKEN_RE = re.compile(r"[a-z0-9]+")
_SOURCE_TRIM_CHARS = (
    "\t\n\v\f\r \x1c\x1d\x1e\x1f\x85\xa0\u1680"
    "\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
    "\u2028\u2029\u202f\u205f\u3000"
)
_MUTE_WS_CLASS = "[" + re.escape(_SOURCE_TRIM_CHARS) + "]"
_MUTE_COMMAND_RE = re.compile(
    rf"^{_MUTE_WS_CLASS}*(mute|unmute){_MUTE_WS_CLASS}+([A-Za-z0-9_.:-]+)(?:{_MUTE_WS_CLASS}+(once))?{_MUTE_WS_CLASS}*$",
    re.IGNORECASE,
)
_EXPLICIT_OVERRIDE_RE = re.compile(
    r"这次(?:临时|先不|不用|跳过|忽略|就别)|临时跳过|"
    r"这次用.+?(?:不用|别用)|跳过(?:测试|检查|校验)|不用(?:跑|执行|运行)(?:测试|检查)?|"
    r"(?<![A-Za-z0-9_])(?:this time|for this one)\s+(?:skip|ignore|use\b|don['’]t\b)|"
    r"ignore\s+(?:the\s+)?(?:stored\s+)?rules?|temporarily\s+skip",
    re.IGNORECASE,
)
_CHAT_PROMPT_RE = re.compile(
    r"^\s*(?:hi|hello|hey|thanks|thank\s+you|ok(?:ay)?|cool|sure|你好|您好|谢谢|好的|嗯+|哈哈+|嗨)[\s!,.，。!?？~～]*$",
    re.IGNORECASE,
)
_READ_ONLY_EXPLAIN_RE = re.compile(
    r"^\s*(?:please\s+)?(?:explain|describe|tell\s+me\s+about|what\s+(?:is|are|does)|why\b|how\s+(?:does|do)\b)|"
    r"^\s*(?:请)?(?:解释一下|解释|介绍一下|说明一下|什么是|为什么|如何理解)",
    re.IGNORECASE,
)
_EDIT_ACTION_CUE_RE = re.compile(
    r"改|修|写|创建|删除|新增|运行|执行|提交|测试|重构|部署|回滚|撤销|替换|调整|"
    r"(?<![A-Za-z0-9_])(?:fix|edit|write|change|update|run|commit|refactor|add|remove|create|delete|deploy|revert|test|migrate|build)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_TASK_TYPE_TAG_SYNONYMS = {
    "test": "test",
    "tests": "test",
    "testing": "test",
    "spec": "test",
    "specs": "test",
    "tdd": "test",
    "doc": "doc",
    "docs": "doc",
    "documentation": "doc",
    "readme": "doc",
    "markdown": "doc",
    "code": "code",
    "coding": "code",
    "dev": "code",
    "development": "code",
    "git": "git",
    "vcs": "git",
    "commit": "git",
    "infra": "infra",
    "devops": "infra",
    "ops": "infra",
    "deploy": "infra",
    "ci": "infra",
    "config": "infra",
}

# --- Correction signal and candidate extraction rules ----------------------
# The signal and cue sets are intentionally decoupled: weak conversational
# phrases (preference statements, bare "错了", etc.) require either a strong
# correction signal or an explicit action cue, and question / one-off-edit
# clauses are filtered before a candidate can be suggested.
_REWORK_SIGNAL_RE = re.compile(
    r"还是不对|又不对|又跑偏|跑偏了|又错了|你改坏了?|又改坏|重做|返工|重来|"
    r"根本没修|根本没改|不对(?=[，,])|(?<![写算看听搞弄])错了(?=[，,])|"
    r"答案有误|不正确(?=[，,])|你错了|你?搞错了?|你?弄错了?|你?理解错了?|搞反了|"
    r"(?<![A-Za-z0-9_])(?:still wrong|wrong again|try again|do (?:it|that) again|"
    r"redo|rework|you broke|didn['’]t fix|did not fix|not fixed|broken again|"
    r"fail(?:s|ed)? again|that['’]s not what|not what I|you misunderstood|"
    r"I meant|I wanted|change it to|incorrect|fix (?:it )?this|that['’]s wrong|"
    r"that is wrong|you['’]re wrong|wrong approach|"
    r"not what I (?:asked|meant|want))(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_RULE_CUE_RE = re.compile(
    r"不要|不能|不准|不许|保留|保持|只修|只改|只调整|必须|应该|以后|下次|"
    r"别再|不要再|别改|别动|别把|别让|别用|别加|别删|避免|改成|换成|"
    r"恢复|还原|回退|撤销|我要的是|我是要|我想要|我希望|我喜欢|请用|改用|使用|"
    r"(?<![引费信通作日使不用])用(?!户|途|法|心|力|于|品|量)|"
    r"更好|更(?:简洁|短|清楚|清晰|简单|准确|稳定|安全)|互换|交换|对调|"
    r"(?<![A-Za-z0-9_])(?:do not|don['’]t|never|keep|preserve|only|must|should|"
    r"next time|from now on|avoid|stop|change (?:it )?to|change to|use|restore|"
    r"revert|undo|I want(?:ed)?|I need|I['’]d like|would like|make it|set it|"
    r"prefer|better)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_META_CLAUSE_RE = re.compile(
    r"^(?:请)?(?:别|不要)?(?:解释|说明|废话|道歉)|^直接给|^直接告诉|^只回复|^不要说太多|"
    r"^(?:no explanation|don['’]t explain|do not explain|just give|reply only|say only)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_REWORK_PREFIX_ZH_RE = re.compile(
    r"^(?:(?:还是不对|又不对|不对|又错了|错了|又跑偏了?|跑偏了?|你?改坏了?|重做|返工|重来|"
    r"搞反了|你?搞错了?|你?弄错了?|你?理解错了?|不是这样|答案有误|不正确)[，,：:\s\-—–]*)"
)
_REWORK_PREFIX_EN_RE = re.compile(
    r"^(?:(?:no(?=[\s,:;\-—–])|still wrong|wrong again|try again|do (?:it|that) again|"
    r"redo|rework|you broke(?: it)?|it broke|broken again|fail(?:s|ed)? again|"
    r"did(?:n['’]t| not) fix(?: it)?|"
    r"that['’]s not what(?: I)?(?: asked| meant| want)?|not what I(?: asked| meant| want)?|"
    r"you misunderstood(?:\s+the question)?|that['’]s wrong|that is wrong|"
    r"you['’]re wrong|wrong approach|this is incorrect|that['’]s incorrect|incorrect|"
    r"fix (?:it )?this)[\s,:;\-—–]*)+",
    re.IGNORECASE,
)
_CAPTURE_QUESTION_START_RE = re.compile(
    r"^(?:(?:and|but|so)\s+)?(?:"
    r"what\s+(?:is|are|was|were|do|does|did|should|can|could|would|will|has|have)\b|"
    r"why\b|how\s+(?:do|does|did|can|could|should|would|is|are|to)\b|"
    r"when\s+(?:do|does|did|is|are|should|can|will)\b|where\b|which\b|who\b|"
    r"(?:is|are|was|were|am|do|does|did|can|could|should|would|will|shall|may|might|have|has)\s+"
    r"(?:you|we|i|they|he|she|it|this|that|these|those|the|a|an|there|my|your|our|his|her|its|any)\b)",
    re.IGNORECASE,
)
_CAPTURE_CJK_QUESTION_RE = re.compile(
    r"怎么|为什么|为何|如何|什么|哪(?:个|些|里|儿|种|边)?|谁|多少|是否|能不能|"
    r"可不可以|要不要|该不该|是不是|对不对|行不行|好不好|有没有|吗\s*$|呢\s*$"
)
_ONE_OFF_CLAUSE_RE = re.compile(
    r"这次|这回|刚才|刚刚|这份|那份|这条|那条|这张|那张|"
    r"第\s*[0-9]+\s*[张行页条个段]|还是按原样|"
    r"\b(?:just asked|this file|that file|this commit|that commit|this edit|that edit|"
    r"this one|that one|only in this|table header|old header|old topics|for now|"
    r"this time|just now)\b",
    re.IGNORECASE,
)
_SELF_ERROR_CLAUSE_RE = re.compile(
    r"(?<!不是)我(?:理解|搞|弄|记|看)错|我刚才",
)
_FRAGMENT_CLAUSE_RE = re.compile(
    r"^(?:it|this|that|these|those|they|he|she)\s+"
    r"(?:is|are|was|were|should|would|could|can|must|has|have|had|will|shall|may|might)\b|"
    r"^(?:这个|那个|这种|那种|这样|那样|这里|那里)(?:提示|问题|现象|情况|东西|地方|部分|片段|引用)|"
    r"^(?:这|那)(?:段|条|张|份)(?:引用|内容|代码|文字|说明)?",
    re.IGNORECASE,
)
_PERSISTENT_RULE_CUE_RE = re.compile(
    r"以后|往后|今后|下次|每次|永远|始终|一律|统一|"
    r"\b(?:from now on|always|never|every|each time|next time)\b",
    re.IGNORECASE,
)
_REUSABLE_CUE_RE = re.compile(
    r"以后|往后|今后|下次|每次|永远|始终|一律|统一|所有|全部|必须|应该|"
    r"不要|不能|不准|不许|禁止|别再|别把|别让|别用|别改|别动|保留|保持|避免|"
    r"\b(?:from now on|always|never|every|each time|next time|must|should|"
    r"do not|don['’]t|avoid|keep|preserve|all)\b",
    re.IGNORECASE,
)
_OPTION_QUESTION_MARKER_RE = re.compile(
    r"还是(?!不对)|或者|或是|抑或|(?:^|\s)or(?:\s|$)",
    re.IGNORECASE,
)
_QUESTION_PROPOSAL_RE = re.compile(
    r"^(?:建议|可以|不如|要不要|(?:我们|咱们|大家)(?:可以|能|应该|要|先|再)?|"
    r"(?:we|i|you)\s+(?:can|could|should|would|might|may|will)\b|"
    r"maybe\b|perhaps\b|or\b|and\b|but\b)",
    re.IGNORECASE,
)
_QUESTION_CONFIRMATION_TAIL_RE = re.compile(
    r"^(?:"
    r"好(?:吗|不好|不)|行(?:吗|不行|不)|成(?:吗|不)|对(?:吗|不|吧|么)|可以(?:吗|么)|"
    r"中(?:不中|不|吗|么)|妥(?:不妥|不|吗|么)|"
    r"[\u4e00-\u9fff]不[\u4e00-\u9fff]|[\u4e00-\u9fff](?:吗|么)|"
    r"(?:你|您)?(?:看|觉得|说)(?:呢|怎么样|如何|行不行|行吗|好吗|对不对|可不可以|咋样|咋办)?|"
    r"怎么样|如何|咋样|咋办|是吧|对吧|对不|对么|呢|"
    r"what do you think|what do you say|how does that sound|"
    r"(?:does|would|will) (?:that|this) (?:sound|work)(?: (?:good|ok|okay|fine|right|alright))?|"
    r"should (?:we|i|you) do (?:that|this)|should (?:we|i)|shall (?:we|i)|"
    r"(?:is|would) (?:that|this) (?:ok|okay|fine|good|right|alright)(?: with you)?|"
    r"(?:isn['’]t|aren['’]t|doesn['’]t|don['’]t|won['’]t)\s+(?:it|that|this|we|you|they)|"
    r"(?:does|would|will) (?:that|this) work(?: for you)?|works for you|"
    r"sound good|sounds good|does that make sense|do you agree|"
    r"don['’]t you think|you know|you see|any thoughts|thoughts|"
    r"yeah|yea|yep|yup|ya|eh|huh|hmm+|uh-huh|innit|"
    r"sure|cool|deal|fair|agreed|correct|true|"
    r"right|okay|ok|alright|all right"
    r")\??$",
    re.IGNORECASE,
)
_DIRECTIVE_CUE_RE = re.compile(
    r"改成|换成|改用|请用|使用|恢复|还原|回退|撤销|保留|保持|互换|交换|对调|"
    r"(?<![引费信通作日使不用])用(?!户|途|法|心|力|于|品|量)|"
    r"(?<![A-Za-z0-9_])(?:change (?:it )?to|change to|use|restore|revert|undo|"
    r"keep|preserve|make it|set it)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_SPECIFIC_OBJECT_CLAUSE_RE = re.compile(r"^把")
_PAIRED_THIS_TIME_RE = re.compile(r"这次|这回|this time", re.IGNORECASE)
_PAIRED_NEXT_RE = re.compile(r"^下次(?:再|还是)")
_CONTINUATION_CLAUSE_RE = re.compile(
    r"^(?:not\b|but not\b|rather than\b|instead of\b|而不是|不是)",
    re.IGNORECASE,
)
_CANDIDATE_PREFIX_ZH_RE = re.compile(
    r"^(?:我要的是|我是要|我想要|我希望|我喜欢|我是说)\s*"
)
_CANDIDATE_PREFIX_EN_RE = re.compile(
    r"^(?:what\s+I\s+wanted\s+(?:was|is)\s+|"
    r"I(?:['’]d like|\s+(?:want|wanted|need|prefer|would like))\s+(?:you\s+to\s+)?)",
    re.IGNORECASE,
)
_CANDIDATE_DEMONSTRATIVE_ZH_RE = re.compile(
    r"^(?:这个|那个|这些|那些|这|那)(?=[\u4e00-\u9fffA-Za-z0-9_])"
)
_CANDIDATE_DEMONSTRATIVE_EN_RE = re.compile(
    r"^(?:this|that)\s+(?=[A-Za-z0-9_])",
    re.IGNORECASE,
)


class RuleError(Exception):
    """A user-facing rule operation error."""


def _utc_now() -> str:
    return (
        _dt.datetime.now(_dt.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


_SOURCE_TRIM_RE = re.compile(
    "^[" + re.escape(_SOURCE_TRIM_CHARS) + "]+|[" + re.escape(_SOURCE_TRIM_CHARS) + "]+$"
)
_SHARED_WHITESPACE_RUN_RE = re.compile("[" + re.escape(_SOURCE_TRIM_CHARS) + "]+")


def _trim_source_whitespace(text: str) -> str:
    return _SOURCE_TRIM_RE.sub("", text)


def _require_supported_python() -> None:
    if (int(sys.version_info.major), int(sys.version_info.minor)) < MIN_PYTHON_VERSION:
        raise RuleError(
            f"Python 3.12+ is required (minimum 3.12; {PYTHON_VERSION_RANGE} tested)."
        )


def _normalize_text(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or ""))
    # Explicitly exclude U+FEFF (matches _SOURCE_TRIM_CHARS / JS SOURCE_TRIM_RE).
    return _trim_source_whitespace(_SHARED_WHITESPACE_RUN_RE.sub(" ", text))


def _clean_field(raw: Any, *, field: str, max_length: int, required: bool) -> str:
    text = _normalize_text(raw)
    if not text:
        if required:
            raise RuleError(f"{field} is required.")
        return ""
    if len(text) > max_length:
        raise RuleError(f"{field} is too long (maximum {max_length} characters).")
    if any(ord(ch) < 32 for ch in text):
        raise RuleError(f"{field} contains control characters.")
    return text


def _normalize_scope(raw: Any) -> str:
    if raw is None:
        return DEFAULT_SCOPE
    if not isinstance(raw, str):
        raise RuleError("scope must be 'project' or 'global'.")
    value = raw.strip().casefold()
    if value not in SCOPES:
        raise RuleError("scope must be 'project' or 'global'.")
    return value


def _rule_scope(rule: Dict[str, Any]) -> str:
    value = rule.get("scope")
    return value if isinstance(value, str) and value in SCOPES else DEFAULT_SCOPE


def _normalize_source(value: Any) -> Optional[str]:
    """Map a raw source/origin value into the public `user|hook-candidate` domain.

    Both hosts trim the same explicit whitespace set and apply full Unicode
    case folding (Python `casefold()` / JS `casefoldText`) so unusual Unicode
    inputs resolve identically. Legacy `origin: "hook"` maps to
    `hook-candidate`; unknown, empty, or non-string values return None so the
    caller can try the next legacy field (or fall back to `user`).
    """
    if not isinstance(value, str):
        return None
    text = _trim_source_whitespace(value).casefold()
    if text == "hook":
        return "hook-candidate"
    if text in SOURCES:
        return text
    return None


def _rule_source(rule: Dict[str, Any]) -> str:
    """Resolve the evidence source, tolerating legacy rules without source.

    `source` is canonical; pre-0.8.4 rules only carried `origin`, and older
    rules may carry neither. Invalid values fall back to a valid legacy
    `origin` value, then to `user`.
    """
    for key in ("source", "origin"):
        normalized = _normalize_source(rule.get(key))
        if normalized is not None:
            return normalized
    return DEFAULT_SOURCE


def _rule_applies_to_project(rule: Dict[str, Any], allowed_project_ids: Any) -> bool:
    return _rule_scope(rule) == "global" or rule.get("project_id") in allowed_project_ids


def _normalize_string_list(value: Any) -> List[str]:
    """Coerce an optional string-list field, dropping non-strings and blanks."""
    if not isinstance(value, list):
        return []
    result: List[str] = []
    for item in value:
        if isinstance(item, str):
            text = _trim_source_whitespace(item)
            if text and text not in result:
                result.append(text)
    return result


def _rule_tags(rule: Dict[str, Any]) -> List[str]:
    return _normalize_string_list(rule.get("tags"))


def _rule_file_globs(rule: Dict[str, Any]) -> List[str]:
    return _normalize_string_list(rule.get("file_globs"))


def _rule_supersedes(rule: Dict[str, Any]) -> Optional[str]:
    value = rule.get("supersedes")
    if isinstance(value, str):
        text = _trim_source_whitespace(value)
        if text:
            return text
    return None


def _rule_last_triggered_at(rule: Dict[str, Any]) -> Optional[str]:
    value = rule.get("last_triggered_at")
    if isinstance(value, str):
        text = _trim_source_whitespace(value)
        if text:
            return text
    return None


def _nonneg_count(value: Any) -> Optional[int]:
    """Coerce a non-negative counter, returning None when the value is invalid.

    Mirrors the JS counter coercion used for `hits`/`reinforce_count` and the
    existing `seen_count`: ASCII decimal strings, fractional numbers truncate
    toward zero, and non-finite/negative/out-of-safe-range values are rejected.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        text = _trim_source_whitespace(value)
        if not _SEEN_COUNT_STRING_RE.match(text):
            return None
        try:
            count = int(text.replace("_", ""))
        except ValueError:
            return None
    elif isinstance(value, int):
        count = value
    elif isinstance(value, float):
        if not math.isfinite(value):
            return None
        count = int(value)
    else:
        return None
    if count < 0 or count > MAX_SAFE_SEEN_COUNT:
        return None
    return count


def _rule_always(rule: Dict[str, Any]) -> bool:
    value = rule.get("always") if isinstance(rule, dict) else None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return _trim_source_whitespace(value).casefold() in {
            "1", "true", "yes", "on",
        }
    return False


def _rule_reinforce_count(rule: Dict[str, Any]) -> int:
    value = _nonneg_count(rule.get("reinforce_count")) if isinstance(rule, dict) else None
    if value is not None:
        return value
    return _seen_count(rule.get("seen_count")) if isinstance(rule, dict) else 1


def _rule_hits(rule: Dict[str, Any]) -> int:
    if not isinstance(rule, dict):
        return 0
    value = _nonneg_count(rule.get("hits"))
    return value if value is not None else 0


def _ensure_project_scope_change_allowed(
    rule: Dict[str, Any], target_scope: str, allowed_project_ids: Any
) -> None:
    if target_scope == "project" and rule.get("project_id") not in allowed_project_ids:
        raise RuleError(
            "Rule belongs to a different project; run this command from that project."
        )


def _feature_weights(text: str) -> Tuple[Dict[str, float], float]:
    normalized = _normalize_text(text).casefold()
    weights: Dict[str, float] = {}

    def add(key: str, weight: float) -> None:
        if weight > weights.get(key, 0.0):
            weights[key] = weight

    for match in _CJK_RUN_RE.finditer(normalized):
        run = match.group(0)
        for index, char in enumerate(run):
            if char not in _CJK_STOP_CHARS:
                add(f"c1:{char}", 0.35)
            if index + 1 < len(run):
                add(f"c2:{run[index:index + 2]}", 1.0)
    for match in _LATIN_WORD_RE.finditer(normalized):
        word = match.group(0)
        if len(word) < 2 or word in _LATIN_STOP_WORDS:
            continue
        add(f"w:{word}", 1.0)
        if len(word) >= 5:
            for index in range(len(word) - 2):
                add(f"l3:{word[index:index + 3]}", 0.3)
    return weights, sum(weights.values())


def _weighted_similarity(
    left: Tuple[Dict[str, float], float],
    right: Tuple[Dict[str, float], float],
) -> float:
    left_weights, left_sum = left
    right_weights, right_sum = right
    if not left_sum or not right_sum:
        return 0.0
    smaller, larger = (
        (left_weights, right_weights)
        if len(left_weights) <= len(right_weights)
        else (right_weights, left_weights)
    )
    overlap = 0.0
    for key, weight in smaller.items():
        if key in larger:
            overlap += min(weight, larger[key])
    if not overlap:
        return 0.0
    dice = (2.0 * overlap) / (left_sum + right_sum)
    containment = overlap / min(left_sum, right_sum)
    length_ratio = min(left_sum, right_sum) / max(left_sum, right_sum)
    return 0.55 * dice + 0.45 * containment if length_ratio >= 0.45 else dice


def rule_similarity(left: Dict[str, Any], right: Dict[str, Any]) -> float:
    left_when = _normalize_text(left.get("when"))
    right_when = _normalize_text(right.get("when"))
    left_then = _normalize_text(left.get("then"))
    right_then = _normalize_text(right.get("then"))
    if not left_then or not right_then:
        return 0.0
    if (
        left_when.casefold() == right_when.casefold()
        and left_then.casefold() == right_then.casefold()
    ):
        return 1.0
    left_full = f"{left_when} {left_then}".strip()
    right_full = f"{right_when} {right_then}".strip()
    full_score = _weighted_similarity(_feature_weights(left_full), _feature_weights(right_full))
    then_score = 0.0
    if left_when != left_then or right_when != right_then:
        then_score = 0.96 * _weighted_similarity(
            _feature_weights(left_then), _feature_weights(right_then)
        )
    return min(1.0, max(full_score, then_score))


def _constraint_signature(when: str, then: str) -> Tuple[Any, ...]:
    raw = f"{when} {then}"
    value = unicodedata.normalize("NFKC", raw).casefold()
    negative = _NEGATIVE_RE.findall(value)
    direction = _DIRECTION_RE.findall(value)
    numbers = [_COUNT_WORDS.get(item, item) for item in _QUANTITY_RE.findall(value)]
    names = _NAME_RE.findall(raw)
    return (
        tuple(sorted(negative)),
        tuple(sorted(direction)),
        tuple(sorted(numbers)),
        tuple(sorted(names)),
    )


def _same_rule_kind(left: Dict[str, Any], right: Dict[str, Any]) -> bool:
    return (
        _constraint_signature(left.get("when", ""), left.get("then", ""))
        == _constraint_signature(right.get("when", ""), right.get("then", ""))
        and rule_similarity(left, right) >= 0.9
    )


def _chmod_private(path: Path, mode: int) -> None:
    if os.name == "nt":
        return
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def _project_root(start: Optional[str] = None) -> Path:
    raw = Path(start).expanduser() if start else Path.cwd()
    try:
        current = raw.resolve()
    except OSError:
        current = raw.absolute()
    if current.is_file():
        current = current.parent
    root = current
    for candidate in (current, *current.parents):
        if (candidate / ".git").exists():
            root = candidate
            break
    return root


def _project_id_from_canonical(canonical: str) -> str:
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]
    return f"proj-{digest}"


def _project_ids_for_root(root: Path) -> List[str]:
    """Return accepted project ids for read matching.

    The first id is the current canonical id (case-folded on Windows and
    macOS). On macOS the pre-casefold id is still accepted so rules written
    before the macOS case-fold fix remain visible after upgrade.
    """
    base = str(root).replace("\\", "/").rstrip("/")
    folded = base.casefold() if (os.name == "nt" or sys.platform == "darwin") else base
    ids = [_project_id_from_canonical(folded)]
    if sys.platform == "darwin" and base != folded:
        legacy = _project_id_from_canonical(base)
        if legacy not in ids:
            ids.append(legacy)
    return ids


class _ProjectId(str):
    """str project id that also carries accepted legacy ids for read matching."""

    aliases: Tuple[str, ...]

    def __new__(cls, value: str, aliases: List[str]) -> "_ProjectId":
        obj = super().__new__(cls, value)
        obj.aliases = tuple(aliases)
        return obj


def project_ids(start: Optional[str] = None) -> List[str]:
    return _project_ids_for_root(_project_root(start))


def project_identity(start: Optional[str] = None) -> Dict[str, str]:
    root = _project_root(start)
    ids = _project_ids_for_root(root)
    return {"id": _ProjectId(ids[0], ids), "name": root.name or "project"}


def _store_location() -> Tuple[Path, str]:
    override = os.environ.get("PRESSURE_REPAIR_RULES_FILE")
    if override and override.strip():
        return Path(override.strip()).expanduser(), "PRESSURE_REPAIR_RULES_FILE"
    # The shared home store is canonical across hosts for all new reads and
    # writes. Host sandbox paths (PLUGIN_DATA, CLAUDE_PLUGIN_DATA, CODEX_HOME)
    # are only detected as legacy sources for one-time migration.
    return Path.home() / ".pressure-repair" / "rules.json", "default"


def _same_path(left: Path, right: Path) -> bool:
    try:
        return left.resolve() == right.resolve()
    except OSError:
        return str(left) == str(right)


def _legacy_store_candidates() -> List[Tuple[Path, str]]:
    """Return old host-sandbox rule stores that may still hold rules."""
    raw: List[Tuple[Path, str]] = []
    for env_key in ("PLUGIN_DATA", "CLAUDE_PLUGIN_DATA"):
        value = os.environ.get(env_key)
        if value and value.strip():
            raw.append((Path(value.strip()).expanduser() / "rules.json", env_key))
    codex_home = os.environ.get("CODEX_HOME")
    if codex_home and codex_home.strip():
        raw.append(
            (
                Path(codex_home.strip()).expanduser() / "pressure-repair" / "rules.json",
                "CODEX_HOME",
            )
        )
    candidates: List[Tuple[Path, str]] = []
    seen = set()
    for path, source in raw:
        try:
            key = str(path.resolve())
        except OSError:
            key = str(path.absolute())
        if key in seen:
            continue
        seen.add(key)
        try:
            if path.is_file():
                candidates.append((path, source))
        except OSError:
            continue
    return candidates


def _canonical_digest_value(value: Any) -> Any:
    """Normalize numbers so 2 and 2.0 hash identically (JS JSON semantics)."""
    if isinstance(value, float):
        if value == 0:
            return 0
        if value.is_integer() and abs(value) < 1e21:
            return int(value)
        return value
    if isinstance(value, dict):
        return {key: _canonical_digest_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_canonical_digest_value(item) for item in value]
    return value


def _legacy_store_state(target: Path) -> Dict[str, Any]:
    entries: List[Dict[str, Any]] = []
    valid: List[Tuple[Path, str, Dict[str, Any], str]] = []
    for path, source in _legacy_store_candidates():
        if _same_path(path, target):
            continue
        entry: Dict[str, Any] = {"path": str(path), "source": source}
        try:
            data = _read_store(path)
        except (RuleError, OSError) as exc:
            entry["valid"] = False
            entry["error"] = str(exc)
        else:
            entry["valid"] = True
            digest = hashlib.sha256(
                json.dumps(
                    _canonical_digest_value(data),
                    ensure_ascii=False,
                    sort_keys=True,
                ).encode("utf-8")
            ).hexdigest()
            valid.append((path, source, data, digest))
        entries.append(entry)
    if not entries:
        status = "none"
    elif target.exists():
        status = "home_exists"
    elif not valid:
        status = "invalid"
    elif len({item[3] for item in valid}) > 1:
        status = "conflict"
    else:
        status = "migratable"
    return {"status": status, "entries": entries, "_valid": valid}


def _maybe_migrate_legacy_store(home_path: Path) -> None:
    """Copy one legacy host-sandbox store to the home store exactly once.

    Never overwrites an existing home store and never blocks the caller.
    """
    try:
        if home_path.exists() or not _legacy_store_candidates():
            return
        with _store_lock(home_path):
            if home_path.exists():
                return
            state = _legacy_store_state(home_path)
            if state["status"] != "migratable":
                return
            data = state["_valid"][0][2]
            _write_store(home_path, data)
            for legacy_path, _, _, _ in state["_valid"]:
                try:
                    legacy_path.replace(
                        legacy_path.with_name(legacy_path.name + ".migrated")
                    )
                except OSError:
                    pass
    except Exception:
        # Migration is best-effort and must never break a hook or command.
        return


def store_path() -> Path:
    path, source = _store_location()
    if source == "default":
        _maybe_migrate_legacy_store(path)
    return path


def _reject_json_constant(value: str) -> Any:
    raise RuleError(f"Rule store contains unsupported JSON constant: {value}")


def _read_store(path: Path) -> Dict[str, Any]:
    _require_supported_python()
    if not path.exists():
        return {"version": STORE_VERSION, "rules": []}
    try:
        data = json.loads(
            path.read_text(encoding="utf-8-sig"),
            parse_constant=_reject_json_constant,
        )
    except (OSError, ValueError) as exc:
        raise RuleError(f"Cannot read rule store: {exc}") from exc
    if not isinstance(data, dict):
        raise RuleError("Rule store has an invalid shape; refusing to modify it.")
    if "version" in data:
        version = data["version"]
        if (
            isinstance(version, int)
            and not isinstance(version, bool)
            and version > STORE_VERSION
        ):
            raise RuleError(
                f"Rule store version {version} is newer than supported version "
                f"{STORE_VERSION}; refusing to read or modify it. The store was not modified."
            )
        if isinstance(version, bool) or not isinstance(version, int) or version != STORE_VERSION:
            raise RuleError(
                f"Unsupported rule store version {version!r}; this build supports "
                f"version {STORE_VERSION}. The store was not modified."
            )
    if not isinstance(data.get("rules"), list):
        raise RuleError("Rule store has an invalid shape; refusing to modify it.")
    for item in data["rules"]:
        if not isinstance(item, dict) or any(key not in item for key in STRING_RULE_FIELDS):
            raise RuleError("Rule store contains an invalid rule record.")
        if any(not isinstance(item[key], str) for key in STRING_RULE_FIELDS):
            raise RuleError("Rule store contains an invalid rule record.")
        if item["status"] not in STATUSES:
            raise RuleError(f"Rule store contains unsupported status: {item['status']}")
        if "scope" in item and (
            not isinstance(item["scope"], str) or item["scope"] not in SCOPES
        ):
            raise RuleError(
                "Rule store contains unsupported scope: "
                f"{json.dumps(_canonical_digest_value(item['scope']), ensure_ascii=False)}"
            )
    store = dict(data)
    store["version"] = STORE_VERSION
    return store


def _replace_with_retry(source: Path, target: Path) -> None:
    """os.replace with a short Windows retry for transient sharing violations."""
    attempts = 5 if os.name == "nt" else 1
    for attempt in range(attempts):
        try:
            os.replace(str(source), str(target))
            return
        except PermissionError:
            if attempt + 1 >= attempts:
                raise
            time.sleep(0.05 * (attempt + 1))


def _fsync_directory(directory: Path) -> None:
    """Best-effort fsync of a POSIX parent directory after rename."""
    if os.name == "nt":
        return
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    try:
        fd = os.open(str(directory), flags)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def _write_store(path: Path, data: Dict[str, Any]) -> None:
    _require_supported_python()
    if path.exists():
        # Re-check just before replacing: never overwrite a malformed store or
        # one written by an unsupported newer version.
        _read_store(path)
    if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
        raise RuleError("Refusing to write an invalid rule store.")
    version = data.get("version", STORE_VERSION)
    if isinstance(version, bool) or not isinstance(version, int) or version != STORE_VERSION:
        raise RuleError(
            f"Unsupported rule store version {version!r}; refusing to write it."
        )
    payload_data = dict(data)
    payload_data["version"] = STORE_VERSION
    sanitized_rules = []
    for item in data.get("rules", []):
        if isinstance(item, dict):
            rule_copy = dict(item)
            if "seen_count" in item:
                rule_copy["seen_count"] = _seen_count(item.get("seen_count"))
            if "reinforce_count" in item:
                normalized = _nonneg_count(item.get("reinforce_count"))
                rule_copy["reinforce_count"] = (
                    normalized
                    if normalized is not None
                    else _seen_count(item.get("seen_count"))
                )
            if "hits" in item:
                normalized = _nonneg_count(item.get("hits"))
                rule_copy["hits"] = normalized if normalized is not None else 0
            if "always" in item:
                rule_copy["always"] = _rule_always(item)
            sanitized_rules.append(rule_copy)
        else:
            sanitized_rules.append(item)
    payload_data["rules"] = sanitized_rules
    path.parent.mkdir(parents=True, exist_ok=True)
    _chmod_private(path.parent, 0o700)
    try:
        payload = json.dumps(
            payload_data, ensure_ascii=False, indent=2, allow_nan=False
        ) + "\n"
    except (TypeError, ValueError) as exc:
        raise RuleError(
            f"Refusing to write a rule store with unsupported JSON values: {exc}"
        ) from exc
    tmp_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            newline="\n",
            dir=str(path.parent),
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        _chmod_private(tmp_path, 0o600)
        _replace_with_retry(tmp_path, path)
        _fsync_directory(path.parent)
    except Exception:
        if tmp_path is not None:
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def _reclaim_stale_lock(lock_path: Path, observed_owner: str) -> bool:
    """Remove an observed stale lock once, guarded by a reclaim mutex."""
    reclaim_path = Path(f"{lock_path}.reclaim")
    token = f"{os.getpid()}:{time.time_ns()}"
    try:
        rfd = os.open(
            str(reclaim_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600
        )
    except FileExistsError:
        try:
            first_stat = reclaim_path.stat()
            first_owner = reclaim_path.read_text(encoding="utf-8").strip()
            if time.time() - first_stat.st_mtime > LOCK_STALE_SECONDS:
                second_stat = reclaim_path.stat()
                second_owner = reclaim_path.read_text(encoding="utf-8").strip()
                if (
                    second_owner == first_owner
                    and time.time() - second_stat.st_mtime > LOCK_STALE_SECONDS
                ):
                    reclaim_path.unlink()
        except OSError:
            pass
        return False
    except OSError:
        return False
    removed = False
    token_written = False
    try:
        try:
            payload = (token + "\n").encode("utf-8")
            written = os.write(rfd, payload)
            if written != len(payload):
                return False
            os.fsync(rfd)
            token_written = True
        except OSError:
            return False
        try:
            current_owner = lock_path.read_text(encoding="utf-8").strip()
            age = time.time() - lock_path.stat().st_mtime
        except OSError:
            return False
        if age > LOCK_STALE_SECONDS and current_owner == observed_owner:
            try:
                lock_path.unlink()
                removed = True
            except FileNotFoundError:
                pass
            except OSError:
                pass
    finally:
        try:
            os.close(rfd)
        except OSError:
            pass
        if token_written:
            try:
                owner = reclaim_path.read_text(encoding="utf-8").strip()
                if owner == token:
                    reclaim_path.unlink()
            except OSError:
                pass
    return removed


@contextlib.contextmanager
def _store_lock(path: Path) -> Iterator[None]:
    _require_supported_python()
    path.parent.mkdir(parents=True, exist_ok=True)
    _chmod_private(path.parent, 0o700)
    lock_path = Path(f"{path}.lock")
    token = f"{os.getpid()}:{time.time_ns()}"
    deadline = time.monotonic() + LOCK_TIMEOUT_SECONDS
    fd: Optional[int] = None
    while True:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            try:
                observed_owner = lock_path.read_text(encoding="utf-8").strip()
                age = time.time() - lock_path.stat().st_mtime
            except FileNotFoundError:
                if time.monotonic() >= deadline:
                    raise RuleError("Rule store is busy; try again.")
                time.sleep(0.05)
                continue
            except OSError:
                if time.monotonic() >= deadline:
                    raise RuleError("Rule store is busy; try again.")
                time.sleep(0.05)
                continue
            if age > LOCK_STALE_SECONDS:
                if _reclaim_stale_lock(lock_path, observed_owner):
                    continue
            if time.monotonic() >= deadline:
                raise RuleError("Rule store is busy; try again.")
            time.sleep(0.05)
            continue
        payload = (token + "\n").encode("utf-8")
        try:
            written = os.write(fd, payload)
            if written != len(payload):
                raise OSError("Short write while creating rule store lock.")
            os.fsync(fd)
        except BaseException:
            try:
                os.close(fd)
            except OSError:
                pass
            fd = None
            try:
                lock_path.unlink()
            except OSError:
                pass
            raise
        try:
            os.close(fd)
        except OSError:
            fd = None
            try:
                lock_path.unlink()
            except OSError:
                pass
            raise
        fd = None
        break
    try:
        yield
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            owner = lock_path.read_text(encoding="utf-8").strip()
            if owner == token:
                lock_path.unlink()
        except OSError:
            pass


@contextlib.contextmanager
def file_lock(path: Path) -> Iterator[None]:
    with _store_lock(Path(path)):
        yield


def _rule_id(project_id: str, when: str, then: str) -> str:
    payload = "\n".join((project_id, when.casefold(), then.casefold()))
    return "rule-" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def _seen_count(value: Any) -> int:
    """Coerce evidence counts identically to JS `seenCountOf`.

    Strings must be ASCII decimal integers with optional sign/underscores;
    fractional numbers truncate toward zero; non-finite values, non-positive
    counts, and values beyond JavaScript's safe-integer range fall back to 1.
    """
    if value is None or isinstance(value, bool):
        return 1
    if isinstance(value, str):
        text = _trim_source_whitespace(value)
        if not _SEEN_COUNT_STRING_RE.match(text):
            return 1
        try:
            count = int(text.replace("_", ""))
        except ValueError:
            return 1
    elif isinstance(value, int):
        count = value
    elif isinstance(value, float):
        if not math.isfinite(value):
            return 1
        count = int(value)
    else:
        return 1
    if count < 1 or count > MAX_SAFE_SEEN_COUNT:
        return 1
    return count


def _public_rule(rule: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": rule["id"],
        "project_id": rule["project_id"],
        "project_name": rule["project_name"],
        "when": rule["when"],
        "then": rule["then"],
        "status": rule["status"],
        "scope": _rule_scope(rule),
        "created_at": rule["created_at"],
        "updated_at": rule["updated_at"],
        "origin": _rule_source(rule),
        "source": _rule_source(rule),
        "seen_count": _seen_count(rule.get("seen_count")),
        "always": _rule_always(rule),
        "reinforce_count": _rule_reinforce_count(rule),
        "hits": _rule_hits(rule),
        "tags": _rule_tags(rule),
        "file_globs": _rule_file_globs(rule),
        "supersedes": _rule_supersedes(rule),
        "last_triggered_at": _rule_last_triggered_at(rule),
    }


def add_rule(
    when_raw: str,
    then_raw: str,
    project_start: Optional[str] = None,
    scope: Optional[str] = None,
    tags: Optional[List[str]] = None,
    file_globs: Optional[List[str]] = None,
    supersedes: Optional[str] = None,
    always: Optional[bool] = None,
) -> Dict[str, Any]:
    _require_supported_python()
    when = _clean_field(when_raw, field="when", max_length=MAX_WHEN_CHARS, required=False)
    then = _clean_field(then_raw, field="then", max_length=MAX_THEN_CHARS, required=True)
    requested_scope = None if scope is None else _normalize_scope(scope)
    new_scope = requested_scope or DEFAULT_SCOPE
    normalized_tags = _normalize_string_list(tags)
    normalized_globs = _normalize_string_list(file_globs)
    normalized_always = None if always is None else bool(always)
    extras_provided = {
        "tags": tags is not None,
        "file_globs": file_globs is not None,
        "supersedes": supersedes is not None,
        "always": normalized_always is not None,
    }
    supersedes_id = (
        _trim_source_whitespace(supersedes) if isinstance(supersedes, str) else ""
    ) or None

    def apply_extras(rule: Dict[str, Any]) -> bool:
        changed = False
        if extras_provided["tags"]:
            current = _rule_tags(rule)
            if current != normalized_tags:
                if normalized_tags:
                    rule["tags"] = list(normalized_tags)
                else:
                    rule.pop("tags", None)
                changed = True
        if extras_provided["file_globs"]:
            current = _rule_file_globs(rule)
            if current != normalized_globs:
                if normalized_globs:
                    rule["file_globs"] = list(normalized_globs)
                else:
                    rule.pop("file_globs", None)
                changed = True
        if extras_provided["supersedes"]:
            current = _rule_supersedes(rule)
            if current != supersedes_id:
                if supersedes_id:
                    rule["supersedes"] = supersedes_id
                else:
                    rule.pop("supersedes", None)
                changed = True
        if extras_provided["always"]:
            current = _rule_always(rule)
            if current != normalized_always:
                rule["always"] = bool(normalized_always)
                changed = True
        return changed
    project = project_identity(project_start)
    allowed_project_ids = set(project_ids(project_start))
    path = store_path()
    with _store_lock(path):
        store = _read_store(path)
        for existing in store["rules"]:
            if not _rule_applies_to_project(existing, allowed_project_ids):
                continue
            same_text = (
                existing["when"].casefold() == when.casefold()
                and existing["then"].casefold() == then.casefold()
            )
            if same_text or _same_rule_kind(existing, {"when": when, "then": then}):
                if existing["status"] == "suggested":
                    target_scope = (
                        requested_scope
                        if requested_scope is not None
                        else _rule_scope(existing)
                    )
                    _ensure_project_scope_change_allowed(
                        existing, target_scope, allowed_project_ids
                    )
                    existing["status"] = "on"
                    existing["scope"] = target_scope
                    if existing.get("when", "") != when:
                        existing["when"] = when
                    if existing.get("then", "") != then:
                        existing["then"] = then
                    apply_extras(existing)
                    existing["updated_at"] = _utc_now()
                    _write_store(path, store)
                    return {
                        "action": "approved",
                        "rule": _public_rule(existing),
                    }
                if existing["status"] in ("off", "dismissed"):
                    action = "enable" if existing["status"] == "off" else "approve"
                    current_scope = _rule_scope(existing)
                    scope_note = ""
                    if requested_scope is not None and requested_scope != current_scope:
                        _ensure_project_scope_change_allowed(
                            existing, requested_scope, allowed_project_ids
                        )
                        scope_note = (
                            f" Scope unchanged ({current_scope}); run '{action} {existing['id']}' "
                            f"first (keeps scope), then re-run add with --scope {requested_scope} to change it."
                        )
                    extras_changed = apply_extras(existing)
                    if extras_changed:
                        existing["updated_at"] = _utc_now()
                        _write_store(path, store)
                    return {
                        "action": "unchanged",
                        "reason": "matching rule already exists",
                        "rule": _public_rule(existing),
                        "hint": (
                            f"Matching rule is {existing['status']}; use "
                            f"{action} {existing['id']} to reactivate it.{scope_note}"
                        ),
                    }
                if (
                    requested_scope is not None
                    and requested_scope != _rule_scope(existing)
                ):
                    _ensure_project_scope_change_allowed(
                        existing, requested_scope, allowed_project_ids
                    )
                    existing["scope"] = requested_scope
                    apply_extras(existing)
                    existing["updated_at"] = _utc_now()
                    _write_store(path, store)
                    return {"action": "updated", "rule": _public_rule(existing)}
                extras_changed = apply_extras(existing)
                if extras_changed:
                    existing["updated_at"] = _utc_now()
                    _write_store(path, store)
                    return {"action": "updated", "rule": _public_rule(existing)}
                return {
                    "action": "unchanged",
                    "reason": "matching rule already exists",
                    "rule": _public_rule(existing),
                }
        now = _utc_now()
        rule = {
            "id": _rule_id(project["id"], when, then),
            "project_id": project["id"],
            "project_name": project["name"],
            "when": when,
            "then": then,
            "status": "on",
            "scope": new_scope,
            "created_at": now,
            "updated_at": now,
            "origin": "user",
            "source": "user",
            "seen_count": 1,
            "always": bool(normalized_always) if normalized_always is not None else False,
            "reinforce_count": 1,
            "hits": 0,
        }
        if normalized_tags:
            rule["tags"] = normalized_tags
        if normalized_globs:
            rule["file_globs"] = normalized_globs
        if supersedes_id:
            rule["supersedes"] = supersedes_id
        store["rules"].append(rule)
        _write_store(path, store)
    return {"action": "added", "rule": _public_rule(rule)}


def list_rules(project_start: Optional[str] = None, show_all: bool = False) -> Dict[str, Any]:
    project = project_identity(project_start)
    allowed_project_ids = set(project_ids(project_start))
    store = _read_store(store_path())
    rules = store["rules"] if show_all else [
        rule
        for rule in store["rules"]
        if _rule_applies_to_project(rule, allowed_project_ids)
    ]
    rules = sorted(rules, key=lambda rule: rule["id"])
    rules = sorted(rules, key=lambda rule: rule["updated_at"], reverse=True)
    rules = sorted(rules, key=lambda rule: STATUS_ORDER.get(rule["status"], 99))
    return {
        "project": project,
        "show_all": show_all,
        "count": len(rules),
        "rules": [_public_rule(rule) for rule in rules],
    }


def change_status(
    rule_id: str,
    status: str,
    project_start: Optional[str] = None,
) -> Dict[str, Any]:
    if status not in STATUSES:
        raise RuleError(f"Unsupported status: {status}")
    project = project_identity(project_start)
    allowed_project_ids = set(project_ids(project_start))
    path = store_path()
    with _store_lock(path):
        store = _read_store(path)
        match = next((rule for rule in store["rules"] if rule["id"] == rule_id), None)
        if match is None:
            raise RuleError(f"Rule not found: {rule_id}")
        if not _rule_applies_to_project(match, allowed_project_ids):
            raise RuleError(
                "Rule belongs to a different project; run this command from that project."
            )
        if match["status"] in ("suggested", "dismissed"):
            raise RuleError(
                "Candidate rules use approve or dismiss; enable/disable applies only to approved rules."
            )
        if match["status"] == status:
            return {"action": "unchanged", "rule": _public_rule(match)}
        match["status"] = status
        match["updated_at"] = _utc_now()
        _write_store(path, store)
    return {
        "action": "enabled" if status == "on" else "disabled",
        "rule": _public_rule(match),
    }


def delete_rule(rule_id: str, project_start: Optional[str] = None) -> Dict[str, Any]:
    project = project_identity(project_start)
    allowed_project_ids = set(project_ids(project_start))
    path = store_path()
    with _store_lock(path):
        store = _read_store(path)
        index = next(
            (i for i, rule in enumerate(store["rules"]) if rule["id"] == rule_id),
            None,
        )
        if index is None:
            raise RuleError(f"Rule not found: {rule_id}")
        match = store["rules"][index]
        if not _rule_applies_to_project(match, allowed_project_ids):
            raise RuleError(
                "Rule belongs to a different project; run this command from that project."
            )
        del store["rules"][index]
        _write_store(path, store)
    return {"action": "deleted", "rule": _public_rule(match)}


def approve_rule(
    rule_id: str,
    project_start: Optional[str] = None,
    scope: Optional[str] = None,
    when: Optional[str] = None,
    then: Optional[str] = None,
    always: Optional[bool] = None,
) -> Dict[str, Any]:
    requested_scope = None if scope is None else _normalize_scope(scope)
    requested_always = None if always is None else bool(always)
    requested_when = (
        None
        if when is None
        else _clean_field(when, field="when", max_length=MAX_WHEN_CHARS, required=False)
    )
    requested_then = (
        None
        if then is None
        else _clean_field(then, field="then", max_length=MAX_THEN_CHARS, required=True)
    )
    project = project_identity(project_start)
    allowed_project_ids = set(project_ids(project_start))
    path = store_path()
    with _store_lock(path):
        store = _read_store(path)
        match = next((rule for rule in store["rules"] if rule["id"] == rule_id), None)
        if match is None:
            raise RuleError(f"Rule not found: {rule_id}")
        if match["project_id"] not in allowed_project_ids:
            raise RuleError(
                "Rule belongs to a different project; run this command from that project."
            )
        if match["status"] == "on":
            changed = False
            if requested_scope is not None and requested_scope != _rule_scope(match):
                match["scope"] = requested_scope
                changed = True
            if requested_when is not None and match.get("when", "") != requested_when:
                match["when"] = requested_when
                changed = True
            if requested_then is not None and match.get("then", "") != requested_then:
                match["then"] = requested_then
                changed = True
            if requested_always is not None and _rule_always(match) != requested_always:
                match["always"] = requested_always
                changed = True
            if not changed:
                return {"action": "unchanged", "rule": _public_rule(match)}
            match["updated_at"] = _utc_now()
            _write_store(path, store)
            return {"action": "approved", "rule": _public_rule(match)}
        match["status"] = "on"
        match["scope"] = (
            requested_scope if requested_scope is not None else _rule_scope(match)
        )
        if requested_when is not None:
            match["when"] = requested_when
        if requested_then is not None:
            match["then"] = requested_then
        if requested_always is not None:
            match["always"] = requested_always
        match["updated_at"] = _utc_now()
        _write_store(path, store)
    return {"action": "approved", "rule": _public_rule(match)}


def dismiss_rule(rule_id: str, project_start: Optional[str] = None) -> Dict[str, Any]:
    project = project_identity(project_start)
    allowed_project_ids = set(project_ids(project_start))
    path = store_path()
    with _store_lock(path):
        store = _read_store(path)
        match = next((rule for rule in store["rules"] if rule["id"] == rule_id), None)
        if match is None:
            raise RuleError(f"Rule not found: {rule_id}")
        if not _rule_applies_to_project(match, allowed_project_ids):
            raise RuleError(
                "Rule belongs to a different project; run this command from that project."
            )
        if match["status"] == "dismissed":
            return {"action": "unchanged", "rule": _public_rule(match)}
        if match["status"] != "suggested":
            raise RuleError(
                "Only suggested candidate rules can be dismissed; use disable or delete for approved rules."
            )
        match["status"] = "dismissed"
        match["updated_at"] = _utc_now()
        _write_store(path, store)
    return {"action": "dismissed", "rule": _public_rule(match)}


def _split_prompt_clauses(prompt: str) -> List[Tuple[str, bool]]:
    normalized = _normalize_text(prompt)
    parts = re.split(r"([。！？!?；;\n]+|(?<!\d)\.(?!\d))", normalized)
    clauses: List[Tuple[str, bool]] = []
    index = 0
    while index < len(parts):
        chunk = parts[index]
        delimiter = parts[index + 1] if index + 1 < len(parts) else ""
        ends_question = "?" in delimiter or "？" in delimiter
        pieces: List[str] = []
        for piece in re.split(r"[，,]+", chunk):
            cleaned = piece.strip(" \t\r\n：:-\"'“”‘’—–")
            if cleaned:
                pieces.append(cleaned)
        question_flags = [
            bool(
                _CAPTURE_QUESTION_START_RE.search(piece)
                or _CAPTURE_CJK_QUESTION_RE.search(piece)
            )
            for piece in pieces
        ]
        option_marker = any(_OPTION_QUESTION_MARKER_RE.search(piece) for piece in pieces)
        option_question = bool(
            ends_question
            and pieces
            and (
                option_marker
                or any(_QUESTION_PROPOSAL_RE.match(piece) for piece in pieces)
                or _QUESTION_CONFIRMATION_TAIL_RE.match(pieces[-1])
            )
        )
        for piece_index, piece in enumerate(pieces):
            is_last = piece_index == len(pieces) - 1
            is_question = bool(
                question_flags[piece_index]
                                or (
                    ends_question
                    and (
                        (
                            option_question
                            and not (
                                (
                                    _PERSISTENT_RULE_CUE_RE.search(piece)
                                    if option_marker
                                    else _REUSABLE_CUE_RE.search(piece)
                                )
                                and not _QUESTION_PROPOSAL_RE.match(piece)
                                and not _OPTION_QUESTION_MARKER_RE.search(piece)
                            )
                        )
                        or is_last
                    )
                )
            )
            clauses.append((piece, is_question))
        index += 2
    return clauses


def _clause_allows_reusable_candidate(clause: str) -> bool:
    if _REUSABLE_CUE_RE.search(clause):
        return True
    if _SPECIFIC_OBJECT_CLAUSE_RE.search(clause):
        return False
    return bool(_DIRECTIVE_CUE_RE.search(clause))


def _one_off_paired_next(clauses: List[Tuple[str, bool]]) -> bool:
    return any(_PAIRED_THIS_TIME_RE.search(text) for text, _ in clauses)


def _is_one_off_clause(clause: str, paired_next: bool) -> bool:
    if _ONE_OFF_CLAUSE_RE.search(clause):
        return True
    return bool(paired_next and _PAIRED_NEXT_RE.match(clause))


def _is_pure_one_off_prompt(prompt: str) -> bool:
    clauses = _split_prompt_clauses(prompt)
    if not any(_ONE_OFF_CLAUSE_RE.search(text) for text, _ in clauses):
        return False
    paired_next = _one_off_paired_next(clauses)
    for raw_clause, is_question in clauses:
        if is_question:
            continue
        clause = _strip_rework_prefix(raw_clause)
        if not clause:
            continue
        if _is_one_off_clause(clause, paired_next):
            continue
        if _clause_allows_reusable_candidate(clause):
            return False
    return True


def _is_question_only_prompt(prompt: str) -> bool:
    clauses = _split_prompt_clauses(prompt)
    return bool(clauses) and all(is_question for _text, is_question in clauses)


def _strip_rework_prefix(clause: str) -> str:
    clause = clause.strip(" \t\r\n：:-\"'“”‘’—–")
    previous = None
    while clause and clause != previous:
        previous = clause
        clause = _REWORK_PREFIX_ZH_RE.sub("", clause, count=1).strip(" \t\r\n：:-\"'“”‘’—–")
        clause = _REWORK_PREFIX_EN_RE.sub("", clause, count=1).strip(" \t\r\n：:-\"'“”‘’—–")
    return clause


def _normalize_candidate_clause(clause: str) -> str:
    text = _CANDIDATE_PREFIX_ZH_RE.sub("", clause, count=1)
    text = _CANDIDATE_PREFIX_EN_RE.sub("", text, count=1)
    text = _CANDIDATE_DEMONSTRATIVE_ZH_RE.sub("", text, count=1)
    text = _CANDIDATE_DEMONSTRATIVE_EN_RE.sub("", text, count=1)
    return text.strip(" \t\r\n：:-\"'“”‘’—–")


def extract_candidate_rule(prompt: str) -> str:
    normalized = _normalize_text(prompt)
    if not normalized or not _REWORK_SIGNAL_RE.search(normalized):
        return ""
    raw_clauses = _split_prompt_clauses(prompt)
    has_one_off_context = any(
        _ONE_OFF_CLAUSE_RE.search(text) for text, _is_question in raw_clauses
    )
    has_self_error_context = any(
        _SELF_ERROR_CLAUSE_RE.search(text) for text, _is_question in raw_clauses
    )
    paired_next = _one_off_paired_next(raw_clauses)
    require_reusable = has_one_off_context or has_self_error_context
    selected: List[str] = []
    seen = set()
    for raw_clause, is_question in raw_clauses:
        if is_question:
            continue
        clause = _strip_rework_prefix(raw_clause)
        if not clause or _META_CLAUSE_RE.search(clause):
            continue
        if _is_one_off_clause(clause, paired_next) or _SELF_ERROR_CLAUSE_RE.search(clause):
            continue
        if _FRAGMENT_CLAUSE_RE.search(clause):
            continue
        if require_reusable and not _clause_allows_reusable_candidate(clause):
            continue
        is_continuation = bool(selected and _CONTINUATION_CLAUSE_RE.match(clause))
        if not is_continuation and not _RULE_CUE_RE.search(clause):
            continue
        normalized_clause = _normalize_candidate_clause(clause)
        if not normalized_clause:
            continue
        key = normalized_clause.casefold()
        if key in seen:
            continue
        seen.add(key)
        selected.append(normalized_clause)
        if len(selected) >= 3:
            break
    if not selected:
        return ""
    candidate = ""
    for index, clause in enumerate(selected):
        if not candidate:
            trial = clause
        else:
            if _CONTINUATION_CLAUSE_RE.match(clause):
                separator = ", "
            else:
                separator = "; "
            trial = f"{candidate}{separator}{clause}"
        if len(trial) > MAX_THEN_CHARS:
            break
        candidate = trial
    return candidate or selected[0][:MAX_THEN_CHARS].rstrip()


def suggest_candidate(then_raw: str, project_start: Optional[str] = None) -> Dict[str, Any]:
    then = _clean_field(then_raw, field="then", max_length=MAX_THEN_CHARS, required=True)
    project = project_identity(project_start)
    allowed_project_ids = set(project_ids(project_start))
    path = store_path()
    with _store_lock(path):
        store = _read_store(path)
        candidate_shape = {"when": "", "then": then}
        for existing in store["rules"]:
            if not _rule_applies_to_project(existing, allowed_project_ids):
                continue
            if not _same_rule_kind(existing, candidate_shape):
                continue
            if existing["status"] == "suggested":
                seen_count = _seen_count(existing.get("seen_count"))
                reinforce_count = _rule_reinforce_count(existing)
                existing["seen_count"] = seen_count + 1
                existing["reinforce_count"] = reinforce_count + 1
                existing["updated_at"] = _utc_now()
                existing["last_triggered_at"] = existing["updated_at"]
                _write_store(path, store)
                return {"action": "updated", "rule": _public_rule(existing)}
            if existing["status"] == "dismissed":
                return {"action": "suppressed", "reason": "matching rule was dismissed", "rule": _public_rule(existing)}
            return {"action": "existing", "rule": _public_rule(existing)}
        suggested_count = sum(
            1
            for rule in store["rules"]
            if _rule_applies_to_project(rule, allowed_project_ids)
            and rule["status"] == "suggested"
        )
        if suggested_count >= MAX_SUGGESTED_RULES:
            return {"action": "capped", "reason": "suggested rule limit reached", "rule": None}
        now = _utc_now()
        rule = {
            "id": _rule_id(project["id"], "", then),
            "project_id": project["id"],
            "project_name": project["name"],
            "when": "",
            "then": then,
            "status": "suggested",
            "scope": DEFAULT_SCOPE,
            "created_at": now,
            "updated_at": now,
            "origin": "hook-candidate",
            "source": "hook-candidate",
            "seen_count": 1,
            "always": False,
            "reinforce_count": 1,
            "hits": 0,
            "last_triggered_at": now,
        }
        store["rules"].append(rule)
        _write_store(path, store)
    return {"action": "created", "rule": _public_rule(rule)}


def _format_rule(rule: Dict[str, Any]) -> str:
    when = str(rule.get("when", "")).strip()
    then = str(rule.get("then", "")).strip()
    return f"When {when}: {then}" if when else then


def _session_mutes_path() -> Path:
    return _store_location()[0].parent / SESSION_MUTES_NAME


def _read_session_mutes(path: Optional[Path] = None) -> Dict[str, List[str]]:
    target = path or _session_mutes_path()
    try:
        data = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    raw = data.get("mutes")
    if not isinstance(raw, dict):
        return {}
    mutes: Dict[str, List[str]] = {}
    for session, rule_ids in raw.items():
        if not isinstance(session, str) or not isinstance(rule_ids, list):
            continue
        normalized: List[str] = []
        for rule_id in rule_ids:
            if isinstance(rule_id, str):
                text = _trim_source_whitespace(rule_id)
                if text and text not in normalized:
                    normalized.append(text)
        if normalized:
            mutes[session] = normalized
    return mutes


MAX_MUTED_SESSIONS = 200


def _prune_session_mutes(mutes: Dict[str, List[str]]) -> Dict[str, List[str]]:
    """Keep '*' pinned and cap non-wildcard session keys at MAX_MUTED_SESSIONS."""
    cleaned: Dict[str, List[str]] = {}
    if mutes.get("*"):
        cleaned["*"] = list(mutes["*"])
    session_items = [
        (key, list(ids))
        for key, ids in mutes.items()
        if key != "*" and ids
    ]
    if len(session_items) > MAX_MUTED_SESSIONS:
        session_items = session_items[-MAX_MUTED_SESSIONS:]
    for key, ids in session_items:
        cleaned[key] = ids
    return cleaned


def _write_session_mutes(mutes: Dict[str, List[str]], path: Optional[Path] = None) -> None:
    _require_supported_python()
    target = path or _session_mutes_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    _chmod_private(target.parent, 0o700)
    pruned = _prune_session_mutes(mutes)
    payload = json.dumps(
        {"version": 1, "mutes": pruned}, ensure_ascii=False, indent=2, allow_nan=False
    ) + "\n"
    tmp_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            newline="\n",
            dir=str(target.parent),
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        _chmod_private(tmp_path, 0o600)
        _replace_with_retry(tmp_path, target)
        _fsync_directory(target.parent)
    except Exception:
        if tmp_path is not None:
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def _normalize_session_key(session_id: Any) -> str:
    if isinstance(session_id, str):
        text = _trim_source_whitespace(session_id)
        if text:
            return text
    return "*"


def _muted_rule_ids(
    session_id: Any = None, mutes: Optional[Dict[str, List[str]]] = None
) -> set:
    data = mutes if mutes is not None else _read_session_mutes()
    ids = set(data.get("*", []))
    key = _normalize_session_key(session_id)
    if key != "*":
        ids.update(data.get(key, []))
    return ids


def mute_rule_once(
    rule_id: str,
    project_start: Optional[str] = None,
    session_id: Optional[str] = None,
    once: bool = True,
) -> Dict[str, Any]:
    _require_supported_python()
    raw_session = (
        _trim_source_whitespace(session_id) if isinstance(session_id, str) else ""
    )
    if once and not raw_session:
        raise RuleError(
            "One-session mute requires an explicit session id; omit 'once' to mute all sessions."
        )
    allowed_project_ids = set(project_ids(project_start))
    store_file = store_path()
    with _store_lock(store_file):
        store = _read_store(store_file)
        match = next((rule for rule in store["rules"] if rule["id"] == rule_id), None)
        if match is None:
            raise RuleError(f"Rule not found: {rule_id}")
        if not _rule_applies_to_project(match, allowed_project_ids):
            raise RuleError(
                "Rule belongs to a different project; run this command from that project."
            )
        public = _public_rule(match)
    mutes_path = store_file.parent / SESSION_MUTES_NAME
    key = raw_session if once else "*"
    with _store_lock(mutes_path):
        mutes = _read_session_mutes(mutes_path)
        current = list(mutes.pop(key, []))
        if rule_id not in current:
            current.append(rule_id)
        mutes[key] = current
        _write_session_mutes(mutes, mutes_path)
    return {
        "action": "muted",
        "rule_id": rule_id,
        "rule": public,
        "session": key,
        "duration": "once" if once else "global",
        "scope": "session" if once else "global",
    }


def unmute_rule(
    rule_id: str,
    project_start: Optional[str] = None,
    session_id: Optional[str] = None,
) -> Dict[str, Any]:
    _require_supported_python()
    allowed_project_ids = set(project_ids(project_start))
    store_file = store_path()
    store = _read_store(store_file)
    match = next((rule for rule in store["rules"] if rule["id"] == rule_id), None)
    if match is None:
        raise RuleError(f"Rule not found: {rule_id}")
    if not _rule_applies_to_project(match, allowed_project_ids):
        raise RuleError(
            "Rule belongs to a different project; run this command from that project."
        )
    mutes_path = store_file.parent / SESSION_MUTES_NAME
    raw_session = (
        _trim_source_whitespace(session_id) if isinstance(session_id, str) else ""
    )
    removed = False
    removed_sessions: List[str] = []
    still_muted_globally = False
    with _store_lock(mutes_path):
        mutes = _read_session_mutes(mutes_path)
        if not raw_session:
            for existing_key in list(mutes.keys()):
                current = list(mutes.get(existing_key, []))
                if rule_id in current:
                    current = [item for item in current if item != rule_id]
                    removed = True
                    removed_sessions.append(existing_key)
                if current:
                    mutes[existing_key] = current
                else:
                    mutes.pop(existing_key, None)
            if removed:
                _write_session_mutes(mutes, mutes_path)
            result_session = "*"
        else:
            current = list(mutes.get(raw_session, []))
            if rule_id in current:
                current = [item for item in current if item != rule_id]
                removed = True
                removed_sessions.append(raw_session)
            if current:
                mutes[raw_session] = current
            else:
                mutes.pop(raw_session, None)
            if removed:
                _write_session_mutes(mutes, mutes_path)
            still_muted_globally = (
                raw_session != "*" and rule_id in mutes.get("*", [])
            )
            result_session = raw_session
    response: Dict[str, Any] = {
        "action": "unmuted" if removed else "unchanged",
        "rule_id": rule_id,
        "rule": _public_rule(match),
        "session": result_session,
        "removed_sessions": removed_sessions,
        "still_muted_globally": still_muted_globally,
    }
    if still_muted_globally:
        response["hint"] = (
            f"Rule {rule_id} is still muted globally; run `unmute {rule_id}` "
            "without --session to clear the global mute."
        )
    return response


def _parse_mute_command(prompt: str) -> Optional[Tuple[str, str, bool]]:
    match = _MUTE_COMMAND_RE.match(prompt or "")
    if not match:
        return None
    action = match.group(1).casefold()
    rule_id = match.group(2)
    once = bool(match.group(3))
    return action, rule_id, once


def injection_fingerprint(rule_ids: List[str]) -> str:
    if isinstance(rule_ids, str):
        rule_ids = [rule_ids]
    ids = []
    for rule_id in rule_ids:
        if isinstance(rule_id, str) and rule_id and rule_id not in ids:
            ids.append(rule_id)
    if not ids:
        return "[pr: injected 0 rules]"
    return f"[pr: injected {len(ids)} rules: {', '.join(ids)}]"


def log_injection_fingerprint(rule_ids: List[str]) -> str:
    if isinstance(rule_ids, str):
        rule_ids = [rule_ids]
    fingerprint = injection_fingerprint(rule_ids)
    try:
        location, _source = _store_location()
        target = location.parent / INJECTION_LOG_NAME
        target.parent.mkdir(parents=True, exist_ok=True)
        _chmod_private(target.parent, 0o700)
        try:
            if target.exists() and target.stat().st_size >= 1024 * 1024:
                rotated = target.with_name(target.name + ".1")
                _replace_with_retry(target, rotated)
        except OSError:
            pass
        fd = os.open(str(target), os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
        try:
            with os.fdopen(fd, "a", encoding="utf-8") as handle:
                handle.write(fingerprint + "\n")
        except Exception:
            try:
                os.close(fd)
            except OSError:
                pass
            raise
        _chmod_private(target, 0o600)
    except OSError:
        pass
    return fingerprint


def _canonical_tag(value: Any) -> str:
    text = _normalize_text(value).casefold()
    if not text:
        return ""
    return _TASK_TYPE_TAG_SYNONYMS.get(text, text)


def _canonical_tags(values: Any) -> set:
    result = set()
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, (list, tuple, set)):
        return result
    for value in values:
        if isinstance(value, str):
            canonical = _canonical_tag(value)
            if canonical:
                result.add(canonical)
    return result


def _normalize_context_files(files: Any) -> List[str]:
    if isinstance(files, str):
        files = [files]
    if not isinstance(files, (list, tuple, set)):
        return []
    result: List[str] = []
    for item in files:
        if isinstance(item, str):
            text = _trim_source_whitespace(item)
            if text and text not in result:
                result.append(text)
    return result


def _normalize_context_tags(tags: Any) -> List[str]:
    if isinstance(tags, str):
        tags = [tags]
    if not isinstance(tags, (list, tuple, set)):
        return []
    result: List[str] = []
    for item in tags:
        if isinstance(item, str):
            text = _trim_source_whitespace(item)
            if text and text not in result:
                result.append(text)
    return result


def _normalize_context_path(raw: str, root: Optional[Path]) -> str:
    text = str(raw).strip().replace("\\", "/")
    if not text:
        return ""
    if root is not None:
        try:
            raw_path = Path(raw).resolve()
            if raw_path.is_absolute():
                rel = os.path.relpath(str(raw_path), str(Path(root).resolve())).replace("\\", "/")
                if rel != ".." and not rel.startswith("../"):
                    text = rel
                else:
                    try:
                        common = os.path.commonpath([str(Path(root).resolve()), str(raw_path)])
                    except ValueError:
                        common = ""
                    if common and os.path.normcase(common) == os.path.normcase(str(Path(root).resolve())):
                        text = rel
            else:
                root_text = str(root).replace("\\", "/").rstrip("/")
                if text.casefold().startswith(root_text.casefold() + "/"):
                    text = text[len(root_text) + 1:]
        except (OSError, ValueError):
            pass
    while text.startswith("./"):
        text = text[2:]
    return text


def _task_types_for_context(
    files: List[str],
    command: str,
    tool: str = "",
) -> set:
    types = set()
    for raw in files:
        file_path = raw.replace("\\", "/").casefold()
        name = file_path.rsplit("/", 1)[-1]
        segments = [part for part in file_path.split("/") if part]
        suffix = "." + name.rsplit(".", 1)[-1] if "." in name else ""
        if (
            any(part in ("test", "tests", "__tests__", "spec", "specs") for part in segments)
            or name.startswith("test_")
            or name.endswith("_test.py")
            or ".test." in name
            or ".spec." in name
        ):
            types.add("test")
        if (
            suffix in (".md", ".mdx", ".rst", ".txt", ".adoc", ".org")
            or any(part in ("doc", "docs", "documentation") for part in segments)
        ):
            types.add("doc")
        if (
            any(
                part in (
                    ".github", "infra", "deploy", "deployment", "ops", "k8s",
                    "terraform", "ansible", "helm", "migrations",
                )
                for part in segments
            )
            or name in ("dockerfile", "containerfile", "makefile")
            or name.startswith("docker-compose")
            or suffix in (".tf", ".tfvars")
        ):
            types.add("infra")
        if suffix in (
            ".py", ".pyi", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs",
            ".go", ".rs", ".java", ".kt", ".kts", ".c", ".cc", ".cpp", ".h",
            ".hpp", ".cs", ".rb", ".php", ".swift", ".scala", ".sh", ".sql",
        ):
            types.add("code")
    cmd = _normalize_text(command).casefold()
    if cmd:
        if re.search(r"(?<![A-Za-z0-9_])git(?![A-Za-z0-9_])", cmd):
            types.add("git")
        if re.search(
            r"(?<![A-Za-z0-9_])(?:pytest|py\.test|jest|vitest|mocha|"
            r"npm\s+(?:run\s+)?test|yarn\s+test|pnpm\s+test|go\s+test|"
            r"cargo\s+test|mvn\s+test|gradle\s+test|unittest)(?![A-Za-z0-9_])",
            cmd,
        ):
            types.add("test")
        if re.search(
            r"(?<![A-Za-z0-9_])(?:docker|podman|kubectl|helm|terraform|"
            r"ansible|systemctl|nginx|make|deploy|migrate)(?![A-Za-z0-9_])",
            cmd,
        ):
            types.add("infra")
        if re.search(
            r"(?<![A-Za-z0-9_])(?:python|node|npm|pnpm|yarn|go|cargo|mvn|gradle|"
            r"gcc|clang|rustc|tsc)(?![A-Za-z0-9_])",
            cmd,
        ):
            types.add("code")
    tool_canonical = _canonical_tag(tool)
    if tool_canonical:
        if tool_canonical in ("test", "doc", "code", "git", "infra"):
            types.add(tool_canonical)
    return types


def _context_tokens(text: str) -> set:
    normalized = _normalize_text(text).casefold()
    tokens: set = set()
    for match in _CJK_RUN_RE.finditer(normalized):
        run = match.group(0)
        if len(run) == 1:
            if run not in _CJK_STOP_CHARS:
                tokens.add(run)
            continue
        for index in range(len(run) - 1):
            left, right = run[index], run[index + 1]
            if left in _CJK_STOP_CHARS and right in _CJK_STOP_CHARS:
                continue
            tokens.add(left + right)
    for match in _LATIN_TOKEN_RE.finditer(normalized):
        word = match.group(0)
        if word in _LATIN_STOP_WORDS:
            continue
        if len(word) < 2 and not word.isdigit():
            continue
        tokens.add(word)
    return tokens


def _rule_tags_tokens(rule: Dict[str, Any]) -> set:
    tokens: set = set()
    for tag in _rule_tags(rule):
        normalized = _normalize_text(tag).casefold()
        if normalized:
            tokens.add(normalized)
            tokens.update(_context_tokens(normalized))
    return tokens


def _rule_text_tokens(rule: Dict[str, Any]) -> set:
    return _context_tokens(
        f"{rule.get('when', '')} {rule.get('then', '')}"
    )


def _match_file_globs(
    patterns: List[str], files: List[str], root: Optional[Path]
) -> int:
    path_hits = 0
    if not patterns or not files:
        return path_hits
    for raw in files:
        normalized = _normalize_context_path(raw, root)
        if not normalized:
            continue
        matched = False
        basename = normalized.rsplit("/", 1)[-1]
        for pattern in patterns:
            normalized_pattern = pattern.replace("\\", "/")
            if _glob_match(normalized_pattern, normalized):
                matched = True
                break
            if "/" not in normalized_pattern and _glob_match(
                normalized_pattern, basename
            ):
                matched = True
                break
        if matched:
            path_hits += 1
    return path_hits


def _tag_hit_count(rule_tag_values: List[str], context_tags: set) -> int:
    if not context_tags:
        return 0
    return sum(
        1 for tag in rule_tag_values if _canonical_tag(tag) in context_tags
    )


def _match_rule_signals(
    rule: Dict[str, Any],
    *,
    query_tokens: set,
    query_text: str,
    files: List[str],
    root: Optional[Path],
    explicit_tags: set,
    task_types: set,
    tool: str,
) -> Dict[str, int]:
    path_hits = _match_file_globs(_rule_file_globs(rule), files, root)
    rule_tag_values = _rule_tags(rule)
    rule_tag_tokens = _rule_tags_tokens(rule)
    rule_canonical_tags = _canonical_tags(rule_tag_values)
    context_tags = set(explicit_tags) | set(task_types)
    tag_hits = _tag_hit_count(rule_tag_values, context_tags)
    for token in query_tokens:
        if token in rule_tag_tokens:
            tag_hits += 1
    tool_hits = 0
    if tool:
        tool_canonical = _canonical_tag(tool)
        if tool_canonical and (
            tool_canonical in rule_canonical_tags
            or tool_canonical in rule_tag_tokens
            or _normalize_text(tool).casefold() in rule_tag_tokens
        ):
            tool_hits = 1
    rule_tokens = _rule_text_tokens(rule)
    rule_text = _normalize_text(
        f"{rule.get('when', '')} {rule.get('then', '')}"
    ).casefold()
    keyword_hits = 0
    for token in query_tokens:
        if token in rule_tokens or token in rule_tag_tokens:
            keyword_hits += 1
        elif (
            token.isascii()
            and token.isalpha()
            and len(token) >= 3
            and token in rule_text
        ):
            keyword_hits += 1
        elif token.isascii() and token.isalpha() and len(token) >= 3:
            if any(
                candidate.isascii()
                and candidate.isalpha()
                and len(candidate) >= 3
                and candidate in token
                for candidate in rule_tokens
            ):
                keyword_hits += 1
    return {
        "path_hits": path_hits,
        "tag_hits": tag_hits,
        "tool_hits": tool_hits,
        "keyword_hits": keyword_hits,
    }


def _is_exploratory_request(
    prompt: str,
    files: List[str],
    command: str,
    tags: List[str],
    tool: str,
) -> bool:
    normalized = _normalize_text(prompt)
    if normalized and _EXPLICIT_OVERRIDE_RE.search(normalized):
        return True
    if normalized and _CHAT_PROMPT_RE.match(normalized):
        return True
    if not normalized:
        return not (files or command or tags or tool)
    if (
        _is_question_only_prompt(normalized)
        and not command
        and not _EDIT_ACTION_CUE_RE.search(normalized)
        and not _REWORK_SIGNAL_RE.search(normalized)
    ):
        return True
    if (
        _READ_ONLY_EXPLAIN_RE.match(normalized)
        and not command
        and not _EDIT_ACTION_CUE_RE.search(normalized)
        and not _REWORK_SIGNAL_RE.search(normalized)
    ):
        return True
    return False


def _rule_blocked_for_retrieval(rule: Dict[str, Any]) -> bool:
    if isinstance(rule, dict):
        approved = rule.get("approved")
        if approved is False:
            return True
        for key in ("muted", "blocked"):
            value = rule.get(key)
            if _rule_always({"always": value}):
                return True
        cooldown = rule.get("cooldown_until")
        if isinstance(cooldown, str) and cooldown.strip():
            ts = _parse_iso_timestamp_ms(cooldown)
            if ts is not None:
                now_ms = int(
                    _dt.datetime.now(_dt.timezone.utc).timestamp() * 1000
                )
                if ts > now_ms:
                    return True
    return False


def _active_retrievable_rules(
    store: Dict[str, Any],
    allowed_project_ids: Any,
    muted_ids: set,
) -> List[Dict[str, Any]]:
    effective_muted = set(muted_ids)
    for key in ("muted_rules", "blocked_rules"):
        value = store.get(key)
        if isinstance(value, list):
            for item in value:
                if isinstance(item, str) and item:
                    effective_muted.add(item)
    applicable: List[Dict[str, Any]] = []
    for rule in store.get("rules", []):
        if rule.get("status") != "on":
            continue
        if not _rule_applies_to_project(rule, allowed_project_ids):
            continue
        if rule.get("id") in effective_muted:
            continue
        if _rule_blocked_for_retrieval(rule):
            continue
        applicable.append(rule)
    superseded = {
        value
        for value in (_rule_supersedes(rule) for rule in applicable)
        if value
    }
    return [rule for rule in applicable if rule.get("id") not in superseded]


def _resident_sort_key(rule: Dict[str, Any]) -> Tuple[Any, ...]:
    return (
        1 if _rule_always(rule) else 0,
        _rule_reinforce_count(rule),
        _seen_count(rule.get("seen_count")),
        _rule_hits(rule),
        _rule_sort_timestamp_ms(rule),
        str(rule.get("updated_at", "")),
        str(rule.get("id", "")),
    )


def _select_resident_records(
    store: Dict[str, Any],
    allowed_project_ids: Any,
    muted_ids: set,
    limit: int = MAX_RESIDENT_RULES,
) -> List[Dict[str, Any]]:
    candidates = [
        rule
        for rule in _active_retrievable_rules(store, allowed_project_ids, muted_ids)
        if _rule_scope(rule) == "project"
    ]
    candidates.sort(key=_resident_sort_key, reverse=True)
    return candidates[: max(0, limit)]


def _rank_retrieval_entries(
    rules: List[Dict[str, Any]],
    *,
    prompt: str,
    files: List[str],
    command: str,
    tags: List[str],
    tool: str,
    root: Optional[Path],
    limit: int,
    exclude_ids: Optional[set] = None,
) -> List[Tuple[Dict[str, Any], Dict[str, int], Tuple[Any, ...]]]:
    query_tokens = _context_tokens(f"{prompt} {command} {tool}")
    query_text = _normalize_text(f"{prompt} {command} {tool}").casefold()
    explicit_tags = _canonical_tags(tags)
    task_types = _task_types_for_context(files, command, tool)
    excluded = exclude_ids or set()
    scored: List[Tuple[Dict[str, Any], Dict[str, int], Tuple[Any, ...]]] = []
    for rule in rules:
        if rule.get("id") in excluded:
            continue
        signals = _match_rule_signals(
            rule,
            query_tokens=query_tokens,
            query_text=query_text,
            files=files,
            root=root,
            explicit_tags=explicit_tags,
            task_types=task_types,
            tool=tool,
        )
        primary_hits = signals["path_hits"] + signals["tool_hits"]
        if primary_hits <= 0 and signals["tag_hits"] <= 0 and signals["keyword_hits"] <= 0:
            continue
        rank = (
            1 if primary_hits > 0 else 0,
            primary_hits,
            signals["keyword_hits"],
            signals["tag_hits"],
            _rule_reinforce_count(rule),
            _rule_sort_timestamp_ms(rule),
            _rule_hits(rule),
            str(rule.get("updated_at", "")),
            str(rule.get("id", "")),
        )
        scored.append((rule, signals, rank))
    scored.sort(key=lambda item: item[2], reverse=True)
    return scored[: max(0, limit)]


def find_relevant_rules(
    project_id: str,
    prompt: str,
    limit: int = MAX_RELEVANT_RULES,
    allowed_project_ids: Optional[List[str]] = None,
    *,
    files: Any = None,
    command: str = "",
    tags: Any = None,
    tool: str = "",
    session_id: Optional[str] = None,
    project_start: Optional[str] = None,
    context: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    if isinstance(context, dict):
        files = context.get(
            "files", context.get("file_paths", context.get("changed_files", files))
        )
        command = (
            context.get(
                "command", context.get("shell_command", context.get("cmd", command))
            )
            or ""
        )
        tags = context.get("tags", context.get("labels", tags))
        tool = context.get("tool", context.get("tool_name", tool)) or ""
        session_id = context.get("session_id", context.get("sessionId", session_id))
        project_start = context.get("project", project_start) or context.get(
            "cwd", project_start
        )
    file_list = _normalize_context_files(files)
    tag_list = _normalize_context_tags(tags)
    command_text = command if isinstance(command, str) else ""
    tool_text = tool if isinstance(tool, str) else ""
    if _is_exploratory_request(prompt or "", file_list, command_text, tag_list, tool_text):
        return []
    accepted = set(allowed_project_ids or ())
    accepted.add(project_id)
    accepted.update(getattr(project_id, "aliases", ()))
    store = _read_store(store_path())
    muted_ids = _muted_rule_ids(session_id)
    rules = _active_retrievable_rules(store, accepted, muted_ids)
    root = _project_root(project_start) if project_start else None
    ranked = _rank_retrieval_entries(
        rules,
        prompt=prompt or "",
        files=file_list,
        command=command_text,
        tags=tag_list,
        tool=tool_text,
        root=root,
        limit=limit,
    )
    return [_public_rule(rule) for rule, _signals, _rank in ranked]


def select_resident_rules(
    project_start: Optional[str] = None,
    session_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    root = _project_root(project_start)
    allowed_project_ids = set(_project_ids_for_root(root))
    store = _read_store(store_path())
    muted_ids = _muted_rule_ids(session_id)
    return [
        _public_rule(rule)
        for rule in _select_resident_records(
            store, allowed_project_ids, muted_ids
        )
    ]


def retrieve_injection(
    project_start: Optional[str] = None,
    prompt: str = "",
    *,
    files: Any = None,
    command: str = "",
    tags: Any = None,
    tool: str = "",
    session_id: Optional[str] = None,
    record: bool = False,
    log: bool = False,
    record_scope: str = "all",
    log_scope: str = "all",
    context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build the hybrid injection decision: up to 2 resident + 3 dynamic."""
    _require_supported_python()
    if isinstance(context, dict):
        prompt = context.get("prompt", prompt) or ""
        files = context.get(
            "files", context.get("file_paths", context.get("changed_files", files))
        )
        command = (
            context.get(
                "command", context.get("shell_command", context.get("cmd", command))
            )
            or ""
        )
        tags = context.get("tags", context.get("labels", tags))
        tool = context.get("tool", context.get("tool_name", tool)) or ""
        session_id = context.get("session_id", context.get("sessionId", session_id))
        project_start = context.get("project", project_start) or context.get(
            "cwd", project_start
        )
    root = _project_root(project_start)
    project = project_identity(str(root))
    allowed_project_ids = set(_project_ids_for_root(root))
    store = _read_store(store_path())
    muted_ids = _muted_rule_ids(session_id)
    active = [
        rule
        for rule in store.get("rules", [])
        if rule.get("status") == "on"
        and _rule_applies_to_project(rule, allowed_project_ids)
        and rule.get("id") not in muted_ids
    ]
    resident_records = _select_resident_records(
        store, allowed_project_ids, muted_ids
    )
    resident_ids = {rule["id"] for rule in resident_records}
    dynamic_records: List[Tuple[Dict[str, Any], Dict[str, int], Tuple[Any, ...]]] = []
    matched_resident_records: List[
        Tuple[Dict[str, Any], Dict[str, int], Tuple[Any, ...]]
    ] = []
    file_list = _normalize_context_files(files)
    tag_list = _normalize_context_tags(tags)
    command_text = command if isinstance(command, str) else ""
    tool_text = tool if isinstance(tool, str) else ""
    if not _is_exploratory_request(
        prompt or "", file_list, command_text, tag_list, tool_text
    ):
        retrievable = _active_retrievable_rules(store, allowed_project_ids, muted_ids)
        dynamic_records = _rank_retrieval_entries(
            retrievable,
            prompt=prompt or "",
            files=file_list,
            command=command_text,
            tags=tag_list,
            tool=tool_text,
            root=root,
            limit=MAX_DYNAMIC_RULES,
            exclude_ids=resident_ids,
        )
        if resident_records:
            matched_resident_records = _rank_retrieval_entries(
                resident_records,
                prompt=prompt or "",
                files=file_list,
                command=command_text,
                tags=tag_list,
                tool=tool_text,
                root=root,
                limit=len(resident_records),
            )
    resident = [_public_rule(rule) for rule in resident_records]
    matched_resident = [
        _public_rule(rule) for rule, _s, _r in matched_resident_records
    ]
    dynamic = [_public_rule(rule) for rule, _s, _r in dynamic_records]
    combined = resident + dynamic
    all_ids = [rule["id"] for rule in combined]
    if not combined:
        text = ""
    else:
        lines = []
        if resident:
            lines.extend(
                _resident_context_lines(project, resident_records, len(active))
            )
        if dynamic:
            if lines:
                lines.append("")
            lines.append("Relevant approved rules:")
            for rule in dynamic:
                lines.append(f"- {_format_rule(rule)}")
            lines.append(
                "If a stored rule conflicts with the current user instruction, you MUST explicitly "
                "disclose the conflict and ask whether to disable the old rule."
            )
        text = "\n".join(lines)
    dynamic_ids = [rule["id"] for rule in dynamic]
    fingerprint = injection_fingerprint(all_ids)
    dynamic_fingerprint = injection_fingerprint(dynamic_ids)
    record_ids = dynamic_ids if record_scope == "dynamic" else all_ids
    log_ids = dynamic_ids if log_scope == "dynamic" else all_ids
    if record and record_ids:
        _record_injected_rules(record_ids)
    if log:
        log_injection_fingerprint(log_ids)
    return {
        "project": project,
        "active_count": len(active),
        "resident": resident,
        "resident_rules": resident,
        "matched_resident": matched_resident,
        "dynamic": dynamic,
        "dynamic_rules": dynamic,
        "rules": combined,
        "count": len(combined),
        "text": text,
        "fingerprint": fingerprint,
        "dynamic_fingerprint": dynamic_fingerprint,
        "matches": {
            rule["id"]: signals for rule, signals, _rank in dynamic_records
        },
    }


def _resident_context_lines(
    project: Dict[str, str],
    selected: List[Dict[str, Any]],
    active_count: int,
) -> List[str]:
    lines = [
        "Approved Pressure Repair rules for project "
        f"\"{project['name']}\" (prior user-approved defaults; the current user "
        "instruction always overrides them. If a stored rule conflicts with the "
        "current instruction, you MUST explicitly disclose the conflict and ask "
        "whether to disable the old rule. Otherwise apply these rules silently "
        "unless the user asks about them):",
        INJECTION_HEADER_ZH,
    ]
    for rule in selected:
        if rule.get("when"):
            lines.append(f"- When {rule['when']}: {rule['then']}")
        else:
            lines.append(f"- {rule['then']}")
    if active_count > len(selected):
        lines.append(
            f"({active_count - len(selected)} active rule(s) are not loaded in this session.)"
        )
    return lines


def _record_injected_rules(rule_ids: List[str]) -> int:
    """Increment `hits` for rules included in an actual injection decision."""
    wanted = {str(rule_id) for rule_id in rule_ids if rule_id}
    if not wanted:
        return 0
    path = store_path()
    changed = 0
    with _store_lock(path):
        store = _read_store(path)
        for rule in store.get("rules", []):
            if rule.get("id") in wanted and rule.get("status") == "on":
                rule["hits"] = _rule_hits(rule) + 1
                changed += 1
        if changed:
            _write_store(path, store)
    return changed


build_injection_context = retrieve_injection
retrieve_rules = find_relevant_rules


def _read_hook_payload() -> Dict[str, Any]:
    stdin_data = "" if sys.stdin.isatty() else sys.stdin.read(1_000_000)
    if not stdin_data.strip():
        return {}
    try:
        payload = json.loads(stdin_data)
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _hook_prompt(payload: Dict[str, Any]) -> str:
    for key in ("prompt", "user_prompt", "message"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def _first_payload_string(payload: Dict[str, Any], keys: Tuple[str, ...]) -> str:
    for key in keys:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _payload_context(payload: Dict[str, Any]) -> Dict[str, Any]:
    files: List[str] = []
    tags: List[str] = []
    command = ""
    tool_name = ""
    session_id = _first_payload_string(
        payload, ("session_id", "sessionId", "conversation_id", "conversationId", "session")
    )

    def add_strings(key: str, target: List[str]) -> None:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            text = value.strip()
            if text not in target:
                target.append(text)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, str) and item.strip():
                    text = item.strip()
                    if text not in target:
                        target.append(text)

    for key in (
        "files", "file_paths", "changed_files", "open_files", "filePaths",
        "changedFiles", "openFiles", "git_diff_files", "paths",
    ):
        add_strings(key, files)
    for key in (
        "file", "file_path", "filePath", "target_file", "targetFile",
        "open_file", "openFile", "current_file", "currentFile",
    ):
        add_strings(key, files)
    for key in ("tags", "labels", "task_types", "taskTypes"):
        add_strings(key, tags)
    command = _first_payload_string(
        payload, ("command", "shell_command", "shellCommand", "cmd", "command_line")
    )
    diff_text = payload.get("git_diff") or payload.get("gitDiff") or payload.get("diff")
    if isinstance(diff_text, str) and diff_text:
        for line in diff_text.splitlines():
            match = re.match(r"^\+\+\+\s+(?:b/)?(.+?)\s*$", line)
            if match and match.group(1) != "/dev/null":
                text = match.group(1).strip()
                if text and text not in files:
                    files.append(text)
            match = re.match(r"^diff --git a/\S+ b/(\S+)\s*$", line)
            if match:
                text = match.group(1).strip()
                if text and text not in files:
                    files.append(text)
    tool_name = _first_payload_string(payload, ("tool", "tool_name", "toolName"))
    tool_candidates: List[Any] = []
    for key in ("tool_call", "toolCall", "tool_calls", "toolCalls"):
        value = payload.get(key)
        if isinstance(value, dict):
            tool_candidates.append(value)
        elif isinstance(value, list):
            tool_candidates.extend(item for item in value if isinstance(item, dict))
    if isinstance(payload.get("tool"), dict):
        tool_candidates.append(payload["tool"])

    def scan_tool(call: Dict[str, Any]) -> None:
        nonlocal command, tool_name
        name = call.get("name") or call.get("tool") or call.get("tool_name")
        if isinstance(name, str) and name.strip() and not tool_name:
            tool_name = name.strip()
        args: Any = call
        for key in ("args", "arguments", "input", "params", "arguments_json"):
            if isinstance(call.get(key), dict):
                args = call[key]
                break
            if isinstance(call.get(key), str) and call[key].strip():
                try:
                    parsed = json.loads(call[key])
                except ValueError:
                    parsed = None
                if isinstance(parsed, dict):
                    args = parsed
                    break
        if not isinstance(args, dict):
            return
        for key in (
            "path", "file", "file_path", "filePath", "target_file", "targetFile",
            "filename", "paths", "files",
        ):
            value = args.get(key)
            if isinstance(value, str) and value.strip():
                text = value.strip()
                if text not in files:
                    files.append(text)
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, str) and item.strip():
                        text = item.strip()
                        if text not in files:
                            files.append(text)
        for key in ("command", "shell_command", "cmd", "command_line"):
            value = args.get(key)
            if isinstance(value, str) and value.strip() and not command:
                command = value.strip()
        for key in ("tags", "labels"):
            value = args.get(key)
            if isinstance(value, str) and value.strip() and value.strip() not in tags:
                tags.append(value.strip())
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, str) and item.strip() and item.strip() not in tags:
                        tags.append(item.strip())

    for call in tool_candidates:
        scan_tool(call)
    return {
        "files": files,
        "command": command,
        "tags": tags,
        "tool": tool_name,
        "session_id": session_id or None,
    }


def _build_context_data(
    project_start: Optional[str] = None,
    session_id: Optional[str] = None,
) -> Tuple[Dict[str, str], int, int, str, List[str]]:
    _require_supported_python()
    project = project_identity(project_start)
    allowed_project_ids = set(project_ids(project_start))
    store = _read_store(store_path())
    muted_ids = _muted_rule_ids(session_id)
    active = [
        rule
        for rule in store["rules"]
        if rule["status"] == "on"
        and _rule_applies_to_project(rule, allowed_project_ids)
        and rule.get("id") not in muted_ids
    ]
    selected_records = _select_resident_records(
        store, allowed_project_ids, muted_ids
    )
    if not active and not selected_records:
        return project, 0, 0, CAPTURE_GUIDANCE, []
    if not selected_records:
        return project, 0, len(active), "", []
    text = "\n".join(
        _resident_context_lines(project, selected_records, len(active))
    )
    return (
        project,
        len(selected_records),
        len(active),
        text,
        [rule["id"] for rule in selected_records],
    )


def build_context(
    project_start: Optional[str] = None,
    session_id: Optional[str] = None,
) -> Tuple[Dict[str, str], int, int, str]:
    project, loaded, active, context, _ids = _build_context_data(
        project_start, session_id
    )
    return project, loaded, active, context


def context_summary(
    project_start: Optional[str] = None,
    session_id: Optional[str] = None,
) -> Dict[str, Any]:
    project, loaded, active, context, ids = _build_context_data(
        project_start, session_id
    )
    return {
        "project": project,
        "loaded_count": loaded,
        "active_count": active,
        "context": context,
        "resident_ids": ids,
    }


def _count_rules(rules: List[Dict[str, Any]]) -> Dict[str, int]:
    counts = {status: 0 for status in STATUSES}
    for rule in rules:
        counts[rule["status"]] += 1
    return counts


def _session_start_summary(
    active_count: int, resident_count: Optional[int] = None
) -> Dict[str, int]:
    loaded = (
        min(active_count, MAX_RESIDENT_RULES)
        if resident_count is None
        else resident_count
    )
    return {
        "loaded_count": loaded,
        "active_count": active_count,
        "not_loaded_count": active_count - loaded,
    }


def status_summary(project_start: Optional[str] = None) -> Dict[str, Any]:
    root = _project_root(project_start)
    project = project_identity(str(root))
    path, source = _store_location()
    store = _read_store(path)
    legacy_entries: List[Dict[str, Any]] = []
    if source == "default":
        legacy_entries = [
            {
                "path": entry["path"],
                "source": entry["source"],
                "valid": bool(entry.get("valid")),
            }
            for entry in _legacy_store_state(path)["entries"]
        ]
    allowed_project_ids = set(_project_ids_for_root(root))
    project_rules = [
        rule
        for rule in store["rules"]
        if _rule_applies_to_project(rule, allowed_project_ids)
    ]
    counts = _count_rules(project_rules)
    scopes = {
        scope: sum(1 for rule in project_rules if _rule_scope(rule) == scope)
        for scope in SCOPES
    }
    muted_ids = _muted_rule_ids()
    resident_count = len(
        _select_resident_records(store, allowed_project_ids, muted_ids)
    )
    return {
        "project": {
            "id": project["id"],
            "name": project["name"],
            "path": str(root),
        },
        "store": {
            "path": str(path),
            "source": source,
            "exists": path.exists(),
            "legacy": legacy_entries,
        },
        "counts": counts,
        "scopes": scopes,
        "total": len(project_rules),
        "session_start": _session_start_summary(counts["on"], resident_count),
    }


def _directory_writable(directory: Path) -> bool:
    """Probe real write access with a temporary file (os.access is weak on Windows)."""
    probe: Optional[Path] = None
    try:
        fd, name = tempfile.mkstemp(
            prefix=".pressure-repair-write-test.", dir=str(directory)
        )
        probe = Path(name)
        os.close(fd)
        return True
    except OSError:
        return False
    finally:
        if probe is not None:
            try:
                probe.unlink()
            except OSError:
                pass


def _python_support_status() -> Tuple[str, str]:
    version = (
        int(sys.version_info.major),
        int(sys.version_info.minor),
    )
    rendered = f"{version[0]}.{version[1]}"
    if version < MIN_PYTHON_VERSION:
        return (
            "fail",
            f"Python {rendered} is below the minimum supported version 3.12 "
            f"(supported range: Python {PYTHON_VERSION_RANGE}).",
        )
    if version > MAX_TESTED_PYTHON_VERSION:
        return (
            "warn",
            f"Python {rendered} is not yet supported or tested "
            f"(supported range: Python {PYTHON_VERSION_RANGE}).",
        )
    return (
        "pass",
        f"Python {rendered} at {sys.executable}; "
        f"supported range: Python {PYTHON_VERSION_RANGE}.",
    )


def doctor_report(project_start: Optional[str] = None) -> Dict[str, Any]:
    root = _project_root(project_start)
    project = project_identity(str(root))
    path, source = _store_location()
    checks: List[Dict[str, str]] = []

    def add_check(name: str, status: str, detail: str) -> None:
        checks.append({"name": name, "status": status, "detail": detail})

    runtime_status, runtime_detail = _python_support_status()
    add_check("python_runtime", runtime_status, runtime_detail)
    if root.exists():
        add_check("project_path", "pass", f"Project root: {root}")
    else:
        add_check("project_path", "fail", f"Project path does not exist: {root}")

    store_exists = path.exists()
    store_valid = False
    raw_loaded = False
    raw_has_version = False
    store_version: Any = None
    store_error = ""
    counts = {status: 0 for status in STATUSES}

    if store_exists:
        try:
            raw = json.loads(
                path.read_text(encoding="utf-8-sig"),
                parse_constant=_reject_json_constant,
            )
            if isinstance(raw, dict):
                raw_loaded = True
                raw_has_version = "version" in raw
                store_version = raw.get("version")
        except (OSError, ValueError, RuleError):
            raw_loaded = False
            raw_has_version = False
            store_version = None
    version_is_supported = (
        isinstance(store_version, int)
        and not isinstance(store_version, bool)
        and store_version == STORE_VERSION
    )

    try:
        store = _read_store(path)
        store_valid = True
    except (RuleError, OSError, ValueError) as exc:
        store = None
        store_error = str(exc)

    if store_valid:
        allowed_project_ids = set(_project_ids_for_root(root))
        project_rules = [
            rule
            for rule in store["rules"]
            if _rule_applies_to_project(rule, allowed_project_ids)
        ]
        counts = _count_rules(project_rules)
        if store_exists:
            add_check("rule_store", "pass", f"Readable: {path} ({source}).")
            if version_is_supported:
                add_check("rule_store_version", "pass", "Schema version 1.")
            elif not raw_has_version:
                add_check(
                    "rule_store_version",
                    "warn",
                    "No explicit version field; version 1 is assumed.",
                )
            else:
                rendered = str(store_version)
                if len(rendered) > 40:
                    rendered = rendered[:40] + "..."
                add_check(
                    "rule_store_version",
                    "fail",
                    f"Unsupported schema version {rendered!r}; doctor did not modify the store.",
                )
        else:
            add_check(
                "rule_store",
                "pass",
                f"No store yet; the first approved rule will create {path} ({source}).",
            )
            add_check(
                "rule_store_version",
                "pass",
                "Not created yet; new stores use schema version 1.",
            )
    else:
        add_check("rule_store", "fail", store_error)
        if store_exists:
            if raw_loaded and version_is_supported:
                add_check("rule_store_version", "pass", "Schema version 1.")
            elif raw_loaded and not raw_has_version:
                add_check(
                    "rule_store_version",
                    "warn",
                    "No explicit version field; version 1 is assumed.",
                )
            elif raw_loaded:
                rendered = str(store_version)
                if len(rendered) > 40:
                    rendered = rendered[:40] + "..."
                add_check(
                    "rule_store_version",
                    "fail",
                    f"Unsupported schema version {rendered!r}; doctor did not modify the store.",
                )
            else:
                add_check(
                    "rule_store_version",
                    "fail",
                    "Could not determine a supported schema version; doctor did not modify the store.",
                )
        else:
            add_check(
                "rule_store_version",
                "fail",
                "Rule store could not be read; doctor did not modify the store.",
            )
        add_check(
            "rule_store_write",
            "fail",
            "Write access was not tested because the rule store could not be read.",
        )

    if store_valid:
        parent = path.parent
        while not parent.exists() and parent != parent.parent:
            parent = parent.parent
        if _directory_writable(parent):
            add_check("rule_store_write", "pass", f"Writable location: {parent}")
        else:
            add_check(
                "rule_store_write",
                "warn",
                f"Could not confirm write access for {parent}",
            )

    if source == "default":
        legacy_state = _legacy_store_state(path)
        legacy_status = legacy_state["status"]
        if legacy_status != "none":
            paths_text = ", ".join(
                f"{entry['path']} ({entry['source']})"
                for entry in legacy_state["entries"]
            )
            if legacy_status == "migratable":
                add_check(
                    "legacy_rule_store",
                    "warn",
                    f"Legacy rule store found at {paths_text}; it will be copied once "
                    f"to {path} on the next rule operation.",
                )
            elif legacy_status == "home_exists":
                add_check(
                    "legacy_rule_store",
                    "warn",
                    f"Legacy rule store found at {paths_text}; the home store at {path} "
                    "already exists and was not overwritten.",
                )
            elif legacy_status == "conflict":
                add_check(
                    "legacy_rule_store",
                    "warn",
                    f"Multiple legacy rule stores differ ({paths_text}); none was copied "
                    "automatically. Merge them or set PRESSURE_REPAIR_RULES_FILE explicitly.",
                )
            else:
                errors_text = "; ".join(
                    f"{entry['path']}: {entry.get('error', 'unreadable')}"
                    for entry in legacy_state["entries"]
                    if not entry.get("valid")
                )
                add_check(
                    "legacy_rule_store",
                    "warn",
                    f"Legacy rule store found but not migrated: {errors_text}",
                )

    host_roots = [
        key
        for key in ("PLUGIN_ROOT", "CLAUDE_PLUGIN_ROOT", "CODEBUDDY_PLUGIN_ROOT")
        if os.environ.get(key)
    ]
    if host_roots:
        add_check(
            "hook_environment",
            "pass",
            f"Host plugin environment detected ({', '.join(host_roots)}).",
        )
    else:
        add_check(
            "hook_environment",
            "warn",
            "No host plugin root variable detected; start a new host session to verify automatic hook execution.",
        )

    if store_valid:
        resident_count = len(
            _select_resident_records(
                store,
                set(_project_ids_for_root(root)),
                _muted_rule_ids(),
            )
        )
        session_start = _session_start_summary(counts["on"], resident_count)
        if counts["on"]:
            add_check(
                "session_start_context",
                "pass",
                (
                    f"{session_start['loaded_count']} of {counts['on']} active rule(s) "
                    "will be injected as resident slots for this project "
                    f"(max {MAX_RESIDENT_RULES}; up to {MAX_DYNAMIC_RULES} more are "
                    "retrieved per task when relevant)."
                ),
            )
        else:
            add_check(
                "session_start_context",
                "pass",
                (
                    "No active approved rules for this project yet; session-start "
                    "injection will be empty until one is approved."
                ),
            )
    else:
        session_start = _session_start_summary(0)
        add_check(
            "session_start_context",
            "fail",
            "Session-start context is unavailable because the rule store could not be read.",
        )

    summary = {
        status: sum(1 for check in checks if check["status"] == status)
        for status in ("pass", "warn", "fail")
    }
    return {
        "ok": summary["fail"] == 0,
        "python": {
            "version": sys.version.split()[0],
            "executable": sys.executable,
        },
        "project": {
            "id": project["id"],
            "name": project["name"],
            "path": str(root),
            "exists": root.exists(),
        },
        "store": {
            "path": str(path),
            "source": source,
            "exists": store_exists,
            "version": store_version
            if store_valid or (store_exists and raw_loaded and version_is_supported)
            else None,
        },
        "counts": counts,
        "total": sum(counts.values()),
        "session_start": session_start,
        "checks": checks,
        "summary": summary,
    }


def hook_session_start() -> int:
    context = ""
    try:
        payload = _read_hook_payload()
        cwd = payload.get("cwd")
        if not isinstance(cwd, str) or not cwd.strip():
            cwd = os.getcwd()
        ctx = _payload_context(payload)
        _, _, _, context, rule_ids = _build_context_data(cwd, ctx["session_id"])
        log_injection_fingerprint(rule_ids)
    except Exception as exc:
        print(f"[pressure-repair] {type(exc).__name__}: {exc}", file=sys.stderr)
        context = ""
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "SessionStart",
                    "additionalContext": context,
                }
            },
            ensure_ascii=False,
        )
    )
    return 0


def _record_active_triggers(rule_ids: List[str]) -> int:
    """Increment evidence for active rules actually surfaced on a rework prompt.

    Suggested candidates are counted in `suggest_candidate`; active rules are
    counted here from the injection/relevance path, independent of candidate
    extraction and of any dismissed or unrelated rules in the store.
    """
    wanted = {str(rule_id) for rule_id in rule_ids if rule_id}
    if not wanted:
        return 0
    path = store_path()
    changed = 0
    with _store_lock(path):
        store = _read_store(path)
        now = _utc_now()
        for rule in store["rules"]:
            if rule.get("id") in wanted and rule.get("status") == "on":
                seen_count = _seen_count(rule.get("seen_count"))
                reinforce_count = _rule_reinforce_count(rule)
                hits = _rule_hits(rule)
                rule["seen_count"] = seen_count + 1
                rule["reinforce_count"] = reinforce_count + 1
                rule["updated_at"] = now
                rule["last_triggered_at"] = now
                changed += 1
        if changed:
            _write_store(path, store)
    return changed


def prompt_hook_context(
    prompt: str,
    project_start: Optional[str] = None,
    *,
    files: Any = None,
    command: str = "",
    tags: Any = None,
    tool: str = "",
    session_id: Optional[str] = None,
    context: Optional[Dict[str, Any]] = None,
) -> str:
    _require_supported_python()
    if isinstance(context, dict):
        files = context.get(
            "files", context.get("file_paths", context.get("changed_files", files))
        )
        command = (
            context.get(
                "command", context.get("shell_command", context.get("cmd", command))
            )
            or ""
        )
        tags = context.get("tags", context.get("labels", tags))
        tool = context.get("tool", context.get("tool_name", tool)) or ""
        session_id = context.get("session_id", context.get("sessionId", session_id))
        project_start = context.get("project", project_start) or context.get(
            "cwd", project_start
        )
    file_list = _normalize_context_files(files)
    tag_list = _normalize_context_tags(tags)
    command_text = command if isinstance(command, str) else ""
    tool_text = tool if isinstance(tool, str) else ""
    cwd = project_start or os.getcwd()
    normalized = _normalize_text(prompt)
    mute_cmd = _parse_mute_command(normalized or prompt or "")
    if mute_cmd:
        action, mute_id, once = mute_cmd
        raw_session = (
            _trim_source_whitespace(session_id) if isinstance(session_id, str) else ""
        )
        try:
            if action == "mute":
                result = mute_rule_once(
                    mute_id, cwd, session_id=raw_session or None, once=once
                )
                if once:
                    return f'Pressure Repair: muted {mute_id} for session "{result["session"]}".'
                return f"Pressure Repair: muted {mute_id} globally (all sessions)."
            if once and not raw_session:
                return (
                    f"Pressure Repair: cannot unmute {mute_id} once without a session id; "
                    f"run `unmute {mute_id}` to clear all sessions."
                )
            result = unmute_rule(
                mute_id, cwd, session_id=(raw_session if once else None)
            )
            if result.get("still_muted_globally"):
                if result["action"] == "unchanged":
                    return (
                        f"Pressure Repair: {mute_id} is still muted globally "
                        f"(not session-muted in this session). Run `unmute {mute_id}` "
                        "without 'once' to clear the global mute."
                    )
                return (
                    f'Pressure Repair: unmuted {mute_id} for session "{result["session"]}", '
                    f"but it is still muted globally. Run `unmute {mute_id}` to clear the global mute."
                )
            if result["action"] == "unchanged":
                return f"Pressure Repair: {mute_id} is not currently muted."
            if once:
                return f'Pressure Repair: unmuted {mute_id} for session "{result["session"]}".'
            return f"Pressure Repair: unmuted {mute_id} across all sessions."
        except RuleError as exc:
            return f"Pressure Repair: could not {action} {mute_id}: {exc}"
    if not normalized and not file_list and not command_text and not tag_list and not tool_text:
        return ""
    project = project_identity(cwd)
    has_rework = bool(normalized and _REWORK_SIGNAL_RE.search(normalized))
    candidate = None
    candidate_capped = False
    candidate_text = extract_candidate_rule(prompt) if has_rework else ""
    if candidate_text:
        outcome = suggest_candidate(candidate_text, cwd)
        if outcome["action"] in ("created", "updated"):
            candidate = outcome["rule"]
        elif outcome["action"] == "capped":
            candidate_capped = True
    decision = retrieve_injection(
        cwd,
        prompt or "",
        files=file_list,
        command=command_text,
        tags=tag_list,
        tool=tool_text,
        session_id=session_id,
        record=True,
        log=True,
        record_scope="dynamic",
        log_scope="dynamic",
    )
    relevant = decision["dynamic"]
    matched_resident = decision.get("matched_resident", [])
    if not has_rework:
        if not relevant:
            return ""
        lines = [
            f'Pressure Repair retrieved rules for project "{project["name"]}". '
            "The current user instruction always overrides stored rules.",
            INJECTION_HEADER_ZH,
            "Relevant approved rules:",
        ]
        for rule in relevant:
            lines.append(f"- {_format_rule(rule)}")
        lines.append(
            "If a stored rule conflicts with the current user instruction, you MUST explicitly "
            "disclose the conflict and ask whether to disable the old rule."
        )
        return "\n".join(lines)
    trigger_ids = [rule["id"] for rule in relevant] + [
        rule["id"] for rule in matched_resident
    ]
    if trigger_ids:
        _record_active_triggers(trigger_ids)
    if not candidate and not relevant and not candidate_capped:
        if (
            matched_resident
            or candidate_text
            or _is_question_only_prompt(prompt)
            or _is_pure_one_off_prompt(prompt)
        ):
            return ""
        return CAPTURE_GUIDANCE
    lines = [
        f'Pressure Repair rework prompt detected for project "{project["name"]}". '
        "The current user instruction always overrides stored rules.",
        INJECTION_HEADER_ZH,
    ]
    if relevant:
        lines.append("Relevant approved rules:")
        for rule in relevant:
            lines.append(f"- {_format_rule(rule)}")
        lines.append(
            "If a stored rule conflicts with the current user instruction, you MUST explicitly "
            "disclose the conflict and ask whether to disable the old rule."
        )
    if candidate is not None:
        lines.append("Candidate rule for user approval (status: suggested; NOT active):")
        lines.append(f"- {_format_rule(candidate)} [id: {candidate['id']}]")
        lines.append(
            "Do not treat this candidate as active or interrupt the current repair for it. "
            "After completing the repair, ask once whether the user wants to approve or dismiss it; "
            "if the wording needs changes or needs a when condition, use "
            "`repair_rules.py approve <id> --when ... --then ...` or dismiss it."
        )
    if candidate_capped:
        lines.append(
            f"Candidate rule queue is full ({MAX_SUGGESTED_RULES}/{MAX_SUGGESTED_RULES}). "
            "Tell the user to approve or dismiss existing candidates before saving new ones."
        )
    return "\n".join(lines)


def hook_user_prompt() -> int:
    try:
        payload = _read_hook_payload()
        prompt = _hook_prompt(payload)
        ctx = _payload_context(payload)
        if (
            not prompt
            and not ctx["files"]
            and not ctx["command"]
            and not ctx["tags"]
            and not ctx["tool"]
        ):
            return 0
        cwd = payload.get("cwd")
        if not isinstance(cwd, str) or not cwd.strip():
            cwd = os.getcwd()
        context = prompt_hook_context(
            prompt,
            cwd,
            files=ctx["files"],
            command=ctx["command"],
            tags=ctx["tags"],
            tool=ctx["tool"],
            session_id=ctx["session_id"],
        )
        if not context:
            return 0
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "UserPromptSubmit",
                        "additionalContext": context,
                    }
                },
                ensure_ascii=False,
            )
        )
    except Exception as exc:
        print(f"[pressure-repair] {type(exc).__name__}: {exc}", file=sys.stderr)
    return 0


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, OSError):
            pass
    try:
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError, ValueError):
        pass


# --- sync: project approved rules into managed blocks ----------------------

_SYNC_REDACTIONS = (
    (
        "private-key",
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"
            r"(?:[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----|[\s\S]*)"
        ),
        "[REDACTED:PRIVATE_KEY]",
    ),
    (
        "github-token",
        re.compile(
            r"(?<![A-Za-z0-9_])(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})(?![A-Za-z0-9_])"
        ),
        "[REDACTED:GITHUB_TOKEN]",
    ),
    (
        "api-key",
        re.compile(r"(?<![A-Za-z0-9_-])sk-[A-Za-z0-9_-]{16,}"),
        "[REDACTED:API_KEY]",
    ),
    (
        "aws-key",
        re.compile(r"(?<![A-Za-z0-9_])AKIA[0-9A-Z]{16}(?![A-Za-z0-9_])"),
        "[REDACTED:AWS_KEY]",
    ),
    (
        "jwt",
        re.compile(
            r"(?<![A-Za-z0-9_])eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}(?![A-Za-z0-9_])"
        ),
        "[REDACTED:JWT]",
    ),
    (
        "slack-token",
        re.compile(
            r"(?<![A-Za-z0-9_])(?:xox[baprs]-[A-Za-z0-9-]{10,}|xapp-[A-Za-z0-9-]{10,})(?![A-Za-z0-9_])"
        ),
        "[REDACTED:SLACK_TOKEN]",
    ),
    (
        "email",
        re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
        "[REDACTED:EMAIL]",
    ),
    (
        "home-path",
        re.compile(
            r"(?:[A-Za-z]:[\\/][Uu][Ss][Ee][Rr][Ss][\\/][^\\/ \t\r\n\f\v]+"
            r"|/home/[^/ \t\r\n\f\v]+|/Users/[^/ \t\r\n\f\v]+|(?<![A-Za-z0-9_])/root(?=/|[ \t\r\n\f\v]|$))"
        ),
        "[REDACTED:HOME_PATH]",
    ),
    (
        "ipv4",
        re.compile(r"(?<![0-9.])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?![0-9.])"),
        "[REDACTED:IPV4]",
    ),
)


def _glob_match(pattern: str, path: str) -> bool:
    """Match a normalized path against a simple glob (``**``, ``*``, ``?``)."""
    normalized_pattern = str(pattern).replace("\\", "/")
    normalized_path = str(path).replace("\\", "/")
    parts: List[str] = []
    index = 0
    while index < len(normalized_pattern):
        char = normalized_pattern[index]
        if char == "*":
            if index + 1 < len(normalized_pattern) and normalized_pattern[index + 1] == "*":
                if (
                    index + 2 < len(normalized_pattern)
                    and normalized_pattern[index + 2] == "/"
                ):
                    parts.append("(?:[\\s\\S]*/)?")
                    index += 3
                    continue
                parts.append("[\\s\\S]*")
                index += 2
                continue
            parts.append("[^/]*")
        elif char == "?":
            parts.append("[^/]")
        else:
            parts.append(re.escape(char))
        index += 1
    return re.match("".join(parts) + r"\Z", normalized_path) is not None


def _redact_sync_text(text: str) -> str:
    """Apply redactions without collecting warnings (for display-only diff)."""
    result = text
    for _kind, pattern, placeholder in _SYNC_REDACTIONS:
        result = pattern.sub(placeholder, result)
    return result


def _sanitize_sync_text(
    text: str, rule_id: str, field: str, warnings: List[Dict[str, str]]
) -> str:
    """Redact credentials and privacy data; never echo the matched plaintext."""
    result = text
    for kind, pattern, placeholder in _SYNC_REDACTIONS:
        def _replace(_match: Any, kind: str = kind, placeholder: str = placeholder) -> str:
            warnings.append(
                {
                    "rule_id": rule_id,
                    "field": field,
                    "kind": kind,
                    "placeholder": placeholder,
                }
            )
            return placeholder

        result = pattern.sub(_replace, result)
    return result


def _collapse_sync_field(text: str) -> str:
    collapsed = re.sub(r"(?:\r\n|\r|\n)+", " ", text)
    return _trim_source_whitespace(collapsed)


def _render_sync_body(rules: List[Dict[str, Any]]) -> Tuple[str, List[Dict[str, str]]]:
    warnings: List[Dict[str, str]] = []
    lines = [SYNC_BODY_HEADER]
    if rules:
        lines.append("")
    for rule in rules:
        rule_id = str(rule.get("id", ""))
        when = _sanitize_sync_text(
            _collapse_sync_field(str(rule.get("when", ""))), rule_id, "when", warnings
        )
        then = _sanitize_sync_text(
            _collapse_sync_field(str(rule.get("then", ""))), rule_id, "then", warnings
        )
        lines.append(f"- When {when}: {then}" if when else f"- {then}")
    body = "\n".join(lines) + "\n"
    body = re.sub(r"[\ud800-\udfff]", "\ufffd", body)
    deduped: List[Dict[str, str]] = []
    seen = set()
    for item in warnings:
        key = (item["rule_id"], item["field"], item["kind"])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
    return body, deduped


def _render_sync_block(body: str, count: int, sha: str, newline: str) -> str:
    start = f"<!-- pressure-repair:start count={count} sha256={sha} -->"
    body_lines = body.rstrip("\n").split("\n") if body.strip() else []
    return newline.join([start] + body_lines + [SYNC_END_MARKER]) + newline


def _split_lines_keepends(text: str) -> List[str]:
    lines: List[str] = []
    start = 0
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char == "\n":
            lines.append(text[start:index + 1])
            start = index + 1
        elif char == "\r":
            if index + 1 < length and text[index + 1] == "\n":
                index += 1
            lines.append(text[start:index + 1])
            start = index + 1
        index += 1
    if start < length:
        lines.append(text[start:])
    return lines


def _strip_line_ending(line: str) -> str:
    if line.endswith("\r\n"):
        return line[:-2]
    if line.endswith("\n") or line.endswith("\r"):
        return line[:-1]
    return line


def _split_lines(text: str) -> List[str]:
    return [_strip_line_ending(line) for line in _split_lines_keepends(text)]


def _is_marker_line(line: str, prefix: str) -> bool:
    trimmed = _trim_source_whitespace(line)
    return trimmed.lstrip("\ufeff").startswith(prefix)


def _parse_sync_block(text: str) -> Dict[str, Any]:
    lines = _split_lines(text)
    starts = [
        i for i, line in enumerate(lines)
        if _is_marker_line(line, SYNC_START_PREFIX)
    ]
    ends = [
        i for i, line in enumerate(lines)
        if _is_marker_line(line, "<!-- pressure-repair:end")
    ]
    if not starts and not ends:
        return {"status": "none"}
    if len(starts) > 1:
        return {
            "status": "corrupt",
            "line": starts[1] + 1,
            "message": f"duplicate start marker at line {starts[1] + 1}",
        }
    if starts and not ends:
        return {
            "status": "corrupt",
            "line": starts[0] + 1,
            "message": f"start marker at line {starts[0] + 1} has no matching end marker",
        }
    if ends and not starts:
        return {
            "status": "corrupt",
            "line": ends[0] + 1,
            "message": f"end marker at line {ends[0] + 1} has no matching start marker",
        }
    if len(ends) > 1:
        return {
            "status": "corrupt",
            "line": ends[1] + 1,
            "message": f"duplicate end marker at line {ends[1] + 1}",
        }
    start_idx, end_idx = starts[0], ends[0]
    if end_idx < start_idx:
        return {
            "status": "corrupt",
            "line": end_idx + 1,
            "message": (
                f"end marker at line {end_idx + 1} appears before start marker at line {start_idx + 1}"
            ),
        }
    start_text = _trim_source_whitespace(lines[start_idx])
    match = SYNC_START_RE.match(start_text)
    if not match:
        return {
            "status": "corrupt",
            "line": start_idx + 1,
            "message": f"malformed start marker at line {start_idx + 1}",
        }
    try:
        count = int(match.group(1))
    except ValueError:
        return {
            "status": "corrupt",
            "line": start_idx + 1,
            "message": f"malformed start marker at line {start_idx + 1}",
        }
    if count > SYNC_MAX_COUNT:
        return {
            "status": "corrupt",
            "line": start_idx + 1,
            "message": f"malformed start marker at line {start_idx + 1}",
        }
    if _trim_source_whitespace(lines[end_idx]) != SYNC_END_MARKER:
        return {
            "status": "corrupt",
            "line": end_idx + 1,
            "message": f"malformed end marker at line {end_idx + 1}",
        }
    body_lines = lines[start_idx + 1:end_idx]
    body = "\n".join(body_lines) + ("\n" if body_lines else "")
    return {
        "status": "ok",
        "start": start_idx,
        "end": end_idx,
        "count": count,
        "sha256": match.group(2),
        "body": body,
    }


def _sync_newline_style(text: str) -> str:
    if "\r\n" in text:
        return "\r\n"
    if "\n" in text:
        return "\n"
    if "\r" in text:
        return "\r"
    return "\n"


def _apply_sync_block(
    existing: Optional[str], body: str, count: int, sha: str
) -> Tuple[str, str]:
    """Return (new_text, status); status is created/appended/replaced/unchanged."""
    if existing is None:
        return _render_sync_block(body, count, sha, "\n"), "created"
    newline = _sync_newline_style(existing)
    parsed = _parse_sync_block(existing)
    if parsed["status"] == "corrupt":
        raise RuleError(parsed["message"])
    block_text = _render_sync_block(body, count, sha, newline)
    if parsed["status"] == "ok":
        if (
            parsed["body"] == body
            and parsed["sha256"] == sha
            and parsed["count"] == count
        ):
            return existing, "unchanged"
        lines = _split_lines_keepends(existing)
        new_text = (
            "".join(lines[:parsed["start"]])
            + block_text
            + "".join(lines[parsed["end"] + 1:])
        )
        return new_text, "replaced"
    if _trim_source_whitespace(existing):
        base = existing
        if not (base.endswith("\n") or base.endswith("\r")):
            base += newline
        if not base.endswith(newline + newline):
            base += newline
        return base + block_text, "appended"
    return block_text, "appended"


def _simple_sync_diff(old_text: str, new_text: str) -> str:
    old_lines = _split_lines(_redact_sync_text(old_text))
    new_lines = _split_lines(_redact_sync_text(new_text))
    prefix = 0
    while (
        prefix < len(old_lines)
        and prefix < len(new_lines)
        and old_lines[prefix] == new_lines[prefix]
    ):
        prefix += 1
    suffix = 0
    while (
        suffix < len(old_lines) - prefix
        and suffix < len(new_lines) - prefix
        and old_lines[len(old_lines) - 1 - suffix] == new_lines[len(new_lines) - 1 - suffix]
    ):
        suffix += 1
    lines: List[str] = []
    for line in old_lines[prefix:len(old_lines) - suffix]:
        lines.append("-" + line)
    for line in new_lines[prefix:len(new_lines) - suffix]:
        lines.append("+" + line)
    return "\n".join(lines)


_ISO_TIMESTAMP_RE = re.compile(
    r"^([0-9]{4})-([0-9]{2})-([0-9]{2})[T ]"
    r"([0-9]{2}):([0-9]{2}):([0-9]{2})"
    r"(?:\.([0-9]+))?(Z|[+-][0-9]{2}:?[0-9]{2})?$"
)


def _parse_iso_timestamp_ms(value: Any) -> Optional[int]:
    if not isinstance(value, str):
        return None
    text = _trim_source_whitespace(value)
    match = _ISO_TIMESTAMP_RE.match(text)
    if not match:
        return None
    year, month, day, hour, minute, second = (int(match.group(i)) for i in range(1, 7))
    try:
        base = _dt.datetime(year, month, day, hour, minute, second, tzinfo=_dt.timezone.utc)
    except ValueError:
        return None
    fraction = match.group(7) or ""
    millis = int((fraction + "000")[:3]) if fraction else 0
    zone = match.group(8)
    offset_minutes = 0
    if zone and zone != "Z":
        sign = 1 if zone[0] == "+" else -1
        digits = zone[1:].replace(":", "")
        offset_hours, offset_mins = int(digits[:2]), int(digits[2:])
        if offset_hours > 23 or offset_mins > 59:
            return None
        offset_minutes = sign * (offset_hours * 60 + offset_mins)
    epoch = _dt.datetime(1970, 1, 1, tzinfo=_dt.timezone.utc)
    seconds = int((base - epoch).total_seconds()) - offset_minutes * 60
    return seconds * 1000 + millis


def _rule_sort_timestamp_ms(rule: Dict[str, Any]) -> int:
    last = _parse_iso_timestamp_ms(_rule_last_triggered_at(rule))
    if last is not None:
        return last
    updated = _parse_iso_timestamp_ms(rule.get("updated_at"))
    if updated is not None:
        return updated
    return _MIN_SYNC_TIMESTAMP_MS


def _read_store_for_sync() -> Dict[str, Any]:
    path, _source = _store_location()
    return _read_store(path)


def select_sync_rules(
    project_start: Optional[str] = None,
    project_only: bool = False,
    tags: Optional[List[str]] = None,
    files: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Pick the approved rules to project into a managed block (cap 5)."""
    _require_supported_python()
    root = _project_root(project_start)
    allowed_project_ids = set(_project_ids_for_root(root))
    store = _read_store_for_sync()
    rules = store["rules"]
    tag_set = _canonical_tags(tags or [])
    file_list = _normalize_context_files(files)

    def is_hit(rule: Dict[str, Any]) -> bool:
        if _tag_hit_count(_rule_tags(rule), tag_set) > 0:
            return True
        if _match_file_globs(_rule_file_globs(rule), file_list, root) > 0:
            return True
        return False

    applicable: List[Dict[str, Any]] = []
    for rule in rules:
        if rule.get("status") != "on":
            continue
        scope = _rule_scope(rule)
        if scope == "global":
            if project_only:
                continue
        elif rule.get("project_id") not in allowed_project_ids:
            continue
        applicable.append(rule)

    superseded = {
        supersedes
        for supersedes in (_rule_supersedes(rule) for rule in applicable)
        if supersedes
    }
    candidates = [rule for rule in applicable if rule.get("id") not in superseded]

    def sort_key(rule: Dict[str, Any]) -> Tuple[int, int, int, str]:
        return (
            1 if is_hit(rule) else 0,
            _seen_count(rule.get("seen_count")),
            _rule_sort_timestamp_ms(rule),
            str(rule.get("id", "")),
        )

    candidates.sort(key=sort_key, reverse=True)
    return candidates[:MAX_SYNC_RULES]


def _resolve_sync_targets(targets: Optional[List[str]]) -> List[Tuple[str, bool]]:
    if not targets:
        return [(name, False) for name in SYNC_TARGETS]
    resolved: List[Tuple[str, bool]] = []
    index_by_name: Dict[str, int] = {}
    for raw in targets:
        for part in str(raw).split(","):
            name = _trim_source_whitespace(part).replace("\\", "/")
            if not name:
                continue
            if name == "auto":
                for target in SYNC_TARGETS:
                    if target not in index_by_name:
                        index_by_name[target] = len(resolved)
                        resolved.append((target, False))
                continue
            if name not in SYNC_TARGETS:
                raise RuleError(f"Unsupported sync target: {_trim_source_whitespace(part)}")
            if name in index_by_name:
                existing_name, _explicit = resolved[index_by_name[name]]
                resolved[index_by_name[name]] = (existing_name, True)
            else:
                index_by_name[name] = len(resolved)
                resolved.append((name, True))
    if not resolved:
        return [(name, False) for name in SYNC_TARGETS]
    return resolved


def _remove_sync_tmp(tmp_path: Optional[Path]) -> None:
    if tmp_path is None:
        return
    try:
        os.chmod(tmp_path, 0o600)
    except OSError:
        pass
    try:
        tmp_path.unlink()
    except OSError:
        pass


def _prepare_sync_target(path: Path, text: str, bom: bool) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = (b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8")
    tmp_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(
            "wb",
            dir=str(path.parent),
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            mode = path.stat().st_mode & 0o777
        except OSError:
            mode = 0o644
        try:
            os.chmod(tmp_path, mode)
        except OSError:
            pass
        return tmp_path
    except Exception:
        _remove_sync_tmp(tmp_path)
        raise


def _write_raw_atomic(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(
            "wb",
            dir=str(path.parent),
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            mode = path.stat().st_mode & 0o777
        except OSError:
            mode = 0o644
        try:
            os.chmod(tmp_path, mode)
        except OSError:
            pass
        _replace_with_retry(tmp_path, path)
        _fsync_directory(path.parent)
    except Exception:
        _remove_sync_tmp(tmp_path)
        raise


def _write_sync_target(path: Path, text: str, bom: bool) -> None:
    payload = (b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8")
    _write_raw_atomic(path, payload)


def _restore_sync_target(path: Path, original_bytes: Optional[bytes]) -> None:
    if original_bytes is None:
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        try:
            path.unlink()
        except OSError:
            pass
        try:
            _fsync_directory(path.parent)
        except OSError:
            pass
        return
    _write_raw_atomic(path, original_bytes)


def _commit_sync_items(items: List[Tuple[Dict[str, Any], Dict[str, Any]]]) -> None:
    prepared: List[Dict[str, Any]] = []
    for item, _entry in items:
        path = Path(item["path"])
        try:
            tmp_path = _prepare_sync_target(path, item["new_text"], item["bom"])
        except Exception as exc:
            for prep in prepared:
                _remove_sync_tmp(prep["tmp"])
            raise RuleError(
                f"Sync target write failed for {item['target']}: {exc}"
            ) from exc
        prepared.append({"tmp": tmp_path, "path": path, "item": item})
    committed: List[Dict[str, Any]] = []
    try:
        for prep in prepared:
            try:
                _replace_with_retry(prep["tmp"], prep["path"])
                prep["tmp"] = None
                _fsync_directory(prep["path"].parent)
            except Exception as exc:
                raise RuleError(
                    f"Sync target write failed for {prep['item']['target']}: {exc}"
                ) from exc
            committed.append(prep)
    except Exception:
        for prep in prepared:
            if prep.get("tmp") is not None:
                _remove_sync_tmp(prep["tmp"])
        rollback_errors: List[str] = []
        for prep in reversed(committed):
            try:
                _restore_sync_target(
                    prep["path"], prep["item"].get("original_bytes")
                )
            except Exception as rollback_exc:
                rollback_errors.append(
                    f"{prep['item']['target']}: {rollback_exc}"
                )
        if rollback_errors:
            raise RuleError(
                "Sync target write failed and rollback was incomplete: "
                + "; ".join(rollback_errors)
            )
        raise


def _well_formed_text(value: Any) -> Any:
    """Replace lone surrogates so Python/JS sync JSON output matches."""
    if isinstance(value, str):
        return re.sub(r"[\ud800-\udfff]", "\ufffd", value)
    return value


def sync_project(
    project_start: Optional[str] = None,
    targets: Optional[List[str]] = None,
    dry_run: bool = False,
    project_only: bool = False,
    tags: Optional[List[str]] = None,
    files: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Project approved rules into managed blocks in CLAUDE.md / AGENTS.md /
    .cursorrules / .pressure-repair/RULES.md."""
    _require_supported_python()
    root = _project_root(project_start)
    project = project_identity(str(root))
    rules = select_sync_rules(
        project_start, project_only=project_only, tags=tags, files=files
    )
    body, warnings = _render_sync_body(rules)
    sha = hashlib.sha256(body.encode("utf-8")).hexdigest()[:8]
    count = len(rules)
    resolved = _resolve_sync_targets(targets)
    planned: List[Dict[str, Any]] = []
    for name, explicit in resolved:
        path = root / name
        exists = path.exists()
        if not exists and not explicit:
            planned.append({"target": name, "path": str(path), "status": "skipped"})
            continue
        existing: Optional[str] = None
        bom = False
        raw: Optional[bytes] = None
        if exists:
            try:
                raw = path.read_bytes()
            except OSError as exc:
                raise RuleError(f"Cannot read sync target {name}: {exc}") from exc
            bom = raw.startswith(b"\xef\xbb\xbf")
            try:
                existing = raw.decode("utf-8-sig")
            except UnicodeDecodeError as exc:
                raise RuleError(
                    f"Cannot read sync target {name}: invalid UTF-8"
                ) from exc
        try:
            new_text, status = _apply_sync_block(existing, body, count, sha)
        except RuleError as exc:
            raise RuleError(f"Corrupt managed block in {name}: {exc}") from exc
        planned.append(
            {
                "target": name,
                "path": str(path),
                "existing": existing,
                "original_bytes": raw,
                "new_text": new_text,
                "status": status,
                "bom": bom,
            }
        )
    results: List[Dict[str, Any]] = []
    write_items: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    for item in planned:
        entry: Dict[str, Any] = {
            "target": item["target"],
            "path": item["path"],
            "status": item["status"],
        }
        if "existing" not in item:
            results.append(entry)
            continue
        if dry_run:
            if item["status"] == "unchanged":
                entry["status"] = "unchanged"
            elif item["existing"] is None:
                entry["status"] = "would-create"
                entry["diff"] = _simple_sync_diff("", item["new_text"])
            else:
                entry["status"] = "would-write"
                entry["diff"] = _simple_sync_diff(item["existing"], item["new_text"])
            results.append(entry)
            continue
        if item["status"] != "unchanged":
            entry["status"] = "created" if item["existing"] is None else "written"
            write_items.append((item, entry))
        results.append(entry)
    if not dry_run and write_items:
        _commit_sync_items(write_items)
    return {
        "ok": True,
        "project": {"id": str(project["id"]), "name": project["name"], "path": str(root)},
        "dry_run": bool(dry_run),
        "project_only": bool(project_only),
        "count": count,
        "sha256": sha,
        "rules": [
            _well_formed_text(str(rule.get("id", ""))) for rule in rules
        ],
        "warnings": [
            {
                key: _well_formed_text(value)
                for key, value in warning.items()
            }
            for warning in warnings
        ],
        "targets": results,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Manage local, project/global-scoped, user-approved Pressure Repair rules."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    add = subparsers.add_parser("add", help="save an explicitly approved rule")
    add.add_argument("--when", default="", help="trigger situation for the rule")
    add.add_argument("--then", required=True, help="required rework action")
    add.add_argument(
        "--scope",
        choices=SCOPES,
        default=None,
        help="rule scope: project (default) or global",
    )
    add.add_argument(
        "--global",
        dest="scope",
        action="store_const",
        const="global",
        help="shorthand for --scope global",
    )
    add.add_argument("--project", default="", help="project path (default: current directory)")
    add.add_argument("--tag", action="append", default=None, help="rule tag (repeatable)")
    add.add_argument(
        "--file-glob",
        action="append",
        default=None,
        help="file glob the rule applies to (repeatable)",
    )
    add.add_argument(
        "--supersedes",
        default=None,
        help="rule id this rule supersedes (the old rule is not projected)",
    )
    add.add_argument(
        "--always",
        action="store_true",
        help="mark the rule as a red-line resident slot (max 2 project-scoped rules)",
    )

    listing = subparsers.add_parser("list", help="list saved rules")
    listing.add_argument("--project", default="", help="project path (default: current directory)")
    listing.add_argument("--all", action="store_true", help="show rules for every project")

    for name in ("disable", "enable"):
        command = subparsers.add_parser(name, help=f"{name} a saved rule by id")
        command.add_argument("rule_id", help="rule id from list")
        command.add_argument("--project", default="", help="project path (default: current directory)")

    for name in ("approve", "dismiss"):
        command = subparsers.add_parser(name, help=f"{name} a suggested rule by id")
        command.add_argument("rule_id", help="rule id from list")
        if name == "approve":
            command.add_argument(
                "--scope",
                choices=SCOPES,
                default=None,
                help="scope after approval: project (default) or global",
            )
            command.add_argument(
                "--global",
                dest="scope",
                action="store_const",
                const="global",
                help="shorthand for --scope global",
            )
            command.add_argument(
                "--when",
                default=None,
                help="override the candidate's trigger condition while approving",
            )
            command.add_argument(
                "--then",
                default=None,
                help="override the candidate's required action while approving",
            )
            command.add_argument(
                "--always",
                action="store_true",
                help="mark the approved rule as a resident red-line slot",
            )
        command.add_argument("--project", default="", help="project path (default: current directory)")

    delete = subparsers.add_parser("delete", help="delete a saved rule by id")
    delete.add_argument("rule_id", help="rule id from list")
    delete.add_argument("--project", default="", help="project path (default: current directory)")
    delete.add_argument(
        "--yes",
        action="store_true",
        help="confirm deletion after the user explicitly approved it",
    )

    context = subparsers.add_parser("context", help="show the session-start context")
    context.add_argument("--project", default="", help="project path (default: current directory)")
    context.add_argument("--session", default=None, help="session id for session mutes")

    retrieve = subparsers.add_parser(
        "retrieve",
        aliases=["inject"],
        help="compute hybrid injection (up to 2 resident + 3 dynamic rules) for a task context",
    )
    retrieve.add_argument("--project", default="", help="project path (default: current directory)")
    retrieve.add_argument("--prompt", default="", help="current user prompt / task text")
    retrieve.add_argument(
        "--file",
        action="append",
        default=None,
        help="current/open/changed file path (repeatable)",
    )
    retrieve.add_argument(
        "--command",
        dest="run_command",
        default="",
        help="shell command about to run",
    )
    retrieve.add_argument(
        "--tag",
        action="append",
        default=None,
        help="explicit task/tag hint (repeatable)",
    )
    retrieve.add_argument("--tool", default="", help="tool name or tool hint")
    retrieve.add_argument("--session", default=None, help="session id for session mutes")
    retrieve.add_argument(
        "--no-record",
        action="store_true",
        help="do not update hits evidence",
    )
    retrieve.add_argument(
        "--dry-run",
        action="store_true",
        help="do not update hits evidence or write an injection log line",
    )

    mute = subparsers.add_parser(
        "mute",
        help="one-click mute a rule for the current session: mute <rule-id> once",
    )
    mute.add_argument("rule_id", help="rule id from list")
    mute.add_argument(
        "duration",
        nargs="?",
        choices=("once",),
        default=None,
        help="mute duration (once requires --session; omit for all sessions)",
    )
    mute.add_argument(
        "--once",
        action="store_true",
        help="explicit one-session mute (same as positional once)",
    )
    mute.add_argument("--project", default="", help="project path (default: current directory)")
    mute.add_argument("--session", default=None, help="session id (required for once; omit for all sessions)")

    unmute = subparsers.add_parser(
        "unmute",
        help="clear a session mute for a rule",
    )
    unmute.add_argument("rule_id", help="rule id from list")
    unmute.add_argument("--project", default="", help="project path (default: current directory)")
    unmute.add_argument("--session", default=None, help="session id (omit to clear from all sessions)")

    status = subparsers.add_parser(
        "status",
        help="show current project and rule-store summary",
    )
    status.add_argument("--project", default="", help="project path (default: current directory)")

    doctor = subparsers.add_parser(
        "doctor",
        help="check Python, project path, rule store, and hook environment",
    )
    doctor.add_argument("--project", default="", help="project path (default: current directory)")

    sync = subparsers.add_parser(
        "sync",
        help=(
            "project approved rules into managed blocks in CLAUDE.md / AGENTS.md / "
            ".cursorrules / .pressure-repair/RULES.md"
        ),
    )
    sync.add_argument("--project", default="", help="project path (default: current directory)")
    sync.add_argument(
        "--target",
        action="append",
        default=None,
        help=(
            "target name (CLAUDE.md, AGENTS.md, .cursorrules, "
            ".pressure-repair/RULES.md, or auto); repeatable, comma-separated allowed"
        ),
    )
    sync.add_argument(
        "--dry-run",
        action="store_true",
        help="report the planned changes and diff without writing files",
    )
    sync.add_argument(
        "--project-only",
        action="store_true",
        help="project only project-scoped rules (exclude global rules)",
    )
    sync.add_argument(
        "--tag",
        action="append",
        default=None,
        help="context tag; rules with a matching tag take priority slots (repeatable)",
    )
    sync.add_argument(
        "--file",
        action="append",
        default=None,
        help="context file path; rules with matching file_globs take priority slots (repeatable)",
    )

    subparsers.add_parser("hook-session-start", help="emit Codex/Claude SessionStart JSON")
    subparsers.add_parser("hook-user-prompt", help="detect rework signals and emit prompt context")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    _configure_stdio()
    if (int(sys.version_info.major), int(sys.version_info.minor)) < MIN_PYTHON_VERSION:
        print(
            json.dumps(
                {"error": f"Python 3.12+ is required (minimum 3.12; {PYTHON_VERSION_RANGE} tested)."},
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 1
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "hook-session-start":
            return hook_session_start()
        if args.command == "hook-user-prompt":
            return hook_user_prompt()
        project = args.project or None
        if args.command == "add":
            result = add_rule(
                args.when,
                args.then,
                project,
                scope=args.scope,
                tags=args.tag,
                file_globs=args.file_glob,
                supersedes=args.supersedes,
                always=args.always,
            )
        elif args.command == "list":
            result = list_rules(project, show_all=args.all)
        elif args.command == "disable":
            result = change_status(args.rule_id, "off", project)
        elif args.command == "enable":
            result = change_status(args.rule_id, "on", project)
        elif args.command == "approve":
            result = approve_rule(
                args.rule_id,
                project,
                scope=args.scope,
                when=getattr(args, "when", None),
                then=getattr(args, "then", None),
                always=args.always,
            )
        elif args.command == "dismiss":
            result = dismiss_rule(args.rule_id, project)
        elif args.command == "delete":
            if not args.yes:
                raise RuleError(
                    "Deletion requires explicit confirmation; rerun with --yes after the user confirms."
                )
            result = delete_rule(args.rule_id, project)
        elif args.command == "context":
            result = context_summary(project, session_id=args.session)
        elif args.command in ("retrieve", "inject"):
            record = not args.dry_run and not args.no_record
            log = not args.dry_run
            result = retrieve_injection(
                project,
                args.prompt,
                files=args.file,
                command=args.run_command,
                tags=args.tag,
                tool=args.tool,
                session_id=args.session,
                record=record,
                log=log,
            )
        elif args.command == "mute":
            explicit_once = args.once or args.duration == "once"
            session = _trim_source_whitespace(args.session) if isinstance(args.session, str) else ""
            if explicit_once and not session:
                raise RuleError(
                    "One-session mute requires --session <id>; omit 'once' to mute all sessions explicitly."
                )
            if not explicit_once and session:
                raise RuleError(
                    "Passing --session requires 'once' (for example: mute <id> once --session <id>); "
                    "omit --session to mute all sessions explicitly."
                )
            result = mute_rule_once(
                args.rule_id,
                project,
                session_id=session or None,
                once=explicit_once,
            )
        elif args.command == "unmute":
            result = unmute_rule(
                args.rule_id,
                project,
                session_id=args.session,
            )
        elif args.command == "status":
            result = status_summary(project)
        elif args.command == "doctor":
            result = doctor_report(project)
        elif args.command == "sync":
            result = sync_project(
                project,
                targets=args.target,
                dry_run=args.dry_run,
                project_only=args.project_only,
                tags=args.tag,
                files=args.file,
            )
        else:
            raise RuleError(f"Unknown command: {args.command}")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if args.command == "doctor" and not result["ok"]:
            return 1
        return 0
    except RuleError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    except OSError as exc:
        prefix = (
            "Sync target operation failed"
            if args.command == "sync"
            else "Rule store operation failed"
        )
        print(
            json.dumps(
                {"error": f"{prefix}: {exc}"},
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
