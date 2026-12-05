"""The rider's device. Holds ONLY the Metro public key; encrypts a one-hot of (station, coach,
direction) locally and sends the ciphertext straight to the aggregator.

    python -m gardi.rider_edge tap --station Hinjewadi --coach 2 --direction maan
    python -m gardi.rider_edge serve            # phone-emulator page on :8082 for the demo
"""
from __future__ import annotations

import argparse
import os
import time
from pathlib import Path

import httpx
from pydantic import BaseModel

from . import fhe, line

METRO = os.environ.get("METRO_URL", "http://localhost:8080").rstrip("/")
AGG = os.environ.get("AGGREGATOR_URL", "http://localhost:8081").rstrip("/")
_pub = {"ctx": None, "fetched": 0}


class Tap(BaseModel):
    station: str
    coach: int
    direction: str


def public_ctx(force: bool = False):
    if force or _pub["ctx"] is None or time.time() - _pub["fetched"] > 60:
        r = httpx.get(METRO + "/api/public-context", timeout=30)
        r.raise_for_status()
        ctx = fhe.load_context(r.content)
        assert not ctx.is_private(), "a phone must never receive a secret key"
        _pub.update(ctx=ctx, fetched=time.time(), bytes=len(r.content))
    return _pub["ctx"]


def tap(station: str, coach: int, direction: str) -> dict:
    s = line.station_index(station)
    d = 1 if ("maan" in direction.lower() or "hinj" in direction.lower()) else 0
    c = max(0, min(line.N_CO - 1, coach - 1))
    t = fhe.Timer()
    blob = fhe.encrypt(public_ctx(), line.one_hot(s, c, d)).serialize()
    enc_ms = t.ms()
    t = fhe.Timer()
    r = httpx.post(AGG + "/report", content=blob, headers={"content-type": "application/octet-stream"}, timeout=60)
    if r.status_code == 400 and "context" in r.text:  # Metro re-keyed: refresh and retry once
        blob = fhe.encrypt(public_ctx(force=True), line.one_hot(s, c, d)).serialize()
        r = httpx.post(AGG + "/report", content=blob, headers={"content-type": "application/octet-stream"}, timeout=60)
    r.raise_for_status()
    return {"station": line.STATIONS[s], "coach": line.COACHES[c], "direction": line.DIRECTIONS[d],
            "encrypt_ms": enc_ms, "send_ms": t.ms(), "bytes": len(blob), "hex_preview": blob[:256].hex(),
            "aggregator": r.json(), "plaintext_left_device": False}


def serve(port: int):
    import uvicorn
    from fastapi import FastAPI
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles
    static = Path(__file__).resolve().parent.parent / "static"
    app = FastAPI(title="Gardi rider edge (phone)")
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
    app.mount("/static", StaticFiles(directory=static), name="static")

    @app.get("/")
    def page():
        return FileResponse(static / "index.html")

    @app.get("/edge/info")
    def info():
        return {"edge": True, "metro": METRO, "aggregator": AGG}

    @app.post("/edge/tap")
    def do_tap(t: Tap):
        return tap(t.station, t.coach, t.direction)

    uvicorn.run(app, host="0.0.0.0", port=port)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("tap")
    a.add_argument("--station", required=True)
    a.add_argument("--coach", type=int, default=2)
    a.add_argument("--direction", default="maan")
    b = sub.add_parser("serve")
    b.add_argument("--port", type=int, default=8082)
    args = p.parse_args()
    if args.cmd == "tap":
        import json
        out = tap(args.station, args.coach, args.direction)
        out["hex_preview"] = out["hex_preview"][:96] + "…"
        print(json.dumps(out, indent=2))
    else:
        serve(args.port)
