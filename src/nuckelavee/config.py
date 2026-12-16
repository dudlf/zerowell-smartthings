from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

from dotenv import load_dotenv

TUYA_REGION_ENDPOINTS = {
    "us": "https://openapi.tuyaus.com",
    "eu": "https://openapi.tuyaeu.com",
    "cn": "https://openapi.tuyacn.com",
    "in": "https://openapi.tuyain.com",
    "sg": "https://openapi.tuyasg.com",
}

DEFAULT_ALLOWED_REDIRECT_HOSTS = {
    "c2c-us.smartthings.com",
    "c2c-eu.smartthings.com",
    "c2c-ap.smartthings.com",
    "api.smartthings.com",
}


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def _parse_csv(value: str | None) -> List[str]:
    if not value:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


@dataclass
class Settings:
    public_host: str = "bridge.example.com"
    public_base_url: str = "https://bridge.example.com"

    tuya_region: str = "us"
    tuya_endpoint: str = "https://openapi.tuyaus.com"
    tuya_access_id: str = ""
    tuya_access_secret: str = ""
    tuya_device_ids: List[str] = field(default_factory=list)

    oauth_client_id: str = "nuckelavee-st-client"
    oauth_client_secret: str = ""
    admin_pin: str = ""
    allowed_redirect_hosts: set[str] = field(
        default_factory=lambda: set(DEFAULT_ALLOWED_REDIRECT_HOSTS)
    )

    st_client_id: str = ""
    st_client_secret: str = ""
    st_device_profile_id: str = ""
    st_zerowell_namespace: str = ""
    st_single_component: bool = False
    st_expose_virtual_controls: bool = True

    db_path: str = "nuckelavee.db"
    dp_map_path: str = "profiles/zwh-820wi-v3.dp-map.json"
    poll_interval_seconds: int = 30
    log_level: str = "INFO"

    @classmethod
    def from_env(cls, env_file: str | Path | None = None) -> "Settings":
        if env_file:
            load_dotenv(env_file, override=False)
        else:
            load_dotenv(override=False)

        region = os.getenv("TUYA_REGION", "us").strip().lower()
        raw_endpoint = os.getenv("TUYA_ENDPOINT", "").strip()
        if raw_endpoint:
            endpoint = raw_endpoint.rstrip("/")
        else:
            endpoint = TUYA_REGION_ENDPOINTS.get(region, TUYA_REGION_ENDPOINTS["us"])

        public_host = os.getenv("PUBLIC_HOST", "bridge.example.com").strip()
        public_base_url = os.getenv("PUBLIC_BASE_URL", f"https://{public_host}").strip().rstrip("/")

        extra_hosts = set(_parse_csv(os.getenv("OAUTH_ALLOWED_REDIRECT_HOSTS")))
        allowed_hosts = set(DEFAULT_ALLOWED_REDIRECT_HOSTS) | extra_hosts

        return cls(
            public_host=public_host,
            public_base_url=public_base_url,
            tuya_region=region,
            tuya_endpoint=endpoint,
            tuya_access_id=os.getenv("TUYA_ACCESS_ID", "").strip(),
            tuya_access_secret=os.getenv("TUYA_ACCESS_SECRET", "").strip(),
            tuya_device_ids=_parse_csv(os.getenv("TUYA_DEVICE_IDS")),
            oauth_client_id=os.getenv("OAUTH_CLIENT_ID", "nuckelavee-st-client").strip(),
            oauth_client_secret=os.getenv("OAUTH_CLIENT_SECRET", "").strip(),
            admin_pin=os.getenv("ADMIN_PIN", "").strip(),
            allowed_redirect_hosts=allowed_hosts,
            st_client_id=os.getenv("ST_CLIENT_ID", "").strip(),
            st_client_secret=os.getenv("ST_CLIENT_SECRET", "").strip(),
            st_device_profile_id=os.getenv("ST_DEVICE_PROFILE_ID", "").strip(),
            st_zerowell_namespace=os.getenv("ST_ZEROWELL_NAMESPACE", "").strip(),
            st_single_component=_parse_bool(os.getenv("ST_SINGLE_COMPONENT"), False),
            st_expose_virtual_controls=_parse_bool(
                os.getenv("ST_EXPOSE_VIRTUAL_CONTROLS"), default=True
            ),
            db_path=os.getenv("DB_PATH", "nuckelavee.db").strip(),
            dp_map_path=os.getenv("DP_MAP_PATH", "profiles/zwh-820wi-v3.dp-map.json").strip(),
            poll_interval_seconds=max(5, int(os.getenv("POLL_INTERVAL_SECONDS", "30"))),
            log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper(),
        )
