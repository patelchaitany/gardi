# Gardi: 2-minute explainer for the judges

**[0:00 – Problem]**
At Hinjewadi rush hour you squeeze into a packed coach while the next one is half empty. Knowing
where the space is means knowing where everyone is, and that's a surveillance system. The
companies that build forecasting models won't hand their models over either. So right now it's
privacy *or* insight.

**[0:20 – Idea]**
Gardi gives you both. We use fully homomorphic encryption, which lets a server do math on data it
cannot read.

**[0:30 – How it works]**
1. A rider's phone encrypts "Hinjewadi, coach 2, towards Civil Court" with Gardi's public key.
   What leaves the phone is about 331 KB of noise.
2. An untrusted server on Cloud Run adds up all the encrypted reports. It runs the vendor's forecast
   model, and **the model's weights are encrypted too**. The server has no secret key, and it shows
   that live on its `/whoami` endpoint.
3. Only Gardi's key service can decrypt, and it only gets totals. Any coach with fewer than 3 reports is hidden.

On a normal CPU, the server adds up 500 encrypted reports in about 0.3 seconds. The forecast for all
23 stations takes about 0.35 seconds. The decrypted answer matches plaintext to within 0.00003.

**[1:00 – Gemini]**
Gemini only ever sees those safe totals, plus the public timetable and events. It:
- tells the rider which coach to board and adds a one-line tip for their trip: which train, and
  where crowds are building ahead
- reads a photo of an event poster, maps it to the nearest station, and we feed the surge into the
  forecast
- answers a rider's voice question, like "which coach has space?", in their own language

**[1:35 – Honest about the demo]**
The 500 riders are simulated. A real tap is encrypted on the device by our small Python app.
Next step: the same encryption
(Microsoft SEAL) compiled to WebAssembly in the browser, or inside the Android/iOS app.

**[1:45 – Impact]**
Riders get a less crowded ride and keep their privacy. Employers and event organisers pay for it,
so it stays free for riders. Vendors can sell models without exposing them. The same engine works for buses,
stadiums and hospitals. **No rider tracked, no model leaked, built on a moving train.**
