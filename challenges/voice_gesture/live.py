"""PersonaPlex client with PortAudio devices and injected approved motion adapter.

The transport targets NVIDIA's documented binary protocol. Local audio devices
must be approved/echo-controlled; this is not a replacement for the stock robot
speaker's AimDK focus and arbitration path.
"""
import asyncio
import ssl
from urllib.parse import urlencode, urlsplit

from .core import Session, decode_frame

RATE = 24000
BLOCK = 480  # 20 ms
PERSONA = (
    "You are Robert, a friendly expressive humanoid robot. "
    "Speak naturally in short conversational sentences. Listen carefully."
)


def chat_url(base, voice, persona):
    url = urlsplit(base)
    if (url.scheme not in ("ws", "wss") or not url.hostname or url.username
            or url.password or url.query or url.fragment or url.path not in ("", "/")):
        raise ValueError("Use ws://127.0.0.1:8998 (SSH tunnel) or verified wss URL")
    if url.scheme == "ws" and url.hostname not in ("127.0.0.1", "::1", "localhost"):
        raise ValueError("Plain ws allowed only on loopback via approved SSH tunnel")
    return base.rstrip("/") + "/api/chat?" + urlencode(
        {"voice_prompt": voice, "text_prompt": persona}
    )


async def converse(args, scheduler):
    import numpy as np
    import sounddevice as sd
    import sphn
    import websockets

    session = Session(scheduler)
    audio_queue = asyncio.Queue(maxsize=16)
    writer = sphn.OpusStreamWriter(RATE)
    reader = sphn.OpusStreamReader(RATE)
    if not hasattr(reader, "read_pcm") or not hasattr(writer, "read_bytes"):
        raise RuntimeError("Use the sphn API version pinned by the installed PersonaPlex repo")
    url = chat_url(args.server, args.voice, args.persona)
    tls = ssl.create_default_context(cafile=args.cafile) if url.startswith("wss:") else None
    input_device = args.input_device
    output_device = args.output_device
    sd.check_input_settings(device=input_device, channels=1, samplerate=RATE, dtype="float32")
    sd.check_output_settings(device=output_device, channels=1, samplerate=RATE, dtype="float32")
    with sd.InputStream(device=input_device, channels=1, samplerate=RATE,
                        blocksize=BLOCK, dtype="float32") as mic, sd.OutputStream(
                            device=output_device, channels=1, samplerate=RATE,
                            blocksize=BLOCK, dtype="float32") as speaker:
        async with websockets.connect(url, ssl=tls, max_queue=8, max_size=2**20,
                                      open_timeout=10) as ws:
            first = await asyncio.wait_for(ws.recv(), timeout=120)
            if decode_frame(first)[0] != "ready":
                raise RuntimeError("Expected PersonaPlex handshake")
            print("PersonaPlex connected. Speak; Ctrl+C stops. Use a headset.", flush=True)

            async def send():
                loud_frames = quiet_frames = 0
                while True:
                    frame, overflow = await asyncio.to_thread(mic.read, BLOCK)
                    if overflow:
                        raise RuntimeError("Microphone overflow: stop instead of accumulating lag")
                    pcm = frame[:, 0]
                    loud = float(np.sqrt(np.mean(pcm*pcm))) >= args.vad
                    loud_frames = loud_frames + 1 if loud else 0
                    quiet_frames = quiet_frames + 1 if not loud else 0
                    if loud_frames >= 2 and not session.listening:
                        await session.user_start()
                    elif quiet_frames >= 10 and session.listening:
                        session.user_end()
                    writer.append_pcm(pcm)
                    payload = writer.read_bytes()
                    if payload:
                        await ws.send(b"\x01" + payload)

            async def receive():
                async for message in ws:
                    kind, payload = decode_frame(message)
                    if kind == "text":
                        print(payload, end="", flush=True)
                        session.text(payload)
                    elif kind == "audio":
                        reader.append_bytes(payload)
                        pcm = np.asarray(reader.read_pcm(), dtype=np.float32).reshape(-1)
                        if pcm.size:
                            if not np.isfinite(pcm).all() or pcm.size > RATE:
                                raise RuntimeError("Invalid or oversized decoded audio")
                            for offset in range(0, pcm.size, BLOCK):
                                # Abort on overload: never drop encoded Opus frames or
                                # grow latency indefinitely.
                                audio_queue.put_nowait(pcm[offset:offset+BLOCK].copy())
                raise ConnectionError("PersonaPlex disconnected")

            async def playback():
                gate = None
                try:
                    while True:
                        pcm = await audio_queue.get()
                        voiced = float(np.sqrt(np.mean(pcm*pcm))) >= args.output_vad
                        if gate and gate.done():
                            gate.result()
                            gate = None
                        if gate is None:
                            # Trigger near the write call; this is an estimate, not
                            # an observed physical acoustic/gesture onset.
                            gate = asyncio.create_task(session.playback(voiced))
                        underflow = await asyncio.to_thread(speaker.write, pcm[:, None])
                        if underflow:
                            print("\nAudio output underflow; timing may be inaccurate", flush=True)
                        audio_queue.task_done()
                finally:
                    if gate:
                        gate.cancel()
                        await asyncio.gather(gate, return_exceptions=True)

            tasks = [asyncio.create_task(coro()) for coro in (send, receive, playback)]
            try:
                await asyncio.gather(*tasks)
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                await scheduler.interrupt()
                args.response_ms = session.response_ms
