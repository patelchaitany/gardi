"""Metro console (Cloud Run #2): the only holder of the CKKS secret key. Decrypts aggregates
only, applies k-anonymity, serves the dashboard and runs Gemini on the public side."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import threading
import time
from pathlib import Path

import httpx
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel

from . import fhe, gemini, line

AGG = os.environ.get("AGGREGATOR_URL", "http://localhost:8081").rstrip("/")
STATIC = Path(__file__).resolve().parent.parent / "static"
CHUNK = 8 * 1024 * 1024

app = FastAPI(title="Gardi Metro console")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.mount("/static", StaticFiles(directory=STATIC), name="static")
http = httpx.Client(timeout=httpx.Timeout(180.0, connect=15.0))
_lock = threading.Lock()

M: dict = {"ctx": None, "pub": None, "snapshot": None, "hour": 9.0, "events": [dict(e) for e in line.DEFAULT_EVENTS],
           "boot": None, "sim": None, "speech_cache": {}}


def _clock(h: float) -> str:
    return f"{int(h):02d}:{int(round((h % 1) * 60)) % 60:02d}"


def view() -> dict:
    return {"snapshot": M["snapshot"], "events": M["events"], "hour": M["hour"], "clock": _clock(M["hour"])}


def _agg(method: str, path: str, **kw):
    try:
        r = http.request(method, AGG + path, **kw)
    except httpx.HTTPError as e:
        raise HTTPException(502, f"aggregator unreachable at {AGG}: {e}")
    if r.status_code >= 400:
        raise HTTPException(r.status_code, f"aggregator: {r.text[:300]}")
    return r.json()


def _ai(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except gemini.NoKey as e:
        raise HTTPException(503, str(e))
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Gemini error: {e}")


def _need_snapshot():
    if not M["snapshot"]:
        raise HTTPException(409, "no forecast yet: press Bootstrap")


# ------------------------------------------------------------------ pages
@app.get("/")
@app.get("/rider")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/health")
def health():
    return {"ok": True}


# ------------------------------------------------------------------ keys
@app.get("/api/public-context")
def public_context():
    """Public key only. What riders' phones and the forecast vendor download."""
    if M["pub"] is None:
        raise HTTPException(409, "no keys yet")
    return Response(M["pub"], media_type="application/octet-stream")


@app.post("/api/bootstrap")
def bootstrap(riders: int = 400, hour: float = 9.0):
    t = fhe.Timer()
    ctx = fhe.keygen()
    keygen_ms = t.ms()
    ev = fhe.eval_context_bytes(ctx)
    pub = fhe.public_context_bytes(ctx)
    t = fhe.Timer()
    chunks = [ev[i:i + CHUNK] for i in range(0, len(ev), CHUNK)]
    _agg("POST", "/setup/begin", json={"chunks": len(chunks), "sha256": hashlib.sha256(ev).hexdigest()})
    for i, c in enumerate(chunks):
        _agg("POST", f"/setup/chunk/{i}", content=c, headers={"content-type": "application/octet-stream"})
    commit = _agg("POST", "/setup/commit")
    upload_ms = t.ms()
    with _lock:
        M["ctx"], M["pub"], M["snapshot"] = ctx, pub, None
    vendor = _agg("POST", "/vendor/simulate")
    M["boot"] = {"keygen_ms": keygen_ms, "eval_keys_bytes": len(ev), "public_key_bytes": len(pub),
                 "key_upload_ms": upload_ms, "aggregator_context_private": commit["is_private"],
                 "vendor": vendor, "at": time.time()}
    sim = simulate(SimReq(riders=riders, hour=hour))
    return {"boot": M["boot"], **sim}


# ------------------------------------------------------------------ simulate + forecast
class SimReq(BaseModel):
    riders: int = 400
    hour: float = 9.0
    seed: int | None = None


def _event_surge(hour: float) -> dict[str, float]:
    surge = {}
    for e in M["events"]:
        try:
            hh, mm = (int(x) for x in e["start"].split(":")[:2])
        except Exception:  # noqa: BLE001
            continue
        start = hh + mm / 60
        if start - 1.5 <= hour <= start + 0.5:  # crowd arrives before the event starts
            surge[e["station"]] = max(surge.get(e["station"], 0), min(4.0, (e.get("expected_crowd") or 3000) / 4000))
    return surge


@app.post("/api/simulate")
def simulate(req: SimReq):
    if M["ctx"] is None:
        raise HTTPException(409, "press Bootstrap first")
    M["hour"] = req.hour
    surge = _event_surge(req.hour)
    sim = _agg("POST", "/simulate", json={"riders": req.riders, "hour": req.hour, "seed": req.seed, "surge": surge})
    M["sim"] = {**sim, "surge": surge}
    return {"sim": M["sim"], "snapshot": forecast()}


@app.post("/api/forecast")
def forecast():
    if M["ctx"] is None:
        raise HTTPException(409, "press Bootstrap first")
    t = fhe.Timer()
    r = _agg("POST", "/forecast")
    roundtrip_ms = t.ms()
    ctx = M["ctx"]
    t = fhe.Timer()
    totals = fhe.vector_from(ctx, base64.b64decode(r["totals"])).decrypt()
    fc = [fhe.vector_from(ctx, base64.b64decode(b)).decrypt()[0] for b in r["forecast"]]
    decrypt_ms = t.ms()
    snap = _build_snapshot(totals, fc, r, roundtrip_ms, decrypt_ms)
    with _lock:
        M["snapshot"] = snap
    return snap


def _level(p: float) -> str:
    return "crowded" if p >= 100 else "busy" if p >= 80 else "moderate" if p >= 50 else "comfortable"


def _build_snapshot(totals, fc, r, roundtrip_ms, decrypt_ms) -> dict:
    hour = M["hour"]
    counts = [round(x) for x in totals]
    coaches = []
    for idx, n in enumerate(counts):
        s, c, d = line.unslot(idx)
        sup = n < line.K_ANON
        coaches.append({"station": s, "name": line.STATIONS[s], "coach": line.COACHES[c], "c": c, "dir": d,
                        "direction": line.DIRECTIONS[d], "suppressed": sup, "count": None if sup else n,
                        "load_pct": None if sup else round(n * line.OPT_IN_SCALE / line.COACH_CAPACITY * 100)})
    cap15 = 15 / line.headway_min(hour) * line.N_CO * line.COACH_CAPACITY
    stations = []
    for s in range(line.N_ST):
        def dir_pct(d):
            n = sum(counts[line.slot(s, c, d)] for c in range(line.N_CO))
            return None if n < line.K_ANON else round(n * line.OPT_IN_SCALE / (line.N_CO * line.COACH_CAPACITY) * 100)
        est = max(0, round(fc[s] * line.OPT_IN_SCALE))
        pct = round(est / cap15 * 100)
        stations.append({"i": s, "name": line.STATIONS[s], "load_to_civil_court_pct": dir_pct(0),
                         "load_to_maan_pct": dir_pct(1), "forecast_15m": est, "forecast_15m_pct": pct,
                         "level": _level(pct)})
    # demo verification: CKKS noise, and forecast vs the vendor's published test weights
    noise = max(abs(x - round(x)) for x in totals)
    ref = line.plaintext_forecast(counts, line.vendor_weights())
    fc_err = max(abs(a - b) for a, b in zip(fc, ref))
    return {
        "hour": hour, "clock": _clock(hour), "n_reports": r["n_reports"], "n_live": r["n_live"],
        "stations": stations, "coaches": coaches, "k": line.K_ANON, "suppressed_cells": sum(c["suppressed"] for c in coaches),
        "timings": {"aggregator_compute_ms": r["compute_ms"], "roundtrip_ms": roundtrip_ms, "decrypt_ms": decrypt_ms},
        "bytes": r["bytes"], "aggregator_can_decrypt": r["aggregator_can_decrypt"],
        "verification": {"ckks_noise_max": noise, "forecast_err_max": fc_err},
        "at": time.time(),
    }


@app.get("/api/snapshot")
def snapshot():
    _need_snapshot()
    return M["snapshot"]


@app.get("/api/meta")
def meta():
    return {"stations": line.STATIONS, "coaches": line.COACHES, "directions": line.DIRECTIONS,
            "aggregator": AGG, "has_keys": M["ctx"] is not None, "has_snapshot": M["snapshot"] is not None,
            "gemini_model": gemini.LAST_MODEL["name"], "tts_model": gemini.TTS_MODEL,
            "gemini_ready": bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
                                 or os.environ.get("GOOGLE_GENAI_USE_VERTEXAI"))}


@app.get("/api/proof")
def proof():
    who = _agg("GET", "/whoami")
    ins = _agg("GET", "/inspect")
    return {"aggregator": who, "last_report": ins, "metro": {"holds_secret_key": M["ctx"] is not None and M["ctx"].is_private()},
            "boot": M["boot"], "sim": M["sim"],
            "verification": (M["snapshot"] or {}).get("verification"), "timings": (M["snapshot"] or {}).get("timings")}


@app.get("/api/public/occupancy")
def occupancy(station: str, direction: str = "maan"):
    """Rider-facing: k-suppressed coach loads only."""
    _need_snapshot()
    i = line.station_index(station)
    d = 1 if "maan" in direction.lower() or "hinj" in direction.lower() else 0
    rows = [c for c in M["snapshot"]["coaches"] if c["station"] == i and c["dir"] == d]
    s = M["snapshot"]["stations"][i]
    return {"station": line.STATIONS[i], "direction": line.DIRECTIONS[d], "clock": M["snapshot"]["clock"],
            "coaches": [{"coach": c["coach"], "load_pct": c["load_pct"], "suppressed": c["suppressed"]} for c in rows],
            "forecast_15m_pct": s["forecast_15m_pct"], "level": s["level"], "next": line.timetable(i, d, M["hour"])}


# ------------------------------------------------------------------ events
@app.get("/api/events")
def events():
    return M["events"]


@app.delete("/api/events/{i}")
def delete_event(i: int):
    if 0 <= i < len(M["events"]):
        M["events"].pop(i)
    return M["events"]


@app.post("/api/poster")
async def poster(file: UploadFile = File(...)):
    data = await file.read()
    # Gemini calls block, so run them off the event loop: one slow call must not freeze the app
    ev = await run_in_threadpool(_ai, gemini.poster_event, data, file.content_type or "image/jpeg")
    if ev.get("is_event", True):
        ev["source"] = "poster (Gemini)"
        M["events"].append(ev)
    return {"event": ev, "events": M["events"]}


# ------------------------------------------------------------------ Gemini
@app.get("/api/rider/tip")
def rider_tip(station: str, direction: str = "maan", to: str | None = None):
    """One Gemini tip per (forecast, trip): cached so browsing stations is cheap."""
    _need_snapshot()
    i = line.station_index(station)
    j = line.station_index(to) if to else None
    d = (0 if j > i else 1) if j is not None and j != i else (1 if "maan" in direction.lower() or "hinj" in direction.lower() else 0)
    key = (M["snapshot"]["at"], i, d, j, len(M["events"]))
    tips = M.setdefault("tips", {})
    if key not in tips:
        tips[key] = _ai(gemini.rider_tip, view, i, d, j)
    return {**tips[key], "model": gemini.LAST_MODEL["name"]}


# ------------------------------------------------------------------ plan my day
def _typical(hour: float) -> tuple[list[float], list[float]]:
    """Typical-day totals and 15-min forecast for a quarter hour. In production this is the average
    of past days' decrypted, k-suppressed totals at that time (no new rider data). The demo
    regenerates three past days with the rider model, plus the surge from known events."""
    q = round(hour * 4) / 4
    riders = (M["sim"] or {}).get("riders", 500)
    key = (q, riders, json.dumps(M["events"], sort_keys=True, default=str))
    cache = M.setdefault("typical", {})
    if key not in cache:
        surge = {line.station_index(k): w for k, w in _event_surge(q).items()}
        # fewer people travel off-peak: scale the day's volume by the commute peaks
        n_at = round(riders * (0.3 + 0.9 * max(line._peak(q, 9.3, 1.3), line._peak(q, 18.6, 1.4))))
        tot = [0.0] * line.N_SLOTS
        for day in range(3):
            for k, n in enumerate(line.plaintext_totals(line.sample_riders(n_at, q, seed=day * 997 + int(q * 4), surge=surge))):
                tot[k] += n / 3
        cache[key] = (tot, line.plaintext_forecast(tot, line.vendor_weights()))
    return cache[key]


def _hhmm(t: str) -> float:
    hh, mm = (int(x) for x in t.split(":")[:2])
    return hh + mm / 60


def _trip_option(i: int, j: int, d: int, h: float) -> dict:
    tot, fc = _typical(h)
    coaches = []
    for c in range(line.N_CO):
        n = tot[line.slot(i, c, d)]
        coaches.append({"coach": line.COACHES[c], "load_pct": None if n < line.K_ANON else round(n * line.OPT_IN_SCALE / line.COACH_CAPACITY * 100)})
    pct = lambda c: c["load_pct"] if c["load_pct"] is not None else 5  # hidden = nearly empty
    best = min(coaches, key=pct)
    general = min(coaches[1:], key=pct)
    cap15 = 15 / line.headway_min(h) * line.N_CO * line.COACH_CAPACITY
    stretch = range(i, j + 1) if d == 0 else range(i, j - 1, -1)
    route = [(line.STATIONS[s], round(max(0.0, fc[s]) * line.OPT_IN_SCALE / cap15 * 100)) for s in stretch]
    busiest = max(route, key=lambda r: r[1])
    leave = (line.timetable(i, d, h, 1) or [_clock(h)])[0]
    arrive = _hhmm(leave) + abs(j - i) * line.MIN_PER_HOP / 60
    return {"leave_at": leave, "arrive_at": _clock(arrive), "coaches": coaches, "best": best["coach"], "best_pct": best["load_pct"],
            "general": general["coach"], "general_pct": general["load_pct"],
            "busiest": {"station": busiest[0], "pct": busiest[1]}, "_score": pct(general) + 0.5 * max(0, busiest[1] - 80)}


class Trip(BaseModel):
    start: str
    end: str
    at: str  # HH:MM the rider wants to travel


class PlanReq(BaseModel):
    trips: list[Trip]
    prefs: str = ""  # the rider's own words, e.g. "I can use the women's coach, must arrive by 9:15"


@app.post("/api/plan")
def plan(req: PlanReq):
    """Plan the rider's day with Gemini. Gardi gives Gemini up to five real departures per trip
    (±30 min of the asked time) with typical-day coach loads; Gemini chooses the departure and coach
    for each trip and explains the day. Gemini's picks are checked against those options."""
    if not 1 <= len(req.trips) <= 6:
        raise HTTPException(400, "add 1 to 6 trips")
    trips = []
    for t in sorted(req.trips, key=lambda t: _hhmm(t.at)):
        i, j = line.station_index(t.start), line.station_index(t.end)
        if i == j:
            raise HTTPException(400, f"{t.start}: pick a different destination")
        d, h = (0 if j > i else 1), _hhmm(t.at)
        opts = []
        for dt in (-0.5, -0.25, 0.0, 0.25, 0.5):
            if 6 <= h + dt <= 22.75:
                o = _trip_option(i, j, d, h + dt)
                o["_score"] += 6 * abs(dt * 4)
                if all(o["leave_at"] != x["leave_at"] for x in opts):
                    opts.append(o)
        trips.append({"start": line.STATIONS[i], "end": line.STATIONS[j], "asked": t.at, "h": h,
                      "direction": line.DIRECTIONS[d], "opts": opts})
    load = lambda c: "nearly empty" if c["load_pct"] is None else f'{c["load_pct"]}%'
    facts = {
        "rider_preferences": req.prefs.strip()[:300] or "none given",
        "trips": [{"trip": n + 1, "from": t["start"], "to": t["end"], "asked_time": t["asked"],
                   "options": [{"leave_at": o["leave_at"], "arrive_at": o["arrive_at"],
                                "coach_load": {c["coach"]: load(c) for c in o["coaches"]},
                                "busiest_on_route": o["busiest"]} for o in t["opts"]]} for n, t in enumerate(trips)],
        "events": [{k: e.get(k) for k in ("name", "station", "start", "end", "expected_crowd")} for e in M["events"]],
    }
    key = json.dumps(facts, sort_keys=True, default=str)
    plans = M.setdefault("plans", {})
    err = None
    if key not in plans:
        try:
            plans[key] = _ai(gemini.day_plan, facts)
        except HTTPException as e:
            err = str(e.detail)[:200]
    g = plans.get(key) or {}
    gtrips = g.get("trips") or []
    out = []
    for n, t in enumerate(trips):
        gp = gtrips[n] if n < len(gtrips) else {}
        opt = next((o for o in t["opts"] if o["leave_at"] == gp.get("leave_at")), None)
        coach = gp.get("coach") if gp.get("coach") in line.COACHES else None
        by = "gemini" if opt and coach else "fallback"  # Gemini answered with something off the list
        opt = opt or min(t["opts"], key=lambda o: o["_score"])
        coach = coach or opt["general"]
        women = opt["coaches"][0]
        out.append({"start": t["start"], "end": t["end"], "asked": t["asked"], "direction": t["direction"],
                    "leave_at": opt["leave_at"], "arrive_at": opt["arrive_at"],
                    "shift_min": round((_hhmm(opt["leave_at"]) - t["h"]) * 60),
                    "coach": coach, "coach_pct": next(c["load_pct"] for c in opt["coaches"] if c["coach"] == coach),
                    "women_pct": women["load_pct"], "coaches": opt["coaches"], "busiest": opt["busiest"],
                    "note": gp.get("note"), "picked_by": by, "options": len(t["opts"])})
    return {"trips": out, "summary": g.get("summary"), "model": gemini.LAST_MODEL["name"] if g else None,
            "gemini_error": err, "basis": "typical day"}


class SpeakReq(BaseModel):
    text: str


@app.post("/api/speak")
def speak(req: SpeakReq):
    text = req.text[:1500]
    cache = M["speech_cache"]
    if text not in cache:
        cache[text] = _ai(gemini.speak, text, "Puck", "friendly, clear, warm")
    return {"wav_b64": cache[text]}


@app.post("/api/rider/ask")
async def rider_ask(question: str = Form(""), speak_reply: bool = Form(False), audio: UploadFile | None = File(None),
                    station: str = Form(""), to: str = Form("")):
    _need_snapshot()
    data = await audio.read() if audio else None
    if not question and not data:
        raise HTTPException(400, "ask something")
    trip = None
    try:  # the From/To the rider picked: Gemini answers for that trip
        i, j = (line.station_index(station), line.station_index(to)) if station and to else (0, 0)
        if i != j:
            d = 0 if j > i else 1
            trip = {"from": line.STATIONS[i], "to": line.STATIONS[j], "d": d, "dir": "civil court" if d == 0 else "maan",
                    "stops": abs(j - i)}
    except (KeyError, ValueError):
        pass
    ans = await run_in_threadpool(_ai, gemini.rider_answer, view, question or None, data,
                                  (audio.content_type if audio else None) or "audio/webm", trip)
    ans["trip"] = trip
    if speak_reply and ans["text"]:
        try:
            ans["wav_b64"] = await run_in_threadpool(gemini.speak, ans["text"], "Puck", "friendly, quick, helpful")
        except Exception as e:  # noqa: BLE001  text answer still useful without voice
            ans["tts_error"] = str(e)[:200]
    return ans
