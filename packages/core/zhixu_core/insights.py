from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone

from .records import Record, RecordKind

_ENGLISH_WORD = re.compile(r"[A-Za-z][A-Za-z0-9'-]{2,}")
_CHINESE_PHRASE = re.compile(r"[\u3400-\u9fff]{2,6}")
_ENGLISH_STOPWORDS = {
    "and",
    "are",
    "for",
    "from",
    "into",
    "review",
    "that",
    "the",
    "this",
    "with",
}
_CHINESE_STOPWORDS = {
    "一个",
    "今天",
    "他们",
    "可以",
    "已经",
    "我们",
    "没有",
    "自己",
    "这个",
    "进行",
}
_MAX_EXCERPT = 160


@dataclass(frozen=True, slots=True)
class InsightKeyword:
    text: str
    count: int


@dataclass(frozen=True, slots=True)
class InsightHighlight:
    record_id: str
    kind: str
    occurred_at: str
    excerpt: str


@dataclass(frozen=True, slots=True)
class WeeklyInsight:
    week_start: str
    week_end: str
    total: int
    previous_total: int
    delta: int
    active_days: int
    streak_days: int
    kinds: dict[str, int]
    keywords: tuple[InsightKeyword, ...]
    highlights: tuple[InsightHighlight, ...]
    memory: InsightHighlight | None
    prompt: str


def _excerpt(body: str) -> str:
    normalized = " ".join(body.split())
    if len(normalized) <= _MAX_EXCERPT:
        return normalized
    return normalized[: _MAX_EXCERPT - 1].rstrip() + "…"


def _keyword_tokens(record: Record) -> Iterable[str]:
    for value in (*record.tags, record.body):
        for match in _ENGLISH_WORD.finditer(value):
            token = match.group().lower()
            if token not in _ENGLISH_STOPWORDS:
                yield token
        for match in _CHINESE_PHRASE.finditer(value):
            token = match.group()
            if token not in _CHINESE_STOPWORDS:
                yield token


def _highlight(record: Record) -> InsightHighlight:
    return InsightHighlight(
        record_id=record.record_id,
        kind=record.kind.value,
        occurred_at=record.occurred_at.isoformat(),
        excerpt=_excerpt(record.body),
    )


def _current_streak(active_dates: set, today) -> int:
    if not active_dates:
        return 0
    latest = max(active_dates)
    if (today - latest).days not in (0, 1):
        return 0
    length = 0
    cursor = latest
    while cursor in active_dates:
        length += 1
        cursor -= timedelta(days=1)
    return length


def _prompt(total: int, active_days: int, kinds: Counter[str], keywords) -> str:
    if total == 0:
        return "这一周还没有记录。先留下一句话，让回顾从真实的一笔开始。"
    if kinds[RecordKind.AUDIO.value] == 0:
        return "试着用一段语音记录此刻；原件会先安全保存在本机。"
    if active_days < 3:
        return "挑一个反复出现的主题，再补一笔当下的判断。"
    if keywords:
        return f"从“{keywords[0].text}”开始，回看本周最值得继续的一条线索。"
    return "从本周的一段原文开始，写下它为什么仍然重要。"


def build_weekly_insight(
    records: Iterable[Record], *, now: datetime, offset_minutes: int
) -> WeeklyInsight:
    """Build a deterministic, read-only weekly view from saved records."""
    if type(offset_minutes) is not int or not -840 <= offset_minutes <= 840:
        raise ValueError("timezone offset must be an integer between -840 and 840 minutes")
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")

    local_zone = timezone(-timedelta(minutes=offset_minutes))
    local_now = now.astimezone(local_zone)
    today = local_now.date()
    week_date = today - timedelta(days=today.weekday())
    week_start = datetime.combine(week_date, time.min, local_zone)
    week_end = week_start + timedelta(days=7)
    previous_start = week_start - timedelta(days=7)

    saved = [record for record in records if not record.deleted and record.occurred_at <= now]
    current = [
        record
        for record in saved
        if week_start <= record.occurred_at.astimezone(local_zone) < week_end
    ]
    previous = [
        record
        for record in saved
        if previous_start <= record.occurred_at.astimezone(local_zone) < week_start
    ]

    kind_counts: Counter[str] = Counter(record.kind.value for record in current)
    kinds = {kind.value: kind_counts[kind.value] for kind in RecordKind}
    active_dates = {record.occurred_at.astimezone(local_zone).date() for record in current}
    all_active_dates = {record.occurred_at.astimezone(local_zone).date() for record in saved}
    counts = Counter(token for record in current for token in _keyword_tokens(record))
    keywords = tuple(
        InsightKeyword(text, count)
        for text, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:8]
    )

    with_body = [record for record in current if record.body.strip()]
    with_body.sort(key=lambda record: (record.occurred_at, record.record_id), reverse=True)
    highlights = tuple(_highlight(record) for record in with_body[:3])

    memory_cutoff = now - timedelta(days=7)
    memory_candidates = [
        record for record in saved if record.body.strip() and record.occurred_at <= memory_cutoff
    ]
    memory_candidates.sort(key=lambda record: (record.occurred_at, record.record_id))
    memory = None
    if memory_candidates:
        chosen = memory_candidates[today.toordinal() % len(memory_candidates)]
        memory = _highlight(chosen)

    return WeeklyInsight(
        week_start=week_start.isoformat(),
        week_end=week_end.isoformat(),
        total=len(current),
        previous_total=len(previous),
        delta=len(current) - len(previous),
        active_days=len(active_dates),
        streak_days=_current_streak(all_active_dates, today),
        kinds=kinds,
        keywords=keywords,
        highlights=highlights,
        memory=memory,
        prompt=_prompt(len(current), len(active_dates), kind_counts, keywords),
    )
