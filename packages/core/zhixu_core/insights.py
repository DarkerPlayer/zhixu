from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta, timezone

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
_MAX_ENGLISH_WORD = 32
# Elapsed UTC time also represents instants just outside datetime's calendar range.
_UTC_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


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
            if match.end() - match.start() > _MAX_ENGLISH_WORD:
                continue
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


def _chronological_key(record: Record) -> tuple[timedelta, str]:
    return record.occurred_at - _UTC_EPOCH, record.record_id


def _current_streak(active_dates: set[int], today: int) -> int:
    cursor = today if today in active_dates else today - 1
    length = 0
    while cursor in active_dates:
        length += 1
        cursor -= 1
    return length


def _prompt(
    total: int,
    active_days: int,
    kinds: Counter[str],
    keywords: tuple[InsightKeyword, ...],
    *,
    has_excerpt: bool,
) -> str:
    if total == 0:
        return "这一周还没有记录。先留下一句话，让回顾从真实的一笔开始。"
    if not has_excerpt:
        return "选一条本周保存的记录，补记一句当时想留下它的原因。"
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

    local_offset = -timedelta(minutes=offset_minutes)
    local_zone = timezone(local_offset)
    now_utc = now - _UTC_EPOCH
    today_index = (now_utc + local_offset).days
    today = _UTC_EPOCH.date() + timedelta(days=today_index)
    week_date = today - timedelta(days=today.weekday())
    week_start = datetime.combine(week_date, time.min, local_zone)
    week_end = week_start + timedelta(days=7)
    week_start_utc = week_start - _UTC_EPOCH
    previous_start_utc = week_start_utc - timedelta(days=7)
    local_midnight = datetime.combine(today, time.min, local_zone)
    memory_cutoff = (local_midnight - _UTC_EPOCH) - timedelta(days=7)

    current = []
    previous_total = 0
    active_dates = set()
    all_active_dates = set()
    memory_candidates = []
    for record in records:
        if record.deleted:
            continue
        if record.occurred_at.utcoffset() is None:
            raise TypeError("record.occurred_at must be timezone-aware")
        instant = record.occurred_at - _UTC_EPOCH
        if instant > now_utc:
            continue
        local_day = (instant + local_offset).days
        all_active_dates.add(local_day)
        if instant >= week_start_utc:
            current.append(record)
            active_dates.add(local_day)
        elif instant >= previous_start_utc:
            previous_total += 1
        if instant <= memory_cutoff and record.body.strip():
            memory_candidates.append(record)

    kind_counts: Counter[str] = Counter(record.kind.value for record in current)
    kinds = {kind.value: kind_counts[kind.value] for kind in RecordKind}
    counts = Counter(token for record in current for token in _keyword_tokens(record))
    keywords = tuple(
        InsightKeyword(text, count)
        for text, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:8]
    )

    with_body = [record for record in current if record.body.strip()]
    with_body.sort(key=_chronological_key, reverse=True)
    highlights = tuple(_highlight(record) for record in with_body[:3])

    memory_candidates.sort(key=_chronological_key)
    memory = None
    if memory_candidates:
        chosen = memory_candidates[today.toordinal() % len(memory_candidates)]
        memory = _highlight(chosen)

    return WeeklyInsight(
        week_start=week_start.isoformat(),
        week_end=week_end.isoformat(),
        total=len(current),
        previous_total=previous_total,
        delta=len(current) - previous_total,
        active_days=len(active_dates),
        streak_days=_current_streak(all_active_dates, today_index),
        kinds=kinds,
        keywords=keywords,
        highlights=highlights,
        memory=memory,
        prompt=_prompt(
            len(current), len(active_dates), kind_counts, keywords, has_excerpt=bool(highlights)
        ),
    )
