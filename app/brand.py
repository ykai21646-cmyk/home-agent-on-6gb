"""品牌配置：同一套服务同时服务国内乐橙 App 和海外 Imou Life App。

助手名称：国内叫“小乐”，海外叫 “yeemo”。新增品牌只改这里，业务代码不出现品牌字符串。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

PROMPT_DIR = Path(__file__).resolve().parent.parent / "prompts"


@dataclass(frozen=True)
class Brand:
    app_id: str
    app_name: str
    assistant_name: str
    default_locale: str
    deeplink_scheme: str
    prompt_file: str
    region: str  # cn / overseas，决定数据落在哪个区域

    def system_prompt(self, locale: str | None = None, tz: str | None = None) -> str:
        text = (PROMPT_DIR / self.prompt_file).read_text(encoding="utf-8")
        return text.format(
            assistant_name=self.assistant_name,
            app_name=self.app_name,
            locale=locale or self.default_locale,
            tz=tz or ("Asia/Shanghai" if self.region == "cn" else "UTC"),
        )


BRANDS: dict[str, Brand] = {
    "lechange": Brand(
        app_id="lechange",
        app_name="乐橙",
        assistant_name="小乐",
        default_locale="zh-CN",
        deeplink_scheme="imou://",
        prompt_file="system.zh.md",
        region="cn",
    ),
    "imou_life": Brand(
        app_id="imou_life",
        app_name="Imou Life",
        assistant_name="yeemo",
        default_locale="en-US",
        deeplink_scheme="imoulife://",
        prompt_file="system.en.md",
        region="overseas",
    ),
}


class UnknownBrandError(ValueError):
    pass


def get_brand(app_id: str) -> Brand:
    try:
        return BRANDS[app_id]
    except KeyError as e:
        raise UnknownBrandError(f"unknown app_id: {app_id}") from e
