"""Unit tests for historical long-term statistics builder."""

from __future__ import annotations

from datetime import datetime, timezone

from custom_components.advizeo_infra.statistics import (
    build_statistics_data,
    compute_forward_adjustment,
)


def test_build_statistics_data_bucketing_and_monotonic_sum() -> None:
    """Verify hourly bucketing (latest wins) and monotonic non-negative sum."""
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


def test_compute_forward_adjustment_aligns_live_statistics() -> None:
    """Ensure live stats after historical data are shifted forward, not history negative."""
    points = [
        (datetime(2026, 7, 31, 9, 0, tzinfo=timezone.utc), 38.0),
        (datetime(2026, 12, 9, 9, 0, tzinfo=timezone.utc), 2185.0),
    ]
    rows = build_statistics_data(points)
    assert rows[0]["sum"] == 0.0
    assert rows[-1]["sum"] == 2147.0

    # Live recorder started at 0.0 with same meter reading 2185.0 -> shift +2147.0
    assert compute_forward_adjustment(rows, 2185.0, 0.0) == 2147.0
    # Live recorder recorded +5.0 kWh growth starting from 0.0 -> shift +2152.0
    assert compute_forward_adjustment(rows, 2190.0, 0.0) == 2152.0
    # Already aligned -> 0.0
    assert compute_forward_adjustment(rows, 2185.0, 2147.0) == 0.0

    # Minor jitter at the historical/live boundary ignores -0.001 dip
    jitter_rows = build_statistics_data(
        [
            (datetime(2026, 9, 1, 9, 0, tzinfo=timezone.utc), 38.0),
            (datetime(2026, 9, 2, 9, 0, tzinfo=timezone.utc), 38.627),
        ]
    )
    assert compute_forward_adjustment(jitter_rows, 38.626, 0.0) == 0.627
