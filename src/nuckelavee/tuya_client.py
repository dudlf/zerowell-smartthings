from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import httpx

from .config import TUYA_REGION_ENDPOINTS

logger = logging.getLogger(__name__)

TUYA_ERR_TOKEN_INVALID = 1010


class TuyaAPIError(RuntimeError):
    def __init__(self, message: str, code: Any = None, payload: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.code = code
        self.payload = payload or {}


@dataclass
class TuyaPropertySpec:
    dp_id: Optional[int]
    code: str
    access_mode: str  # "rw", "ro", "wr"
    dp_type: str  # "bool", "value", "enum", "bitmap", "string", "raw"
    type_spec: Dict[str, Any] = field(default_factory=dict)


@dataclass
class TuyaDeviceSnapshot:
    device_id: str
    name: str
    product_id: str = ""
    product_name: str = ""
    category: str = "jsq"
    online: bool = True
    ip: str = ""
    local_key: str = ""
    dps_by_code: Dict[str, Any] = field(default_factory=dict)
    dps_by_id: Dict[int, Any] = field(default_factory=dict)
    specs_by_code: Dict[str, TuyaPropertySpec] = field(default_factory=dict)


def calculate_tuya_signature(
    access_id: str,
    access_secret: str,
    method: str,
    path: str,
    timestamp_ms: int,
    access_token: str = "",
    nonce: str = "",
    params: Optional[Dict[str, Any]] = None,
    body_str: str = "",
) -> Tuple[str, str]:
    """Compute official Tuya OpenAPI v2.0 HMAC-SHA256 signature and canonical URL path."""
    method_upper = method.upper()
    content_sha256 = hashlib.sha256(body_str.encode("utf-8")).hexdigest().lower()

    canonical_url = path
    if params:
        non_none = {k: v for k, v in params.items() if v is not None}
        if non_none:
            sorted_items = [f"{k}={non_none[k]}" for k in sorted(non_none.keys())]
            canonical_url = f"{path}?{'&'.join(sorted_items)}"

    string_to_sign = f"{method_upper}\n{content_sha256}\n\n{canonical_url}"
    prefix = f"{access_id}{access_token}{timestamp_ms}{nonce}"
    payload = prefix + string_to_sign
    digest = (
        hmac.new(
            access_secret.encode("utf-8"),
            msg=payload.encode("utf-8"),
            digestmod=hashlib.sha256,
        )
        .hexdigest()
        .upper()
    )
    return digest, canonical_url


class TuyaCloudClient:
    """Async Tuya Cloud OpenAPI v2.0 client supporting both Shadow Things Model (v2.0) and IoT-03 (v1.0)."""

    def __init__(
        self,
        access_id: str,
        access_secret: str,
        endpoint: str = "https://openapi.tuyaus.com",
        http_client: Optional[httpx.AsyncClient] = None,
    ):
        self.access_id = access_id
        self.access_secret = access_secret
        self.endpoint = endpoint.rstrip("/")
        self._external_client = http_client is not None
        self._client = http_client or httpx.AsyncClient(timeout=15.0)

        self._access_token: str = ""
        self._refresh_token: str = ""
        self._expire_at_ms: int = 0
        self._token_lock = asyncio.Lock()
        self._spec_cache: Dict[str, Dict[str, TuyaPropertySpec]] = {}

    async def aclose(self) -> None:
        if not self._external_client:
            await self._client.aclose()

    async def _ensure_token(self, force_refresh: bool = False) -> str:
        now_ms = int(time.time() * 1000)
        if not force_refresh and self._access_token and (self._expire_at_ms - 60_000 > now_ms):
            return self._access_token

        async with self._token_lock:
            now_ms = int(time.time() * 1000)
            if not force_refresh and self._access_token and (self._expire_at_ms - 60_000 > now_ms):
                return self._access_token

            if not force_refresh and self._refresh_token:
                try:
                    data = await self._raw_request(
                        "GET",
                        f"/v1.0/token/{self._refresh_token}",
                        use_token=False,
                    )
                    if data.get("success"):
                        self._store_token_payload(data)
                        return self._access_token
                except Exception as exc:
                    logger.debug("Tuya token refresh fell back to grant_type=1: %s", exc)

            data = await self._raw_request(
                "GET",
                "/v1.0/token",
                params={"grant_type": 1},
                use_token=False,
            )
            if not data.get("success"):
                raise TuyaAPIError(
                    f"Failed to obtain Tuya access token: {data.get('msg')} (code={data.get('code')})",
                    code=data.get("code"),
                    payload=data,
                )
            self._store_token_payload(data)
            return self._access_token

    def _store_token_payload(self, data: Dict[str, Any]) -> None:
        result = data.get("result") or {}
        server_t = int(data.get("t") or int(time.time() * 1000))
        expire_sec = int(result.get("expire_time") or result.get("expire") or 7200)
        self._access_token = str(result.get("access_token") or "")
        self._refresh_token = str(result.get("refresh_token") or "")
        self._expire_at_ms = server_t + expire_sec * 1000

    async def _raw_request(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        body: Optional[Dict[str, Any]] = None,
        use_token: bool = True,
    ) -> Dict[str, Any]:
        token = await self._ensure_token() if use_token else ""
        body_str = json.dumps(body, separators=(",", ":"), ensure_ascii=False) if body else ""
        timestamp_ms = int(time.time() * 1000)
        nonce = uuid.uuid4().hex

        sign, canonical_url = calculate_tuya_signature(
            access_id=self.access_id,
            access_secret=self.access_secret,
            method=method,
            path=path,
            timestamp_ms=timestamp_ms,
            access_token=token,
            nonce=nonce,
            params=params,
            body_str=body_str,
        )

        headers = {
            "client_id": self.access_id,
            "sign": sign,
            "t": str(timestamp_ms),
            "sign_method": "HMAC-SHA256",
            "nonce": nonce,
            "Content-Type": "application/json",
        }
        if token:
            headers["access_token"] = token

        url = f"{self.endpoint}{canonical_url}"
        content = body_str.encode("utf-8") if body_str else None
        resp = await self._client.request(method.upper(), url, headers=headers, content=content)
        resp.raise_for_status()
        return resp.json()

    async def request(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        body: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        data = await self._raw_request(method, path, params=params, body=body, use_token=True)
        if not data.get("success") and data.get("code") == TUYA_ERR_TOKEN_INVALID:
            await self._ensure_token(force_refresh=True)
            data = await self._raw_request(method, path, params=params, body=body, use_token=True)
        return data

    async def list_devices(
        self,
        configured_ids: Optional[List[str]] = None,
        categories: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Return device metadata entries either for configured IDs or discovered project devices."""
        devices: List[Dict[str, Any]] = []
        seen: set[str] = set()

        if configured_ids:
            for dev_id in configured_ids:
                res = await self.request("GET", f"/v1.0/devices/{dev_id}")
                if res.get("success") and isinstance(res.get("result"), dict):
                    item = res["result"]
                    seen.add(dev_id)
                    devices.append(item)
                else:
                    logger.warning("Failed to fetch configured Tuya device %s: %s", dev_id, res)
            return devices

        # Auto-discover linked project devices via v2.0 cloud thing list, fallback to iot-01 associated users
        res_v2 = await self.request("GET", "/v2.0/cloud/thing/device", params={"page_size": 20})
        candidates: List[Dict[str, Any]] = []
        if res_v2.get("success") and isinstance(res_v2.get("result"), list):
            candidates.extend(res_v2["result"])
        else:
            res_v1 = await self.request(
                "GET",
                "/v1.0/iot-01/associated-users/devices",
                params={"size": 50},
            )
            if res_v1.get("success"):
                r = res_v1.get("result") or {}
                candidates.extend(r.get("devices") or [])

        allowed_cats = set(categories or [])
        for c in candidates:
            dev_id = str(c.get("id") or "")
            if not dev_id or dev_id in seen:
                continue
            cat = str(c.get("category") or "")
            prod_name = str(c.get("product_name") or c.get("productName") or c.get("name") or "")
            if allowed_cats and cat and cat not in allowed_cats:
                if not any(k in prod_name.lower() for k in ("820", "800", "zero", "well", "가습")):
                    continue
            seen.add(dev_id)
            devices.append(c)

        return devices

    async def get_device_specs(
        self, device_id: str, use_cache: bool = True
    ) -> Dict[str, TuyaPropertySpec]:
        if use_cache and device_id in self._spec_cache:
            return self._spec_cache[device_id]

        specs: Dict[str, TuyaPropertySpec] = {}

        # 1. Primary: Tuya Things Data Model (/v2.0/cloud/thing/{id}/model) -> includes ALL OEM DPs + dp_id!
        model_res = await self.request("GET", f"/v2.0/cloud/thing/{device_id}/model")
        if model_res.get("success") and model_res.get("result"):
            raw_model = model_res["result"].get("model")
            try:
                parsed = json.loads(raw_model) if isinstance(raw_model, str) else (raw_model or {})
                for svc in parsed.get("services") or []:
                    for prop in svc.get("properties") or []:
                        code = str(prop.get("code") or "")
                        if not code:
                            continue
                        ts = prop.get("typeSpec") or {}
                        dp_id_raw = prop.get("abilityId")
                        dp_id = int(dp_id_raw) if dp_id_raw is not None else None
                        specs[code] = TuyaPropertySpec(
                            dp_id=dp_id,
                            code=code,
                            access_mode=str(prop.get("accessMode") or "rw"),
                            dp_type=str(ts.get("type") or "raw").lower(),
                            type_spec=ts,
                        )
            except Exception as exc:
                logger.warning("Failed parsing Tuya v2 model for %s: %s", device_id, exc)

        # 2. Fallback/supplement: Standard Instruction Specification (/v1.0/iot-03/devices/{id}/specification)
        if not specs:
            spec_res = await self.request("GET", f"/v1.0/iot-03/devices/{device_id}/specification")
            if spec_res.get("success") and isinstance(spec_res.get("result"), dict):
                result = spec_res["result"]
                fn_codes = {
                    str(f.get("code")): f for f in (result.get("functions") or []) if f.get("code")
                }
                st_codes = {
                    str(s.get("code")): s for s in (result.get("status") or []) if s.get("code")
                }
                for code in sorted(set(fn_codes.keys()) | set(st_codes.keys())):
                    entry = fn_codes.get(code) or st_codes.get(code) or {}
                    raw_vals = entry.get("values")
                    try:
                        ts = json.loads(raw_vals) if isinstance(raw_vals, str) else (raw_vals or {})
                    except Exception:
                        ts = {}
                    raw_type = str(entry.get("type") or ts.get("type") or "raw").lower()
                    norm_type = {
                        "boolean": "bool",
                        "integer": "value",
                        "enum": "enum",
                        "bitmap": "bitmap",
                        "string": "string",
                    }.get(raw_type, raw_type)
                    access = "rw" if code in fn_codes and code in st_codes else (
                        "wr" if code in fn_codes else "ro"
                    )
                    dp_id_raw = entry.get("dp_id")
                    specs[code] = TuyaPropertySpec(
                        dp_id=int(dp_id_raw) if dp_id_raw is not None else None,
                        code=code,
                        access_mode=access,
                        dp_type=norm_type,
                        type_spec=ts,
                    )

        if specs:
            self._spec_cache[device_id] = specs
        return specs

    async def get_device_snapshot(self, device_id: str) -> TuyaDeviceSnapshot:
        """Fetch live online status, metadata, local_key, and complete DP values for a device."""
        dev_task = asyncio.create_task(self.request("GET", f"/v1.0/devices/{device_id}"))
        shadow_task = asyncio.create_task(
            self.request("GET", f"/v2.0/cloud/thing/{device_id}/shadow/properties")
        )
        specs_task = asyncio.create_task(self.get_device_specs(device_id))

        dev_res, shadow_res, specs = await asyncio.gather(dev_task, shadow_task, specs_task)

        info = dev_res.get("result") if (dev_res.get("success") and isinstance(dev_res.get("result"), dict)) else {}
        dps_by_code: Dict[str, Any] = {}
        dps_by_id: Dict[int, Any] = {}

        # Populate from /v1.0/devices/{id} status first
        for st in (info.get("status") or []):
            code = st.get("code")
            if code:
                dps_by_code[str(code)] = st.get("value")

        # Overlay richer /v2.0/cloud/thing/{id}/shadow/properties (includes custom OEM DPs + dp_id)
        if shadow_res.get("success") and isinstance(shadow_res.get("result"), dict):
            for prop in (shadow_res["result"].get("properties") or []):
                code = prop.get("code")
                val = prop.get("value")
                dp_id = prop.get("dp_id")
                if code:
                    dps_by_code[str(code)] = val
                if dp_id is not None:
                    dps_by_id[int(dp_id)] = val

        # Backfill dps_by_id from specs if missing
        for code, val in dps_by_code.items():
            spec = specs.get(code)
            if spec and spec.dp_id is not None and spec.dp_id not in dps_by_id:
                dps_by_id[spec.dp_id] = val

        if not dev_res.get("success") and not shadow_res.get("success"):
            raise TuyaAPIError(
                f"Unable to fetch Tuya device {device_id}: {dev_res.get('msg') or shadow_res.get('msg')}",
                code=dev_res.get("code") or shadow_res.get("code"),
                payload=dev_res,
            )

        return TuyaDeviceSnapshot(
            device_id=device_id,
            name=str(info.get("name") or info.get("product_name") or "ZEROWELL Humidifier"),
            product_id=str(info.get("product_id") or ""),
            product_name=str(info.get("product_name") or "ZWH-820WI_V3"),
            category=str(info.get("category") or "jsq"),
            online=bool(info.get("online", True)),
            ip=str(info.get("ip") or ""),
            local_key=str(info.get("local_key") or ""),
            dps_by_code=dps_by_code,
            dps_by_id=dps_by_id,
            specs_by_code=specs,
        )

    async def send_dp_updates(self, device_id: str, updates: Dict[str, Any]) -> None:
        """Issue DP property updates using v2.0 shadow issue endpoint with fallback to v1.0 commands."""
        if not updates:
            return

        shadow_body = {"properties": json.dumps(updates, separators=(",", ":"), ensure_ascii=False)}
        res_v2 = await self.request(
            "POST",
            f"/v2.0/cloud/thing/{device_id}/shadow/properties/issue",
            body=shadow_body,
        )
        if res_v2.get("success"):
            return

        logger.info(
            "Tuya v2 shadow issue returned %s for %s; falling back to v1.0 commands",
            res_v2.get("code"),
            device_id,
        )
        commands = [{"code": k, "value": v} for k, v in updates.items()]
        res_v1 = await self.request(
            "POST",
            f"/v1.0/iot-03/devices/{device_id}/commands",
            body={"commands": commands},
        )
        if not res_v1.get("success"):
            raise TuyaAPIError(
                f"Failed to send Tuya DP updates {updates} to {device_id}: "
                f"v2=({res_v2.get('code')}: {res_v2.get('msg')}), "
                f"v1=({res_v1.get('code')}: {res_v1.get('msg')})",
                code=res_v1.get("code"),
                payload=res_v1,
            )


async def probe_tuya_regions(
    access_id: str, access_secret: str
) -> List[Tuple[str, str, int, List[Dict[str, Any]]]]:
    """Probe all Tuya regional data centers to find where the user's linked Smart Life devices live."""
    results: List[Tuple[str, str, int, List[Dict[str, Any]]]] = []
    for region, endpoint in TUYA_REGION_ENDPOINTS.items():
        client = TuyaCloudClient(access_id=access_id, access_secret=access_secret, endpoint=endpoint)
        try:
            devs = await client.list_devices()
            results.append((region, endpoint, len(devs), devs))
        except Exception:
            results.append((region, endpoint, -1, []))
        finally:
            await client.aclose()
    return results
