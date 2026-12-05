# Gardi (गर्दी) — which coach has space, without tracking anyone

Riders' phones encrypt where they are (station × coach × direction) with fully homomorphic
encryption. An untrusted aggregator on Cloud Run adds the encrypted reports and runs a forecast
model whose **weights are also encrypted**. Only Gardi's key service can decrypt, and only the
totals. Gemini then turns those privacy-safe totals into help for riders: which coach to board,
a tip for their trip, and voice answers in Marathi, Hindi or English.

Gardi is a rider app. It is not a tool for the Metro authority and gives the authority no advice.

**Live:** https://how2me.me/gardi/ · **Code:** https://github.com/patelchaitany/gardi

See [PROJECT.md](PROJECT.md) for the plain-language explanation and business model, and
[ARCHITECTURE.md](ARCHITECTURE.md) for the trust model and data flow.

## Run locally (2 minutes)

```bash
export GEMINI_API_KEY=...        # aistudio.google.com/apikey
./run_local.sh                   # aggregator :8081 · metro :8080 · rider phone :8082
```

Open http://localhost:8080 → **Bootstrap keys**. Rider phone emulator: http://localhost:8082.
CLI tap from a "phone": `python -m gardi.rider_edge tap --station Hinjewadi --coach 2 --direction maan`

## Deploy to Cloud Run

```bash
gcloud config set project YOUR_PROJECT
export GEMINI_API_KEY=...
./deploy.sh                      # builds once, deploys gardi-aggregator + gardi
```

## Measured (CPU, TenSEAL 0.3.18, N=8192)

| Step | Time / size |
|---|---|
| Keygen | 0.15 s |
| Rider encrypt | 4–8 ms, 331 KB ciphertext |
| Eval keys → aggregator | 35 MB, no secret key |
| Sum 400 reports | 0.2 s |
| Encrypted × encrypted forecast (23 stations) | 0.34 s |
| Decrypt (Metro) | 32 ms |
| Max error vs plaintext | ~2×10⁻⁵ |

## Deploy (Oracle VM, no Docker)

The live demo runs as plain Python on an Ubuntu VM behind the nginx that already serves how2me.me.

```bash
# on the VM, in ~/gardi (code copied over, .env holds GEMINI_API_KEY)
uv venv -p 3.12 .venv && uv pip install -p .venv/bin/python -r requirements.txt
./start_vm.sh        # aggregator on 127.0.0.1:8095, rider app on 127.0.0.1:8081
# nginx: copy deploy/nginx-gardi.conf to /etc/nginx/snippets/gardi.conf,
# add "include snippets/gardi.conf;" to the how2me.me server block, then nginx -t && reload
```

Both services listen on localhost only; nginx serves the app over HTTPS at `/gardi/`.
`deploy.sh` is still there for Cloud Run.

## Gemini capabilities used

| Feature | Model | Capability |
|---|---|---|
| Trip tip | `gemini-4-hydrogen` | structured JSON output from decrypted totals |
| Plan my day | `gemini-4-hydrogen` + `gemini-3.8-flash-tts` | structured JSON: Gemini chooses each trip's train and coach from up to 5 real departures (±30 min, typical-day totals), following the rider's own words ("must reach by 9:00"); picks are checked against the real options; spoken on request |
| Ask Gardi (text or voice) | `gemini-4-hydrogen` + `gemini-3.8-flash-tts` | audio input, function calling over 5 tools, spoken reply in the rider's language |
| Event posters | `gemini-4-hydrogen` | image understanding → event JSON → crowd surge in the forecast |

Models are env-configurable (`GEMINI_MODEL`, `GEMINI_TTS_MODEL`). When a model hits its free-tier
daily quota, Gardi moves down a fallback chain of Gemini models (`GEMINI_FALLBACK_MODELS`), so every
answer still comes from Gemini.

## Honest limits

- Non-collusion: Gardi's key service holds the only secret key; if it and the aggregator colluded,
  they could decrypt single reports. Production: threshold CKKS with an auditor key share.
- Our Python FHE library (TenSEAL) has no browser build, so for the demo on-device encryption runs in `gardi.rider_edge` (Python, public key
  only). Production: SEAL/OpenFHE in the Android/iOS app.
- Plan my day uses a typical day's crowd for later times, not live counts. In production that is the
  average of past days' decrypted totals; the demo regenerates those days with the rider model. The
  rider's trips are saved on the phone and sent to Gemini only to write the plan, with no account.
- Demo phones and the demo vendor are simulated next to the aggregator to avoid pushing 130 MB over
  train mobile data; they only ever hold the public key.

## Writeup (≤250 words)

**Gardi: Which Coach Has Space, Without Tracking Anyone** — *Encrypted crowd forecasting for Pune Metro riders, explained by Gemini*

On the Pink Line at Hinjewadi rush hour, riders squeeze into packed coaches while the next coach
is half empty. Knowing where the space is means knowing where everyone is, and nobody should have
to be tracked for that. Gardi removes that trade-off. Each rider's phone encrypts its station, coach
and direction with fully homomorphic encryption (CKKS). An untrusted aggregator on Cloud Run adds
the encrypted reports and runs a forecast model whose weights are also encrypted, so it never sees
a rider or the model; it holds no secret key and proves it live. Gardi's key service decrypts only
the totals, and any coach with fewer than three reports is hidden before anyone, including Gemini,
sees it.

Gemini works only on that privacy-safe side, and only for riders. Pick your station and direction
and Gardi answers one question: which coach to board. Gemini adds a one-line tip for your trip,
such as which train to take and where crowds are building ahead. Riders can ask by voice in
Marathi, Hindi or English and hear the answer spoken back. Gemini also reads event posters and
feeds the expected crowd into the forecast.

The full encrypted round trip for 500 riders takes under a second on CPU, with a maximum error of
0.00003. Riders get a less crowded ride without anyone building a surveillance system.
