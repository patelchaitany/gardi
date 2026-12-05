# Gardi — architecture

Private crowd insights for the Pune Metro Pink Line (Line 3, Maan/Hinjewadi ↔ Civil Court).
Riders' locations and the vendor's forecast model are both encrypted (CKKS FHE). The
server that does the math sees neither. Gemini works only on privacy-safe aggregates.

```
 ┌──────────────┐   public key    ┌──────────────────────────────┐
 │ Rider phones │ ─ ciphertext ─▶ │  AGGREGATOR  (Cloud Run #1)  │
 │ (one-hot of  │    332 KB each  │  untrusted · NO secret key   │
 │ stn×coach×dir)│                │                              │
 └──────────────┘                 │  Σ reports  (running sum)    │
 ┌──────────────┐   public key    │  forecast = Σ(total ⊙ W_s)   │
 │ Forecast     │ ─ enc(W) ────▶  │  enc × enc, 23 dot products  │
 │ vendor (IP)  │   23 rows       │  /whoami → is_private:false  │
 └──────────────┘                 └──────────────┬───────────────┘
                                   ciphertexts   │  (enc totals + enc forecast)
                                                 ▼
 ┌─────────────────────────────────────────────────────────────────┐
 │  GARDI APP + KEY SERVICE (Cloud Run #2) — only secret-key holder │
 │  keygen → public ctx (riders/vendor) + eval ctx (aggregator)     │
 │  decrypt ONLY aggregates → k-anonymity suppression (k<3 hidden)  │
 │  rider app (best coach, line map, ask by voice, proof panel)     │
 └──────────────┬──────────────────────────────────────────────────┘
                │ privacy-safe aggregates + public context only
                ▼
 ┌─────────────────────────────────────────────────────────────────┐
 │  GEMINI (public side)                                            │
 │  1. Trip tip        gemini-4-hydrogen · structured JSON          │
 │  2. Rider Q&A       text or VOICE in · function calling over     │
 │     line / station / coach / timetable / events tools ·          │
 │     spoken reply (gemini-3.8-flash-tts) in mr / hi / en          │
 │  3. Event posters   multimodal image → event JSON → surge        │
 │  4. Plan my day     Gemini picks train + coach per trip from     │
 │     real options (typical day) + summary, spoken on request      │
 │  Riders only: Gardi gives no advice to the Metro authority.      │
 └─────────────────────────────────────────────────────────────────┘
```

## Trust model

| Party      | Secret key | Sees individual riders | Sees model weights |
|------------|-----------|------------------------|--------------------|
| Rider      | no        | own only               | no                 |
| Vendor     | no        | no                     | own only           |
| Aggregator | **no**    | no                     | no                 |
| Key service | yes      | totals only*           | no*                |
| Gemini     | no        | k-suppressed totals    | no                 |

\* assumes the key service and the aggregator do not collude (stated openly). Upgrade path:
threshold CKKS with an auditor holding a second key share.

## FHE details (TenSEAL CKKS)

- N = 8192, coeff modulus [60, 40, 40, 60], scale 2^40 (N=4096 measured too noisy).
- Slot layout: `idx = (station*3 + coach)*2 + direction` → 23×3×2 = 138 slots.
- Rider report: one-hot vector, encrypted with the **public-only** context.
- Aggregator keeps an encrypted running sum (O(1) memory), never forwards single reports.
- Vendor model: linear propagation model W (23×138) — "riders now at station i heading
  toward s will load s within ~15 min, with retention 0.9^hops". Encrypted row by row.
- Forecast: for each station s, `(total * enc(W_s)).sum()` → depth-1 circuit, < 1 s on CPU.
- Key transport: eval context (~35 MB, relin + Galois, no secret key) is chunk-uploaded
  Metro → aggregator inside GCP (Cloud Run's 32 MiB request cap).
- Proof panel: aggregator `/whoami` shows `is_private: false`; hex preview of the last
  rider ciphertext; FHE result vs plaintext recomputation (max error ~1e-6).

## Demo shortcuts (said openly)

- 500 simulated rider phones + the simulated vendor run next to the aggregator so we don't push
  166 MB over train mobile data. They only ever hold the public context.
- TenSEAL has no browser build, so a live "tap" is encrypted by `gardi.rider_edge` (Python,
  public key only). Production: SEAL/OpenFHE on-device.
- State is in memory; both services run with min/max instances = 1. Re-bootstrap re-keys.

## Repo layout

```
gardi/fhe.py         CKKS params, keygen, (de)serialisation, slot encoding
gardi/line.py        Pink Line stations, coaches, timetable, synthetic ridership, vendor model
gardi/aggregator.py  FastAPI — untrusted compute service
gardi/metro.py       FastAPI — rider app server + key holder: decrypt, public API, Gemini endpoints
gardi/gemini.py      Gemini client: rider tools, trip tip, TTS, posters, rider Q&A
gardi/rider_edge.py  CLI "phone": encrypt a tap with the public key and send it
static/              rider app (index.html, served at / and /rider)
Dockerfile           one image; SERVICE=metro|aggregator picks the app
deploy.sh            two `gcloud run deploy --source` commands
```
