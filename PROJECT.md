# Gardi (गर्दी): the project and how it makes money

## In one line

Gardi tells metro riders which coach has space without tracking anyone. Riders' locations and the
forecasting company's AI model both stay encrypted the whole time. Riders use it free; employers,
event organisers, local brands and businesses pay.

Gardi is built for riders. It does not sell to, work for or give advice to the Metro authority, and
it needs nothing from them beyond the public timetable.

---

## 1. The problem

At Hinjewadi rush hour, riders squeeze into a packed coach while the next one is half empty. Nobody
knows where the space is, because knowing that means knowing where everyone is.

| Who | Wants | Won't give up |
|---|---|---|
| **Riders** | To know which coach and which train has space | Their location history |
| **Employers and event organisers** | Their people to travel comfortably and arrive on time | Tracking their staff or attendees |
| **Forecasting vendors** | To sell their prediction models | The model itself (it's their IP) |

So today it's one of two options:
- **Privacy:** no data, so riders guess and pile into the nearest door.
- **Insight:** a tracking app that builds a location history of every commuter, with the legal risk
  that brings under India's DPDP Act, 2023.

## 2. What Gardi does

1. **The rider's phone encrypts** "I'm at Hinjewadi, coach 2, heading to Civil Court" using fully
   homomorphic encryption (FHE). The data leaves the phone as 331 KB of mathematical noise.
2. **An untrusted cloud server adds up** thousands of these encrypted reports. It also runs the
   vendor's forecast model, and **the model's weights are encrypted too**. The server can't read
   anything: it holds no decryption key, and it shows this live on its `/whoami` endpoint.
3. **Only Gardi's key service can decrypt, and only the totals**: "Wakad Chowk towards Maan:
   coach 1 at 24%, coach 3 at 82%." Any coach with fewer than 3 reports is hidden, so no single
   rider can be singled out.
4. **Gemini works on the safe side**, for the rider only:
   - tells you which coach to board and adds a one-line tip for your trip (which train, where
     crowds are building ahead)
   - plans your day: enter today's trips and get the train and coach with the most space for each,
     chosen by Gemini around the IT shift change, a stadium match and your own needs ("must reach by 9:00"), with a short spoken summary
   - answers voice questions ("which coach has space?") in Marathi, Hindi or English, out loud
   - reads a photo of an event poster and adds the expected crowd to the forecast

**Result:** the rider gets a less crowded ride and keeps their privacy, and the vendor keeps its IP.
No one, including us, ever sees an individual rider or the model.

## 3. Who pays: the money-making part

Riders never pay for the core answer, because more riders sharing makes the answer better for
everyone. Money comes from the people who benefit from riders travelling comfortably, and from
privacy-safe totals that are DPDP-compliant to buy.

### Revenue streams (in order of priority)

| # | Stream | Who pays | Model | Why they pay |
|---|---|---|---|---|
| 1 | **Commute benefit** (core) | Employers on the line: Hinjewadi IT parks, Baner/Balewadi offices | Per employee per month | Staff get coach guidance and shift-change crowd alerts; employers get k-anonymous arrival patterns to stagger shifts. No staff tracking |
| 2 | **Event edition** | Event organisers, stadiums, concert and match promoters | Per event | Attendees get "which station, which coach, leave when" guidance in their language; organisers get live, k-anonymous arrival curves for safety planning |
| 3 | **Station sponsorship** | Local brands and shops near stations | Per station per month | One sponsor line under the answer ("Coach 3 has space, brought to you by …"), tied to the **station, not the person**. Ads without tracking |
| 4 | **Privacy-safe footfall API** | Ride-hailing and last-mile (autos, bike taxis), retail, real estate, advertisers | Pay per query or a data subscription | Aggregated, k-anonymous footfall ("Baner, 6–7 pm, outbound, busy") with no personal data |
| 5 | **Model marketplace fee** | Forecasting / AI vendors | 15–30% revenue share on every forecast their encrypted model runs | Vendors sell forecasts to the buyers above **without handing over their model** |
| 6 | **Gardi Plus** | Riders who want more | Small monthly fee | Saved commutes and "leave now" alerts. The coach answer stays free |

### Illustrative unit economics (assumptions, not quotes)

| Line item | Assumption |
|---|---|
| Commute benefit | ₹50 per employee per month; one 10,000-person IT campus ≈ **₹60 lakh / year** |
| Event edition | ₹1–3 lakh per large event (an ISL match at Balewadi Stadium) |
| Station sponsorship | ₹30,000 per station per month × 23 stations ≈ **₹83 lakh / year** for one line |
| Marketplace cut | 20% of vendor forecast fees on top |
| Footfall API | pay-per-query, near-zero marginal cost once the line is live |
| Cost to serve | CPU only. 500 riders → forecast in under 1 s, so 2 small Cloud Run instances per line. Gemini calls are cached per forecast and station |

**Why the margins are high:** the expensive part, FHE, runs in under a second on an ordinary CPU
because the math is kept shallow on purpose (additions plus one encrypted multiply). We don't need
GPUs to serve a whole line.

### Who to sell to first

1. **Hinjewadi IT employers.** One campus brings thousands of daily riders on the same line, which
   solves the cold start, and shift changes are the worst crowding of the day.
2. **Balewadi Stadium events.** Short sales cycles and high willingness to pay per day.
3. **Local brands near busy stations**, once the rider base is there.
4. **Other cities' metro and bus lines**, going straight to riders and employers there.

## 4. Why we win (the moat)

- **Riders trust it.** Gardi can prove it never sees anyone's location, so people opt in where they
  would refuse a tracking app.
- **Data network effect.** More riders sharing makes coach answers more accurate, which brings more
  riders.
- **Vendor IP protection is unique.** Competitors (CCTV analytics, Wi-Fi / Bluetooth counting,
  telecom data) can't protect the model. Vendors who join Gardi can't take that protection elsewhere.
- **No permission needed.** Gardi runs on rider opt-in and the public timetable, so it can launch on
  any line without waiting for an operator contract.
- **Gemini makes it usable.** Encrypted math on its own is invisible. Gemini turns it into one clear
  answer, a trip tip and spoken replies in Marathi, Hindi and English.

## 5. Honest risks

| Risk | Mitigation |
|---|---|
| Cold start: too few riders sharing | Launch through employer pilots (one campus fills a line); until then, a coach with few reports shows as nearly empty |
| Rider opt-in rates | Give value back instantly (coach space, voice help), plus rewards for sharing |
| Our FHE library (TenSEAL) has no browser build | Native SDK (SEAL / OpenFHE) inside the Gardi Android/iOS app; the demo uses an edge app |
| Key service + server could collude to decrypt | Threshold FHE: an independent auditor (a university or privacy NGO) holds a second key share |
| Sponsorship feels like spam | One line per answer, tied to the station, never to the person |

## 6. The pitch in 20 seconds

> "At Hinjewadi rush hour you squeeze into a packed coach while the next one is half empty. Gardi
> tells you which coach has space without tracking you: your phone's report and the forecasting AI
> both stay encrypted, the server computes without seeing anything, and Gemini answers you in
> Marathi, Hindi or English. Riders use it free; employers, event organisers and local brands pay.
> A less crowded ride, without a surveillance system."
