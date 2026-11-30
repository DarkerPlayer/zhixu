from datetime import UTC, datetime
from uuid import uuid4

import pytest
from zhixu_core.insights import build_weekly_insight
from zhixu_core.records import Record, RecordKind

WORKSPACE_ID = "9ed28644-e62b-4d4a-87fb-45aad87f6830"


def record(
    occurred_at: str,
    body: str,
    *,
    kind: RecordKind = RecordKind.NOTE,
    tags: tuple[str, ...] = (),
    deleted: bool = False,
) -> Record:
    timestamp = datetime.fromisoformat(occurred_at)
    return Record(
        record_id=str(uuid4()),
        workspace_id=WORKSPACE_ID,
        kind=kind,
        source_device_id="synthetic-test",
        occurred_at=timestamp,
        source_timezone="UTC",
        created_at=timestamp,
        body=body,
        tags=tags,
        deleted=deleted,
    )


def test_empty_week_has_truthful_zero_state() -> None:
    insight = build_weekly_insight(
        [], now=datetime(2026, 12, 6, 4, tzinfo=UTC), offset_minutes=-480
    )

    assert insight.week_start == "2026-11-30T00:00:00+08:00"
    assert insight.week_end == "2026-12-07T00:00:00+08:00"
    assert insight.total == 0
    assert insight.previous_total == 0
    assert insight.delta == 0
    assert insight.active_days == 0
    assert insight.streak_days == 0
    assert insight.kinds == {
        "note": 0,
        "audio": 0,
        "document": 0,
        "image": 0,
        "video": 0,
        "metric": 0,
    }
    assert insight.keywords == ()
    assert insight.highlights == ()
    assert insight.memory is None
    assert "还没有记录" in insight.prompt


def test_week_boundary_counts_local_time_and_previous_week() -> None:
    records = [
        record("2026-11-29T15:59:59+00:00", "上周边界"),
        record("2026-11-29T16:00:00+00:00", "本周开始", tags=("知序",)),
        record("2026-12-01T03:00:00+00:00", "知序 界面 设计", kind=RecordKind.IMAGE),
        record("2026-12-05T10:00:00+00:00", "知序 weekly review", kind=RecordKind.AUDIO),
        record("2026-12-06T05:00:00+00:00", "未来资料不应计入"),
        record("2026-12-02T03:00:00+00:00", "已删除", deleted=True),
    ]

    insight = build_weekly_insight(
        records, now=datetime(2026, 12, 6, 4, tzinfo=UTC), offset_minutes=-480
    )

    assert insight.total == 3
    assert insight.previous_total == 1
    assert insight.delta == 2
    assert insight.active_days == 3
    assert insight.kinds["note"] == 1
    assert insight.kinds["image"] == 1
    assert insight.kinds["audio"] == 1
    assert [item.text for item in insight.keywords][:2] == ["知序", "weekly"]
    assert [item.count for item in insight.keywords][:2] == [3, 1]
    assert len(insight.highlights) == 3
    assert insight.highlights[0].kind == "audio"


def test_positive_non_hour_offset_uses_its_local_monday() -> None:
    insight = build_weekly_insight(
        [
            record("2026-11-30T05:29:59+00:00", "前一周"),
            record("2026-11-30T05:30:00+00:00", "本周"),
        ],
        now=datetime(2026, 12, 6, 12, tzinfo=UTC),
        offset_minutes=330,
    )

    assert insight.week_start == "2026-11-30T00:00:00-05:30"
    assert insight.total == 1
    assert insight.previous_total == 1


def test_current_streak_allows_yesterday_but_not_an_older_gap() -> None:
    now = datetime(2026, 12, 6, 12, tzinfo=UTC)
    active = [
        record("2026-12-03T10:00:00+00:00", "星期四"),
        record("2026-12-04T10:00:00+00:00", "星期五"),
        record("2026-12-05T10:00:00+00:00", "星期六"),
    ]
    stale = active[:-1]

    assert build_weekly_insight(active, now=now, offset_minutes=0).streak_days == 3
    assert build_weekly_insight(stale, now=now, offset_minutes=0).streak_days == 0


def test_current_streak_continues_across_week_boundary() -> None:
    insight = build_weekly_insight(
        [
            record("2026-12-06T10:00:00+00:00", "星期日"),
            record("2026-12-07T10:00:00+00:00", "星期一"),
        ],
        now=datetime(2026, 12, 7, 12, tzinfo=UTC),
        offset_minutes=0,
    )

    assert insight.total == 1
    assert insight.streak_days == 2


def test_memory_is_stable_for_local_day_and_excerpt_is_bounded() -> None:
    old = [
        record("2026-10-01T01:00:00+00:00", "甲" * 240),
        record("2026-10-02T01:00:00+00:00", "第二条旧记录"),
    ]

    morning = build_weekly_insight(old, now=datetime(2026, 12, 6, 1, tzinfo=UTC), offset_minutes=0)
    evening = build_weekly_insight(old, now=datetime(2026, 12, 6, 22, tzinfo=UTC), offset_minutes=0)

    assert morning.memory is not None
    assert evening.memory is not None
    assert morning.memory.record_id == evening.memory.record_id
    assert len(morning.memory.excerpt) <= 160


@pytest.mark.parametrize("offset", [-841, 841, True])
def test_invalid_timezone_offset_is_rejected(offset: int) -> None:
    with pytest.raises(ValueError, match="offset"):
        build_weekly_insight([], now=datetime(2026, 12, 6, tzinfo=UTC), offset_minutes=offset)


def test_naive_now_is_rejected() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        build_weekly_insight([], now=datetime(2026, 12, 6), offset_minutes=330)
