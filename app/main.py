"""HTTP 入口。启动：uvicorn app.main:create_app --factory --reload --env-file .env"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from .agent import run_turn
from .answerable import AnswerChecker, build_checker
from .config import Settings
from .dev_routes import register_dev_routes
from .devices.mock_cloud import DeviceNotFound, MockDeviceCloud, seed_demo
from .intent import build_router
from .kb.factory import build_index
from .kb.index import KnowledgeIndex
from .llm.base import LLMGateway
from .llm.factory import build_gateway
from .notify import MockPush, NotificationCenter
from .operations import OperationNotFound, OperationStore
from .schemas import ActionRequest, ActionResponse, ChatRequest, NotificationFrame, NotificationList
from .session import InMemorySessionStore
from .sse import format_ping, format_sse
from .store.db import connect
from .store.operations import SqliteOperationRepo
from .store.sessions import SqliteSessionStore
from .tools.device_tools import ToolDeps, build_device_tools
from .tools.kb_tools import register_kb_tools
from .watcher import OperationWatcher

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


def create_app(
    settings: Settings | None = None,
    gateway: LLMGateway | None = None,
    store: InMemorySessionStore | SqliteSessionStore | None = None,
    cloud: MockDeviceCloud | None = None,
    operations: OperationStore | None = None,
    notifications: NotificationCenter | None = None,
    kb: KnowledgeIndex | None = None,
    router: LLMGateway | None = None,
    checker: AnswerChecker | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    # 外部传入 gateway（测试、评测）时不自动连模型，需要就一起传 router
    owns_router = router is None and gateway is None
    router = build_router(settings) if owns_router else router
    owns_checker = checker is None and gateway is None
    checker = build_checker(settings) if owns_checker else checker
    gateway = gateway or build_gateway(settings)
    conn = connect(settings.db_path)
    store = store or SqliteSessionStore(
        conn, ttl_s=settings.session_ttl_s, max_turns=settings.history_max_turns
    )
    cloud = cloud or seed_demo(MockDeviceCloud(), "u_dev")
    operations = operations or OperationStore(
        repo=SqliteOperationRepo(conn), pending_ttl_s=settings.pending_ttl_s
    )
    notifications = notifications or NotificationCenter(operations.repo.conn, push=MockPush())
    if notifications.conn is not operations.repo.conn:
        raise ValueError("Notifier and operation repository must share the connection")
    if operations.notifier is None:
        operations.notifier = notifications
    watcher = OperationWatcher(operations, cloud)
    watcher.start()
    owns_kb = kb is None
    kb = kb if kb is not None else build_index(settings)
    tools = register_kb_tools(build_device_tools())
    deps = ToolDeps(
        cloud,
        operations,
        kb=kb,
        device_context=bool(settings.device_context),
        kb_prefetch=bool(settings.kb_prefetch),
        router=router,
        direct_reply=bool(settings.direct_reply),
        checker=checker,
    )

    async def sweep_pending() -> None:
        while True:
            await asyncio.sleep(max(0.01, settings.sweep_interval_s))
            try:
                await operations.sweep(cloud)
            except Exception:
                logging.getLogger(__name__).exception("定时核验失败")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        task = asyncio.create_task(sweep_pending())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            watcher.stop()
            conn.close()
            if owns_router and router is not None:
                await router.aclose()
            if owns_checker and checker is not None:
                await checker.aclose()
            # 注入的索引由调用方管理；应用创建的向量客户端随服务关闭。
            if owns_kb:
                inner = getattr(kb.embedder, "inner", kb.embedder)
                close = getattr(inner, "aclose", None)
                if close is not None:
                    await close()

    app = FastAPI(title="xiaole-agent", version="0.1.0", lifespan=lifespan)
    app.state.settings, app.state.gateway, app.state.store = settings, gateway, store

    app.state.kb, app.state.tools = kb, tools
    app.state.cloud, app.state.operations = cloud, operations
    app.state.notifications, app.state.watcher = notifications, watcher

    @app.get("/healthz")
    async def healthz() -> dict:
        return {
            "status": "ok",
            "env": settings.env,
            "llm_provider": settings.llm_provider,
            "llm_model": gateway.model,
        }

    @app.post("/v1/agent/chat")
    async def chat(req: ChatRequest, x_user_id: str | None = Header(default=None)) -> StreamingResponse:
        if not x_user_id or not x_user_id.strip():
            raise HTTPException(status_code=401, detail="X-User-Id is required")

        async def events() -> AsyncIterator[str]:
            async for frame in run_turn(req, x_user_id, gateway, store, tools=tools, deps=deps):
                yield format_sse(frame)

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/v1/agent/action")
    async def action(req: ActionRequest, x_user_id: str | None = Header(default=None)) -> ActionResponse:
        if not x_user_id or not x_user_id.strip():
            raise HTTPException(status_code=401, detail="X-User-Id is required")
        try:
            return await operations.handle_action(
                req.card_id, x_user_id, req.action, req.idempotency_key, cloud
            )
        except OperationNotFound:
            raise HTTPException(status_code=404, detail="Card not found") from None

    @app.get("/v1/agent/operations/{operation_id}")
    async def operation_status(
        operation_id: str, x_user_id: str | None = Header(default=None)
    ) -> ActionResponse:
        if not x_user_id or not x_user_id.strip():
            raise HTTPException(status_code=401, detail="X-User-Id is required")
        try:
            return operations.status_of(operation_id, x_user_id, cloud)
        except OperationNotFound:
            raise HTTPException(status_code=404, detail="Operation not found") from None

    @app.get("/v1/agent/notifications")
    async def inbox(
        after: int = Query(default=0, ge=0),
        limit: int = Query(default=50, ge=1, le=100),
        x_user_id: str | None = Header(default=None),
    ) -> NotificationList:
        if not x_user_id or not x_user_id.strip():
            raise HTTPException(status_code=401, detail="X-User-Id is required")
        return notifications.list_for_user(x_user_id, after=after, limit=limit)

    @app.get("/v1/agent/notifications/stream")
    async def notification_stream(
        request: Request, after: int = Query(default=0, ge=0), x_user_id: str | None = Header(default=None)
    ) -> StreamingResponse:
        if not x_user_id or not x_user_id.strip():
            raise HTTPException(status_code=401, detail="X-User-Id is required")

        async def notification_events() -> AsyncIterator[str]:
            # 先订阅再补拉，覆盖两者之间到达的通知；重复按 seq 消除。
            queue = notifications.subscribe(x_user_id)
            cursor = after
            try:
                yield format_ping()
                while not await request.is_disconnected():
                    page = notifications.list_for_user(x_user_id, after=cursor, limit=100)
                    if page.items:
                        for item in page.items:
                            if item.seq > cursor:
                                cursor = item.seq
                                yield format_sse(NotificationFrame(notification=item))
                        continue
                    try:
                        await asyncio.wait_for(queue.get(), timeout=15)
                    except TimeoutError:
                        # 另一实例写的通知不在本地队列；下一轮用收件箱补拉。
                        yield format_ping()
                    else:
                        # 队列仅用于唤醒；仍从收件箱按序读取，避免跳过同时到达的较小 seq。
                        continue
            finally:
                notifications.unsubscribe(x_user_id, queue)

        return StreamingResponse(
            notification_events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    if settings.env != "prod":

        @app.post("/dev/devices/{device_id}/wake")
        async def wake(device_id: str) -> dict:
            # 演示入口只面向模拟家庭，不能唤醒其他用户的设备。
            try:
                await cloud.get_device("u_dev", device_id)
            except DeviceNotFound:
                raise HTTPException(status_code=404, detail="Device not found") from None
            reports = cloud.wake(device_id)
            return {"status": "ok", "reports": len(reports)}

        register_dev_routes(app, cloud)  # 前端设备模拟器用，见 app/dev_routes.py

    return app
