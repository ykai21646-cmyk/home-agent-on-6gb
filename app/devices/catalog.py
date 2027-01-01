"""属性目录：把“给大模型看的语义名”翻译成“设备物模型 ref”。

为什么需要这一层：物模型 ref 是数字（如 1002），大模型不认识；
设备只接受固定档位，大模型可能填 10 秒。所以工具层只暴露语义名和合法取值，
在这里做翻译和校验，再交给设备云。

每个属性：
- category：适用的设备品类（ipc / smart_lock）
- ref：物模型 ref
- kind：bool / enum / int
- choices：enum 的合法值 → 物模型取值
- range：int 的闭区间
- writable / risk：只读属性不允许写；write 需要确认，high 需要二次确认
- feature：能力表里的特性键，没有该特性的型号不支持
- label：给用户看的中文名
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


@dataclass(frozen=True)
class PropertyDef:
    name: str
    category: Literal["ipc", "smart_lock"]
    ref: str
    kind: Literal["bool", "enum", "int", "object"]
    label: str
    label_en: str
    feature: str | None = None
    writable: bool = True
    risk: Literal["read", "write", "high"] = "write"
    choices: dict[Any, Any] = field(default_factory=dict)
    range: tuple[int, int] | None = None

    def to_device_value(self, value: Any) -> Any:
        """校验并把语义值转成物模型值；不合法时抛 ValueError（错误信息会交给大模型）。"""
        if self.kind == "bool":
            if not isinstance(value, bool):
                raise ValueError(f"{self.name} 只接受 true/false")
            return value
        if self.kind == "enum":
            if value not in self.choices:
                raise ValueError(f"{self.name} 只能是 {list(self.choices)} 之一")
            return self.choices[value]
        if self.kind == "int":
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"{self.name} 需要整数")
            lo, hi = self.range or (0, 0)
            if not lo <= value <= hi:
                raise ValueError(f"{self.name} 取值范围 {lo}-{hi}")
            return value
        raise ValueError(f"{self.name} 不支持写入")

    def from_device_value(self, raw: Any) -> Any:
        if self.kind == "enum":
            for k, v in self.choices.items():
                if v == raw:
                    return k
        return raw


_DEFS = [
    # ---------------- IPC ----------------
    PropertyDef(
        "privacy_mode",
        "ipc",
        "privacy_mode",
        "bool",
        "隐私模式",
        "Privacy mode",
        feature="privacy_mode",
    ),
    PropertyDef(
        "motion_detect",
        "ipc",
        "motion_detect.enable",
        "bool",
        "动检报警",
        "Motion alerts",
        feature="motion_detect",
    ),
    PropertyDef(
        "motion_sensitivity",
        "ipc",
        "motion_detect.sensitivity",
        "int",
        "动检灵敏度",
        "Motion sensitivity",
        feature="motion_detect",
        range=(1, 5),
    ),
    PropertyDef(
        "human_detect",
        "ipc",
        "human_detect.enable",
        "bool",
        "人形检测",
        "Person detection",
        feature="human_detect",
    ),
    PropertyDef(
        "night_vision",
        "ipc",
        "night_vision",
        "enum",
        "夜视模式",
        "Night vision",
        choices={"ir": "ir", "full_color": "full_color", "smart": "smart"},
    ),
    # ---------------- 智能锁 ----------------
    PropertyDef(
        "battery",
        "smart_lock",
        "106200",
        "object",
        "电量",
        "Battery",
        writable=False,
        risk="read",
    ),
    PropertyDef(
        "door_state",
        "smart_lock",
        "106300",
        "enum",
        "门状态",
        "Door state",
        feature="door_states",
        writable=False,
        risk="read",
        choices={"locked": 0, "unlocked": 1, "not_closed": 2},
    ),
    PropertyDef(
        "power_mode",
        "smart_lock",
        "106400",
        "enum",
        "用电模式",
        "Power mode",
        feature="power_mode_switch",
        choices={
            "auto": 0,
            "performance": 1,
            "power_saving": 2,
            "super_power_saving": 3,
        },
    ),
    PropertyDef(
        "loitering_alarm",
        "smart_lock",
        "1001",
        "bool",
        "徘徊报警",
        "Loitering alerts",
        feature="alarm_loitering",
    ),
    PropertyDef(
        "loitering_stay_seconds",
        "smart_lock",
        "1002",
        "enum",
        "徘徊逗留时长",
        "Loitering dwell time",
        feature="loitering_config",
        choices={0: 0, 5: 5, 15: 15, 30: 30, 60: 60},
    ),
    PropertyDef(
        "loitering_distance",
        "smart_lock",
        "1003",
        "enum",
        "徘徊检测距离",
        "Loitering distance",
        feature="loitering_config",
        choices={"far": "far", "mid": "mid", "near": "near"},
    ),
    PropertyDef(
        "prompt_volume",
        "smart_lock",
        "108100",
        "int",
        "提示音音量",
        "Prompt volume",
        feature="app_volume",
        range=(0, 3),
    ),
    PropertyDef(
        "electronic_deadlock",
        "smart_lock",
        "107300",
        "bool",
        "电子反锁",
        "Electronic deadlock",
        feature="electronic_deadlock",
        risk="high",
    ),
]

CATALOG: dict[tuple[str, str], PropertyDef] = {(d.category, d.name): d for d in _DEFS}


def get_property(category: str, name: str) -> PropertyDef | None:
    return CATALOG.get((category, name))


def properties_for(category: str) -> list[PropertyDef]:
    return [d for d in _DEFS if d.category == category]


def all_property_names() -> list[str]:
    return sorted({d.name for d in _DEFS})
