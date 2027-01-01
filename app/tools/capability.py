"""能力闸门：工具执行前先查能力表，不支持的功能直接告诉用户，而不是把指令发下去等它失败。"""

from __future__ import annotations

from ..devices.catalog import PropertyDef


def check_capability(model: str, prop: PropertyDef, capabilities: dict[str, dict]) -> str | None:
    """返回 None 表示通过；否则返回给模型/用户的原因。

    规则：
    - 型号不在能力表里：放行（新型号由设备侧兜底，不能因为表没更新就把用户挡住）；
    - online_model == "offline"（不联网的单机锁/蓝牙锁）：读写都不支持；
    - prop.feature 为空：该品类通用属性，放行；
    - 否则 features[prop.feature] 必须为真值；
      特例：feature 为 app_volume 时，要求列表里包含 "prompt"（提示音音量）。
    """
    capability = capabilities.get(model)
    if capability is None:
        return None
    if capability.get("online_model") == "offline":
        return "该型号不联网，不支持远程读取或修改"
    if not prop.feature:
        return None
    feature = capability.get("features", {}).get(prop.feature)
    supported = (
        "prompt" in feature if prop.feature == "app_volume" and isinstance(feature, list) else bool(feature)
    )
    if prop.feature == "app_volume" and not isinstance(feature, list):
        supported = False
    return None if supported else f"该型号不支持 {prop.feature}（{prop.label}）"
