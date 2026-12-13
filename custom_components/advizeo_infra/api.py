"""Async API client for the Advizeo Infra portal and REST API."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from http.cookies import SimpleCookie
import re
from typing import Any

import aiohttp

from .const import (
    API_BASE_URL,
    DEFAULT_RECENT_DAYS,
    PORTAL_LOGIN_URL,
    PORTAL_ORIGIN,
    SMART_POLLING_BUFFER_MINUTES,
    SMART_POLLING_MAX_HOURS,
    SMART_POLLING_MIN_MINUTES,
    SMART_POLLING_OVERDUE_WINDOW_HOURS,
    SMART_POLLING_RETRY_MINUTES,
)

PAGE_LIMIT = 50
MAX_PAGES = 100
REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=30)


class AdvizeoError(Exception):
    """Base exception for Advizeo Infra errors."""


class AdvizeoAuthError(AdvizeoError):
    """Authentication or authorization failure."""


class AdvizeoConnectionError(AdvizeoError):
    """Network or API communication error."""


@dataclass(slots=True)
class MeasurementPoint:
    """Normalized meter measurement reading."""

    timestamp: datetime
    value: float
    raw_unit: str
    unit: str
    description: str
    measurement_key: str
    device_class: str | None
    is_diagnostic: bool


@dataclass(slots=True)
class AdvizeoMeter:
    """Active utility meter discovered from Advizeo."""

    meter_id: str
    identifier: str
    meter_point_id: str
    category: str
    meter_point_name: str
    remark: str | None
    real_estate_id: str | None
    real_estate_name: str | None
    estate_unit_id: str | None
    estate_unit_name: str | None
    online_status: str | None
    last_message_at: datetime | None
    rssi: int | None
    measurements: dict[str, MeasurementPoint] = field(default_factory=dict)


@dataclass(slots=True)
class AdvizeoGateway:
    """Active gateway discovered from Advizeo."""

    gateway_id: str
    serial_number: str
    mivd: str | None
    device_type: str | None
    firmware_version: str | None
    online: bool
    online_status: str | None
    last_response_at: datetime | None
    battery: float | None
    mobile_signal: float | None
    supply_voltage: float | None
    cpu_temp: float | None
    heartbeat_timestamp: datetime | None
    next_sample_time: datetime | None
    next_transmission_time: datetime | None
    lost_frames: int | None
    transmitted_frames: int | None
    saved_frames: int | None


@dataclass(slots=True)
class AdvizeoData:
    """Aggregated payload returned by the coordinator."""

    account_id: str
    real_estates: dict[str, dict[str, Any]]
    estate_units: dict[str, dict[str, Any]]
    meters: dict[str, AdvizeoMeter]
    gateways: dict[str, AdvizeoGateway]


def parse_iso_datetime(value: Any) -> datetime | None:
    """Parse an ISO-8601 or UTC string timestamp into a timezone-aware datetime."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or text.upper() == "NA":
        return None
    normalized = text
    if normalized.endswith(" UTC"):
        normalized = normalized[:-4].strip() + "+00:00"
    elif normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _parse_float(value: Any) -> float | None:
    """Parse a numeric field, ignoring None, empty strings, and 'NA'."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip()
        if not text or text.upper() == "NA":
            return None
        try:
            return float(text)
        except ValueError:
            return None
    return None


def _parse_int(value: Any) -> int | None:
    """Parse an integer field, ignoring None, empty strings, and 'NA'."""
    num = _parse_float(value)
    return int(round(num)) if num is not None else None


def _slugify(text: str) -> str:
    """Create a lowercase underscore slug from an arbitrary description."""
    slug = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return slug or "measurement"


def normalize_measurement(
    description: str,
    raw_value: float,
    raw_unit: str,
    category: str,
) -> tuple[float, str, str, str | None, bool]:
    """Normalize raw Advizeo meter value and unit for Home Assistant.

    Returns (value, unit, measurement_key, device_class, is_diagnostic).
    """
    desc_lower = (description or "").lower()
    cat_lower = (category or "").lower()
    unit_clean = (raw_unit or "").strip()

    if unit_clean == "Wh":
        return (round(raw_value / 1000.0, 3), "kWh", "energy", "energy", False)
    if unit_clean == "MWh":
        return (round(raw_value * 1000.0, 3), "kWh", "energy", "energy", False)
    if unit_clean == "kWh":
        return (round(raw_value, 3), "kWh", "energy", "energy", False)
    if unit_clean == "m3":
        if "heat" in desc_lower or cat_lower == "heat":
            return (round(raw_value, 3), "m³", "heat_volume", None, True)
        if "water" in desc_lower or "water" in cat_lower:
            return (round(raw_value, 3), "m³", "water", "water", False)
        if "gas" in desc_lower or "gas" in cat_lower:
            return (round(raw_value, 3), "m³", "gas", "gas", False)
        return (round(raw_value, 3), "m³", _slugify(description), None, False)

    return (raw_value, unit_clean, _slugify(description), None, False)


def _extract_rssi(online_status: dict[str, Any] | None) -> int | None:
    """Extract the most recent non-null RSSI from receiving gateways."""
    if not isinstance(online_status, dict):
        return None
    gateways = online_status.get("receiving-gateways")
    if not isinstance(gateways, list):
        return None

    best_rssi: int | None = None
    best_ts: datetime | None = None
    for gw in gateways:
        if not isinstance(gw, dict):
            continue
        rssi = _parse_int(gw.get("meter-rssi"))
        if rssi is None:
            continue
        ts = parse_iso_datetime(gw.get("last-received-at"))
        if best_rssi is None or (
            ts is not None and (best_ts is None or ts > best_ts)
        ):
            best_rssi = rssi
            best_ts = ts
    return best_rssi


class AdvizeoApiClient:
    """Asynchronous client for the Advizeo Infra web portal and v0 API."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        email: str,
        password: str,
        account_id: str | None = None,
    ) -> None:
        """Initialize the Advizeo API client."""
        self._session = session
        self._email = email
        self._password = password
        self._configured_account_id = account_id.strip() if account_id else None
        self._token: str | None = None
        self._account_id: str | None = self._configured_account_id
        self._login_lock = asyncio.Lock()

    @property
    def account_id(self) -> str | None:
        """Return the active account/workspace ID."""
        return self._account_id

    async def _async_ensure_token(
        self, failed_token: str | None = None
    ) -> tuple[str, str]:
        """Ensure a valid token exists, refreshing only if not already refreshed."""
        async with self._login_lock:
            if self._token and self._account_id and (
                failed_token is None or self._token != failed_token
            ):
                return self._token, self._account_id
            return await self._async_login_locked()

    async def async_login(self) -> tuple[str, str]:
        """Authenticate against the Advizeo portal and obtain token & workspace."""
        async with self._login_lock:
            return await self._async_login_locked()

    async def _async_login_locked(self) -> tuple[str, str]:
        """Perform portal login while holding self._login_lock."""
        headers = {
            "Origin": PORTAL_ORIGIN,
            "Referer": PORTAL_LOGIN_URL,
        }
        data = {
            "email": self._email,
            "password": self._password,
        }
        try:
            async with self._session.post(
                PORTAL_LOGIN_URL,
                data=data,
                headers=headers,
                allow_redirects=False,
                timeout=REQUEST_TIMEOUT,
            ) as resp:
                status = resp.status
                raw_set_cookies = resp.headers.getall("Set-Cookie", [])
                resp_cookies = resp.cookies
                try:
                    body = await resp.json(content_type=None)
                except (aiohttp.ContentTypeError, ValueError):
                    body = None
        except (aiohttp.ClientError, TimeoutError) as err:
            raise AdvizeoConnectionError(
                f"Failed to connect to Advizeo login endpoint: {err}"
            ) from err

        if status >= 400:
            raise AdvizeoAuthError(
                f"Advizeo login rejected with HTTP {status}"
            )

        token: str | None = None
        workspace: str | None = None

        for header_val in raw_set_cookies:
            cookie = SimpleCookie()
            cookie.load(header_val)
            if "token" in cookie and cookie["token"].value:
                token = cookie["token"].value
            if "workspace" in cookie and cookie["workspace"].value:
                workspace = cookie["workspace"].value

        if not token and "token" in resp_cookies:
            token = resp_cookies["token"].value
        if not workspace and "workspace" in resp_cookies:
            workspace = resp_cookies["workspace"].value

        if not workspace and isinstance(body, dict):
            location = body.get("location")
            if isinstance(location, str):
                match = re.search(r"/(\d+)(?:[/?#]|$)", location)
                if match:
                    workspace = match.group(1)

        if not token:
            raise AdvizeoAuthError(
                "Advizeo login succeeded without returning a session token"
            )

        resolved_account = self._configured_account_id or workspace
        if not resolved_account:
            raise AdvizeoAuthError(
                "Could not determine Advizeo account/workspace ID"
            )

        self._token = token
        self._account_id = resolved_account
        return token, resolved_account

    async def _async_request(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        _retry: bool = True,
    ) -> dict[str, Any]:
        """Execute an authenticated GET request against the Advizeo v0 API."""
        token, account_id = await self._async_ensure_token()

        url = f"{API_BASE_URL}{path}"
        headers = {
            "Authorization": f"Bearer {token}",
            "X-Account-Id": str(account_id),
            "Accept": "application/vnd.api+json",
        }

        try:
            async with self._session.get(
                url,
                headers=headers,
                params=params,
                timeout=REQUEST_TIMEOUT,
            ) as resp:
                if resp.status in (401, 403):
                    if _retry:
                        await self._async_ensure_token(failed_token=token)
                        return await self._async_request(
                            path, params=params, _retry=False
                        )
                    raise AdvizeoAuthError(
                        f"Advizeo API authorization failed with HTTP {resp.status}"
                    )

                if resp.status >= 400:
                    text = await resp.text()
                    raise AdvizeoConnectionError(
                        f"Advizeo API error {resp.status} for {path}: {text[:200]}"
                    )

                payload = await resp.json(content_type=None)
        except AdvizeoError:
            raise
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise AdvizeoConnectionError(
                f"Error requesting {path} from Advizeo API: {err}"
            ) from err

        if not isinstance(payload, dict):
            raise AdvizeoConnectionError(
                f"Unexpected JSON payload type from {path}: {type(payload).__name__}"
            )
        return payload

    async def _async_get_paginated(
        self,
        path: str,
        params: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch all pages for a JSON:API list endpoint."""
        all_items: list[dict[str, Any]] = []
        offset = 0

        for _ in range(MAX_PAGES):
            query = dict(params or {})
            query.setdefault("page[limit]", PAGE_LIMIT)
            query["page[offset]"] = offset

            payload = await self._async_request(path, params=query)
            chunk = payload.get("data")
            if not isinstance(chunk, list) or not chunk:
                break

            all_items.extend(chunk)
            links = payload.get("links")
            has_next = isinstance(links, dict) and bool(links.get("next"))
            if not has_next or len(chunk) < int(query["page[limit]"]):
                break
            offset += len(chunk)

        return all_items

    async def async_fetch_meter_values(
        self,
        meter_id: str,
        category: str,
        since: datetime | None = None,
    ) -> dict[str, list[MeasurementPoint]]:
        """Fetch and normalize historical values for a single meter."""
        params: dict[str, Any] = {}
        if since is not None:
            params["filter[from]"] = since.astimezone(timezone.utc).strftime("%Y-%m-%d")

        raw_items = await self._async_get_paginated(
            f"/v0/meters/{meter_id}/meter-values",
            params=params or None,
        )

        grouped: dict[str, list[MeasurementPoint]] = {}
        for item in raw_items:
            attrs = item.get("attributes")
            if not isinstance(attrs, dict):
                continue
            ts = parse_iso_datetime(attrs.get("timestamp"))
            raw_val = _parse_float(attrs.get("value"))
            if ts is None or raw_val is None:
                continue
            raw_unit = str(attrs.get("unit") or "")
            description = str(attrs.get("description") or "")
            norm_val, norm_unit, m_key, dev_class, is_diag = normalize_measurement(
                description=description,
                raw_value=raw_val,
                raw_unit=raw_unit,
                category=category,
            )
            point = MeasurementPoint(
                timestamp=ts,
                value=norm_val,
                raw_unit=raw_unit,
                unit=norm_unit,
                description=description,
                measurement_key=m_key,
                device_class=dev_class,
                is_diagnostic=is_diag,
            )
            grouped.setdefault(m_key, []).append(point)

        for series in grouped.values():
            series.sort(key=lambda p: p.timestamp)

        return grouped

    async def async_fetch_all(
        self, recent_days: int = DEFAULT_RECENT_DAYS
    ) -> AdvizeoData:
        """Fetch active real estates, estate units, meter points, meters, and gateways."""
        real_estate_list, estate_unit_list, meter_point_list, gateway_list = (
            await asyncio.gather(
                self._async_get_paginated("/v0/real-estates"),
                self._async_get_paginated("/v0/estate-units"),
                self._async_get_paginated("/v0/meter-points"),
                self._async_get_paginated("/v0/gateways"),
            )
        )

        real_estates: dict[str, dict[str, Any]] = {
            str(item["id"]): item
            for item in real_estate_list
            if isinstance(item, dict) and "id" in item
        }
        estate_units: dict[str, dict[str, Any]] = {
            str(item["id"]): item
            for item in estate_unit_list
            if isinstance(item, dict) and "id" in item
        }

        default_re_id: str | None = None
        default_re_name: str | None = None
        if len(real_estates) == 1:
            only_id, only_re = next(iter(real_estates.items()))
            default_re_id = only_id
            default_re_name = only_re.get("attributes", {}).get("name")

        # Build estate unit -> real estate lookup when multiple real estates exist
        eu_to_re: dict[str, tuple[str, str | None]] = {}
        re_by_ident_prefix: dict[str, tuple[str, str | None]] = {}
        for re_id, re_obj in real_estates.items():
            re_attrs = re_obj.get("attributes", {})
            ident_key = re_attrs.get("identification-key")
            if isinstance(ident_key, str) and ident_key:
                re_by_ident_prefix[ident_key] = (re_id, re_attrs.get("name"))

        for eu_id, eu_obj in estate_units.items():
            eu_attrs = eu_obj.get("attributes", {})
            eu_ident = str(eu_attrs.get("identification-key") or "")
            matched: tuple[str, str | None] | None = None
            for prefix, re_info in re_by_ident_prefix.items():
                if eu_ident.startswith(prefix):
                    matched = re_info
                    break
            if matched is None and default_re_id is not None:
                matched = (default_re_id, default_re_name)
            if matched is not None:
                eu_to_re[eu_id] = matched

        since_dt = datetime.now(timezone.utc) - timedelta(days=recent_days)
        meters: dict[str, AdvizeoMeter] = {}

        for mp in meter_point_list:
            if not isinstance(mp, dict) or "id" not in mp:
                continue
            mp_id = str(mp["id"])
            mp_attrs = mp.get("attributes") or {}
            if mp_attrs.get("active", True) is False:
                continue

            mp_meters = await self._async_get_paginated(
                f"/v0/meter-points/{mp_id}/meters",
                params={"filter[active]": "true"},
            )
            active_meters = [
                m
                for m in mp_meters
                if isinstance(m, dict)
                and "id" in m
                and not (m.get("attributes") or {}).get("is-deactivated", False)
                and (m.get("attributes") or {}).get("end-time") is None
                and (m.get("attributes") or {}).get("installation-status")
                != "uninstalled"
            ]
            if not active_meters:
                continue

            breadcrumbs = mp_attrs.get("breadcrumbs") or []
            estate_unit_id: str | None = None
            estate_unit_name: str | None = None
            real_estate_id: str | None = default_re_id
            real_estate_name: str | None = default_re_name

            for crumb in breadcrumbs:
                if not isinstance(crumb, dict):
                    continue
                if crumb.get("class") == "EstateUnit":
                    estate_unit_id = str(crumb.get("id"))
                    estate_unit_name = crumb.get("breadcrumb_name")
                elif crumb.get("class") == "RealEstate":
                    real_estate_id = str(crumb.get("id"))
                    real_estate_name = crumb.get("breadcrumb_name")

            if estate_unit_id and estate_unit_id in eu_to_re:
                real_estate_id, real_estate_name = eu_to_re[estate_unit_id]

            category = str(mp_attrs.get("category") or "unknown")
            mp_name = str(mp_attrs.get("name") or f"Meter Point {mp_id}")
            remark = mp_attrs.get("remark")
            if isinstance(remark, str):
                remark = remark.strip() or None

            multiple_on_mp = len(active_meters) > 1
            for m in active_meters:
                meter_id = str(m["id"])
                m_attrs = m.get("attributes") or {}
                online_obj = m_attrs.get("online-status")
                online_status = (
                    online_obj.get("status")
                    if isinstance(online_obj, dict)
                    else None
                )
                rssi = _extract_rssi(online_obj)
                last_msg = parse_iso_datetime(m_attrs.get("last-message-at"))

                series_map = await self.async_fetch_meter_values(
                    meter_id=meter_id,
                    category=category,
                    since=since_dt,
                )
                if not series_map:
                    series_map = await self.async_fetch_meter_values(
                        meter_id=meter_id,
                        category=category,
                        since=None,
                    )

                latest_measurements: dict[str, MeasurementPoint] = {
                    m_key: pts[-1]
                    for m_key, pts in series_map.items()
                    if pts
                }

                meter_key = (
                    f"{mp_id}_{meter_id}" if multiple_on_mp else mp_id
                )
                meters[meter_key] = AdvizeoMeter(
                    meter_id=meter_id,
                    identifier=str(m_attrs.get("identifier") or meter_id),
                    meter_point_id=mp_id,
                    category=category,
                    meter_point_name=mp_name,
                    remark=remark,
                    real_estate_id=real_estate_id,
                    real_estate_name=real_estate_name,
                    estate_unit_id=estate_unit_id,
                    estate_unit_name=estate_unit_name,
                    online_status=online_status,
                    last_message_at=last_msg,
                    rssi=rssi,
                    measurements=latest_measurements,
                )

        gateways: dict[str, AdvizeoGateway] = {}
        for gw in gateway_list:
            if not isinstance(gw, dict) or "id" not in gw:
                continue
            gw_id = str(gw["id"])
            gw_attrs = gw.get("attributes") or {}
            if gw_attrs.get("disabled", False):
                continue
            if gw_attrs.get("uninstallation-time") is not None:
                continue

            hb = gw_attrs.get("current-heartbeat")
            if not isinstance(hb, dict):
                hb = {}
            online_obj = gw_attrs.get("online-status")
            online_status = (
                online_obj.get("status")
                if isinstance(online_obj, dict)
                else None
            )
            last_resp = (
                parse_iso_datetime(online_obj.get("last-response-at"))
                if isinstance(online_obj, dict)
                else None
            )

            serial = str(
                gw_attrs.get("serial-number")
                or gw_attrs.get("original-serial-number")
                or gw_id
            )
            gateways[gw_id] = AdvizeoGateway(
                gateway_id=gw_id,
                serial_number=serial,
                mivd=gw_attrs.get("mivd"),
                device_type=hb.get("device-type"),
                firmware_version=gw_attrs.get("firmware-version"),
                online=online_status == "online",
                online_status=online_status,
                last_response_at=last_resp,
                battery=_parse_float(hb.get("battery")),
                mobile_signal=_parse_float(hb.get("mobile-signal")),
                supply_voltage=_parse_float(hb.get("supply-voltage")),
                cpu_temp=_parse_float(hb.get("cpu-temp")),
                heartbeat_timestamp=parse_iso_datetime(hb.get("timestamp")),
                next_sample_time=parse_iso_datetime(hb.get("next-sample-time")),
                next_transmission_time=parse_iso_datetime(
                    hb.get("next-transmission-time")
                ),
                lost_frames=_parse_int(hb.get("lost-frames")),
                transmitted_frames=_parse_int(hb.get("transmitted-frames")),
                saved_frames=_parse_int(hb.get("saved-frames")),
            )

        return AdvizeoData(
            account_id=str(self._account_id),
            real_estates=real_estates,
            estate_units=estate_units,
            meters=meters,
            gateways=gateways,
        )


def compute_next_poll_interval(
    gateways: Iterable[AdvizeoGateway],
    now: datetime,
    fallback_hours: int,
    smart_polling: bool = True,
) -> timedelta:
    """Compute the optimal coordinator interval from gateway transmission schedules.

    When ``smart_polling`` is enabled, schedules the next poll for
    ``next_transmission_time + SMART_POLLING_BUFFER_MINUTES`` (clamped between
    15 minutes and 26 hours). If a transmission is overdue by at most 2 hours,
    retries after 30 minutes. Falls back to ``fallback_hours`` when disabled,
    when no timestamps exist, or when all gateway timestamps are stale.
    """
    fallback = timedelta(hours=fallback_hours)
    if not smart_polling:
        return fallback

    now_utc = (
        now.astimezone(timezone.utc)
        if now.tzinfo is not None
        else now.replace(tzinfo=timezone.utc)
    )

    times = [
        (
            gw.next_transmission_time.astimezone(timezone.utc)
            if gw.next_transmission_time.tzinfo is not None
            else gw.next_transmission_time.replace(tzinfo=timezone.utc)
        )
        for gw in gateways
        if gw.next_transmission_time is not None
    ]
    if not times:
        return fallback

    buffer = timedelta(minutes=SMART_POLLING_BUFFER_MINUTES)
    overdue_window = timedelta(hours=SMART_POLLING_OVERDUE_WINDOW_HOURS)

    upcoming_targets = [ts + buffer for ts in times if ts + buffer > now_utc]
    overdue_recent = [
        ts
        for ts in times
        if ts + buffer <= now_utc and (now_utc - ts) <= overdue_window
    ]

    if overdue_recent:
        return timedelta(minutes=SMART_POLLING_RETRY_MINUTES)

    if upcoming_targets:
        delta = min(upcoming_targets) - now_utc
        min_delta = timedelta(minutes=SMART_POLLING_MIN_MINUTES)
        max_delta = timedelta(hours=SMART_POLLING_MAX_HOURS)
        return max(min_delta, min(max_delta, delta))

    return fallback
