from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

import uvicorn

from .config import Settings
from .dp_mapper import DPMapper
from .tuya_client import TuyaCloudClient, probe_tuya_regions


def _mask_secret(val: str) -> str:
    if not val:
        return "(empty)"
    if len(val) <= 6:
        return "*" * len(val)
    return f"{val[:3]}{'*' * (len(val) - 6)}{val[-3:]}"


async def _cmd_probe_regions(cfg: Settings) -> int:
    if not cfg.tuya_access_id or not cfg.tuya_access_secret:
        print("Error: TUYA_ACCESS_ID and TUYA_ACCESS_SECRET must be set in .env", file=sys.stderr)
        return 1

    print("Probing Tuya Cloud regional data centers...")
    results = await probe_tuya_regions(cfg.tuya_access_id, cfg.tuya_access_secret)
    for region, endpoint, count, devs in results:
        if count < 0:
            print(f"  [{region}] {endpoint} -> auth/connection failed")
        elif count == 0:
            print(f"  [{region}] {endpoint} -> OK (0 linked devices)")
        else:
            names = ", ".join(f"{d.get('name')} ({d.get('id')})" for d in devs)
            print(f"  [{region}] {endpoint} -> FOUND {count} device(s): {names}")
    return 0


async def _cmd_inspect(
    cfg: Settings,
    show_local_key: bool,
    write_locked_path: str | None,
    export_edge_lua_path: str | None,
) -> int:
    if not cfg.tuya_access_id or not cfg.tuya_access_secret:
        print("Error: TUYA_ACCESS_ID and TUYA_ACCESS_SECRET must be set in .env", file=sys.stderr)
        return 1

    mapper = DPMapper.from_file(cfg.dp_map_path)
    client = TuyaCloudClient(
        access_id=cfg.tuya_access_id,
        access_secret=cfg.tuya_access_secret,
        endpoint=cfg.tuya_endpoint,
    )
    try:
        devices = await client.list_devices(
            configured_ids=cfg.tuya_device_ids or None,
            categories=mapper.profile.get("tuya_categories"),
        )
        if not devices:
            print(
                f"No devices found on {cfg.tuya_endpoint} (region={cfg.tuya_region}). "
                "Try `nuckelavee probe-regions` to locate your Tuya data center."
            )
            return 1

        for d in devices:
            dev_id = str(d.get("id"))
            snap = await client.get_device_snapshot(dev_id)
            key_display = snap.local_key if show_local_key else _mask_secret(snap.local_key)
            print("=" * 72)
            print(f"Device Name  : {snap.name}")
            print(f"Device ID    : {snap.device_id}")
            print(f"Product      : {snap.product_name} (product_id={snap.product_id}, category={snap.category})")
            print(f"Online       : {snap.online}")
            print(f"Local Key    : {key_display}  <-- Used for Option 1 (SmartThings Hub Edge LAN)")
            print("-" * 72)
            print("Live DataPoints (DPs):")
            for code in sorted(set(snap.specs_by_code.keys()) | set(snap.dps_by_code.keys())):
                sp = snap.specs_by_code.get(code)
                val = snap.dps_by_code.get(code)
                dp_id_str = f"DP {sp.dp_id:<3d}" if (sp and sp.dp_id is not None) else "DP ?  "
                dp_type = sp.dp_type if sp else type(val).__name__
                ts_str = json.dumps(sp.type_spec, ensure_ascii=False) if (sp and sp.type_spec) else ""
                print(f"  {dp_id_str} | {code:<22s} | {dp_type:<7s} | value={val!r} | {ts_str}")

            print("-" * 72)
            bindings = mapper.resolve_bindings(snap)
            print("Resolved SmartThings Feature Bindings:")
            for feat, b in bindings.items():
                print(f"  {feat:<18s} -> code={b.code!r} (dp_id={b.dp_id}, type={b.dp_type})")

            logical = mapper.snapshot_to_logical(snap)
            print("-" * 72)
            print("Logical Humidifier State:")
            print(f"  {logical}")

            if write_locked_path:
                locked = mapper.export_locked_profile(snap)
                out_p = Path(write_locked_path)
                out_p.parent.mkdir(parents=True, exist_ok=True)
                out_p.write_text(
                    json.dumps(locked, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
                )
                print(f"\n[OK] Wrote locked DP profile to: {out_p}")

            if export_edge_lua_path:
                lua_src = mapper.export_edge_lua_module(snap)
                lua_p = Path(export_edge_lua_path)
                lua_p.parent.mkdir(parents=True, exist_ok=True)
                lua_p.write_text(lua_src, encoding="utf-8")
                print(f"[OK] Exported Option 1 Edge LAN Lua DP module to: {lua_p}")
        return 0
    finally:
        await client.aclose()


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="nuckelavee",
        description="ZEROWELL (ZWH-820WI_V3) SmartThings Schema Cloud Connector & Edge LAN CLI",
    )
    parser.add_argument("--env-file", default=None, help="Path to .env file")
    sub = parser.add_subparsers(dest="cmd", required=True)

    serve_p = sub.add_parser("serve", help="Run the FastAPI SmartThings Schema server")
    serve_p.add_argument("--host", default="0.0.0.0")
    serve_p.add_argument("--port", type=int, default=8080)

    sub.add_parser("probe-regions", help="Auto-detect which Tuya regional cloud holds your device")

    insp_p = sub.add_parser(
        "inspect",
        help="Inspect live ZWH-820WI_V3 DPs, verify mapping, and export locked/Edge configs",
    )
    insp_p.add_argument(
        "--show-local-key",
        action="store_true",
        help="Display unmasked Tuya local_key (needed for Option 1 Edge LAN Driver)",
    )
    insp_p.add_argument(
        "--write-locked",
        default=None,
        help="Write locked DP mapping JSON (e.g. profiles/zwh-820wi-v3.dp-map.json)",
    )
    insp_p.add_argument(
        "--export-edge-lua",
        default=None,
        help="Export Lua DP mapping module for Option 1 (e.g. edge-driver/src/dp_map.lua)",
    )

    args = parser.parse_args()
    cfg = Settings.from_env(args.env_file)

    if args.cmd == "serve":
        from .app import create_app

        app = create_app(settings=cfg)
        uvicorn.run(app, host=args.host, port=args.port)
    elif args.cmd == "probe-regions":
        raise SystemExit(asyncio.run(_cmd_probe_regions(cfg)))
    elif args.cmd == "inspect":
        raise SystemExit(
            asyncio.run(
                _cmd_inspect(
                    cfg,
                    show_local_key=args.show_local_key,
                    write_locked_path=args.write_locked,
                    export_edge_lua_path=args.export_edge_lua,
                )
            )
        )


if __name__ == "__main__":
    main()
