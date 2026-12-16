from __future__ import annotations

import hashlib
import hmac
import json

import httpx
import pytest

from nuckelavee.tuya_client import TuyaCloudClient, calculate_tuya_signature


def test_tuya_hmac_sha256_signature_vector():
    access_id = "test_access_id"
    access_secret = "test_access_secret"
    ts = 1700000000000
    nonce = "abc123nonce"
    body_str = '{"properties":"{\\"switch\\":true}"}'

    sig, canonical = calculate_tuya_signature(
        access_id=access_id,
        access_secret=access_secret,
        method="post",
        path="/v2.0/cloud/thing/dev123/shadow/properties/issue",
        timestamp_ms=ts,
        access_token="tok_xyz",
        nonce=nonce,
        params={"b": 2, "a": 1},
        body_str=body_str,
    )

    assert canonical == "/v2.0/cloud/thing/dev123/shadow/properties/issue?a=1&b=2"
    expected_sha = hashlib.sha256(body_str.encode("utf-8")).hexdigest().lower()
    expected_msg = (
        f"{access_id}tok_xyz{ts}{nonce}POST\n{expected_sha}\n\n{canonical}"
    )
    expected_sig = (
        hmac.new(
            access_secret.encode("utf-8"),
            expected_msg.encode("utf-8"),
            hashlib.sha256,
        )
        .hexdigest()
        .upper()
    )
    assert sig == expected_sig


@pytest.mark.asyncio
async def test_tuya_client_v2_shadow_and_v1_fallback():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.url.path == "/v1.0/token":
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "t": 1700000000000,
                    "result": {
                        "access_token": "acc_1",
                        "refresh_token": "ref_1",
                        "expire_time": 7200,
                    },
                },
            )
        if request.url.path == "/v2.0/cloud/thing/dev1/shadow/properties/issue":
            # Simulate v2 permission/unsupported fallback to v1 commands
            return httpx.Response(200, json={"success": False, "code": 2009, "msg": "not support"})
        if request.url.path == "/v1.0/iot-03/devices/dev1/commands":
            payload = json.loads(request.content.decode("utf-8"))
            assert payload == {"commands": [{"code": "switch", "value": True}]}
            return httpx.Response(200, json={"success": True, "result": True})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as hc:
        client = TuyaCloudClient("id1", "sec1", "https://openapi.tuyaus.com", http_client=hc)
        await client.send_dp_updates("dev1", {"switch": True})

    assert ("GET", "/v1.0/token") in calls
    assert ("POST", "/v2.0/cloud/thing/dev1/shadow/properties/issue") in calls
    assert ("POST", "/v1.0/iot-03/devices/dev1/commands") in calls
