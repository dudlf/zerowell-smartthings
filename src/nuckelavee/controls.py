"""Single-component SmartThings controls and their ZWH-820WI_V3 wire values."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Control:
    feature: str
    name: str
    ko: str
    en: str
    # SmartThings value -> (Tuya value, Korean label, English label)
    choices: dict[str, tuple[str | bool, str, str]]
    toggle: bool = False

    @property
    def capability(self) -> str:
        return "zerowell" + self.name

    @property
    def attribute(self) -> str:
        return self.name[0].lower() + self.name[1:]

    @property
    def command(self) -> str:
        return "set" + self.name

    def decode(self, raw: object) -> str | None:
        for key, (value, _, _) in self.choices.items():
            if type(raw) is type(value) and raw == value:
                return key
        return None


SWITCH = {"off": (False, "꺼짐", "Off"), "on": (True, "켜짐", "On")}
CONTROLS = (
    Control("sleep_mode", "Sleep", "수면모드", "Sleep mode", SWITCH, True),
    Control("child_lock", "Lock", "차일드락", "Child lock", SWITCH, True),
    Control("timer", "Timer", "타이머", "Timer", {
        "cancel": ("cancel", "예약 취소", "Cancel"),
        **{f"h{i}": (f"{i}h", f"{i}시간", f"{i} h") for i in range(1, 7)},
    }),
    Control("auto_target_humidity", "Target", "자동풍 목표 습도", "Auto target humidity", {
        f"p{i}": (str(i), f"{i}%", f"{i}%") for i in range(50, 71, 5)
    }),
    Control("display_brightness", "Light", "무드등", "Mood light", {
        "off": ("Off", "꺼짐", "Off"), "auto": ("Auto", "자동", "Auto"),
        "low": ("Low", "낮음", "Low"), "medium": ("Medium", "중간", "Medium"),
        "high": ("High", "높음", "High"),
    }),
    # DP 101 is mute itself. Unlike the display control, it is not inverted.
    Control("mute", "Mute", "버튼음 음소거", "Mute buttons", SWITCH, True),
    Control("humidity_adjustment", "Offset", "습도 표시 보정", "Humidity display adjustment", {
        "minus30": ("minus_30p", "-30%", "-30%"),
        "minus20": ("minus_20p", "-20%", "-20%"),
        "minus10": ("minus_10p", "-10%", "-10%"),
        "normal": ("normal", "기본", "Normal"),
        "plus10": ("plus_10p", "+10%", "+10%"),
        "plus15": ("plus_15p", "+15%", "+15%"),
    }),
    # switch_8 disables the panel. DP 103 controls the mood light independently.
    Control("display_enabled", "Display", "디스플레이", "Display", {
        "off": (True, "꺼짐", "Off"), "on": (False, "켜짐", "On"),
    }, True),
)
