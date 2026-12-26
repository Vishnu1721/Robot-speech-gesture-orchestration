import asyncio

import pytest

from challenges.voice_gesture.core import (
    Gesture,
    GestureScheduler,
    MockAdapter,
    PhraseMapper,
    Session,
    decode_frame,
)


def run(coro):
    return asyncio.run(coro)


def test_protocol():
    assert decode_frame(b"\x00") == ("ready", b"")
    assert decode_frame(b"\x01abc") == ("audio", b"abc")
    assert decode_frame(b"\x02hello") == ("text", "hello")
    for bad in (b"", b"\x09", b"\x02\xff", "not binary"):
        with pytest.raises(ValueError):
            decode_frame(bad)


def test_incremental_phrase_negation_and_word_boundary():
    mapper = PhraseMapper()
    assert mapper.feed("Hel", 0) is None
    assert mapper.feed("lo!", .1) == "wave"
    assert mapper.feed(" Nice to meet you.", .2) is None
    mapper.clear()
    assert mapper.feed("That's incorrect.", 1) is None
    assert mapper.feed(" Not correct.", 1.1) is None
    mapper.clear()
    assert mapper.feed("Let me explain.", 2) == "explain"


def test_speech_timed_and_cooldown():
    async def scenario():
        adapter = MockAdapter()
        clock = [1.0]
        scheduler = GestureScheduler(adapter, clock=lambda: clock[0])
        session = Session(scheduler)
        session.text("Hello!")
        assert adapter.started == []
        assert await session.playback(False) is False
        assert await session.playback(True) is True
        await scheduler.drain()
        assert adapter.started == ["wave"]
        session.text("For example,")
        assert await session.playback(True) is False
        clock[0] += 3
        session.text("For example,")
        assert await session.playback(True) is True
        await scheduler.drain()
        assert adapter.started == ["wave", "explain"]
    run(scenario())


def test_expiration_and_bounded_pending():
    async def scenario():
        clock = [0.]
        adapter = MockAdapter()
        scheduler = GestureScheduler(adapter, clock=lambda: clock[0], max_age=.5)
        scheduler.offer("wave")
        scheduler.offer("explain")
        assert scheduler.pending.name == "explain"
        clock[0] = 1
        assert not await scheduler.on_audio(True)
        assert not adapter.started
    run(scenario())


def test_unknown_gesture_and_missing_approval():
    async def scenario():
        adapter = MockAdapter(allowed={"wave"})
        scheduler = GestureScheduler(adapter)
        assert not scheduler.offer("unapproved")
        assert not scheduler.offer("explain")
        adapter.ready = False
        scheduler.offer("wave")
        assert not await scheduler.on_audio(True)
        assert not adapter.started
    run(scenario())


def test_interrupt_cancel_and_no_overlap():
    async def scenario():
        adapter = MockAdapter(delay=10)
        scheduler = GestureScheduler(adapter, cooldown=0)
        scheduler.offer("wave")
        assert await scheduler.on_audio(True)
        await asyncio.sleep(0)
        scheduler.offer("explain")
        assert not await scheduler.on_audio(True)
        await scheduler.interrupt()
        assert adapter.cancelled == 1
        assert scheduler.pending is None
        assert scheduler.active is None
        assert adapter.started == ["wave"]
    run(scenario())


def test_timeout_disarms():
    async def scenario():
        adapter = MockAdapter(delay=1)
        scheduler = GestureScheduler(adapter, timeout=.01, cooldown=0)
        scheduler.offer("wave")
        assert await scheduler.on_audio(True)
        await scheduler.drain()
        assert scheduler.faulted
        assert not scheduler.offer("wave")
        assert adapter.cancelled == 1
    run(scenario())


def test_failed_action_disarms():
    async def scenario():
        adapter = MockAdapter(fail=True)
        scheduler = GestureScheduler(adapter, cooldown=0)
        scheduler.offer("wave")
        await scheduler.on_audio(True)
        await scheduler.drain()
        assert scheduler.faulted
        assert not scheduler.offer("wave")
    run(scenario())


def test_session_records_playback_and_latency():
    async def scenario():
        clock = [0.]
        adapter = MockAdapter()
        scheduler = GestureScheduler(adapter, clock=lambda: clock[0])
        session = Session(scheduler)
        session.user_end()
        clock[0] = .3
        session.text("Hello!")
        await session.playback(True)
        await scheduler.drain()
        assert session.response_ms == [300.]
        assert scheduler.events[0]["name"] == "wave"
        assert scheduler.events[0]["dispatch_offset_ms"] == 0
    run(scenario())


def test_gesture_age_is_finite():
    with pytest.raises(ValueError):
        Gesture("wave", float("nan"))


def test_interrupt_during_readiness_check():
    class Slow(MockAdapter):
        async def is_ready(self):
            await asyncio.sleep(.02)
            return True

    async def scenario():
        adapter = Slow()
        scheduler = GestureScheduler(adapter)
        scheduler.offer("wave")
        checking = asyncio.create_task(scheduler.on_audio(True))
        await asyncio.sleep(.005)
        await scheduler.interrupt()
        assert not await checking
        assert not adapter.started

    run(scenario())


def test_adapter_config_defaults_refuse(tmp_path):
    from challenges.voice_gesture.adapter import load_config
    p = tmp_path / "config.json"
    p.write_text('{"firmware":"3.2.x","approved":false}')
    with pytest.raises(ValueError):
        load_config(p)


def test_http_ack_not_completion():
    from challenges.voice_gesture.adapter import AimDKAdapter

    async def scenario():
        replies = iter(["ready", "busy", "ready"])

        async def status():
            return next(replies)

        adapter = AimDKAdapter({"resources": {"wave": {
            "motion_id": "/approved/wave.mcap", "duration_ms": 500,
        }}}, status)
        sent = []
        adapter._send = sent.append
        await adapter.execute("wave")
        assert len(sent) == 1
        assert sent[0]["cmd_repeat"] is False
        assert sent[0]["cmd_end"] is True
        assert not adapter.owned

    run(scenario())


def test_audio_url_uses_loopback_or_tls():
    from challenges.voice_gesture.live import chat_url
    url = chat_url("ws://127.0.0.1:8998", "NATF2.pt", "Hello & welcome")
    assert "/api/chat?" in url and "Hello+%26+welcome" in url
    with pytest.raises(ValueError):
        chat_url("ws://192.0.2.1:8998", "voice.pt", "Hi")
