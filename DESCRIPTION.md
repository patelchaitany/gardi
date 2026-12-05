# Gardi (गर्दी): which coach has space, without tracking anyone

*Encrypted crowd forecasting for Pune Metro Pink Line riders, guided by Gemini.*

**Live:** https://how2me.me/gardi/ · **Code:** https://github.com/patelchaitany/gardi · **Demo:** [docs/gardi_demo.mp4](docs/gardi_demo.mp4)

At Hinjewadi rush hour, riders squeeze into a packed coach while the next is half empty.
Finding space usually means tracking everyone.

Each rider's phone encrypts its station, coach and direction with fully homomorphic encryption
(CKKS). An untrusted server adds the encrypted reports and runs an encrypted forecast model.
It holds no secret key, so it never sees a rider or the model.
Gardi's key service decrypts only the totals and hides any coach with fewer than three reports.
Forecasting 500 riders takes under a second on a CPU.

Gemini works only on those privacy-safe totals, and only for riders:

- **Board the right coach:** pick From and To; Gemini adds a tip for that trip.
- **Ask by voice or text** in Marathi, Hindi or English. Gemini knows the From and To you
  picked, so "which coach should I take?" needs no station names. The answer is spoken back.
- **Plan my day:** list your trips and needs ("must reach Hinjewadi by 9:00"); Gemini picks each
  train and coach around the IT shift change and stadium events.
- **Event posters:** Gemini reads a poster photo and adds the expected crowd to the forecast.

Gardi is a rider app; it never advises the Metro authority. Riders use it free; employers and
event organisers pay for comfortable journeys without tracking anyone.
