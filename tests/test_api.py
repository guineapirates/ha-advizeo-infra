"""Unit tests for the Advizeo Infra API client and normalization helpers."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import aiohttp
from aiohttp import web
import pytest

from custom_components.advizeo_infra.api import (
    AdvizeoApiClient,
    AdvizeoAuthError,
    AdvizeoGateway,
    compute_next_poll_interval,
    normalize_measurement,
    parse_iso_datetime,
)


def test_normalize_measurement_units() -> None:
    """Verify Wh->kWh, heat m3->diagnostic heat_volume, and water m3->water."""
    val, unit, key, dc, diag = normalize_measurement(
        "Heat meter energy in watt-hours", 1209000.0, "Wh", "heat"
    )
    assert val == 1209.0
    assert unit == "kWh"
    assert key == "energy"
    assert dc == "energy"
    assert diag is False

    val, unit, key, dc, diag = normalize_measurement(
        "Heat meter energy in megawatt-hours", 2.5, "MWh", "heat"
    )
    assert val == 2500.0
    assert unit == "kWh"
    assert dc == "energy"

    val, unit, key, dc, diag = normalize_measurement(
        "Heat meter volume in cubic meters", 259.201, "m3", "heat"
    )
    assert val == 259.201
    assert unit == "m³"
    assert key == "heat_volume"
    assert dc is None
    assert diag is True

    val, unit, key, dc, diag = normalize_measurement(
        "Water volume in cubic meters", 23.289, "m3", "cold_water_supply"
    )
    assert val == 23.289
    assert unit == "m³"
    assert key == "water"
    assert dc == "water"
    assert diag is False


def test_parse_iso_datetime_variants() -> None:
    """Verify Z, UTC suffix, offset, and invalid/NA strings."""
    dt1 = parse_iso_datetime("2026-12-09T09:01:50.000Z")
    assert dt1 == datetime(2026, 12, 9, 9, 1, 50, tzinfo=timezone.utc)

    dt2 = parse_iso_datetime("2026-12-09 09:01:50 UTC")
    assert dt2 == datetime(2026, 12, 9, 9, 1, 50, tzinfo=timezone.utc)

    assert parse_iso_datetime("NA") is None
    assert parse_iso_datetime(None) is None
    assert parse_iso_datetime("") is None


@pytest.mark.asyncio
async def test_client_login_fetch_active_only_and_token_refresh(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test login cookie extraction, 401 token refresh, and active-only filtering."""
    state = {"token_seq": 0, "expired_once": False}

    async def handle_login(request: web.Request) -> web.Response:
        form = await request.post()
        if form.get("email") != "user@example.com" or form.get("password") != "secret":
            return web.json_response({"error": "invalid"}, status=401)
        state["token_seq"] += 1
        tok = f"tok_{state['token_seq']}"
        resp = web.json_response({"type": "redirect", "status": 303, "location": "/100"})
        resp.set_cookie("token", tok, httponly=True, path="/")
        resp.set_cookie("workspace", "100", httponly=True, path="/")
        return resp

    def _authorized(request: web.Request) -> bool:
        auth = request.headers.get("Authorization")
        acct = request.headers.get("X-Account-Id")
        if acct != "100":
            return False
        if auth == "Bearer tok_1" and not state["expired_once"]:
            return True
        if auth == "Bearer tok_2":
            return True
        return False

    async def handle_real_estates(request: web.Request) -> web.Response:
        if not _authorized(request):
            return web.Response(status=401)
        return web.json_response(
            {
                "data": [
                    {
                        "id": "1",
                        "type": "real-estates",
                        "attributes": {
                            "name": "Example Building",
                            "identification-key": "EX0001",
                        },
                    }
                ],
                "links": {},
            },
            content_type="application/vnd.api+json",
        )

    async def handle_estate_units(request: web.Request) -> web.Response:
        if not _authorized(request):
            return web.Response(status=401)
        return web.json_response(
            {
                "data": [
                    {
                        "id": "10",
                        "type": "estate-units",
                        "attributes": {
                            "name": "Unit A",
                            "identification-key": "EX0001-0001",
                        },
                    }
                ],
                "links": {},
            },
            content_type="application/vnd.api+json",
        )

    async def handle_meter_points(request: web.Request) -> web.Response:
        if not _authorized(request):
            return web.Response(status=401)
        return web.json_response(
            {
                "data": [
                    {
                        "id": "201",
                        "type": "meter-points",
                        "attributes": {
                            "name": "Basement",
                            "category": "heat",
                            "active": True,
                            "remark": None,
                            "breadcrumbs": [
                                {"id": 10, "class": "EstateUnit", "breadcrumb_name": "Unit A"}
                            ],
                        },
                    },
                    {
                        "id": "202",
                        "type": "meter-points",
                        "attributes": {
                            "name": "Basement",
                            "category": "cold_water_supply",
                            "active": False,
                            "breadcrumbs": [],
                        },
                    },
                ],
                "links": {},
            },
            content_type="application/vnd.api+json",
        )

    async def handle_mp_meters(request: web.Request) -> web.Response:
        if not _authorized(request):
            return web.Response(status=401)
        mp_id = request.match_info["mp_id"]
        if mp_id == "201":
            return web.json_response(
                {
                    "data": [
                        {
                            "id": "9001",
                            "type": "meters",
                            "attributes": {
                                "identifier": "MTR-ACTIVE",
                                "is-deactivated": False,
                                "end-time": None,
                                "installation-status": "installed",
                                "last-message-at": "2026-12-09T13:01:55.000Z",
                                "online-status": {
                                    "status": "online",
                                    "receiving-gateways": [
                                        {
                                            "meter-rssi": 65,
                                            "last-received-at": "2026-12-09T13:01:55.000Z",
                                        }
                                    ],
                                },
                            },
                        },
                        {
                            "id": "9000",
                            "type": "meters",
                            "attributes": {
                                "identifier": "MTR-OLD",
                                "is-deactivated": True,
                                "end-time": "2026-07-01T00:00:00.000Z",
                                "installation-status": "uninstalled",
                            },
                        },
                    ],
                    "links": {},
                },
                content_type="application/vnd.api+json",
            )
        return web.json_response({"data": []}, content_type="application/vnd.api+json")

    async def handle_meter_values(request: web.Request) -> web.Response:
        # Force one 401 expiration on first meter-values call to verify retry
        if request.headers.get("Authorization") == "Bearer tok_1" and not state["expired_once"]:
            state["expired_once"] = True
            return web.Response(status=401)
        if not _authorized(request):
            return web.Response(status=401)
        return web.json_response(
            {
                "data": [
                    {
                        "id": "v1",
                        "attributes": {
                            "value": "450000.0",
                            "unit": "Wh",
                            "description": "Heat meter energy in watt-hours",
                            "timestamp": "2026-12-09T09:00:00.000Z",
                        },
                    },
                    {
                        "id": "v2",
                        "attributes": {
                            "value": "120.5",
                            "unit": "m3",
                            "description": "Heat meter volume in cubic meters",
                            "timestamp": "2026-12-09T09:00:00.000Z",
                        },
                    },
                ],
                "links": {},
            },
            content_type="application/vnd.api+json",
        )

    async def handle_gateways(request: web.Request) -> web.Response:
        if not _authorized(request):
            return web.Response(status=401)
        return web.json_response(
            {
                "data": [
                    {
                        "id": "501",
                        "type": "gateways",
                        "attributes": {
                            "serial-number": "GW-12345",
                            "disabled": False,
                            "uninstallation-time": None,
                            "firmware-version": "1.3.00",
                            "mivd": "APO-12345-4-49",
                            "online-status": {
                                "status": "online",
                                "last-response-at": "2026-12-13T13:05:00.000Z",
                            },
                            "current-heartbeat": {
                                "battery": "95",
                                "mobile-signal": "-80",
                                "supply-voltage": "3.3",
                                "cpu-temp": "12.5",
                                "device-type": "mCON-4",
                                "timestamp": "2026-12-13T13:01:00.000Z",
                                "next-sample-time": "2026-12-16T09:00:00Z",
                                "next-transmission-time": "2026-12-14T13:00:00Z",
                                "lost-frames": "2",
                                "transmitted-frames": "100",
                                "saved-frames": "102",
                            },
                        },
                    },
                    {
                        "id": "502",
                        "type": "gateways",
                        "attributes": {
                            "serial-number": "GW-DISABLED",
                            "disabled": True,
                            "uninstallation-time": None,
                        },
                    },
                ],
                "links": {},
            },
            content_type="application/vnd.api+json",
        )

    app = web.Application()
    app.router.add_post("/auth/login", handle_login)
    app.router.add_get("/v0/real-estates", handle_real_estates)
    app.router.add_get("/v0/estate-units", handle_estate_units)
    app.router.add_get("/v0/meter-points", handle_meter_points)
    app.router.add_get("/v0/meter-points/{mp_id}/meters", handle_mp_meters)
    app.router.add_get("/v0/meters/{meter_id}/meter-values", handle_meter_values)
    app.router.add_get("/v0/gateways", handle_gateways)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
    base_url = f"http://127.0.0.1:{port}"

    import custom_components.advizeo_infra.api as api_mod

    monkeypatch.setattr(api_mod, "PORTAL_ORIGIN", base_url)
    monkeypatch.setattr(api_mod, "PORTAL_LOGIN_URL", f"{base_url}/auth/login")
    monkeypatch.setattr(api_mod, "API_BASE_URL", base_url)

    try:
        async with aiohttp.ClientSession() as session:
            bad_client = AdvizeoApiClient(session, "user@example.com", "wrong")
            with pytest.raises(AdvizeoAuthError):
                await bad_client.async_login()

            client = AdvizeoApiClient(session, "user@example.com", "secret")
            data = await client.async_fetch_all()

            assert data.account_id == "100"
            assert list(data.meters.keys()) == ["201"]
            meter = data.meters["201"]
            assert meter.identifier == "MTR-ACTIVE"
            assert meter.rssi == 65
            assert meter.measurements["energy"].value == 450.0
            assert meter.measurements["energy"].unit == "kWh"
            assert meter.measurements["heat_volume"].value == 120.5
            assert meter.measurements["heat_volume"].is_diagnostic is True

            assert list(data.gateways.keys()) == ["501"]
            gw = data.gateways["501"]
            assert gw.online is True
            assert gw.battery == 95.0
            assert gw.mobile_signal == -80.0
            assert gw.lost_frames == 2
            assert state["token_seq"] == 2
    finally:
        await runner.cleanup()


def _make_gateway(
    gw_id: str, next_transmission: datetime | None
) -> AdvizeoGateway:
    return AdvizeoGateway(
        gateway_id=gw_id,
        serial_number=f"GW-{gw_id}",
        mivd=None,
        device_type="mCON-4",
        firmware_version="1.3.00",
        online=True,
        online_status="online",
        last_response_at=None,
        battery=95.0,
        mobile_signal=-80.0,
        supply_voltage=3.3,
        cpu_temp=12.0,
        heartbeat_timestamp=None,
        next_sample_time=None,
        next_transmission_time=next_transmission,
        lost_frames=0,
        transmitted_frames=10,
        saved_frames=10,
    )


def test_compute_next_poll_interval() -> None:
    """Verify smart polling schedule, clamping, overdue retry, and fallbacks."""
    now = datetime(2026, 12, 13, 13, 0, tzinfo=timezone.utc)

    # Disabled smart polling uses fallback
    gw = _make_gateway("1", datetime(2026, 12, 14, 13, 0, tzinfo=timezone.utc))
    assert compute_next_poll_interval([gw], now, fallback_hours=6, smart_polling=False) == timedelta(hours=6)

    # No gateways / no timestamp uses fallback
    assert compute_next_poll_interval([], now, fallback_hours=6) == timedelta(hours=6)
    assert compute_next_poll_interval([_make_gateway("1", None)], now, fallback_hours=6) == timedelta(hours=6)

    # Normal upcoming transmission: 24h away -> 24h + 15m buffer = 24h15m
    assert compute_next_poll_interval([gw], now, fallback_hours=6) == timedelta(hours=24, minutes=15)

    # Clamps minimum to 15 minutes when transmission+buffer is only 5 minutes away
    very_soon = _make_gateway("1", now - timedelta(minutes=10))
    assert compute_next_poll_interval([very_soon], now, fallback_hours=6) == timedelta(minutes=15)

    # Overdue within 2h window -> retries after 30 minutes
    overdue = _make_gateway("1", now - timedelta(minutes=25))
    assert compute_next_poll_interval([overdue], now, fallback_hours=6) == timedelta(minutes=30)

    # Stale (>2h past) -> falls back to fallback_hours
    stale = _make_gateway("1", now - timedelta(hours=3))
    assert compute_next_poll_interval([stale], now, fallback_hours=6) == timedelta(hours=6)

    # Multiple gateways -> picks earliest upcoming target
    later = _make_gateway("2", datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc))
    sooner = _make_gateway("3", datetime(2026, 12, 13, 18, 0, tzinfo=timezone.utc))
    assert compute_next_poll_interval([later, sooner], now, fallback_hours=6) == timedelta(hours=5, minutes=15)
