"""订阅设备上报，推进在途的写操作。

没有它时，pending_wake 只有在用户主动查询（GET /v1/agent/operations/{id}）时才会变成 verified；
有了它，设备一联网上报，状态立刻推进，NotificationCenter 随即通知用户。

上报回调是“至少一次投递”：同一批上报可能来两次，也可能和查询接口同时触发 refresh。
所以这里不做任何去重，正确性交给 OperationStore 的 CAS 和通知表的唯一索引。

"""

from __future__ import annotations

import logging

from .devices.mock_cloud import MockDeviceCloud, PropertyReport
from .operations import OperationStore

log = logging.getLogger("xiaole.watcher")


class OperationWatcher:
    def __init__(self, operations: OperationStore, cloud: MockDeviceCloud) -> None:
        self.operations = operations
        self.cloud = cloud
        self._active = True
        self._subscribed = False

    def start(self) -> None:
        self._active = True
        if not self._subscribed:
            self.cloud.subscribe(self.on_reports)
            self._subscribed = True

    def stop(self) -> None:
        """模拟云没有取消订阅接口；停用回调，避免服务退出后访问已关闭数据库。"""
        self._active = False

    def on_reports(self, reports: list[PropertyReport]) -> None:
        """对这批上报涉及的每台设备（去重，保持顺序），找出它的在途操作逐个 refresh。

        - 用 operations.repo.find_open(device_id)；
        - 一个操作 refresh 抛异常：记 log.exception，继续处理下一个——不能让一个坏数据卡住所有人的通知。
        """
        if not self._active:
            return
        for device_id in dict.fromkeys(report.device_id for report in reports):
            try:
                operations = self.operations.repo.find_open(device_id)
            except Exception:
                log.exception("读取在途操作失败")
                continue
            for op in operations:
                try:
                    self.operations.refresh(op, self.cloud)
                except Exception:
                    log.exception("上报核验失败：operation_id=%s", op.operation_id)
