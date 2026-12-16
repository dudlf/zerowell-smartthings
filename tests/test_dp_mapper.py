from __future__ import annotations

from pathlib import Path

from nuckelavee.dp_mapper import DPMapper
from nuckelavee.tuya_client import TuyaDeviceSnapshot, TuyaPropertySpec

PROFILE_PATH = Path(__file__).resolve().parents[1] / "profiles" / "zwh-820wi-v3.dp-map.json"


def _make_real_zwh820_v3_snapshot(
    power: bool = True,
    level_val: str = "Auto",
    sleep_val: bool = False,
    lock_val: bool = True,
    humidity_raw: int = 597,
    temp_raw: int = 229,
    tvoc_val: int = 373,
    aq_val: str = "mild",
    filter_val: int = 0,
    fault_val: int = 0,
) -> TuyaDeviceSnapshot:
    specs = {
        "switch": TuyaPropertySpec(1, "switch", "rw", "bool", {"type": "bool"}),
        "temp_current": TuyaPropertySpec(
            10, "temp_current", "ro", "value", {"type": "value", "min": 0, "max": 500, "scale": 1}
        ),
        "humidity_current": TuyaPropertySpec(
            14,
            "humidity_current",
            "ro",
            "value",
            {"type": "value", "min": 0, "max": 1000, "scale": 1},
        ),
        "sleep": TuyaPropertySpec(16, "sleep", "rw", "bool", {"type": "bool"}),
        "fault": TuyaPropertySpec(
            22,
            "fault",
            "ro",
            "bitmap",
            {"type": "bitmap", "label": ["lack_water", "safety_switch_error"], "maxlen": 2},
        ),
        "level": TuyaPropertySpec(
            23,
            "level",
            "rw",
            "enum",
            {"type": "enum", "range": ["Low", "Medium", "Turbo", "Auto"]},
        ),
        "child_lock": TuyaPropertySpec(29, "child_lock", "rw", "bool", {"type": "bool"}),
        "tvoc": TuyaPropertySpec(
            32, "tvoc", "ro", "value", {"type": "value", "min": 0, "max": 99999, "scale": 0}
        ),
        "filter_life": TuyaPropertySpec(
            33, "filter_life", "ro", "value", {"type": "value", "min": 0, "max": 100, "scale": 0}
        ),
        "tvoc_quality_value": TuyaPropertySpec(
            106,
            "tvoc_quality_value",
            "ro",
            "enum",
            {"type": "enum", "range": ["great", "mild", "good", "medium", "severe"]},
        ),
    }
    dps = {
        "switch": power,
        "temp_current": temp_raw,
        "humidity_current": humidity_raw,
        "sleep": sleep_val,
        "fault": fault_val,
        "level": level_val,
        "child_lock": lock_val,
        "tvoc": tvoc_val,
        "filter_life": filter_val,
        "tvoc_quality_value": aq_val,
    }
    return TuyaDeviceSnapshot(
        device_id="exampledevice000000001",
        name="ZWH-820WI_V3",
        product_id="kah29v0h4wdut7pc",
        product_name="ZWH-820WI_V3",
        category="jsq",
        online=True,
        local_key="0" * 16,  # Dummy key for the simulated device.
        dps_by_code=dps,
        specs_by_code=specs,
    )


def test_real_zwh820_v3_snapshot_to_logical_and_exports():
    mapper = DPMapper.from_file(PROFILE_PATH)
    snap = _make_real_zwh820_v3_snapshot(fault_val=2)  # bit 1 = safety_switch_error
    st = mapper.snapshot_to_logical(snap)

    assert st.power is True
    assert st.clean_mode is True
    assert st.speed == 2
    assert st.speed_steps == 3
    assert st.effective_fan_speed == 2
    assert st.effective_switch_level == 66
    assert st.child_lock is True
    assert st.current_humidity == 60
    assert st.current_temperature_c == 22.9
    assert st.tvoc_ppb == 373
    assert st.air_quality_concern == "moderate"
    assert st.filter_needs_replace is False  # 0 ignored as unused washable filter counter
    assert st.water_shortage is True

    lua_src = mapper.export_edge_lua_module(snap)
    assert 'product_id = "kah29v0h4wdut7pc"' in lua_src
    assert 'speed = { dp_id = 23, code = "level"' in lua_src


def test_real_zwh820_v3_command_translations():
    mapper = DPMapper.from_file(PROFILE_PATH)
    snap = _make_real_zwh820_v3_snapshot(power=False, level_val="Low", sleep_val=True)
    cur = mapper.snapshot_to_logical(snap)

    # 1. Setting switchLevel to 100% while off & in sleep -> turns power ON, sleep OFF, level="Turbo"
    updates, nxt = mapper.translate_st_command(
        snap, cur, "main", "st.switchLevel", "setLevel", [100]
    )
    assert updates == {"switch": True, "sleep": False, "level": "Turbo"}
    assert nxt.power is True
    assert nxt.speed == 3
    assert nxt.clean_mode is False
    assert nxt.sleep_mode is False

    # 2. Turning cleanMode (Auto) ON -> level="Auto"
    updates, nxt = mapper.translate_st_command(
        snap, nxt, "cleanMode", "st.switch", "on", []
    )
    assert updates == {"level": "Auto"}
    assert nxt.clean_mode is True

    # 3. Turning cleanMode (Auto) OFF -> level="Medium"
    updates, nxt = mapper.translate_st_command(
        snap, nxt, "cleanMode", "st.switch", "off", []
    )
    assert updates == {"level": "Medium"}
    assert nxt.clean_mode is False

    # 4. Turning sleepMode ON -> sleep=True
    updates, nxt = mapper.translate_st_command(
        snap, nxt, "sleepMode", "st.switch", "on", []
    )
    assert updates == {"sleep": True}
    assert nxt.sleep_mode is True

    # 5. Turning childLock OFF -> child_lock=False
    updates, nxt = mapper.translate_st_command(
        snap, nxt, "childLock", "st.switch", "off", []
    )
    assert updates == {"child_lock": False}
    assert nxt.child_lock is False
    assert nxt.effective_air_purifier_fan_mode == "sleep"

    # 6. AirPurifierFanMode -> "high" (Turbo), "auto", "off", and st.refresh no-op
    updates, nxt = mapper.translate_st_command(
        snap, nxt, "main", "st.airPurifierFanMode", "setAirPurifierFanMode", ["high"]
    )
    assert updates == {"sleep": False, "level": "Turbo"}
    assert nxt.effective_air_purifier_fan_mode == "high"

    updates, nxt = mapper.translate_st_command(
        snap, nxt, "main", "st.airPurifierFanMode", "setAirPurifierFanMode", ["auto"]
    )
    assert updates == {"level": "Auto"}
    assert nxt.effective_air_purifier_fan_mode == "auto"

    updates, nxt = mapper.translate_st_command(
        snap, nxt, "main", "st.refresh", "refresh", []
    )
    assert updates == {}
    assert nxt.effective_air_purifier_fan_mode == "auto"
