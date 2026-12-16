from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any, Dict, List
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from nuckelavee.app import create_app
from nuckelavee.config import Settings
from nuckelavee.controls import CONTROLS
from nuckelavee.tuya_client import TuyaDeviceSnapshot, TuyaPropertySpec

PROFILE_PATH = str(Path(__file__).resolve().parents[1] / "profiles" / "zwh-820wi-v3.dp-map.json")


@pytest.mark.asyncio
async def test_v2_controls_and_tank(tmp_path):
    tuya = FakeTuyaClient()
    dps = tuya.snapshot.dps_by_code
    dps.update(switch=True, sleep=True, ramp_rate="Off")
    settings = Settings(
        db_path=str(tmp_path / "test.db"), dp_map_path=PROFILE_PATH,
        st_device_profile_id="v2", st_zerowell_namespace="example123",
    )
    service = create_app(settings, tuya, enable_poller=False).state.schema_service
    airflow = "example123.zerowellAirflow"

    async def send(cap, command, args, component="main"):
        response = await service._handle_command("test", [{
            "externalDeviceId": tuya.snapshot.device_id,
            "commands": [dict(component=component, capability=cap, command=command, arguments=args)],
        }])
        return response["deviceState"][0]

    try:
        for choice, level in zip(("auto", "low", "medium", "high"), ("Auto", "Low", "Medium", "Turbo")):
            result = await send(airflow, "setAirflow", [choice])
            assert dps["level"] == level and dps["sleep"] is False
            states = result["states"]
            assert next(x["value"] for x in states if x["capability"] == airflow) == choice
            assert not any(x["component"] == "cleanmode" or x["capability"] in
                           ("st.airPurifierFanMode", "st.fanSpeed", "st.waterSensor") for x in states)
        await send("st.switch", "on", [], "sleepmode")
        assert dps["sleep"] and dps["level"] == "Turbo"
        for action, expected in (("on", "Auto"), ("off", "Off")):
            result = await send("st.switch", action, [], "display")
            assert tuya.issued_updates[-1] == {"ramp_rate": expected}
            assert next(x["value"] for x in result["states"] if x["component"] == "display") == action
        count = len(tuya.issued_updates)
        for cap, cmd, arg in ((airflow, "setAirflow", "off"), (airflow, "setAirflow", "sleep"),
                              ("st.fanSpeed", "setFanSpeed", 0), ("st.switchLevel", "setLevel", 0)):
            assert "deviceError" in await send(cap, cmd, [arg])
        assert len(tuya.issued_updates) == count and dps["switch"]
        for fault, value in ((0, "enough"), (1, "low"), (2, "check"), (3, "check"), (None, "unknown")):
            dps["fault"] = fault
            result = await send("st.refresh", "refresh", [])
            assert next(x["value"] for x in result["states"] if x["attribute"] == "tank") == value
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_single_component_commands(tmp_path):
    tuya = FakeTuyaClient()
    tuya.snapshot.dps_by_code.update(
        switch=True, switch_1=False, switch_8=False, adjust_humidity="normal",
        ramp_rate="Off", auto_humidity_adj="55", countdown_set="cancel",
    )
    settings = Settings(
        db_path=str(tmp_path / "v3.db"), dp_map_path=PROFILE_PATH,
        st_device_profile_id="v4", st_zerowell_namespace="example123", st_single_component=True,
    )
    service = create_app(settings, tuya, enable_poller=False).state.schema_service
    codes = {
        "Sleep": "sleep", "Lock": "child_lock", "Light": "ramp_rate", "Timer": "countdown_set",
        "Target": "auto_humidity_adj", "Mute": "switch_1", "Offset": "adjust_humidity",
        "Display": "switch_8",
    }

    async def send(control, value, component="main"):
        response = await service._handle_command("test", [{
            "externalDeviceId": tuya.snapshot.device_id,
            "commands": [dict(component=component, capability="example123." + control.capability,
                              command=control.command, arguments=[value])],
        }])
        return response["deviceState"][0]

    try:
        assert {control.name for control in CONTROLS} == codes.keys()
        display = next(c for c in CONTROLS if c.name == "Display")
        for key, disabled in (("on", False), ("off", True)):
            assert display.decode(disabled) == key
            await send(display, key)
            assert tuya.issued_updates[-1] == {"switch_8": disabled}
            assert tuya.snapshot.dps_by_code["ramp_rate"] == "Off"
        for control in CONTROLS:
            for key, (raw, _, _) in control.choices.items():
                states = (await send(control, key))["states"]
                assert tuya.issued_updates[-1] == {codes[control.name]: raw}
                assert {s["component"] for s in states} == {"main"}
                assert next(s["value"] for s in states if s["attribute"] == control.attribute) == key
                logical = service.mapper.snapshot_to_logical(tuya.snapshot)
                assert service.build_full_device_state_entries(logical)[0]["states"] == states
            count = len(tuya.issued_updates)
            assert "deviceError" in await send(control, "invalid")
            assert "deviceError" in await send(control, key, "childlock")
            assert len(tuya.issued_updates) == count
    finally:
        await service.aclose()


class FakeTuyaClient:
    def __init__(self):
        self.issued_updates: List[Dict[str, Any]] = []
        self.snapshot = TuyaDeviceSnapshot(
            device_id="zwh820_dorm_1",
            name="테스트용 제로웰 가습기",
            product_id="pid_820v3",
            product_name="ZWH-820WI_V3",
            category="jsq",
            online=True,
            local_key="0" * 16,  # Dummy key for the simulated device.
            dps_by_code={
                "switch": False,
                "level": "Medium",
                "sleep": False,
                "child_lock": False,
                "humidity_current": 450,
                "temp_current": 229,
                "tvoc": 300,
                "tvoc_quality_value": "good",
                "filter_life": 0,
                "fault": 0,
            },
            specs_by_code={
                "switch": TuyaPropertySpec(1, "switch", "rw", "bool", {"type": "bool"}),
                "level": TuyaPropertySpec(
                    23,
                    "level",
                    "rw",
                    "enum",
                    {"type": "enum", "range": ["Low", "Medium", "Turbo", "Auto"]},
                ),
                "sleep": TuyaPropertySpec(16, "sleep", "rw", "bool", {"type": "bool"}),
                "child_lock": TuyaPropertySpec(29, "child_lock", "rw", "bool", {"type": "bool"}),
                "humidity_current": TuyaPropertySpec(
                    14,
                    "humidity_current",
                    "ro",
                    "value",
                    {"type": "value", "min": 0, "max": 1000, "scale": 1},
                ),
                "temp_current": TuyaPropertySpec(
                    10,
                    "temp_current",
                    "ro",
                    "value",
                    {"type": "value", "min": 0, "max": 500, "scale": 1},
                ),
                "tvoc": TuyaPropertySpec(
                    32, "tvoc", "ro", "value", {"type": "value", "min": 0, "max": 99999}
                ),
                "tvoc_quality_value": TuyaPropertySpec(
                    106,
                    "tvoc_quality_value",
                    "ro",
                    "enum",
                    {"type": "enum", "range": ["great", "mild", "good", "medium", "severe"]},
                ),
                "filter_life": TuyaPropertySpec(
                    33, "filter_life", "ro", "value", {"type": "value", "min": 0, "max": 100}
                ),
                "fault": TuyaPropertySpec(
                    22, "fault", "ro", "bitmap", {"type": "bitmap", "label": ["lack_water"]}
                ),
            },
        )

    async def list_devices(self, configured_ids=None, categories=None):
        return [
            {
                "id": self.snapshot.device_id,
                "name": self.snapshot.name,
                "product_name": self.snapshot.product_name,
                "category": "jsq",
            }
        ]

    async def get_device_snapshot(self, device_id: str) -> TuyaDeviceSnapshot:
        assert device_id == self.snapshot.device_id
        return self.snapshot

    async def send_dp_updates(self, device_id: str, updates: Dict[str, Any]) -> None:
        assert device_id == self.snapshot.device_id
        self.issued_updates.append(updates)
        self.snapshot.dps_by_code.update(updates)

    async def aclose(self) -> None:
        pass


@pytest.mark.asyncio
async def test_full_st_schema_lifecycle_and_proactive_callback(tmp_path):
    st_pushed_events: List[Dict[str, Any]] = []

    def st_cloud_mock(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        if str(request.url) == "https://c2c-ap.smartthings.com/oauth/token":
            assert body["headers"]["interactionType"] == "accessTokenRequest"
            return httpx.Response(
                200,
                json={
                    "headers": body["headers"],
                    "callbackAuthentication": {
                        "tokenType": "Bearer",
                        "accessToken": "st_cb_access_001",
                        "refreshToken": "st_cb_refresh_001",
                        "expiresIn": 86400,
                    },
                },
            )
        if str(request.url) == "https://c2c-ap.smartthings.com/device/events":
            assert body["headers"]["interactionType"] == "stateCallback"
            assert body["authentication"]["token"] == "st_cb_access_001"
            st_pushed_events.append(body)
            return httpx.Response(200, json={})
        return httpx.Response(404)

    settings = Settings(
        db_path=str(tmp_path / "test.db"),
        dp_map_path=PROFILE_PATH,
        tuya_access_id="tuya_id",
        tuya_access_secret="tuya_sec",
        oauth_client_id="st-oauth-id",
        oauth_client_secret="st-oauth-secret-12345",
        admin_pin="9482",
        st_client_id="st-cb-client-id",
        st_client_secret="st-cb-client-secret",
        st_device_profile_id="profile-uuid-zwh820-v3",
    )

    fake_tuya = FakeTuyaClient()
    async with httpx.AsyncClient(transport=httpx.MockTransport(st_cloud_mock)) as mock_st_http:
        app = create_app(
            settings=settings,
            tuya_client=fake_tuya,
            st_http_client=mock_st_http,
            enable_poller=False,
        )

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="https://st.example.com") as client:
            # 1. Health check
            hz = await client.get("/healthz")
            assert hz.status_code == 200
            assert hz.json()["model"] == "ZWH-820WI_V3"

            # 2. OAuth2 Authorize (wrong PIN -> 401, right PIN -> 302 with code)
            redirect_uri = "https://c2c-ap.smartthings.com/oauth/callback"
            bad_res = await client.post(
                "/oauth/authorize",
                data={
                    "client_id": "st-oauth-id",
                    "redirect_uri": redirect_uri,
                    "state": "xyz_state",
                    "scope": "app",
                    "pin": "0000",
                },
            )
            assert bad_res.status_code == 401

            auth_res = await client.post(
                "/oauth/authorize",
                data={
                    "client_id": "st-oauth-id",
                    "redirect_uri": redirect_uri,
                    "state": "xyz_state",
                    "scope": "app",
                    "pin": "9482",
                },
                follow_redirects=False,
            )
            assert auth_res.status_code == 302
            loc = urlparse(auth_res.headers["location"])
            qs = parse_qs(loc.query)
            assert qs["state"] == ["xyz_state"]
            auth_code = qs["code"][0]

            # 3. OAuth2 Token exchange with HTTP Basic Auth (just like SmartThings Cloud!)
            basic = base64.b64encode(b"st-oauth-id:st-oauth-secret-12345").decode("ascii")
            tok_res = await client.post(
                "/oauth/token",
                headers={"Authorization": f"Basic {basic}"},
                data={
                    "grant_type": "authorization_code",
                    "code": auth_code,
                    "redirect_uri": redirect_uri,
                },
            )
            assert tok_res.status_code == 200
            tok_data = tok_res.json()
            access_token = tok_data["access_token"]
            refresh_token = tok_data["refresh_token"]

            # 4. Discovery Request
            disc_res = await client.post(
                "/st/schema",
                json={
                    "headers": {
                        "schema": "st-schema",
                        "version": "1.0",
                        "interactionType": "discoveryRequest",
                        "requestId": "req-disc-1",
                    },
                    "authentication": {"tokenType": "Bearer", "token": access_token},
                },
            )
            assert disc_res.status_code == 200
            disc_body = disc_res.json()
            assert disc_body["headers"]["interactionType"] == "discoveryResponse"
            assert len(disc_body["devices"]) == 1
            assert disc_body["devices"][0]["externalDeviceId"] == "zwh820_dorm_1"
            assert disc_body["devices"][0]["deviceHandlerType"] == "profile-uuid-zwh820-v3"

            # 5. State Refresh Request (verify zero None/null `unit` fields!)
            ref_res = await client.post(
                "/st/schema",
                json={
                    "headers": {
                        "schema": "st-schema",
                        "version": "1.0",
                        "interactionType": "stateRefreshRequest",
                        "requestId": "req-ref-1",
                    },
                    "authentication": {"tokenType": "Bearer", "token": access_token},
                    "devices": [{"externalDeviceId": "zwh820_dorm_1"}],
                },
            )
            ref_body = ref_res.json()
            states = ref_body["deviceState"][0]["states"]
            for s in states:
                assert "unit" not in s or s["unit"] is not None
            hum_state = next(
                s for s in states if s["capability"] == "st.relativeHumidityMeasurement"
            )
            assert hum_state["value"] == 45
            assert hum_state["unit"] == "%"
            tvoc_state = next(
                s for s in states if s["capability"] == "st.tvocMeasurement"
            )
            assert tvoc_state["value"] == 0.3
            assert tvoc_state["unit"] == "ppm"
            fan_mode_state = next(
                s
                for s in states
                if s["capability"] == "st.airPurifierFanMode"
                and s["attribute"] == "airPurifierFanMode"
            )
            assert fan_mode_state["value"] == "off"
            assert not any(s["capability"] == "st.switchLevel" for s in states)

            # 5b. Pull-to-refresh command (st.refresh) performs zero Tuya writes and returns fresh states
            refresh_cmd = await client.post(
                "/st/schema",
                json={
                    "headers": {
                        "schema": "st-schema",
                        "version": "1.0",
                        "interactionType": "commandRequest",
                        "requestId": "req-cmd-refresh",
                    },
                    "authentication": {"tokenType": "Bearer", "token": access_token},
                    "devices": [
                        {
                            "externalDeviceId": "zwh820_dorm_1",
                            "commands": [
                                {
                                    "component": "main",
                                    "capability": "st.refresh",
                                    "command": "refresh",
                                    "arguments": [],
                                }
                            ],
                        }
                    ],
                },
            )
            assert refresh_cmd.status_code == 200
            assert "deviceError" not in refresh_cmd.json()["deviceState"][0]
            assert len(fake_tuya.issued_updates) == 0

            # 6. Command Request: Set FanSpeed=3 (Turbo) + SleepMode=on + ChildLock=on
            cmd_res = await client.post(
                "/st/schema",
                json={
                    "headers": {
                        "schema": "st-schema",
                        "version": "1.0",
                        "interactionType": "commandRequest",
                        "requestId": "req-cmd-1",
                    },
                    "authentication": {"tokenType": "Bearer", "token": access_token},
                    "devices": [
                        {
                            "externalDeviceId": "zwh820_dorm_1",
                            "commands": [
                                {
                                    "component": "main",
                                    "capability": "st.fanSpeed",
                                    "command": "setFanSpeed",
                                    "arguments": [3],
                                },
                                {
                                    "component": "sleepMode",
                                    "capability": "st.switch",
                                    "command": "on",
                                    "arguments": [],
                                },
                                {
                                    "component": "childLock",
                                    "capability": "st.switch",
                                    "command": "on",
                                    "arguments": [],
                                },
                            ],
                        }
                    ],
                },
            )
            cmd_body = cmd_res.json()
            assert cmd_body["headers"]["interactionType"] == "commandResponse"
            assert fake_tuya.issued_updates[-1] == {
                "switch": True,
                "level": "Turbo",
                "sleep": True,
                "child_lock": True,
            }

            # 7. grantCallbackAccess + Proactive State Sync on physical humidity change
            grant_res = await client.post(
                "/st/schema",
                json={
                    "headers": {
                        "schema": "st-schema",
                        "version": "1.0",
                        "interactionType": "grantCallbackAccess",
                        "requestId": "req-grant-1",
                    },
                    "authentication": {"tokenType": "Bearer", "token": access_token},
                    "callbackAuthentication": {
                        "grantType": "authorization_code",
                        "scope": "callback-access",
                        "code": "st-cb-code-999",
                        "clientId": "st-cb-client-id",
                    },
                    "callbackUrls": {
                        "oauthToken": "https://c2c-ap.smartthings.com/oauth/token",
                        "stateCallback": "https://c2c-ap.smartthings.com/device/events",
                    },
                },
            )
            assert grant_res.status_code == 200
            assert "globalError" not in grant_res.json()

            # Initial sync pushes baseline state
            pushed = await app.state.poller.sync_once()
            assert pushed == 1
            # Second sync with no DP changes pushes 0 events!
            pushed_unchanged = await app.state.poller.sync_once()
            assert pushed_unchanged == 0
            # Physical humidity rises from 45% -> 58% and water runs out -> pushes 1 event!
            fake_tuya.snapshot.dps_by_code["humidity_current"] = 580
            fake_tuya.snapshot.dps_by_code["fault"] = 1
            pushed_changed = await app.state.poller.sync_once()
            assert pushed_changed == 1
            latest_states = st_pushed_events[-1]["deviceState"][0]["states"]
            assert any(
                s["capability"] == "st.waterSensor" and s["value"] == "dry"
                for s in latest_states
            )

            # 8. Refresh OAuth token preserves active SmartThings callback binding
            ref_tok_res = await client.post(
                "/oauth/token",
                headers={"Authorization": f"Basic {basic}"},
                data={"grant_type": "refresh_token", "refresh_token": refresh_token},
            )
            assert ref_tok_res.status_code == 200
            new_access_token = ref_tok_res.json()["access_token"]

            # 9. integrationDeleted cleans up tokens and callbacks
            del_res = await client.post(
                "/st/schema",
                json={
                    "headers": {
                        "schema": "st-schema",
                        "version": "1.0",
                        "interactionType": "integrationDeleted",
                        "requestId": "req-del-1",
                    },
                    "authentication": {"tokenType": "Bearer", "token": new_access_token},
                },
            )
            assert del_res.status_code == 200
            assert len(app.state.store.list_st_callbacks()) == 0


@pytest.mark.asyncio
async def test_fallback_c2c_dimmer_and_virtual_switches_mode(tmp_path):
    settings = Settings(
        db_path=str(tmp_path / "fallback.db"),
        dp_map_path=PROFILE_PATH,
        tuya_access_id="tuya_id",
        tuya_access_secret="tuya_sec",
        oauth_client_id="st-oauth-id",
        oauth_client_secret="st-oauth-secret-12345",
        admin_pin="1234",
        st_device_profile_id="",  # Fallback mode!
        st_expose_virtual_controls=True,
    )
    fake_tuya = FakeTuyaClient()
    app = create_app(settings=settings, tuya_client=fake_tuya, enable_poller=False)
    token = app.state.store.issue_oauth_tokens("st-oauth-id").access_token

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://st.example.com"
    ) as client:
        disc = (
            await client.post(
                "/st/schema",
                json={
                    "headers": {
                        "schema": "st-schema",
                        "version": "1.0",
                        "interactionType": "discoveryRequest",
                        "requestId": "r1",
                    },
                    "authentication": {"tokenType": "Bearer", "token": token},
                },
            )
        ).json()
        assert len(disc["devices"]) == 5
        by_id = {d["externalDeviceId"]: d for d in disc["devices"]}
        assert by_id["zwh820_dorm_1"]["deviceHandlerType"] == "c2c-dimmer"
        assert by_id["zwh820_dorm_1::env_sensor"]["deviceHandlerType"] == "c2c-humidity"
        assert by_id["zwh820_dorm_1::clean_mode"]["deviceHandlerType"] == "c2c-switch"
        assert by_id["zwh820_dorm_1::sleep_mode"]["deviceHandlerType"] == "c2c-switch"
        assert by_id["zwh820_dorm_1::child_lock"]["deviceHandlerType"] == "c2c-switch"

        # Toggle virtual Clean Mode switch ON -> turns main power ON + level="Auto"
        cmd = (
            await client.post(
                "/st/schema",
                json={
                    "headers": {
                        "schema": "st-schema",
                        "version": "1.0",
                        "interactionType": "commandRequest",
                        "requestId": "r2",
                    },
                    "authentication": {"tokenType": "Bearer", "token": token},
                    "devices": [
                        {
                            "externalDeviceId": "zwh820_dorm_1::clean_mode",
                            "commands": [
                                {
                                    "component": "main",
                                    "capability": "st.switch",
                                    "command": "on",
                                    "arguments": [],
                                }
                            ],
                        }
                    ],
                },
            )
        ).json()
        assert fake_tuya.issued_updates[-1] == {"switch": True, "level": "Auto"}
        st_vals = {
            s["attribute"]: s["value"] for s in cmd["deviceState"][0]["states"]
        }
        assert st_vals["switch"] == "on"
