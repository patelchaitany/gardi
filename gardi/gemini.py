"""Gemini on the public side. Every function here receives only k-suppressed aggregates,
the public timetable and public events. No rider report or model weight ever reaches Gemini."""
from __future__ import annotations

import base64
import io
import json
import os
import re
import wave
from typing import Callable

from google import genai
from google.genai import types

from . import line

TIMEOUT_MS = int(os.environ.get("GEMINI_TIMEOUT_MS", "45000"))  # never let one Gemini call hang a request
BUDGET_S = float(os.environ.get("GEMINI_BUDGET_S", "100"))  # total time across the fallback chain

MODEL = os.environ.get("GEMINI_MODEL", "gemini-4-hydrogen")
FALLBACK_MODELS = [m.strip() for m in os.environ.get("GEMINI_FALLBACK_MODELS", "gemini-3.6-flash,gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3.8-flash,gemini-3.7-flash").split(",") if m.strip()]
TTS_MODEL = os.environ.get("GEMINI_TTS_MODEL", "gemini-3.8-flash-tts")
TTS_FALLBACK = os.environ.get("GEMINI_TTS_FALLBACK_MODEL", "gemini-2.5-flash-preview-tts")
LANGS = {"en": "English", "hi": "Hindi", "mr": "Marathi"}
THINKING = os.environ.get("GEMINI_THINKING", "low")  # low ≈ 3 s per call vs ~27 s at the default

_client: genai.Client | None = None


class NoKey(RuntimeError):
    pass


def client() -> genai.Client:
    global _client
    if _client is None:
        if not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
                or os.environ.get("GOOGLE_GENAI_USE_VERTEXAI")):
            raise NoKey("Set GEMINI_API_KEY (from aistudio.google.com) to enable Gemini.")
        _client = genai.Client(http_options=types.HttpOptions(timeout=TIMEOUT_MS))
    return _client


_cooldown: dict[str, float] = {}  # model -> time it may be retried (after 429 / 404)
LAST_MODEL = {"name": MODEL}


def _retry_after(err: str) -> float:
    m = re.search(r"retryDelay'?:\s*'?(\d+)s", err)
    return min(float(m.group(1)), 3600) if m else 300


def _generate(contents, config: types.GenerateContentConfig, model: str = MODEL, fallback=None, think: bool = True):
    """Primary model, then the fallback chain. A model that answers 429 (quota) or 404 sits out for a while."""
    import time as _t
    chain = [model] + [m for m in (FALLBACK_MODELS if fallback is None else ([fallback] if fallback else [])) if m != model]
    if think and THINKING and config.thinking_config is None:
        config = config.model_copy(update={"thinking_config": types.ThinkingConfig(thinking_level=THINKING)})
    last = None
    start = _t.time()
    for m in chain:
        if _t.time() - start > BUDGET_S and last is not None:
            break  # out of time: answer with an error rather than keep the rider waiting
        if _cooldown.get(m, 0) > _t.time() and m != chain[-1]:
            continue
        cfg = config
        for _ in range(2):
            try:
                resp = client().models.generate_content(model=m, contents=contents, config=cfg)
                LAST_MODEL["name"] = m
                return resp
            except NoKey:
                raise
            except Exception as e:  # noqa: BLE001
                err, last = str(e), e
                if "thinking" in err.lower() and cfg.thinking_config is not None:
                    cfg = cfg.model_copy(update={"thinking_config": None})  # older model: no thinking levels
                    continue
                if "429" in err or "RESOURCE_EXHAUSTED" in err:
                    _cooldown[m] = _t.time() + _retry_after(err)
                elif "404" in err or "not found" in err.lower() or "not supported" in err.lower():
                    _cooldown[m] = _t.time() + 86400
                elif "503" in err or "UNAVAILABLE" in err or "overloaded" in err.lower():
                    _cooldown[m] = _t.time() + 60
                elif "timed out" in err.lower() or "timeout" in err.lower() or "DEADLINE_EXCEEDED" in err:
                    _cooldown[m] = _t.time() + 120  # slow model: try the next one instead of waiting again
                elif "SSL" in err or "EOF" in err or "connection" in err.lower():
                    continue  # transient network blip: retry the same model once
                else:
                    raise
                break
    raise last


def _tool_trace(resp) -> list[dict]:
    out = []
    for c in getattr(resp, "automatic_function_calling_history", None) or []:
        for p in c.parts or []:
            if p.function_call:
                out.append({"name": p.function_call.name, "args": dict(p.function_call.args or {})})
    return out


# ------------------------------------------------------------------ tools (public side only)
def make_tools(view: Callable[[], dict]):
    """`view()` returns the Metro's privacy-safe view: snapshot (k-suppressed), events, hour."""

    def get_line_overview() -> dict:
        """Crowd overview of the whole Pink Line right now: per-station load % in each direction,
        the 15-minute forecast and crowd level. Use this first for any network-wide question."""
        v = view()
        snap = v["snapshot"]
        if not snap:
            return {"error": "no forecast yet"}
        return {"time": v["clock"], "reports_in_window": snap["n_reports"],
                "stations": [{k: s[k] for k in ("name", "load_to_civil_court_pct", "load_to_maan_pct",
                                                  "forecast_15m_pct", "level")} for s in snap["stations"]]}

    def get_station_forecast(station: str) -> dict:
        """Forecast for one station: estimated riders passing in the next 15 minutes, capacity %,
        crowd level, and current coach-by-coach load in both directions.

        Args:
            station: Station name on the Pink Line, e.g. "Hinjewadi" or "Civil Court".
        """
        v = view()
        snap = v["snapshot"]
        if not snap:
            return {"error": "no forecast yet"}
        i = line.station_index(station)
        s = snap["stations"][i]
        coaches = [c for c in snap["coaches"] if c["station"] == i]
        return {"station": s["name"], "forecast_15m_riders": s["forecast_15m"],
                "forecast_15m_pct": s["forecast_15m_pct"], "level": s["level"],
                "coaches": [{"direction": c["direction"], "coach": c["coach"],
                             "load_pct": c["load_pct"], "suppressed_for_privacy": c["suppressed"]} for c in coaches]}

    def get_coach_space(station: str, direction: str) -> dict:
        """Which coach has the most space on trains leaving a station in a direction.

        Args:
            station: Pink Line station name.
            direction: "civil court" (towards Shivajinagar / Civil Court) or "maan" (towards Hinjewadi / Maan).
        """
        v = view()
        snap = v["snapshot"]
        if not snap:
            return {"error": "no forecast yet"}
        i = line.station_index(station)
        d = 1 if ("maan" in direction.lower() or "hinjew" in direction.lower()) else 0
        rows = [c for c in snap["coaches"] if c["station"] == i and c["dir"] == d]
        ranked = sorted(rows, key=lambda c: (c["load_pct"] if c["load_pct"] is not None else 0))
        return {"station": line.STATIONS[i], "direction": line.DIRECTIONS[d],
                "coaches_emptiest_first": [{"coach": c["coach"], "load_pct": c["load_pct"],
                                            "suppressed_for_privacy": c["suppressed"]} for c in ranked],
                "note": "suppressed = fewer than k reports, shown as low"}

    def get_timetable(station: str, direction: str) -> dict:
        """Next departures from a station.

        Args:
            station: Pink Line station name.
            direction: "civil court" or "maan".
        """
        v = view()
        i = line.station_index(station)
        d = 1 if ("maan" in direction.lower() or "hinjew" in direction.lower()) else 0
        return {"station": line.STATIONS[i], "direction": line.DIRECTIONS[d],
                "headway_min": line.headway_min(v["hour"]), "next": line.timetable(i, d, v["hour"])}

    def get_events() -> dict:
        """Public events near Pink Line stations (matches, festivals, shift changes, closures)."""
        return {"events": view()["events"]}

    return [get_line_overview, get_station_forecast, get_coach_space, get_timetable, get_events]


def _tool_cfg(view, system: str, **kw) -> types.GenerateContentConfig:
    return types.GenerateContentConfig(
        system_instruction=system, tools=make_tools(view),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(maximum_remote_calls=8), **kw)


def _wav(pcm: bytes, rate: int = 24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


_tts_client: genai.Client | None = None


def speak(text: str, voice: str = "Kore", style: str = "friendly, clear, warm") -> str:
    """Native speech via the Interactions API (gemini-3.8-flash-tts). Returns base64 WAV."""
    global _tts_client
    client()  # key check
    text = re.sub(r"[*_#`]+", "", text)
    if _tts_client is None:
        _tts_client = genai.Client(http_options=types.HttpOptions(api_version="v1beta", timeout=TIMEOUT_MS))
    try:
        it = _tts_client.interactions.create(
            model=TTS_MODEL,
            input=[{"type": "user_input", "content": [{"type": "text", "text": text,
                    "annotations": [{"type": "speech_metadata", "style": style}]}]}],
            response_format={"type": "audio"},
            generation_config={"speech_config": [{"voice": voice}]})
        a = it.output_audio
        data = a.data if isinstance(a.data, bytes) else base64.b64decode(a.data)
        if (getattr(a, "mime_type", "") or "").startswith("audio/wav") or data[:4] == b"RIFF":
            return base64.b64encode(data).decode()
        return base64.b64encode(_wav(data)).decode()
    except Exception:  # noqa: BLE001  older TTS model through generate_content
        cfg = types.GenerateContentConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice))))
        resp = _generate(f"Say in a {style} voice: {text}", cfg, model=TTS_FALLBACK, fallback="", think=False)  # noqa
        part = resp.candidates[0].content.parts[0].inline_data
        m = re.search(r"rate=(\d+)", part.mime_type or "")
        data = part.data if isinstance(part.data, bytes) else base64.b64decode(part.data)
        return base64.b64encode(_wav(data, int(m.group(1)) if m else 24000)).decode()


def poster_event(image: bytes, mime: str) -> dict:
    schema = {"type": "object", "properties": {
        "is_event": {"type": "boolean"},
        "name": {"type": "string"}, "venue": {"type": "string"},
        "station": {"type": "string", "enum": line.STATIONS, "description": "nearest Pink Line station"},
        "date": {"type": "string"}, "start": {"type": "string", "description": "HH:MM 24h"},
        "end": {"type": "string", "description": "HH:MM 24h"},
        "expected_crowd": {"type": "integer"}, "reasoning": {"type": "string"},
    }, "required": ["is_event", "name", "station", "start", "expected_crowd", "reasoning"]}
    prompt = (f"This is a poster, notice or photo from Pune. Extract the public event it announces and map the venue "
              f"to the nearest Pune Metro Pink Line station ({', '.join(line.STATIONS)}). Estimate the crowd it brings "
              f"to the metro and explain briefly. If it is a closure or diversion, still fill the fields.")
    cfg = types.GenerateContentConfig(response_mime_type="application/json", response_json_schema=schema)
    return json.loads(_generate([types.Part.from_bytes(data=image, mime_type=mime), prompt], cfg).text)


# ------------------------------------------------------------------ 5. rider Q&A (text or voice)
RIDER_SYS = """You are Gardi, a friendly assistant for Pune Metro Pink Line riders.
Reply in the SAME language and script the rider used (Marathi, Hindi, English or Hinglish).
Use tools for crowd, coach and timetable facts; never guess. Keep it to 1-3 short sentences.
Never ask for or store the rider's location: crowd data is aggregated under encryption.
Plain text only, no markdown: the answer is read aloud.
When the rider's trip (From and To, picked in the app) is given, answer for that trip unless they name
other stations: "which coach?" means at their From station, in their direction of travel."""


def rider_answer(view, question: str | None = None, audio: bytes | None = None, audio_mime: str = "audio/webm",
                 trip: dict | None = None) -> dict:
    parts = []
    if trip:  # what the rider picked in the app; sent with this question only, never stored
        parts.append(types.Part.from_text(text=(
            f"[App note, not the rider's words; reply in the language of the rider's question] "
            f"Rider's trip: from {trip['from']} to {trip['to']} ({trip['stops']} stops), "
            f"travelling {line.DIRECTIONS[trip['d']]}. For tools use station=\"{trip['from']}\" and "
            f"direction=\"{trip['dir']}\". Time now: {view()['clock']}.")))
    if audio:
        parts.append(types.Part.from_bytes(data=audio, mime_type=audio_mime))
        parts.append(types.Part.from_text(text="(The rider asked this by voice. Answer their spoken question.)"))
    if question:
        parts.append(types.Part.from_text(text=question))
    cfg = _tool_cfg(view, RIDER_SYS)
    resp = _generate([types.Content(role="user", parts=parts)], cfg)
    return {"text": resp.text or "", "tools": _tool_trace(resp)}


# ------------------------------------------------------------------ 6. one tip for the rider's own trip
TIP_SCHEMA = {"type": "object", "properties": {
    "tip": {"type": "string", "description": "one plain sentence to the rider, at most 22 words"},
    "board": {"type": "string", "description": "departure HH:MM the rider should take"},
}, "required": ["tip"]}

TIP_SYS = """You are Gardi, a pocket guide for Pune Metro Pink Line riders.
You talk only to the rider about their own trip: which coach, which train, what crowd is ahead.
Never give advice to Metro staff, operators or authorities. Plain text, no markdown."""


def rider_tip(view, i: int, d: int, j: int | None = None) -> dict:
    """Privacy-safe aggregates in, one practical sentence out (structured JSON)."""
    v = view()
    snap = v["snapshot"]
    step = 1 if d == 0 else -1  # d=0 runs towards Civil Court (higher index)
    coaches = [{"coach": c["coach"], "load_pct": c["load_pct"], "nearly_empty": c["suppressed"]}
               for c in snap["coaches"] if c["station"] == i and c["dir"] == d]
    # same rule as the app: a hidden (nearly empty) coach first, else the lowest load
    best = next((c for c in coaches if c["nearly_empty"]), None) or min(coaches, key=lambda c: c["load_pct"] or 0)
    end = j if j is not None else i + 6 * step
    ahead = [snap["stations"][k] for k in range(i, end + step, step) if 0 <= k < len(line.STATIONS)]
    facts = {
        "station": line.STATIONS[i], "going_to": line.STATIONS[j] if j is not None else None,
        "direction": line.DIRECTIONS[d], "time": v["clock"],
        "coaches": coaches,
        "app_shows_best_coach": best["coach"],
        "next_departures": line.timetable(i, d, v["hour"]),
        "stations_on_route_crowd_in_15_min_pct": [{"station": s["name"], "pct": s["forecast_15m_pct"]} for s in ahead],
        "events": [{k: e.get(k) for k in ("name", "station", "start", "expected_crowd")} for e in v["events"]],
    }
    prompt = ("Facts for this rider (aggregates only, decrypted totals):\n" + json.dumps(facts) +
              "\nGive one practical tip that agrees with app_shows_best_coach. If that is the women's coach, also "
              "name the best other coach for everyone else. Add the next train or the one after, and any crowd "
              "building ahead on their route (mention an event only if it is on their route soon).")
    cfg = types.GenerateContentConfig(system_instruction=TIP_SYS, response_mime_type="application/json",
                                      response_json_schema=TIP_SCHEMA)
    return json.loads(_generate(prompt, cfg).text)


# ------------------------------------------------------------------ 7. plan my day
DAY_SCHEMA = {"type": "object", "properties": {
    "summary": {"type": "string", "description": "the whole day in one or two plain sentences, at most 35 words"},
    "trips": {"type": "array", "description": "one entry per trip, in the same order", "items": {
        "type": "object", "properties": {
            "leave_at": {"type": "string", "description": "copy exactly one of this trip's option leave_at times"},
            "coach": {"type": "string", "enum": line.COACHES},
            "note": {"type": "string", "description": "why this train and coach, plus one heads-up; at most 25 words"},
        }, "required": ["leave_at", "coach", "note"]}},
}, "required": ["summary", "trips"]}

PLAN_SYS = """You are Gardi, planning a Pune Metro Pink Line rider's day. You talk only to the rider.
For every trip you get up to five real departures within 30 minutes of the time they asked for. Each has
the typical crowd in every coach at their boarding station, the busiest station on their route and the
arrival time. Choose ONE departure (copy its leave_at exactly) and ONE coach for each trip.
Weigh, in order: the rider's preferences and any arrival deadline; a coach with real space (under about
60% is comfortable, "nearly empty" is best); avoiding routes above 100%; staying close to the asked time
(do not move a trip more than 15 minutes unless it buys clearly more space); events and the IT shift change.
Coach 1 is the women's coach. If the preferences say the rider can use it, treat it like any other
coach and choose it whenever it is the emptiest. Otherwise choose Coach 2 or Coach 3, and mention Coach 1
in the note when it is much emptier. Plain text, no markdown."""


def day_plan(facts: dict) -> dict:
    """Gemini plans the day: picks each trip's departure and coach from real options and explains it."""
    prompt = "Plan this rider's day.\n" + json.dumps(facts)
    cfg = types.GenerateContentConfig(system_instruction=PLAN_SYS, response_mime_type="application/json",
                                      response_json_schema=DAY_SCHEMA)
    return json.loads(_generate(prompt, cfg).text)
