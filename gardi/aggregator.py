"""Untrusted aggregator (Cloud Run #1). Holds evaluation keys only: it can add and multiply
ciphertexts but can never decrypt a rider report, the totals, the forecast, or the weights."""
from __future__ import annotations

import base64
import hashlib
import os
import threading
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from . import fhe, line

app = FastAPI(title="Gardi aggregator (untrusted)")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

_lock = threading.Lock()
S: dict = {
    "ctx": None, "pub_ctx": None, "chunks": {}, "expected": None,
    "weights": None, "weights_source": None,
    "total": None, "n_reports": 0, "n_live": 0,
    "last_report": None, "last_report_at": None, "window_started": None,
}


def _need_ctx():
    if S["ctx"] is None:
        raise HTTPException(409, "no evaluation context yet: Metro must run /setup first")


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/whoami")
def whoami():
    ctx = S["ctx"]
    return {
        "role": "aggregator (untrusted)",
        "has_context": ctx is not None,
        "is_private": bool(ctx.is_private()) if ctx is not None else False,
        "has_secret_key": bool(ctx.is_private()) if ctx is not None else False,
        "poly_modulus_degree": fhe.POLY_DEGREE,
        "has_encrypted_weights": S["weights"] is not None,
        "weights_source": S["weights_source"],
        "n_reports": S["n_reports"],
        "n_live_reports": S["n_live"],
        "revision": os.environ.get("K_REVISION", "local"),
    }


# ------------------------------------------------------------ key setup (chunked: 35 MB > 32 MiB cap)
class SetupBegin(BaseModel):
    chunks: int
    sha256: str


@app.post("/setup/begin")
def setup_begin(b: SetupBegin):
    S["chunks"], S["expected"] = {}, b
    return {"ok": True}


@app.post("/setup/chunk/{i}")
async def setup_chunk(i: int, request: Request):
    S["chunks"][i] = await request.body()
    return {"ok": True, "received": len(S["chunks"])}


@app.post("/setup/commit")
def setup_commit():
    exp: SetupBegin | None = S["expected"]
    if exp is None or len(S["chunks"]) != exp.chunks:
        raise HTTPException(400, "missing chunks")
    data = b"".join(S["chunks"][i] for i in range(exp.chunks))
    if hashlib.sha256(data).hexdigest() != exp.sha256:
        raise HTTPException(400, "checksum mismatch")
    ctx = fhe.load_context(data)
    if ctx.is_private():
        raise HTTPException(400, "refusing a context that contains a secret key")
    with _lock:
        S["ctx"] = ctx
        # what a phone / the vendor would hold: public key only
        S["pub_ctx"] = fhe.load_context(ctx.serialize(save_public_key=True, save_secret_key=False,
                                                       save_galois_keys=False, save_relin_keys=False))
        S["chunks"], S["weights"], S["weights_source"] = {}, None, None
        _reset_window()
    return {"ok": True, "context_bytes": len(data), "is_private": ctx.is_private()}


def _reset_window():
    S["total"], S["n_reports"], S["n_live"] = None, 0, 0
    S["window_started"] = time.time()


@app.post("/reset")
def reset():
    with _lock:
        _reset_window()
    return {"ok": True}


# ------------------------------------------------------------ vendor weights
@app.post("/weights")
async def upload_weights(request: Request):
    """Real vendor path: JSON {"rows": [base64 ciphertext, ...]} encrypted with Metro's public key."""
    _need_ctx()
    body = await request.json()
    rows = [fhe.vector_from(S["ctx"], base64.b64decode(r)) for r in body["rows"]]
    if len(rows) != line.N_ST:
        raise HTTPException(400, f"expected {line.N_ST} rows")
    S["weights"], S["weights_source"] = rows, body.get("source", "vendor upload")
    return {"ok": True, "rows": len(rows)}


@app.post("/vendor/simulate")
def vendor_simulate():
    """Demo: a simulated vendor co-located here encrypts its weights with the PUBLIC key only.
    The plaintext matrix lives in this function's locals and is discarded."""
    _need_ctx()
    t = fhe.Timer()
    rows = [fhe.encrypt(S["pub_ctx"], r) for r in line.vendor_weights()]
    blobs = [r.serialize() for r in rows]
    S["weights"] = [fhe.vector_from(S["ctx"], b) for b in blobs]
    S["weights_source"] = "simulated vendor (public key only)"
    return {"ok": True, "rows": len(rows), "encrypt_ms": t.ms(), "bytes_per_row": len(blobs[0])}


# ------------------------------------------------------------ rider reports
def _add(vec):
    with _lock:
        S["total"] = vec if S["total"] is None else S["total"] + vec
        S["n_reports"] += 1


@app.post("/report")
async def report(request: Request):
    """One rider's encrypted one-hot. We cannot read it; we only add it to the running sum."""
    _need_ctx()
    data = await request.body()
    try:
        vec = fhe.vector_from(S["ctx"], data)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"not a CKKS ciphertext for this context: {e}")
    if vec.size() != line.N_SLOTS:
        raise HTTPException(400, f"expected {line.N_SLOTS} slots, got {vec.size()}")
    _add(vec)
    with _lock:
        S["n_live"] += 1
        S["last_report"], S["last_report_at"] = data, time.time()
    return {"ok": True, "bytes": len(data), "n_reports": S["n_reports"]}


class Simulate(BaseModel):
    riders: int = 400
    hour: float = 9.0
    seed: int | None = None
    surge: dict[str, float] | None = None


@app.post("/simulate")
def simulate(b: Simulate):
    """Demo: simulated phones next to the aggregator (so 130 MB of ciphertext never crosses the
    train's mobile data). Each phone encrypts with the public key; we only ever add ciphertexts."""
    _need_ctx()
    surge = {line.station_index(k): v for k, v in (b.surge or {}).items()}
    with _lock:
        _reset_window()
    t_enc = t_add = 0.0
    last = None
    for s, c, d in line.sample_riders(min(b.riders, 2000), b.hour, b.seed, surge):
        t0 = time.perf_counter()
        last = fhe.encrypt(S["pub_ctx"], line.one_hot(s, c, d)).serialize()  # on the phone
        t1 = time.perf_counter()
        _add(fhe.vector_from(S["ctx"], last))                                 # here
        t_add += time.perf_counter() - t1
        t_enc += t1 - t0
    with _lock:
        S["last_report"], S["last_report_at"] = last, time.time()
    return {"ok": True, "riders": S["n_reports"], "phone_encrypt_ms_each": round(t_enc / max(1, b.riders) * 1000, 2),
            "aggregate_ms": round(t_add * 1000, 1), "report_bytes": len(last or b"")}


# ------------------------------------------------------------ encrypted forecast
@app.post("/forecast")
def forecast():
    _need_ctx()
    if S["weights"] is None:
        raise HTTPException(409, "no encrypted vendor weights yet")
    if S["total"] is None:
        raise HTTPException(409, "no rider reports in this window")
    with _lock:
        total, n, n_live = S["total"], S["n_reports"], S["n_live"]
    t = fhe.Timer()
    preds = [(total * w).sum() for w in S["weights"]]  # encrypted x encrypted, then rotate-sum
    compute_ms = t.ms()
    total_b = total.serialize()
    pred_b = [p.serialize() for p in preds]
    return {
        "n_reports": n, "n_live": n_live, "compute_ms": compute_ms,
        "totals": base64.b64encode(total_b).decode(),
        "forecast": [base64.b64encode(p).decode() for p in pred_b],
        "bytes": {"totals": len(total_b), "forecast_each": len(pred_b[0])},
        "aggregator_can_decrypt": bool(S["ctx"].is_private()),
    }


@app.get("/inspect")
def inspect():
    r = S["last_report"]
    if r is None:
        return {"has_report": False}
    return {
        "has_report": True, "bytes": len(r), "sha256": hashlib.sha256(r).hexdigest(),
        "hex_preview": r[:384].hex(), "received_at": S["last_report_at"],
        "n_reports": S["n_reports"], "live_reports": S["n_live"],
    }
