"""Process-local notifications for completed feedback analysis and Action creation."""

import asyncio
from collections import defaultdict
from dataclasses import dataclass
import json
import threading
from typing import Any


@dataclass(frozen=True)
class _Subscriber:
    business_id: int
    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue[dict[str, Any]]


_subscribers: dict[int, set[_Subscriber]] = defaultdict(set)
_lock = threading.Lock()


def subscribe(business_id: int) -> _Subscriber:
    subscriber = _Subscriber(
        business_id=business_id,
        loop=asyncio.get_running_loop(),
        queue=asyncio.Queue(maxsize=32),
    )
    with _lock:
        _subscribers[business_id].add(subscriber)
    return subscriber


def unsubscribe(subscriber: _Subscriber) -> None:
    with _lock:
        subscribers = _subscribers.get(subscriber.business_id)
        if subscribers is not None:
            subscribers.discard(subscriber)
            if not subscribers:
                _subscribers.pop(subscriber.business_id, None)


def _enqueue(queue: asyncio.Queue[dict[str, Any]], event: dict[str, Any]) -> None:
    if queue.full():
        try:
            queue.get_nowait()
        except asyncio.QueueEmpty:
            pass
    try:
        queue.put_nowait(event)
    except asyncio.QueueFull:
        pass


def publish_feedback_update(business_id: int, event_type: str, feedback_id: int) -> None:
    event = json.dumps({"type": event_type, "feedback_id": feedback_id})
    with _lock:
        subscribers = tuple(_subscribers.get(business_id, ()))
    for subscriber in subscribers:
        try:
            subscriber.loop.call_soon_threadsafe(_enqueue, subscriber.queue, event)
        except RuntimeError:
            unsubscribe(subscriber)


async def feedback_update_stream(request, business_id: int):
    subscriber = subscribe(business_id)
    try:
        yield ": connected\n\n"
        while not await request.is_disconnected():
            try:
                event = await asyncio.wait_for(subscriber.queue.get(), timeout=20)
            except asyncio.TimeoutError:
                yield ": keep-alive\n\n"
                continue
            yield f"data: {event}\n\n"
    finally:
        unsubscribe(subscriber)
