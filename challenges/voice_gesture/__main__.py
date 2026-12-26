import argparse
import asyncio
import importlib
import json
import math
from pathlib import Path

from .core import GestureScheduler, MockAdapter, Session
from .live import PERSONA, converse


async def demo(scheduler):
    session = Session(scheduler)
    for text in ("Hello!", "Let me explain.", "Absolutely!", "Goodbye!"):
        print("Simulated speech:", text)
        session.text(text)
        await session.playback(True)
        await scheduler.drain()
        await asyncio.sleep(.02)
    return {"mode": "mock", "gestures": scheduler.events,
            "physical_motion_verified": False, "personaplex_verified": False}


async def run(args):
    if args.enable_motion:
        if args.mode != "live" or not args.motion_config or not args.status_provider:
            raise ValueError("Hardware needs live mode, approved config and actual status provider")
        from .adapter import AimDKAdapter, load_config
        module, sep, name = args.status_provider.partition(":")
        if not sep:
            raise ValueError("Status provider format: approved_module:async_status")
        status = getattr(importlib.import_module(module), name)
        adapter = AimDKAdapter(load_config(args.motion_config), status)
    else:
        adapter = MockAdapter()
    scheduler = GestureScheduler(adapter, cooldown=0 if args.mode == "mock" else 2.5)
    outcome = "completed"
    result = {}
    try:
        if args.mode == "mock":
            result = await demo(scheduler)
        else:
            await converse(args, scheduler)
    except asyncio.CancelledError:
        outcome = "cancelled"
        raise
    except Exception as exc:
        outcome = "failed"
        result["error_type"] = type(exc).__name__
        print(f"Live session stopped: {type(exc).__name__}: {exc}")
        raise
    finally:
        await scheduler.interrupt()
        report = {
            "mode": args.mode, "outcome": outcome, "faulted": scheduler.faulted,
            "hardware_enabled": args.enable_motion, "motion_events": scheduler.events,
            "software_response_latency_ms_estimate": getattr(args, "response_ms", []),
            "physical_motion_verified": False,
            "notes": "Dispatch time is not observed physical motion onset."
        }
        report.update(result)
        path = Path(args.report)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2)+"\n")
        print(f"Report: {path}")


def main():
    p = argparse.ArgumentParser(description="Challenge 2: mock by default; live audio opt-in")
    p.add_argument("mode", choices=["mock", "live"], nargs="?", default="mock")
    p.add_argument("--server", default="ws://127.0.0.1:8998")
    p.add_argument("--voice", default="NATF2.pt")
    p.add_argument("--persona", default=PERSONA)
    p.add_argument("--cafile")
    p.add_argument("--input-device", type=int)
    p.add_argument("--output-device", type=int)
    p.add_argument("--vad", type=float, default=.025)
    p.add_argument("--output-vad", type=float, default=.008)
    p.add_argument("--report", default="artifacts/challenge2_report.json")
    p.add_argument("--enable-motion", action="store_true")
    p.add_argument("--motion-config")
    p.add_argument("--status-provider")
    args = p.parse_args()
    if not all(math.isfinite(x) and 0 < x < 1 for x in (args.vad, args.output_vad)):
        p.error("VAD thresholds must be finite and between zero and one")
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        print("Cancelled.")


if __name__ == "__main__":
    main()
