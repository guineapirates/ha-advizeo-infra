"""Historical statistics builder and Home Assistant recorder importer."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from .coordinator import AdvizeoDataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)

# Match Home Assistant Core's 10% drop heuristic for TOTAL_INCREASING resets so
# minor rounding or backflow jitter (e.g. -0.001 m3) is not treated as a reset.
RESET_THRESHOLD_RATIO = 0.9


def build_statistics_data(
    points: list[tuple[datetime, float]],
    existing_first_stat: tuple[datetime, float, float] | None = None,
) -> list[dict[str, Any]]:
    """Convert raw timestamped meter readings into hourly recorder StatisticData rows.

    Buckets readings to top-of-hour UTC (keeping the latest reading per hour),
    computes a monotonically increasing cumulative ``sum`` handling genuine meter
    resets while ignoring minor backflow/rounding jitter, and—when
    ``existing_first_stat = (start, state, sum)`` is provided—filters to hours
    strictly before ``start`` and shifts ``sum`` so there is no jump at the
    boundary.
    """
    if not points:
        return []

    hourly_latest: dict[datetime, tuple[datetime, float]] = {}
    for ts, value in points:
        ts_utc = (
            ts.astimezone(timezone.utc)
            if ts.tzinfo is not None
            else ts.replace(tzinfo=timezone.utc)
        )
        hour_start = ts_utc.replace(minute=0, second=0, microsecond=0)
        prev = hourly_latest.get(hour_start)
        if prev is None or ts_utc >= prev[0]:
            hourly_latest[hour_start] = (ts_utc, float(value))

    sorted_hours = sorted(hourly_latest.items(), key=lambda item: item[0])

    if existing_first_stat is not None:
        existing_start, existing_state, existing_sum = existing_first_stat
        existing_start_utc = (
            existing_start.astimezone(timezone.utc)
            if existing_start.tzinfo is not None
            else existing_start.replace(tzinfo=timezone.utc)
        )
        sorted_hours = [
            (hour, pair)
            for hour, pair in sorted_hours
            if hour < existing_start_utc
        ]
        if not sorted_hours:
            return []

    rows: list[dict[str, Any]] = []
    running_sum = 0.0
    high_water: float | None = None

    for hour_start, (_, val) in sorted_hours:
        if high_water is None:
            running_sum = 0.0
            high_water = val
        elif val >= high_water:
            running_sum += val - high_water
            high_water = val
        elif val < high_water * RESET_THRESHOLD_RATIO:
            # Genuine meter reset / replacement
            running_sum += val
            high_water = val
        # Else: minor jitter/backflow within 10%; keep running_sum and high_water

        rows.append(
            {
                "start": hour_start,
                "state": round(val, 6),
                "sum": round(running_sum, 6),
            }
        )

    if existing_first_stat is not None and rows and high_water is not None:
        _, existing_state, existing_sum = existing_first_stat
        if existing_state >= high_water:
            bridge_delta = existing_state - high_water
        elif existing_state < high_water * RESET_THRESHOLD_RATIO:
            bridge_delta = existing_state
        else:
            bridge_delta = 0.0
        offset = float(existing_sum) - (running_sum + bridge_delta)
        for row in rows:
            row["sum"] = round(row["sum"] + offset, 6)

    return rows


def _parse_stat_start(raw_start: Any) -> datetime | None:
    """Convert a recorder statistic 'start' field into a UTC datetime."""
    if isinstance(raw_start, datetime):
        return (
            raw_start.astimezone(timezone.utc)
            if raw_start.tzinfo is not None
            else raw_start.replace(tzinfo=timezone.utc)
        )
    if isinstance(raw_start, (int, float)):
        return datetime.fromtimestamp(raw_start, tz=timezone.utc)
    return None


def _build_metadata(
    statistic_id: str,
    name: str | None,
    unit: str,
) -> Any:
    """Build StatisticMetaData compatible with HA 2024.11 through 2026.12+."""
    from homeassistant.components.recorder.models import StatisticMetaData

    annotations: dict[str, Any] = getattr(StatisticMetaData, "__annotations__", {})
    kwargs: dict[str, Any] = {
        "has_sum": True,
        "name": name,
        "source": "recorder",
        "statistic_id": statistic_id,
        "unit_of_measurement": unit,
    }

    if "mean_type" in annotations:
        try:
            from homeassistant.components.recorder.models import StatisticMeanType

            kwargs["mean_type"] = StatisticMeanType.NONE
        except ImportError:
            kwargs["mean_type"] = 0
    else:
        kwargs["has_mean"] = False

    if "unit_class" in annotations:
        if unit == "kWh":
            kwargs["unit_class"] = "energy"
        elif unit == "m³":
            kwargs["unit_class"] = "volume"
        else:
            kwargs["unit_class"] = None

    return StatisticMetaData(**kwargs)


async def async_import_history(
    hass: HomeAssistant,
    coordinator: AdvizeoDataUpdateCoordinator,
    entry_id: str,
    force: bool = False,
) -> dict[str, int]:
    """Import historical meter values into Home Assistant long-term statistics."""
    try:
        from homeassistant.components.recorder import get_instance
        from homeassistant.components.recorder.models import StatisticData
        from homeassistant.components.recorder.statistics import (
            async_import_statistics,
            get_last_statistics,
            statistics_during_period,
        )
        from homeassistant.helpers import entity_registry as er
    except ImportError as err:
        _LOGGER.warning("Recorder component unavailable, skipping history import: %s", err)
        return {}

    if "recorder" not in hass.config.components:
        _LOGGER.debug("Recorder is not loaded; skipping Advizeo history import")
        return {}

    data = coordinator.data
    if data is None:
        return {}

    ent_reg = er.async_get(hass)
    entries = er.async_entries_for_config_entry(ent_reg, entry_id)
    uid_to_entry = {entry.unique_id: entry for entry in entries}

    results: dict[str, int] = {}
    history_cache: dict[str, dict[str, list[Any]]] = {}
    recorder = get_instance(hass)

    for meter_key, meter in data.meters.items():
        for m_key, latest_point in meter.measurements.items():
            unique_id = f"{data.account_id}_meter_{meter_key}_{m_key}"
            reg_entry = uid_to_entry.get(unique_id)
            if reg_entry is None:
                continue

            entity_id = reg_entry.entity_id
            last_stats = await recorder.async_add_executor_job(
                get_last_statistics,
                hass,
                1,
                entity_id,
                False,
                {"sum", "state"},
            )
            has_existing = bool(last_stats.get(entity_id))
            if has_existing and not force:
                _LOGGER.debug(
                    "Skipping history import for %s because statistics already exist",
                    entity_id,
                )
                continue

            if meter.meter_id not in history_cache:
                history_cache[meter.meter_id] = (
                    await coordinator.api.async_fetch_meter_values(
                        meter_id=meter.meter_id,
                        category=meter.category,
                        since=None,
                    )
                )

            series = history_cache[meter.meter_id].get(m_key, [])
            if not series:
                continue

            raw_points = [(pt.timestamp, pt.value) for pt in series]
            last_hist_hour = max(
                (
                    ts.astimezone(timezone.utc)
                    if ts.tzinfo is not None
                    else ts.replace(tzinfo=timezone.utc)
                ).replace(minute=0, second=0, microsecond=0)
                for ts, _ in raw_points
            )

            existing_first: tuple[datetime, float, float] | None = None
            if has_existing and force:
                period_stats = await recorder.async_add_executor_job(
                    statistics_during_period,
                    hass,
                    last_hist_hour + timedelta(hours=1),
                    None,
                    {entity_id},
                    "hour",
                    None,
                    {"state", "sum"},
                )
                entity_stats = period_stats.get(entity_id) or []
                if entity_stats:
                    first_row = entity_stats[0]
                    first_start = _parse_stat_start(first_row.get("start"))
                    first_state = first_row.get("state")
                    first_sum = first_row.get("sum")
                    if (
                        first_start is not None
                        and first_state is not None
                        and first_sum is not None
                    ):
                        existing_first = (
                            first_start,
                            float(first_state),
                            float(first_sum),
                        )

            stat_dicts = build_statistics_data(
                raw_points,
                existing_first_stat=existing_first,
            )
            if not stat_dicts:
                continue

            stat_rows = [
                StatisticData(
                    start=row["start"],
                    state=row["state"],
                    sum=row["sum"],
                )
                for row in stat_dicts
            ]
            entity_name = reg_entry.name or reg_entry.original_name or entity_id
            metadata = _build_metadata(
                statistic_id=entity_id,
                name=entity_name,
                unit=latest_point.unit,
            )
            async_import_statistics(hass, metadata, stat_rows)
            results[entity_id] = len(stat_rows)
            _LOGGER.info(
                "Imported %d historical statistics points for %s",
                len(stat_rows),
                entity_id,
            )

    return results
