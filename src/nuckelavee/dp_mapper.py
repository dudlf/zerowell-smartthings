from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .controls import CONTROLS, Control
from .tuya_client import TuyaDeviceSnapshot, TuyaPropertySpec

AIR_QUALITY_MAP = {
    "great": "good",
    "good": "good",
    "mild": "moderate",
    "medium": "unhealthy",
    "severe": "veryUnhealthy",
}


@dataclass
class HumidifierLogicalState:
    device_id: str
    name: str
    online: bool = True
    power: bool = False
    speed: int = 1  # 1..speed_steps
    speed_steps: int = 3
    clean_mode: bool = False
    sleep_mode: bool = False
    child_lock: bool = False
    current_humidity: Optional[int] = None
    current_temperature_c: Optional[float] = None
    tvoc_ppb: Optional[int] = None
    air_quality_concern: Optional[str] = None
    filter_life_pct: Optional[int] = None
    filter_needs_replace: bool = False
    water_shortage: bool = False
    tank_status: str = "unknown"
    display_on: Optional[bool] = None
    controls: dict[str, str] = field(default_factory=dict)

    def control_value(self, control: Control) -> str | None:
        if control.feature == "sleep_mode":
            return "on" if self.power and self.sleep_mode else "off"
        if control.feature == "child_lock":
            return "on" if self.child_lock else "off"
        return self.controls.get(control.feature)

    @property
    def airflow(self) -> str:
        return "auto" if self.clean_mode else {1: "low", 2: "medium", 3: "high"}[self.speed]

    @property
    def effective_fan_speed(self) -> int:
        return self.speed if self.power else 0

    @property
    def effective_air_purifier_fan_mode(self) -> str:
        if not self.power:
            return "off"
        if self.sleep_mode:
            return "sleep"
        if self.clean_mode:
            return "auto"
        if self.speed <= 1:
            return "low"
        if self.speed == 2:
            return "medium"
        return "high"

    @property
    def effective_switch_level(self) -> int:
        if not self.power:
            return 0
        steps = max(1, self.speed_steps)
        if steps == 3:
            return {1: 33, 2: 66, 3: 100}.get(self.speed, 100)
        return min(100, max(1, int(round((self.speed / steps) * 100))))


@dataclass
class ResolvedBinding:
    feature: str
    code: str
    dp_id: Optional[int]
    dp_type: str
    spec: Optional[TuyaPropertySpec] = None


class DPMapper:
    """Shared ZWH-820WI_V3 DP <-> SmartThings capability mapper for Cloud Schema & Edge LAN."""

    def __init__(self, profile_data: Dict[str, Any]):
        self.profile = profile_data
        self.datapoints: Dict[str, Dict[str, Any]] = profile_data.get("datapoints") or {}

    @classmethod
    def from_file(cls, path: str | Path) -> "DPMapper":
        with open(path, "r", encoding="utf-8") as f:
            return cls(json.load(f))

    @property
    def speed_steps(self) -> int:
        cfg = self.datapoints.get("speed") or {}
        manual_vals = cfg.get("manual_enum_values")
        if isinstance(manual_vals, list) and len(manual_vals) > 0:
            return len(manual_vals)
        return max(1, int(cfg.get("steps", 3)))

    def resolve_bindings(self, snapshot: TuyaDeviceSnapshot) -> Dict[str, ResolvedBinding]:
        bindings: Dict[str, ResolvedBinding] = {}
        available_codes = set(snapshot.specs_by_code.keys()) | set(snapshot.dps_by_code.keys())

        code_by_dp_id: Dict[int, str] = {}
        for c, sp in snapshot.specs_by_code.items():
            if sp.dp_id is not None:
                code_by_dp_id[sp.dp_id] = c

        used_heuristic_codes: set[str] = set()

        for feature, cfg in self.datapoints.items():
            chosen_code: Optional[str] = None
            locked_code = cfg.get("code")
            locked_dp_id = cfg.get("dp_id")

            # Explicit locked code/dp_id is allowed to share a multi-purpose DP (e.g., DP 23 `level` for speed + Auto)
            if locked_code and locked_code in available_codes:
                chosen_code = str(locked_code)
            elif locked_dp_id is not None and int(locked_dp_id) in code_by_dp_id:
                chosen_code = code_by_dp_id[int(locked_dp_id)]

            if not chosen_code:
                for cand in cfg.get("candidate_codes") or []:
                    if cand in available_codes and cand not in used_heuristic_codes:
                        chosen_code = str(cand)
                        used_heuristic_codes.add(chosen_code)
                        break

            if not chosen_code:
                continue

            spec = snapshot.specs_by_code.get(chosen_code)
            val = snapshot.dps_by_code.get(chosen_code)
            dp_type = self._infer_type(cfg.get("type"), spec, val)
            dp_id = (
                spec.dp_id
                if (spec and spec.dp_id is not None)
                else (int(locked_dp_id) if locked_dp_id is not None else None)
            )
            bindings[feature] = ResolvedBinding(
                feature=feature,
                code=chosen_code,
                dp_id=dp_id,
                dp_type=dp_type,
                spec=spec,
            )

        return bindings

    @staticmethod
    def _infer_type(
        cfg_type: Optional[str], spec: Optional[TuyaPropertySpec], sample_val: Any
    ) -> str:
        if spec and spec.dp_type and spec.dp_type != "raw":
            return spec.dp_type
        if cfg_type and cfg_type != "auto":
            return cfg_type
        if isinstance(sample_val, bool):
            return "bool"
        if isinstance(sample_val, int):
            return "value"
        if isinstance(sample_val, str):
            return "enum"
        return "raw"

    def _get_enum_range(self, feature: str, binding: ResolvedBinding) -> List[str]:
        cfg = self.datapoints.get(feature) or {}
        if feature == "speed" and isinstance(cfg.get("manual_enum_values"), list):
            spec_range = (
                [str(x) for x in binding.spec.type_spec["range"]]
                if (binding.spec and isinstance(binding.spec.type_spec.get("range"), list))
                else []
            )
            manual = [str(x) for x in cfg["manual_enum_values"]]
            if not spec_range or all(m in spec_range for m in manual):
                return manual
        if binding.spec and isinstance(binding.spec.type_spec.get("range"), list):
            raw_range = [str(x) for x in binding.spec.type_spec["range"]]
            if feature == "speed":
                filtered = [x for x in raw_range if x.lower() not in ("auto", "smart")]
                if filtered:
                    return filtered
            return raw_range
        if isinstance(cfg.get("enum_values"), list):
            return [str(x) for x in cfg["enum_values"]]
        return []

    def snapshot_to_logical(self, snapshot: TuyaDeviceSnapshot) -> HumidifierLogicalState:
        bindings = self.resolve_bindings(snapshot)
        dps = snapshot.dps_by_code

        power = bool(dps.get(bindings["power"].code, False)) if "power" in bindings else False

        clean_mode = False
        if "clean_mode" in bindings:
            cb = bindings["clean_mode"]
            raw_clean = dps.get(cb.code)
            if raw_clean is not None:
                clean_mode = self._decode_clean_mode(raw_clean, cb)

        steps = self.speed_steps
        speed = 1
        if "speed" in bindings:
            sb = bindings["speed"]
            steps = len(self._get_enum_range("speed", sb)) or self.speed_steps
            raw_speed = dps.get(sb.code)
            if raw_speed is not None:
                speed = self._decode_speed(raw_speed, sb, steps)

        sleep_mode = (
            bool(dps.get(bindings["sleep_mode"].code, False)) if "sleep_mode" in bindings else False
        )
        child_lock = (
            bool(dps.get(bindings["child_lock"].code, False)) if "child_lock" in bindings else False
        )

        # Current Humidity (supports scale=1 -> 597 = 59.7% -> 60%)
        current_humidity: Optional[int] = None
        if "current_humidity" in bindings:
            hb = bindings["current_humidity"]
            raw_hum = dps.get(hb.code)
            if isinstance(raw_hum, (int, float)) and not isinstance(raw_hum, bool):
                scale = self._get_scale("current_humidity", hb)
                val = float(raw_hum) / (10**scale) if scale > 0 else float(raw_hum)
                current_humidity = max(0, min(100, int(round(val))))

        # Current Temperature (supports scale=1 -> 229 = 22.9℃)
        current_temp_c: Optional[float] = None
        if "current_temperature" in bindings:
            tb = bindings["current_temperature"]
            raw_temp = dps.get(tb.code)
            if isinstance(raw_temp, (int, float)) and not isinstance(raw_temp, bool):
                scale = self._get_scale("current_temperature", tb)
                val = float(raw_temp) / (10**scale) if scale > 0 else float(raw_temp)
                current_temp_c = round(val, 1)

        # TVOC & Air Quality
        tvoc_ppb: Optional[int] = None
        if "tvoc_ppb" in bindings:
            raw_tvoc = dps.get(bindings["tvoc_ppb"].code)
            if isinstance(raw_tvoc, (int, float)) and not isinstance(raw_tvoc, bool):
                tvoc_ppb = max(0, int(round(raw_tvoc)))

        air_quality_concern: Optional[str] = None
        if "air_quality" in bindings:
            raw_aq = dps.get(bindings["air_quality"].code)
            if raw_aq is not None:
                air_quality_concern = AIR_QUALITY_MAP.get(str(raw_aq).lower(), "unknown")

        # Filter Life (handles washable-filter ZWH-820WI_V3 reporting 0 when unused)
        filter_life_pct: Optional[int] = None
        filter_needs_replace = False
        if "filter_life" in bindings:
            fb = bindings["filter_life"]
            raw_fl = dps.get(fb.code)
            fl_cfg = self.datapoints.get("filter_life") or {}
            threshold = int(fl_cfg.get("replace_threshold", 10))
            ignore_zero = bool(fl_cfg.get("ignore_zero_as_unused", False))
            if isinstance(raw_fl, (int, float)) and not isinstance(raw_fl, bool):
                filter_life_pct = max(0, min(100, int(round(raw_fl))))
                if ignore_zero and filter_life_pct == 0:
                    filter_needs_replace = False
                else:
                    filter_needs_replace = filter_life_pct <= threshold

        display = bindings.get("display_brightness")
        brightness = dps.get(display.code) if display else None
        tank_status = "unknown"
        water_shortage = False
        if "water_shortage" in bindings:
            wb = bindings["water_shortage"]
            raw_ws = dps.get(wb.code)
            if raw_ws is not None:
                water_shortage = self._decode_water_shortage(raw_ws, wb)
                # DP 22 is a fault bitmap, not a continuous level sensor.
                if isinstance(raw_ws, int) and raw_ws >= 0:
                    if raw_ws & 2:
                        tank_status = "check"
                    elif raw_ws & 1:
                        tank_status = "low"
                    elif raw_ws == 0:
                        tank_status = "enough"

        controls = {}
        for control in CONTROLS:
            binding = bindings.get(control.feature)
            if binding and control.feature not in ("sleep_mode", "child_lock"):
                decoded = control.decode(dps.get(binding.code))
                if decoded is not None:
                    controls[control.feature] = decoded

        return HumidifierLogicalState(
            controls=controls,
            device_id=snapshot.device_id,
            name=snapshot.name,
            online=snapshot.online,
            power=power,
            speed=speed,
            speed_steps=steps,
            clean_mode=clean_mode,
            sleep_mode=sleep_mode,
            child_lock=child_lock,
            current_humidity=current_humidity,
            current_temperature_c=current_temp_c,
            tvoc_ppb=tvoc_ppb,
            air_quality_concern=air_quality_concern,
            filter_life_pct=filter_life_pct,
            filter_needs_replace=filter_needs_replace,
            water_shortage=water_shortage,
            tank_status=tank_status,
            display_on=(brightness != "Off" if brightness in ("Low", "Medium", "High", "Auto", "Off") else None),
        )

    def _get_scale(self, feature: str, binding: ResolvedBinding) -> int:
        if binding.spec and isinstance(binding.spec.type_spec.get("scale"), int):
            return int(binding.spec.type_spec["scale"])
        cfg = self.datapoints.get(feature) or {}
        return int(cfg.get("scale", 0))

    def _decode_speed(self, raw_val: Any, binding: ResolvedBinding, steps: int) -> int:
        if isinstance(raw_val, (int, float)) and not isinstance(raw_val, bool):
            return max(1, min(steps, int(round(raw_val))))

        raw_str = str(raw_val)
        if raw_str.lower() in ("auto", "smart"):
            # In Auto mode, report nominal middle speed (e.g. 2 of 3)
            return max(1, min(steps, (steps + 1) // 2))

        enum_range = self._get_enum_range("speed", binding)
        if raw_str in enum_range and len(enum_range) > 0:
            idx = enum_range.index(raw_str)
            if len(enum_range) == steps:
                return idx + 1
            scaled = round((idx / max(1, len(enum_range) - 1)) * (steps - 1)) + 1
            return max(1, min(steps, int(scaled)))

        digits = "".join(ch for ch in raw_str if ch.isdigit())
        if digits:
            return max(1, min(steps, int(digits)))

        named_map = {
            "low": 1,
            "sleep": 1,
            "mid": min(steps, 2),
            "middle": min(steps, 2),
            "medium": min(steps, 2),
            "high": steps,
            "turbo": steps,
            "max": steps,
        }
        return named_map.get(raw_str.lower(), 1)

    def _encode_speed(self, target_speed: int, binding: ResolvedBinding, steps: int) -> Any:
        clamped = max(1, min(steps, int(target_speed)))

        if binding.dp_type == "value":
            if binding.spec and "max" in binding.spec.type_spec:
                sp_min = int(binding.spec.type_spec.get("min", 1))
                sp_max = int(binding.spec.type_spec.get("max", steps))
                if sp_max == steps and sp_min <= 1:
                    return clamped
                ratio = (clamped - 1) / max(1, steps - 1)
                return int(round(sp_min + ratio * (sp_max - sp_min)))
            return clamped

        enum_range = self._get_enum_range("speed", binding)
        if enum_range:
            if len(enum_range) == steps:
                return enum_range[clamped - 1]
            idx = int(round(((clamped - 1) / max(1, steps - 1)) * (len(enum_range) - 1)))
            return enum_range[max(0, min(len(enum_range) - 1, idx))]

        return str(clamped)

    def _decode_clean_mode(self, raw_val: Any, binding: ResolvedBinding) -> bool:
        if isinstance(raw_val, bool):
            return raw_val
        cfg = self.datapoints.get("clean_mode") or {}
        active_set = {
            str(x).lower()
            for x in (cfg.get("active_enum_candidates") or ["auto", "clean", "smart"])
        }
        return str(raw_val).lower() in active_set

    def _encode_clean_mode(self, enabled: bool, binding: ResolvedBinding) -> Any:
        if binding.dp_type == "bool":
            return bool(enabled)
        cfg = self.datapoints.get("clean_mode") or {}
        full_range = (
            [str(x) for x in binding.spec.type_spec["range"]]
            if (binding.spec and isinstance(binding.spec.type_spec.get("range"), list))
            else self._get_enum_range("clean_mode", binding)
        )
        active_cands = [str(x) for x in (cfg.get("active_enum_candidates") or ["Auto", "auto", "clean"])]
        inactive_cands = [
            str(x) for x in (cfg.get("inactive_enum_candidates") or ["Medium", "manual", "normal"])
        ]

        if enabled:
            for c in active_cands:
                for opt in full_range:
                    if opt.lower() == c.lower():
                        return opt
            return active_cands[0]
        else:
            for c in inactive_cands:
                for opt in full_range:
                    if opt.lower() == c.lower():
                        return opt
            active_lower = {x.lower() for x in active_cands}
            for opt in full_range:
                if opt.lower() not in active_lower:
                    return opt
            return inactive_cands[0]

    def _decode_water_shortage(self, raw_val: Any, binding: ResolvedBinding) -> bool:
        if isinstance(raw_val, bool):
            return raw_val
        cfg = self.datapoints.get("water_shortage") or {}
        if isinstance(raw_val, int):
            if raw_val == 0:
                return False
            labels = (binding.spec.type_spec.get("label") if binding.spec else None) or []
            fault_kws = [
                str(k).lower()
                for k in (cfg.get("fault_bit_labels") or ["water", "lack", "tank", "safety"])
            ]
            if isinstance(labels, list) and labels:
                for bit_idx, lbl in enumerate(labels):
                    if any(kw in str(lbl).lower() for kw in fault_kws):
                        if raw_val & (1 << bit_idx):
                            return True
                return False
            return bool(raw_val & 1)

        alert_set = {
            str(x).lower()
            for x in (cfg.get("alert_enum_candidates") or ["lack", "empty", "no_water", "low", "1"])
        }
        return str(raw_val).lower() in alert_set

    @staticmethod
    def level_to_speed(level: int, steps: int = 3) -> int:
        if level <= 0:
            return 0
        steps = max(1, steps)
        return max(1, min(steps, int(math.ceil((min(100, level) / 100.0) * steps))))

    def translate_control(self, snapshot, current_state, control: Control, command, args):
        if (command != control.command or len(args) != 1 or not isinstance(args[0], str)
                or args[0] not in control.choices):
            raise ValueError(f"Invalid {control.attribute} selection")
        key = args[0]
        binding = self.resolve_bindings(snapshot).get(control.feature)
        if not binding or (binding.spec and binding.spec.access_mode == "ro"):
            raise KeyError(f"{control.feature} is unavailable")
        if control.feature in ("sleep_mode", "child_lock"):
            return self.translate_st_command(
                snapshot, current_state, control.feature.replace("_", ""), "st.switch", key, []
            )
        raw = control.choices[key][0]
        if binding.spec and binding.spec.type_spec.get("range") and raw not in binding.spec.type_spec["range"]:
            raise ValueError(f"Unsupported {control.attribute} value")
        updated = replace(current_state, controls={**current_state.controls, control.feature: key})
        if control.feature == "display_brightness":
            updated.display_on = raw != "Off"
        return {binding.code: raw}, updated

    def translate_st_command(
        self,
        snapshot: TuyaDeviceSnapshot,
        current_state: HumidifierLogicalState,
        component: str,
        capability: str,
        command: str,
        arguments: List[Any],
    ) -> Tuple[Dict[str, Any], HumidifierLogicalState]:
        bindings = self.resolve_bindings(snapshot)
        updates: Dict[str, Any] = {}
        next_state = current_state
        steps = current_state.speed_steps
        cap = capability if capability.startswith("st.") else f"st.{capability}"
        comp_lower = component.strip().lower()

        if (cap == "st.refresh" and command == "refresh") or (
            cap == "st.healthCheck" and command == "ping"
        ):
            return updates, next_state

        if comp_lower == "display" and cap == "st.switch" and command in ("on", "off"):
            display = bindings.get("display_brightness")
            if not display:
                raise KeyError("Display brightness DP unavailable")
            target = command == "on"
            updates[display.code] = "Auto" if target else "Off"
            return updates, replace(next_state, display_on=target)

        if comp_lower == "cleanmode" and cap == "st.switch":
            if "clean_mode" not in bindings:
                raise KeyError("clean_mode DP not available on this device")
            target = command == "on"
            if target:
                if not next_state.power and "power" in bindings:
                    updates[bindings["power"].code] = True
                    next_state = replace(next_state, power=True)
                if next_state.sleep_mode and "sleep_mode" in bindings:
                    updates[bindings["sleep_mode"].code] = False
                    next_state = replace(next_state, sleep_mode=False)
            updates[bindings["clean_mode"].code] = self._encode_clean_mode(
                target, bindings["clean_mode"]
            )
            next_state = replace(next_state, clean_mode=target)
            return updates, next_state

        if comp_lower == "sleepmode" and cap == "st.switch":
            if "sleep_mode" not in bindings:
                raise KeyError("sleep_mode DP not available on this device")
            target = command == "on"
            if target and not next_state.power and "power" in bindings:
                updates[bindings["power"].code] = True
                next_state = replace(next_state, power=True)
            updates[bindings["sleep_mode"].code] = target
            next_state = replace(next_state, sleep_mode=target)
            return updates, next_state

        if comp_lower == "childlock" and cap == "st.switch":
            if "child_lock" not in bindings:
                raise KeyError("child_lock DP not available on this device")
            target = command == "on"
            updates[bindings["child_lock"].code] = target
            next_state = replace(next_state, child_lock=target)
            return updates, next_state

        if comp_lower == "main":
            if cap == "st.switch" and command in ("on", "off"):
                if "power" not in bindings:
                    raise KeyError("power DP not available on this device")
                target = command == "on"
                updates[bindings["power"].code] = target
                next_state = replace(next_state, power=target)
                return updates, next_state

            if cap == "st.airPurifierFanMode" and command == "setAirPurifierFanMode":
                if not arguments:
                    raise ValueError("setAirPurifierFanMode requires mode argument")
                mode = str(arguments[0]).strip().lower()
                if mode == "off":
                    raise ValueError("Use the power switch to turn off")
                if mode == "auto":
                    return self.translate_st_command(
                        snapshot=snapshot,
                        current_state=current_state,
                        component="cleanMode",
                        capability="st.switch",
                        command="on",
                        arguments=[],
                    )
                if mode == "sleep":
                    return self.translate_st_command(
                        snapshot=snapshot,
                        current_state=current_state,
                        component="sleepMode",
                        capability="st.switch",
                        command="on",
                        arguments=[],
                    )
                mode_to_speed = {
                    "low": 1,
                    "quiet": 1,
                    "windfree": 1,
                    "medium": min(steps, 2),
                    "high": steps,
                    "turbo": steps,
                }
                if mode in mode_to_speed:
                    return self.translate_st_command(
                        snapshot=snapshot,
                        current_state=current_state,
                        component="main",
                        capability="st.fanSpeed",
                        command="setFanSpeed",
                        arguments=[mode_to_speed[mode]],
                    )
                raise ValueError(f"Unsupported airPurifierFanMode: {mode}")

            if cap == "st.fanSpeed" and command == "setFanSpeed":
                if not arguments:
                    raise ValueError("setFanSpeed requires speed argument")
                req_speed = int(arguments[0])
                if req_speed <= 0:
                    raise ValueError("Use the power switch to turn off")

                if "speed" not in bindings:
                    raise KeyError("speed DP not available on this device")
                clamped = max(1, min(steps, req_speed))
                if not next_state.power and "power" in bindings:
                    updates[bindings["power"].code] = True
                if next_state.sleep_mode and "sleep_mode" in bindings:
                    updates[bindings["sleep_mode"].code] = False
                updates[bindings["speed"].code] = self._encode_speed(
                    clamped, bindings["speed"], steps
                )
                clean_Cleared = (
                    False
                    if ("clean_mode" in bindings and bindings["clean_mode"].code == bindings["speed"].code)
                    else next_state.clean_mode
                )
                next_state = replace(
                    next_state,
                    power=True,
                    speed=clamped,
                    sleep_mode=False,
                    clean_mode=clean_Cleared,
                )
                return updates, next_state

            if cap == "st.switchLevel" and command == "setLevel":
                if not arguments:
                    raise ValueError("setLevel requires level argument")
                level = int(arguments[0])
                mapped_speed = self.level_to_speed(level, steps=steps)
                return self.translate_st_command(
                    snapshot=snapshot,
                    current_state=current_state,
                    component="main",
                    capability="st.fanSpeed",
                    command="setFanSpeed",
                    arguments=[mapped_speed],
                )

            if cap == "st.filterStatus" and command == "resetFilter":
                if "filter_reset" not in bindings:
                    raise KeyError("filter_reset DP not available on this device")
                updates[bindings["filter_reset"].code] = True
                next_state = replace(next_state, filter_needs_replace=False, filter_life_pct=100)
                return updates, next_state

        raise KeyError(f"Unsupported capability/command: {component}.{capability}.{command}")

    def export_locked_profile(self, snapshot: TuyaDeviceSnapshot) -> Dict[str, Any]:
        bindings = self.resolve_bindings(snapshot)
        locked = json.loads(json.dumps(self.profile))
        locked["product_id"] = snapshot.product_id
        locked["device_name"] = snapshot.name

        for feature, b in bindings.items():
            entry = locked["datapoints"].get(feature)
            if not entry:
                continue
            entry["code"] = b.code
            entry["dp_id"] = b.dp_id
            entry["type"] = b.dp_type
            if b.spec and b.spec.type_spec:
                entry["live_type_spec"] = b.spec.type_spec
                if isinstance(b.spec.type_spec.get("range"), list) and feature == "speed":
                    if "manual_enum_values" not in entry:
                        entry["enum_values"] = [str(x) for x in b.spec.type_spec["range"]]
        return locked

    def export_edge_lua_module(self, snapshot: TuyaDeviceSnapshot) -> str:
        bindings = self.resolve_bindings(snapshot)
        lines = [
            "-- Auto-generated by `nuckelavee inspect --export-edge-lua` from live ZWH-820WI_V3 specification",
            "-- Shared DP mapping for Option 1: SmartThings Edge LAN Lua Driver (Local Tuya TCP:6668)",
            "local M = {",
            f'  model = "{self.profile.get("model", "ZWH-820WI_V3")}",',
            f'  product_id = "{snapshot.product_id}",',
            "  dps = {",
        ]
        for feature, b in bindings.items():
            dp_id_lua = str(b.dp_id) if b.dp_id is not None else "nil"
            enum_range = (
                [str(x) for x in b.spec.type_spec["range"]]
                if (b.spec and isinstance(b.spec.type_spec.get("range"), list))
                else self._get_enum_range(feature, b)
            )
            range_lua = (
                "{ " + ", ".join(f'"{v}"' for v in enum_range) + " }" if enum_range else "nil"
            )
            lines.append(
                f'    {feature} = {{ dp_id = {dp_id_lua}, code = "{b.code}", type = "{b.dp_type}", enum_range = {range_lua} }},'
            )
        lines.extend(["  }", "}", "return M", ""])
        return "\n".join(lines)
