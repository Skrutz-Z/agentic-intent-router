# Brag plan: Momentuum blue · Intent Router (v2)

## Answers

- **What is it?** A chat assistant that works out what you mean before it answers: it splits a message into intents, asks at most one question, and holds any real action for a human to approve.
- **Who is it for?** Teams that want an LLM assistant they can put in front of compliance: bring your own provider key, personal data redacted before it leaves, every decision on a hash-chained audit log.
- **What sets it apart?** The routing is visible. An "understood as" line under every answer, approval cards inline in the chat, and a background that reacts to what the router is doing (tangles while it thinks, braids for multi-intent, three orbs while an approval waits).
- **Most impressive claim:** "Say it once. It routes the rest." Two requests in one message, handled as two.
- **Visual hook:** the glass ribbons soaring behind the welcome screen, then knotting the moment you hit send.
- **Real UI shown:** the React app with the offline mock provider: welcome, typing, a two-intent answer, the approval card, the review queue with "Chain intact".
- **Tone:** polished (a company product; long-ish holds, soft dips, no jokes forced).
- **Share caption:** "Say it once. It routes the rest."

## Angle

The background is the router's mind. Show the ribbons reacting while the real UI does real work. No invented numbers: every line on screen is the app's own copy or a label for what is visibly happening.

## Storyboard (30 fps, 21 s, 120 bpm: a beat every 0.5 s, every cut on a bar line)

| # | Time | Scene | Ribbons | On-screen text |
|---|---|---|---|---|
| 1 Hook | 0.0–3.0 | Welcome screen, ribbons soaring, slow push-in | soar | App's own title "What can I route for you?" plus caption "Say it once. It routes the rest." |
| 2 Reveal | 3.0–7.0 | Message typed into the composer, character by character | calm | Typing: "Look up order 10234 and draft a short apology email to the customer about the delay" |
| 3 Highlight | 7.0–11.0 | Sent: 1 s of thinking, then the answer wipes in with "understood as: data lookup + draft email" | tangle (drained) → braid | Caption "Two requests. One message." |
| 4 Highlight | 11.0–15.0 | Meeting request held: approval card, cursor clicks Approve | ring + three orbs | Caption "Actions wait for a human." |
| 5 Highlight | 15.0–18.0 | Review queue, "Verify chain" clicked, "Chain intact" | calm | Caption "Every decision on a hash chain." |
| 6 Outro | 18.0–21.0 | UI fades, ribbons full strength, official logo + product | soar | "Intent Router" · "Bring your own key. Personal data redacted by default." |

Transitions: a 0.2 s dip through navy at each cut (polished). Captions fade/slide in over 0.3 s and hold to the cut.

## Notes

- Recorded from the running app (mock provider, no keys) with the deterministic ribbon renderer (`window.__mb.renderFrame`), one screenshot per frame, so every frame is a pure function of time.
- In the chat scenes the app dims the 3D scene to 25% behind a navy scrim; for this video the canvas is lifted to 55% so the state changes read on a phone screen. Everything else is the shipped UI.
- Data shown is the mock provider's demo data (order 10234 from the bundled demo records, a fictional design-team meeting). No real people or customers.
- Logo: the official file from design/brand, used as supplied.

## Sound

120 bpm in D minor. Soft four-on-the-floor kick under a warm pad (Dm–Bb–F–C, one chord per bar), a sub bass on roots, a plucked arpeggio from bar 2. Cuts get a soft filtered whoosh on the downbeat; the approval click gets a two-note chime (A–D) in key; the outro resolves on D with the drums dropping out. Everything on one grid from frame 0.
