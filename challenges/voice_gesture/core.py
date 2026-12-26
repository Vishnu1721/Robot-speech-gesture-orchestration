"""Transport-independent streaming intent and fail-closed action scheduling."""
import asyncio
import math
import re
import time
from dataclasses import dataclass

RULES = (
    ("wave", r"\b(?:hello|hi there|nice to meet you|welcome)\b"),
    ("thumbs_up", r"\b(?:absolutely|great job|that's correct)\b"),
    ("explain", r"\b(?:let me explain|for example|here's how)\b"),
    ("farewell", r"\b(?:goodbye|see you later)\b"),
)
NAMES = frozenset(name for name, _ in RULES)


def decode_frame(data):
    if not isinstance(data, bytes) or not data:
        raise ValueError("Expected binary PersonaPlex message")
    if data == b"\x00":
        return "ready", b""
    if data[0] == 1 and len(data) > 1:
        return "audio", data[1:]
    if data[0] == 2:
        try:
            return "text", data[1:].decode("utf-8")
        except UnicodeError as exc:
            raise ValueError("Invalid text frame") from exc
    raise ValueError("Unsupported PersonaPlex message")


class PhraseMapper:
    """Collect token pieces but wait for a word boundary before matching."""
    def __init__(self):
        self.clear()

    def clear(self):
        self.buffer = ""
        self.last = {}

    def feed(self, piece, now):
        self.buffer = (self.buffer + piece.lower())[-384:]
        # Only finalized words; do not match a prefix of an unfinished token.
        complete = re.sub(r"[\w']+$", "", self.buffer)
        for name, pattern in RULES:
            matches = list(re.finditer(pattern, complete))
            if not matches:
                continue
            match = matches[-1]
            prefix = complete[max(0, match.start()-40):match.start()]
            if re.search(r"\b(?:not|never|don't|cannot|no)\b[^.!?]*$", prefix):
                continue
            if now - self.last.get(name, -math.inf) < 2.5:
                continue
            self.last[name] = now
            self.buffer = self.buffer[match.end():]
            return name
        return None


@dataclass(frozen=True)
class Gesture:
    name: str
    created: float

    def __post_init__(self):
        if self.name not in NAMES or not math.isfinite(self.created):
            raise ValueError("Invalid gesture")


class MockAdapter:
    """Explicitly simulated completion and cancellation; no physical commands."""
    def __init__(self, allowed=NAMES, delay=0., fail=False):
        self.allowed = frozenset(allowed)
        self.delay = delay
        self.fail = fail
        self.ready = True
        self.started = []
        self.cancelled = 0

    async def is_ready(self):
        return self.ready

    async def execute(self, name):
        self.started.append(name)
        print("MOCK_GESTURE:", name, flush=True)
        await asyncio.sleep(self.delay)
        if self.fail:
            raise RuntimeError("mock action failure")

    async def cancel(self):
        self.cancelled += 1


class GestureScheduler:
    """At most one waiting intent and one in-flight action; no retries on failures."""
    def __init__(self, adapter, *, clock=time.monotonic, max_age=1.,
                 cooldown=2.5, timeout=8.):
        if not all(math.isfinite(x) and x >= 0 for x in (max_age, cooldown, timeout)):
            raise ValueError("Invalid scheduler limits")
        self.adapter = adapter
        self.clock = clock
        self.max_age = max_age
        self.cooldown = cooldown
        self.timeout = timeout
        self.pending = self.active = None
        self.last_finished = -math.inf
        self.faulted = False
        self.generation = 0
        self.checking = False
        self.events = []

    def offer(self, name):
        if self.faulted or name not in NAMES or name not in self.adapter.allowed:
            return False
        if self.active is not None:
            return False
        if self.clock() - self.last_finished < self.cooldown:
            return False
        self.pending = Gesture(name, self.clock())
        return True

    async def on_audio(self, voiced):
        if (not voiced or self.faulted or not self.pending or self.active is not None
                or self.checking):
            return False
        item, self.pending = self.pending, None
        if self.clock() - item.created > self.max_age:
            return False
        generation = self.generation
        self.checking = True
        try:
            if not await asyncio.wait_for(self.adapter.is_ready(), 1.):
                return False
        except Exception:  # noqa: BLE001 - adapter failures must fail closed
            self.faulted = True
            return False
        finally:
            self.checking = False
        # Readiness check can take time; recheck staleness and interruption.
        if (self.clock() - item.created > self.max_age or self.faulted
                or generation != self.generation):
            return False
        playback = self.clock()
        event = {"name": item.name, "intent_to_playback_ms": 1000*(playback-item.created),
                 "dispatch_offset_ms": None, "result": "pending"}
        self.events.append(event)
        self.active = asyncio.create_task(self._execute(item, event, playback))
        return True

    async def _execute(self, item, event, playback):
        event["dispatch_offset_ms"] = 1000*(self.clock()-playback)
        try:
            await asyncio.wait_for(self.adapter.execute(item.name), self.timeout)
            event["result"] = "completed"
        except asyncio.CancelledError:
            event["result"] = "interrupted"
            raise
        except Exception as exc:  # noqa: BLE001 - fail closed at adapter boundary
            self.faulted = True
            event["result"] = type(exc).__name__
            await self._cancel_adapter()
        finally:
            self.last_finished = self.clock()
            self.active = None

    async def _cancel_adapter(self):
        try:
            await asyncio.wait_for(self.adapter.cancel(), 1.)
        except Exception:  # noqa: BLE001 - adapter failures must fail closed
            self.faulted = True

    async def interrupt(self):
        self.generation += 1
        self.pending = None
        task = self.active
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            self.active = None
            await self._cancel_adapter()

    async def drain(self):
        if self.active:
            await asyncio.gather(self.active, return_exceptions=True)


class Session:
    """Generated text proposes intents; decoded output audio gates dispatch."""
    def __init__(self, scheduler):
        self.scheduler = scheduler
        self.mapper = PhraseMapper()
        self.listening = False
        self.end_time = None
        self.response_ms = []

    def text(self, piece):
        if not self.listening:
            name = self.mapper.feed(piece, self.scheduler.clock())
            if name:
                self.scheduler.offer(name)

    async def user_start(self):
        self.listening = True
        self.end_time = None
        self.mapper.clear()
        await self.scheduler.interrupt()

    def user_end(self):
        self.listening = False
        self.end_time = self.scheduler.clock()

    async def playback(self, voiced):
        if self.listening:
            return False
        if voiced and self.end_time is not None:
            self.response_ms.append(round(1000*(self.scheduler.clock()-self.end_time), 3))
            self.end_time = None
        return await self.scheduler.on_audio(voiced)


