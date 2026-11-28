"""Temporary opt-in request and SQL timing diagnostics.

Enable with FEEDSENSE_PERF_DIAGNOSTICS=1 before starting the backend. This
module observes requests and SQLAlchemy execution events; it does not issue
queries or alter API responses.
"""

from __future__ import annotations

import contextvars
import os
import re
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import event
from sqlalchemy.engine import Engine
from starlette.types import ASGIApp, Message, Receive, Scope, Send


_REQUEST_METRICS: contextvars.ContextVar[RequestMetrics | None] = contextvars.ContextVar(
    "feedsense_perf_request_metrics", default=None,
)
_SSE_PATH = "/api/feedback/events"
_SLOW_SQL_SECONDS = 0.100
_MAX_SLOW_SQL_PER_REQUEST = 10
_MAX_REPEATED_SHAPES = 5


@dataclass
class RequestMetrics:
    started_at: float
    query_count: int = 0
    sql_seconds: float = 0.0
    query_shapes: Counter[str] = field(default_factory=Counter)
    statement_starts: list[tuple[float, str]] = field(default_factory=list)
    slow_statements: list[tuple[float, str]] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)


def _safe_statement(statement: str) -> str:
    """Return a bounded SQL shape without quoted or numeric literal values."""
    safe = re.sub(r"/\*.*?\*/|--[^\r\n]*", " ", statement, flags=re.DOTALL)
    safe = re.sub(r"'(?:''|\\.|[^'])*'|\"(?:\"\"|\\.|[^\"])*\"", "?", safe)
    safe = re.sub(r"(?<![\w])\d+(?:\.\d+)?(?![\w])", "?", safe)
    return re.sub(r"\s+", " ", safe).strip()[:320]


def _before_cursor_execute(
    connection: Any,
    cursor: Any,
    statement: str,
    parameters: Any,
    context: Any,
    executemany: bool,
) -> None:
    metrics = _REQUEST_METRICS.get()
    if metrics is None:
        return
    shape = _safe_statement(statement)
    with metrics.lock:
        metrics.query_count += 1
        metrics.query_shapes[shape] += 1
        metrics.statement_starts.append((time.perf_counter(), shape))


def _finish_statement(metrics: RequestMetrics) -> tuple[float, str] | None:
    with metrics.lock:
        if not metrics.statement_starts:
            return None
        return metrics.statement_starts.pop()


def _after_cursor_execute(
    connection: Any,
    cursor: Any,
    statement: str,
    parameters: Any,
    context: Any,
    executemany: bool,
) -> None:
    metrics = _REQUEST_METRICS.get()
    if metrics is None:
        return
    pending = _finish_statement(metrics)
    if pending is None:
        return
    elapsed, shape = time.perf_counter() - pending[0], pending[1]
    with metrics.lock:
        metrics.sql_seconds += elapsed
        if elapsed >= _SLOW_SQL_SECONDS and len(metrics.slow_statements) < _MAX_SLOW_SQL_PER_REQUEST:
            metrics.slow_statements.append((elapsed, shape))


def _handle_sql_error(exception_context: Any) -> None:
    metrics = _REQUEST_METRICS.get()
    if metrics is None:
        return
    pending = _finish_statement(metrics)
    if pending is None:
        return
    elapsed = time.perf_counter() - pending[0]
    with metrics.lock:
        metrics.sql_seconds += elapsed
        if elapsed >= _SLOW_SQL_SECONDS and len(metrics.slow_statements) < _MAX_SLOW_SQL_PER_REQUEST:
            metrics.slow_statements.append((elapsed, pending[1]))


class PerformanceDiagnosticsMiddleware:
    """Measure complete non-SSE HTTP response handling and correlated SQL."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("path") == _SSE_PATH:
            await self.app(scope, receive, send)
            return

        metrics = RequestMetrics(started_at=time.perf_counter())
        token = _REQUEST_METRICS.set(metrics)
        status_code = 500
        completed_at: float | None = None

        async def measured_send(message: Message) -> None:
            nonlocal status_code, completed_at
            if message["type"] == "http.response.start":
                status_code = message["status"]
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                completed_at = time.perf_counter()

        try:
            await self.app(scope, receive, measured_send)
        except BaseException:
            raise
        finally:
            ended_at = completed_at or time.perf_counter()
            total_seconds = ended_at - metrics.started_at
            with metrics.lock:
                query_count = metrics.query_count
                sql_seconds = metrics.sql_seconds
                repeated = [
                    (count, shape)
                    for shape, count in metrics.query_shapes.most_common()
                    if count > 1
                ][:_MAX_REPEATED_SHAPES]
                slow_statements = list(metrics.slow_statements)
            print(
                "[feedsense-perf] "
                f"method={scope.get('method', '?')} path={scope.get('path', '?')} "
                f"status={status_code} total_ms={total_seconds * 1000:.2f} "
                f"sql_count={query_count} sql_execute_ms={sql_seconds * 1000:.2f} "
                f"non_sql_ms={max(0.0, total_seconds - sql_seconds) * 1000:.2f} "
                f"repeated_sql_shapes={repeated}",
                flush=True,
            )
            for elapsed, shape in slow_statements:
                print(
                    f"[feedsense-perf] slow_sql_ms={elapsed * 1000:.2f} sql={shape}",
                    flush=True,
                )
            _REQUEST_METRICS.reset(token)


def install_performance_diagnostics(app: Any, engine: Engine) -> bool:
    """Install diagnostics only when explicitly enabled in the process env."""
    if os.getenv("FEEDSENSE_PERF_DIAGNOSTICS", "").strip() != "1":
        return False

    event.listen(engine, "before_cursor_execute", _before_cursor_execute)
    event.listen(engine, "after_cursor_execute", _after_cursor_execute)
    event.listen(engine, "handle_error", _handle_sql_error)
    app.add_middleware(PerformanceDiagnosticsMiddleware)
    print(
        "[feedsense-perf] enabled; SSE excluded; SQL parameters and request data omitted; "
        "connection-pool checkout wait is not measured",
        flush=True,
    )
    return True
