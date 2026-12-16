from __future__ import annotations

import logging
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

import httpx

from .config import Settings
from .controls import CONTROLS
from .dp_mapper import DPMapper, HumidifierLogicalState
from .store import SQLiteStore, STCallbackRecord
from .tuya_client import TuyaAPIError, TuyaCloudClient, TuyaDeviceSnapshot

logger = logging.getLogger(__name__)

VIRTUAL_SENSOR_SUFFIX = "::env_sensor"
VIRTUAL_CLEAN_SUFFIX = "::clean_mode"
VIRTUAL_SLEEP_SUFFIX = "::sleep_mode"
VIRTUAL_LOCK_SUFFIX = "::child_lock"


def _make_headers(interaction_type: str, request_id: str) -> Dict[str, str]:
    return {
        "schema": "st-schema",
        "version": "1.0",
        "interactionType": interaction_type,
        "requestId": request_id,
    }


def _make_state(
    component: str,
    capability: str,
    attribute: str,
    value: Any,
    unit: Optional[str] = None,
) -> Dict[str, Any]:
    """Build an st-schema state dict, strictly omitting optional null keys."""
    entry: Dict[str, Any] = {
        "component": component,
        "capability": capability,
        "attribute": attribute,
        "value": value,
    }
    if unit is not None:
        entry["unit"] = unit
    return entry


def _split_external_id(external_id: str) -> Tuple[str, str]:
    """Split virtual sub-device suffix if present -> (tuya_device_id, role)."""
    for suffix, role in (
        (VIRTUAL_SENSOR_SUFFIX, "env_sensor"),
        (VIRTUAL_CLEAN_SUFFIX, "clean_mode"),
        (VIRTUAL_SLEEP_SUFFIX, "sleep_mode"),
        (VIRTUAL_LOCK_SUFFIX, "child_lock"),
    ):
        if external_id.endswith(suffix):
            return external_id[: -len(suffix)], role
    return external_id, "main"


class SmartThingsSchemaService:
    """Official st-schema v1.0 Cloud Connector handler and proactive stateCallback pusher."""

    def __init__(
        self,
        settings: Settings,
        tuya: TuyaCloudClient,
        mapper: DPMapper,
        store: SQLiteStore,
        http_client: Optional[httpx.AsyncClient] = None,
    ):
        self.settings = settings
        self.tuya = tuya
        self.mapper = mapper
        self.store = store
        self._external_http = http_client is not None
        self._http = http_client or httpx.AsyncClient(timeout=15.0)

    async def aclose(self) -> None:
        if not self._external_http:
            await self._http.aclose()

    @property
    def uses_custom_profile(self) -> bool:
        return bool(self.settings.st_device_profile_id)

    def build_st_states_for_logical(
        self, logical: HumidifierLogicalState, role: str = "main"
    ) -> List[Dict[str, Any]]:
        health = "online" if logical.online else "offline"

        if role == "env_sensor":
            states = [
                _make_state("main", "st.healthCheck", "healthStatus", health),
                _make_state("main", "st.battery", "battery", 100, unit="%"),
            ]
            if logical.current_humidity is not None:
                states.append(
                    _make_state(
                        "main",
                        "st.relativeHumidityMeasurement",
                        "humidity",
                        logical.current_humidity,
                        unit="%",
                    )
                )
            if logical.current_temperature_c is not None:
                states.append(
                    _make_state(
                        "main",
                        "st.temperatureMeasurement",
                        "temperature",
                        logical.current_temperature_c,
                        unit="C",
                    )
                )
            return states

        if role == "clean_mode":
            return [
                _make_state("main", "st.healthCheck", "healthStatus", health),
                _make_state(
                    "main",
                    "st.switch",
                    "switch",
                    "on" if (logical.power and logical.clean_mode) else "off",
                ),
            ]

        if role == "sleep_mode":
            return [
                _make_state("main", "st.healthCheck", "healthStatus", health),
                _make_state(
                    "main",
                    "st.switch",
                    "switch",
                    "on" if (logical.power and logical.sleep_mode) else "off",
                ),
            ]

        if role == "child_lock":
            return [
                _make_state("main", "st.healthCheck", "healthStatus", health),
                _make_state("main", "st.switch", "switch", "on" if logical.child_lock else "off"),
            ]

        # Main device states
        states = [
            _make_state("main", "st.healthCheck", "healthStatus", health),
            _make_state("main", "st.switch", "switch", "on" if logical.power else "off"),
        ]

        if not self.uses_custom_profile:
            states.append(
                _make_state(
                    "main", "st.switchLevel", "level", logical.effective_switch_level, unit="%"
                )
            )
        else:
            namespace = self.settings.st_zerowell_namespace
            if namespace:
                states.extend([
                    _make_state("main", f"{namespace}.zerowellAirflow", "airflow", logical.airflow),
                    _make_state("main", f"{namespace}.zerowellTank", "tank", logical.tank_status),
                ])
                if self.settings.st_single_component:
                    for control in CONTROLS:
                        value = logical.control_value(control)
                        if value is not None:
                            states.append(_make_state(
                                "main", f"{namespace}.{control.capability}", control.attribute, value
                            ))
                elif logical.display_on is not None:
                    states.append(_make_state(
                        "display", "st.switch", "switch", "on" if logical.display_on else "off"
                    ))
            else:
                states.extend(
                    [
                        _make_state("main", "st.fanSpeed", "fanSpeed", logical.effective_fan_speed),
                        _make_state(
                            "main",
                            "st.airPurifierFanMode",
                            "supportedAirPurifierFanModes",
                            ["auto", "sleep", "low", "medium", "high"],
                        ),
                        _make_state(
                            "main",
                            "st.airPurifierFanMode",
                            "airPurifierFanMode",
                            logical.effective_air_purifier_fan_mode,
                        ),
                    ]
                )
            if logical.current_humidity is not None:
                states.append(
                    _make_state(
                        "main",
                        "st.relativeHumidityMeasurement",
                        "humidity",
                        logical.current_humidity,
                        unit="%",
                    )
                )
            if logical.current_temperature_c is not None:
                states.append(
                    _make_state(
                        "main",
                        "st.temperatureMeasurement",
                        "temperature",
                        logical.current_temperature_c,
                        unit="C",
                    )
                )
            if logical.tvoc_ppb is not None:
                states.append(
                    _make_state(
                        "main",
                        "st.tvocMeasurement",
                        "tvocLevel",
                        round(logical.tvoc_ppb / 1000.0, 3),
                        unit="ppm",
                    )
                )
            if logical.air_quality_concern is not None:
                states.append(
                    _make_state(
                        "main",
                        "st.airQualityHealthConcern",
                        "airQualityHealthConcern",
                        logical.air_quality_concern,
                    )
                )
            states.append(
                _make_state(
                    "main",
                    "st.filterStatus",
                    "filterStatus",
                    "replace" if logical.filter_needs_replace else "normal",
                )
            )
            if not namespace:
                states.append(
                    _make_state(
                        "cleanmode",
                        "st.switch",
                        "switch",
                        "on" if (logical.power and logical.clean_mode) else "off",
                    )
                )
            if not (namespace and self.settings.st_single_component):
                states.append(
                    _make_state(
                        "sleepmode",
                        "st.switch",
                        "switch",
                        "on" if (logical.power and logical.sleep_mode) else "off",
                    )
                )
                states.append(
                    _make_state(
                        "childlock",
                        "st.switch",
                        "switch",
                        "on" if logical.child_lock else "off",
                    )
                )
            if not namespace:
                states.append(
                    _make_state(
                        "watertank",
                        "st.waterSensor",
                        "water",
                        "dry" if logical.water_shortage else "wet",
                    )
                )

        return states

    async def handle_webhook(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        headers = payload.get("headers")
        if not isinstance(headers, dict):
            return self._global_error(
                "interactionResult",
                uuid.uuid4().hex,
                "BAD-REQUEST",
                "Missing 'headers' object in st-schema request",
            )

        interaction_type = str(headers.get("interactionType") or "")
        request_id = str(headers.get("requestId") or uuid.uuid4().hex)

        auth = payload.get("authentication")
        if not isinstance(auth, dict) or not auth.get("token"):
            return self._global_error(
                self._error_interaction_type(interaction_type),
                request_id,
                "BAD-REQUEST",
                "Missing 'authentication.token' in st-schema request",
            )

        token = str(auth["token"])
        token_status = self.store.validate_access_token(token)
        if interaction_type != "integrationDeleted":
            if token_status == "expired":
                return self._global_error(
                    self._error_interaction_type(interaction_type),
                    request_id,
                    "TOKEN-EXPIRED",
                    "Access token has expired",
                )
            if token_status != "ok":
                return self._global_error(
                    self._error_interaction_type(interaction_type),
                    request_id,
                    "INVALID-TOKEN",
                    "Access token is invalid",
                )

        if interaction_type == "discoveryRequest":
            return await self._handle_discovery(request_id)
        if interaction_type == "stateRefreshRequest":
            return await self._handle_state_refresh(request_id, payload.get("devices") or [])
        if interaction_type == "commandRequest":
            return await self._handle_command(request_id, payload.get("devices") or [])
        if interaction_type == "grantCallbackAccess":
            return await self._handle_grant_callback(request_id, token, payload)
        if interaction_type == "integrationDeleted":
            self.store.revoke_by_access_token(token)
            return {"headers": _make_headers("integrationDeleted", request_id)}
        if interaction_type == "interactionResult":
            logger.warning("SmartThings reported interactionResult: %s", payload)
            return {"headers": _make_headers("interactionResult", request_id)}

        return self._global_error(
            interaction_type or "interactionResult",
            request_id,
            "INVALID-INTERACTION-TYPE",
            f"Unsupported interactionType: {interaction_type}",
        )

    @staticmethod
    def _error_interaction_type(req_type: str) -> str:
        return {
            "discoveryRequest": "discoveryResponse",
            "stateRefreshRequest": "stateRefreshResponse",
            "commandRequest": "commandResponse",
            "grantCallbackAccess": "grantCallbackAccess",
            "integrationDeleted": "integrationDeleted",
        }.get(req_type, req_type or "interactionResult")

    @staticmethod
    def _global_error(
        interaction_type: str, request_id: str, error_enum: str, detail: str
    ) -> Dict[str, Any]:
        return {
            "headers": _make_headers(interaction_type, request_id),
            "globalError": {"errorEnum": error_enum, "detail": detail},
        }

    async def _handle_discovery(self, request_id: str) -> Dict[str, Any]:
        cats = self.mapper.profile.get("tuya_categories") or ["jsq", "kj"]
        raw_devices = await self.tuya.list_devices(
            configured_ids=self.settings.tuya_device_ids or None,
            categories=cats,
        )

        handler_type = (
            self.settings.st_device_profile_id if self.uses_custom_profile else "c2c-dimmer"
        )
        default_model = str(self.mapper.profile.get("model") or "ZWH-820WI_V3")
        manufacturer = str(self.mapper.profile.get("manufacturer") or "ZEROWELL")

        st_devices: List[Dict[str, Any]] = []
        for dev in raw_devices:
            dev_id = str(dev.get("id") or "")
            if not dev_id:
                continue
            friendly = str(
                dev.get("name")
                or self.mapper.profile.get("friendly_name")
                or f"제로웰 가습기 ({default_model})"
            )
            model_name = str(dev.get("product_name") or dev.get("productName") or default_model)

            st_devices.append(
                {
                    "externalDeviceId": dev_id,
                    "friendlyName": friendly,
                    "manufacturerInfo": {
                        "manufacturerName": manufacturer,
                        "modelName": model_name,
                        "hwVersion": "V3",
                        "swVersion": "1.0.7",
                    },
                    "deviceContext": {"categories": ["humidifier"]},
                    "deviceHandlerType": handler_type,
                }
            )

            # Zero-CLI fallback companion devices (instant Temperature/Humidity + Auto + Sleep + ChildLock!)
            if not self.uses_custom_profile and self.settings.st_expose_virtual_controls:
                st_devices.extend(
                    [
                        {
                            "externalDeviceId": f"{dev_id}{VIRTUAL_SENSOR_SUFFIX}",
                            "friendlyName": f"{friendly} - 온습도 센서",
                            "manufacturerInfo": {
                                "manufacturerName": manufacturer,
                                "modelName": f"{model_name} (Temp/Humidity)",
                                "hwVersion": "V3",
                                "swVersion": "1.0.7",
                            },
                            "deviceContext": {"categories": ["TempHumiditySensor"]},
                            "deviceHandlerType": "c2c-humidity",
                        },
                        {
                            "externalDeviceId": f"{dev_id}{VIRTUAL_CLEAN_SUFFIX}",
                            "friendlyName": f"{friendly} - 자동(청정)모드",
                            "manufacturerInfo": {
                                "manufacturerName": manufacturer,
                                "modelName": f"{model_name} (Auto Mode)",
                                "hwVersion": "V3",
                                "swVersion": "1.0.7",
                            },
                            "deviceContext": {"categories": ["switch"]},
                            "deviceHandlerType": "c2c-switch",
                        },
                        {
                            "externalDeviceId": f"{dev_id}{VIRTUAL_SLEEP_SUFFIX}",
                            "friendlyName": f"{friendly} - 수면모드",
                            "manufacturerInfo": {
                                "manufacturerName": manufacturer,
                                "modelName": f"{model_name} (Sleep Mode)",
                                "hwVersion": "V3",
                                "swVersion": "1.0.7",
                            },
                            "deviceContext": {"categories": ["switch"]},
                            "deviceHandlerType": "c2c-switch",
                        },
                        {
                            "externalDeviceId": f"{dev_id}{VIRTUAL_LOCK_SUFFIX}",
                            "friendlyName": f"{friendly} - 차일드락",
                            "manufacturerInfo": {
                                "manufacturerName": manufacturer,
                                "modelName": f"{model_name} (Child Lock)",
                                "hwVersion": "V3",
                                "swVersion": "1.0.7",
                            },
                            "deviceContext": {"categories": ["switch"]},
                            "deviceHandlerType": "c2c-switch",
                        },
                    ]
                )

        return {
            "headers": _make_headers("discoveryResponse", request_id),
            "devices": st_devices,
        }

    async def _handle_state_refresh(
        self, request_id: str, req_devices: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        snapshots: Dict[str, TuyaDeviceSnapshot] = {}
        device_states: List[Dict[str, Any]] = []

        for item in req_devices:
            ext_id = str(item.get("externalDeviceId") or "")
            if not ext_id:
                continue
            tuya_id, role = _split_external_id(ext_id)
            try:
                if tuya_id not in snapshots:
                    snapshots[tuya_id] = await self.tuya.get_device_snapshot(tuya_id)
                logical = self.mapper.snapshot_to_logical(snapshots[tuya_id])
                device_states.append(
                    {
                        "externalDeviceId": ext_id,
                        "states": self.build_st_states_for_logical(logical, role=role),
                    }
                )
            except Exception as exc:
                logger.error("Failed refreshing Tuya device %s: %s", tuya_id, exc)
                device_states.append(
                    {
                        "externalDeviceId": ext_id,
                        "deviceError": [{"errorEnum": "DEVICE-UNAVAILABLE", "detail": str(exc)}],
                    }
                )

        return {
            "headers": _make_headers("stateRefreshResponse", request_id),
            "deviceState": device_states,
        }

    async def _handle_command(
        self, request_id: str, req_devices: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        device_states: List[Dict[str, Any]] = []
        role_to_comp = {
            "clean_mode": "cleanmode",
            "sleep_mode": "sleepmode",
            "child_lock": "childlock",
        }

        for item in req_devices:
            ext_id = str(item.get("externalDeviceId") or "")
            commands = item.get("commands") or []
            if not ext_id:
                continue

            tuya_id, role = _split_external_id(ext_id)
            try:
                snapshot = await self.tuya.get_device_snapshot(tuya_id)
                if not snapshot.online:
                    device_states.append(
                        {
                            "externalDeviceId": ext_id,
                            "deviceError": [
                                {
                                    "errorEnum": "DEVICE-UNAVAILABLE",
                                    "detail": "Humidifier is currently offline in Tuya Cloud",
                                }
                            ],
                        }
                    )
                    continue

                logical = self.mapper.snapshot_to_logical(snapshot)
                merged_updates: Dict[str, Any] = {}

                for cmd in commands:
                    comp = str(cmd.get("component") or "main")
                    cap = str(cmd.get("capability") or "")
                    command_name = str(cmd.get("command") or "")
                    args = list(cmd.get("arguments") or [])

                    effective_comp = role_to_comp.get(role, comp)
                    namespace = self.settings.st_zerowell_namespace
                    if self.uses_custom_profile and namespace:
                        if self.settings.st_single_component:
                            if effective_comp != "main" or role != "main":
                                raise KeyError("Only main is available")
                            control = next((item for item in CONTROLS if
                                            cap.removeprefix("st.") == f"{namespace}.{item.capability}"), None)
                            if control:
                                dp_updates, logical = self.mapper.translate_control(
                                    snapshot, logical, control, command_name, args
                                )
                                merged_updates.update(dp_updates)
                                continue
                        if effective_comp == "main" and cap.removeprefix("st.") == f"{namespace}.zerowellAirflow":
                            if command_name != "setAirflow" or len(args) != 1 or args[0] not in (
                                "auto", "low", "medium", "high"
                            ):
                                raise ValueError("Invalid airflow selection")
                            cap, command_name = "st.airPurifierFanMode", "setAirPurifierFanMode"
                        elif cap.removeprefix("st.") in ("fanSpeed", "airPurifierFanMode", "switchLevel") or effective_comp.lower() == "cleanmode":
                            raise KeyError("Use the airflow selector")
                    dp_updates, logical = self.mapper.translate_st_command(
                        snapshot=snapshot,
                        current_state=logical,
                        component=effective_comp,
                        capability=cap,
                        command=command_name,
                        arguments=args,
                    )
                    merged_updates.update(dp_updates)

                if merged_updates:
                    await self.tuya.send_dp_updates(tuya_id, merged_updates)
                device_states.append(
                    {
                        "externalDeviceId": ext_id,
                        "states": self.build_st_states_for_logical(logical, role=role),
                    }
                )
            except KeyError as exc:
                device_states.append(
                    {
                        "externalDeviceId": ext_id,
                        "deviceError": [
                            {"errorEnum": "CAPABILITY-NOT-SUPPORTED", "detail": str(exc)}
                        ],
                    }
                )
            except ValueError as exc:
                device_states.append(
                    {
                        "externalDeviceId": ext_id,
                        "deviceError": [
                            {"errorEnum": "RESOURCE-CONSTRAINT-VIOLATION", "detail": str(exc)}
                        ],
                    }
                )
            except TuyaAPIError as exc:
                device_states.append(
                    {
                        "externalDeviceId": ext_id,
                        "deviceError": [{"errorEnum": "DEVICE-UNAVAILABLE", "detail": str(exc)}],
                    }
                )

        return {
            "headers": _make_headers("commandResponse", request_id),
            "deviceState": device_states,
        }

    async def _handle_grant_callback(
        self, request_id: str, connector_token: str, payload: Dict[str, Any]
    ) -> Dict[str, Any]:
        cb_auth = payload.get("callbackAuthentication") or {}
        cb_urls = payload.get("callbackUrls") or {}
        incoming_client_id = str(cb_auth.get("clientId") or "")
        code = str(cb_auth.get("code") or "")
        oauth_url = str(cb_urls.get("oauthToken") or "")
        state_url = str(cb_urls.get("stateCallback") or "")

        if self.settings.st_client_id and incoming_client_id != self.settings.st_client_id:
            return self._global_error(
                "grantCallbackAccess",
                request_id,
                "INVALID-CLIENT",
                f"Invalid SmartThings clientId: {incoming_client_id}",
            )

        if not self.settings.st_client_secret or not oauth_url or not code:
            logger.warning(
                "grantCallbackAccess received before ST_CLIENT_SECRET was configured; skipping token exchange"
            )
            return {"headers": _make_headers("grantCallbackAccess", request_id)}

        eff_client_id = self.settings.st_client_id or incoming_client_id
        exchange_body = {
            "headers": _make_headers("accessTokenRequest", uuid.uuid4().hex),
            "callbackAuthentication": {
                "grantType": "authorization_code",
                "code": code,
                "clientId": eff_client_id,
                "clientSecret": self.settings.st_client_secret,
            },
        }
        resp = await self._http.post(
            oauth_url,
            json=exchange_body,
            headers={"Content-Type": "application/json; charset=utf-8"},
        )
        if resp.status_code >= 400:
            logger.error(
                "SmartThings accessTokenRequest failed (%s): %s", resp.status_code, resp.text
            )
            return self._global_error(
                "grantCallbackAccess",
                request_id,
                "INVALID-CODE",
                f"Callback token exchange failed with HTTP {resp.status_code}",
            )

        data = resp.json()
        token_block = data.get("callbackAuthentication") or {}
        expires_in = int(token_block.get("expiresIn") or 86400)
        self.store.upsert_st_callback(
            STCallbackRecord(
                connector_token=connector_token,
                callback_access_token=str(token_block.get("accessToken") or ""),
                callback_refresh_token=str(token_block.get("refreshToken") or ""),
                expires_at=int(time.time()) + expires_in,
                oauth_token_url=oauth_url,
                state_callback_url=state_url,
            )
        )
        return {"headers": _make_headers("grantCallbackAccess", request_id)}

    async def _refresh_st_callback_token(self, rec: STCallbackRecord) -> Optional[STCallbackRecord]:
        if not self.settings.st_client_id or not self.settings.st_client_secret:
            return None

        body = {
            "headers": _make_headers("refreshAccessTokens", uuid.uuid4().hex),
            "callbackAuthentication": {
                "grantType": "refresh_token",
                "refreshToken": rec.callback_refresh_token,
                "clientId": self.settings.st_client_id,
                "clientSecret": self.settings.st_client_secret,
            },
        }
        resp = await self._http.post(
            rec.oauth_token_url,
            json=body,
            headers={"Content-Type": "application/json; charset=utf-8"},
        )
        if resp.status_code >= 400:
            logger.error(
                "Failed refreshing SmartThings callback token (%s): %s", resp.status_code, resp.text
            )
            return None

        token_block = resp.json().get("callbackAuthentication") or {}
        updated = STCallbackRecord(
            connector_token=rec.connector_token,
            callback_access_token=str(token_block.get("accessToken") or ""),
            callback_refresh_token=str(
                token_block.get("refreshToken") or rec.callback_refresh_token
            ),
            expires_at=int(time.time()) + int(token_block.get("expiresIn") or 86400),
            oauth_token_url=rec.oauth_token_url,
            state_callback_url=rec.state_callback_url,
        )
        self.store.upsert_st_callback(updated)
        return updated

    def build_full_device_state_entries(
        self, logical: HumidifierLogicalState
    ) -> List[Dict[str, Any]]:
        entries = [
            {
                "externalDeviceId": logical.device_id,
                "states": self.build_st_states_for_logical(logical, role="main"),
            }
        ]
        if not self.uses_custom_profile and self.settings.st_expose_virtual_controls:
            for suffix, role in (
                (VIRTUAL_SENSOR_SUFFIX, "env_sensor"),
                (VIRTUAL_CLEAN_SUFFIX, "clean_mode"),
                (VIRTUAL_SLEEP_SUFFIX, "sleep_mode"),
                (VIRTUAL_LOCK_SUFFIX, "child_lock"),
            ):
                entries.append(
                    {
                        "externalDeviceId": f"{logical.device_id}{suffix}",
                        "states": self.build_st_states_for_logical(logical, role=role),
                    }
                )
        return entries

    async def push_state_callbacks(self, device_state_entries: List[Dict[str, Any]]) -> int:
        if not device_state_entries:
            return 0

        pushed = 0
        now = int(time.time())
        for rec in self.store.list_st_callbacks():
            active_rec: Optional[STCallbackRecord] = rec
            if active_rec.expires_at - 60 <= now:
                active_rec = await self._refresh_st_callback_token(active_rec)
                if not active_rec:
                    continue

            body = {
                "headers": _make_headers("stateCallback", uuid.uuid4().hex),
                "authentication": {
                    "tokenType": "Bearer",
                    "token": active_rec.callback_access_token,
                },
                "deviceState": device_state_entries,
            }
            resp = await self._http.post(
                active_rec.state_callback_url,
                json=body,
                headers={"Content-Type": "application/json; charset=utf-8"},
            )
            if resp.status_code == 401:
                refreshed = await self._refresh_st_callback_token(active_rec)
                if refreshed:
                    body["authentication"]["token"] = refreshed.callback_access_token
                    resp = await self._http.post(
                        refreshed.state_callback_url,
                        json=body,
                        headers={"Content-Type": "application/json; charset=utf-8"},
                    )
            if resp.status_code in (401, 403, 410):
                logger.warning("Removing stale SmartThings callback after HTTP %s", resp.status_code)
                self.store.delete_st_callback(active_rec.connector_token)
            elif resp.status_code < 300:
                pushed += 1
        return pushed
