"""Unit tests for historical long-term statistics builder."""

from __future__ import annotations

from datetime import datetime, timezone

from custom_components.advizeo_infra.statistics import build_statistics_data


def test_build_statistics_data_bucketing_and_monotonic_sum() -> None:
    """Verify hourly bucketing (latest wins) and monotonic cumulative sum."""
    points = [
        (datetime(2026, 7, 1, 9, 10, tzinfo=timezone.utc), 10.0),
        (datetime(2026, 7, 1, 9, 45, tzinfo=timezone.utc), 12.5),
        (datetime(2026, 7, 2, 9, 5, tzinfo=timezone.utc), 15.0),
        (datetime(2026, 7, 3, 9, 5, tzinfo=timezone.utc), 20.0),
    ]

    rows = build_statistics_data(points)
    assert len(rows) == 3

    assert rows[0]["start"] == datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)
    assert rows[0]["state"] == 12.5
    assert rows[0]["sum"] == 0.0

    assert rows[1]["start"] == datetime(2026, 7, 2, 9, 0, tzinfo=timezone.utc)
    assert rows[1]["state"] == 15.0
    assert rows[1]["sum"] == 2.5

    assert rows[2]["start"] == datetime(2026, 7, 3, 9, 0, tzinfo=timezone.utc)
    assert rows[2]["state"] == 20.0
    assert rows[2]["sum"] == 7.5


def test_build_statistics_data_handles_meter_reset() -> None:
    """Ensure meter replacement/reset does not reduce cumulative sum."""
    points = [
        (datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc), 100.0),
        (datetime(2026, 7, 2, 9, 0, tzinfo=timezone.utc), 110.0),
        (datetime(2026, 7, 3, 9, 0, tzinfo=timezone.utc), 3.0),
        (datetime(2026, 7, 4, 9, 0, tzinfo=timezone.utc), 8.0),
    ]

    rows = build_statistics_data(points)
    assert [r["sum"] for r in rows] == [0.0, 10.0, 13.0, 18.0]


def test_build_statistics_data_ignores_minor_jitter() -> None:
    """Ensure minor rounding/backflow dips (<10%) do not trigger a false meter reset."""
    points = [
        (datetime(2026, 9, 1, 9, 0, tzinfo=timezone.utc), 38.627),
        (datetime(2026, 9, 2, 9, 0, tzinfo=timezone.utc), 38.626),
        (datetime(2026, 9, 9, 9, 0, tzinfo=timezone.utc), 38.776),
    ]

    rows = build_statistics_data(points)
    assert [r["sum"] for r in rows] == [0.0, 0.0, 0.149]


def test_build_statistics_data_aligns_before_existing_statistic() -> None:
    """Ensure backfill before existing stats aligns sum seamlessly without spikes."""
    points = [
        (datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc), 10.0),
        (datetime(2026, 7, 2, 9, 0, tzinfo=timezone.utc), 14.0),
        (datetime(2026, 7, 3, 9, 0, tzinfo=timezone.utc), 20.0),
        # At or after existing_start -> must be excluded
        (datetime(2026, 7, 4, 9, 0, tzinfo=timezone.utc), 25.0),
    ]
    existing_first = (
        datetime(2026, 7, 4, 9, 0, tzinfo=timezone.utc),
        25.0,
        0.0,
    )

    rows = build_statistics_data(points, existing_first_stat=existing_first)
    assert len(rows) == 3
    # Bridge from last historical (20.0) to existing_first (25.0) is +5.0 -> existing_sum (0.0) - 5.0 = -5.0
    assert rows[2]["sum"] == -5.0
    assert rows[1]["sum"] == -11.0
    assert rows[0]["sum"] == -15.0
