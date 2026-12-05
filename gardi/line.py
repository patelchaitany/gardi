"""Pune Metro Pink Line (Line 3) model: stations, slot layout, timetable, synthetic riders,
and the forecast vendor's (private) model. Index 0 = Maan end, 22 = Civil Court."""
from __future__ import annotations

import math
import random

STATIONS = [
    "Megapolis Circle", "Embassy Quadron", "Dohler", "Infosys Phase II", "Wipro Phase II",
    "Pall India", "Shivaji Chowk", "Hinjewadi", "Wakad Chowk", "Balewadi Stadium", "NICMAR",
    "Ramnagar Colony", "Laxmi Nagar", "Balewadi Phata", "Baner Gaon", "Baner",
    "Krishi Anusandhan", "Sakal Nagar", "University", "RBI", "Agriculture College",
    "Shivajinagar", "Civil Court",
]
N_ST = len(STATIONS)
COACHES = ["Coach 1 (women)", "Coach 2", "Coach 3"]
N_CO = len(COACHES)
DIRECTIONS = ["to Civil Court", "to Maan (Hinjewadi)"]  # 0: index increasing, 1: decreasing
N_DIR = len(DIRECTIONS)
N_SLOTS = N_ST * N_CO * N_DIR  # 138

IT_HUBS = set(range(0, 8))          # Maan / Hinjewadi phases
CITY = {18, 19, 20, 21, 22}         # University .. Civil Court
COACH_CAPACITY = 330                # passengers per coach (approx.)
OPT_IN_SCALE = 16                   # one opted-in reporting phone ≈ 16 riders
MIN_PER_HOP = 2.4
K_ANON = 3                          # cells with fewer reports are suppressed


def slot(station: int, coach: int, direction: int) -> int:
    return (station * N_CO + coach) * N_DIR + direction


def unslot(idx: int) -> tuple[int, int, int]:
    station, rest = divmod(idx, N_CO * N_DIR)
    coach, direction = divmod(rest, N_DIR)
    return station, coach, direction


def station_index(name: str) -> int:
    q = name.strip().lower()
    for i, s in enumerate(STATIONS):
        if s.lower() == q:
            return i
    for i, s in enumerate(STATIONS):
        if q in s.lower() or s.lower() in q:
            return i
    raise ValueError(f"unknown station {name!r}; valid: {', '.join(STATIONS)}")


def one_hot(station: int, coach: int, direction: int) -> list[float]:
    v = [0.0] * N_SLOTS
    v[slot(station, coach, direction)] = 1.0
    return v


# ---------------------------------------------------------------- synthetic riders
def _peak(hour: float, centre: float, width: float) -> float:
    return math.exp(-((hour - centre) / width) ** 2)


def sample_riders(n: int, hour: float, seed: int | None = None, surge: dict | None = None):
    """Yield (station, coach, direction) for n opted-in riders at time-of-day `hour`.
    Morning: city -> Hinjewadi IT parks. Evening: reverse. `surge` = {station: weight} for events."""
    rng = random.Random(seed)
    morning, evening = _peak(hour, 9.3, 1.3), _peak(hour, 18.6, 1.4)
    p_out = 0.5 + 0.38 * morning - 0.38 * evening  # share heading to Maan
    surge = surge or {}
    for _ in range(n):
        direction = 1 if rng.random() < p_out else 0
        commuter = rng.random() < 0.75 * max(morning, evening) + 0.15
        if direction == 1:  # heading to Maan (decreasing index)
            origin = rng.choice(sorted(CITY) + [15, 13, 8]) if commuter else rng.randrange(3, N_ST)
            dest = rng.choice(sorted(IT_HUBS)) if commuter else rng.randrange(0, origin)
            dest = min(dest, origin - 1)
            pos = rng.randint(dest + 1, origin)
        else:  # heading to Civil Court
            origin = rng.choice(sorted(IT_HUBS) + [8]) if commuter else rng.randrange(0, N_ST - 3)
            dest = rng.choice(sorted(CITY)) if commuter else rng.randrange(origin + 1, N_ST)
            dest = max(dest, origin + 1)
            pos = rng.randint(origin, dest - 1)
        for st, w in surge.items():  # event crowd boarding near the venue
            if rng.random() < w * 0.06:
                pos, direction = st, rng.randrange(2)
        # coach choice: women's coach lighter; coach 3 sits by the exits at big city stations
        cw = [0.22, 0.43, 0.35]
        if pos in CITY:
            cw = [0.18, 0.32, 0.50]
        elif pos in IT_HUBS:
            cw = [0.25, 0.50, 0.25]
        coach = rng.choices(range(N_CO), weights=cw)[0]
        yield pos, coach, direction


def plaintext_totals(riders) -> list[float]:
    v = [0.0] * N_SLOTS
    for s, c, d in riders:
        v[slot(s, c, d)] += 1.0
    return v


# ---------------------------------------------------------------- vendor model (private IP)
HORIZON_HOPS = 6  # ~15 minutes of travel
_BOARDING = {7: 1.25, 9: 1.15, 15: 1.2, 18: 1.2, 21: 1.3, 22: 1.35, 0: 1.1, 3: 1.15}


def vendor_weights() -> list[list[float]]:
    """W[s][slot]: contribution of a rider reported in `slot` now to the load passing station s
    within the next ~15 minutes. Retention 0.9 per hop, station boarding multipliers."""
    W = []
    for s in range(N_ST):
        row = [0.0] * N_SLOTS
        for idx in range(N_SLOTS):
            i, _c, d = unslot(idx)
            hops = (s - i) if d == 0 else (i - s)
            if 0 <= hops <= HORIZON_HOPS:
                row[idx] = round(_BOARDING.get(s, 1.0) * 0.9 ** hops, 4)
        W.append(row)
    return W


def plaintext_forecast(totals: list[float], W: list[list[float]]) -> list[float]:
    return [sum(t * w for t, w in zip(totals, row)) for row in W]


# ---------------------------------------------------------------- public context
def headway_min(hour: float) -> int:
    if 8 <= hour < 11 or 17 <= hour < 20:
        return 7
    return 10


def timetable(station: int, direction: int, hour: float, n: int = 4) -> list[str]:
    """Next departures (HH:MM) from `station` in `direction` after `hour`."""
    terminal = 0 if direction == 0 else N_ST - 1
    offset = abs(station - terminal) * MIN_PER_HOP
    h = headway_min(hour)
    now = hour * 60
    first = 6 * 60 + offset
    k = max(0, math.ceil((now - first) / h))
    out = []
    for j in range(k, k + n):
        t = first + j * h
        if t > 23 * 60:
            break
        out.append(f"{int(t // 60):02d}:{int(t % 60):02d}")
    return out


DEFAULT_EVENTS = [
    {"name": "ISL football: Pune vs Mumbai", "venue": "Shree Shiv Chhatrapati Sports Complex",
     "station": "Balewadi Stadium", "start": "19:30", "end": "21:30", "expected_crowd": 9000,
     "source": "default"},
    {"name": "IT park shift change", "venue": "Rajiv Gandhi Infotech Park, Hinjewadi",
     "station": "Hinjewadi", "start": "18:00", "end": "19:00", "expected_crowd": 15000,
     "source": "default"},
]
