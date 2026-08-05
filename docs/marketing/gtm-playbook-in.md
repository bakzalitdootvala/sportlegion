# GTM playbook — India

**Language:** English · [Русский](gtm-playbook-in.ru.md)

## Positioning for IN tenants

**Primary message**: "The first booking platform built for India and connected to the world. Cult.fit-class member experience, plus your members find your facility wherever they travel — and global members find you when they come to India."

**Differentiator vs Cult.fit (the IN incumbent)**: Cult.fit is a fitness *operator* (they run the gyms) plus a SaaS layer for partner gyms. SportLegion is **only** the SaaS layer — pure platform, no competitive vertical conflict with operator-tenants. Plus the global angle: travelling-Indian and incoming-foreigner use cases that Cult.fit doesn't address.

## ICP (Ideal Customer Profile)

- **Primary**: independent fitness chains (3-30 locations) in Tier-1 cities (Bangalore, Mumbai, Delhi-NCR, Hyderabad, Chennai, Pune)
- **Secondary**: yoga studio chains, especially urban premium-tier (Akshar, The Yoga Institute style)
- **Tertiary**: cricket academies, kabaddi training centres, badminton-court operators, 5/7-a-side football turf operators
- **Quaternary**: corporate wellness programs (large IT companies in Bangalore/Pune)

## Value proposition pillars

1. **Cult.fit-class member experience** — slot booking, freeze/pause memberships, referral codes, PT credits separate, waitlist, the works that Indian users expect
2. **UPI AutoPay native** — recurring payments through UPI, the dominant rail (~80% of digital transactions IN); no fighting card-payment friction
3. **WhatsApp-first communication** — booking confirmations, reminders, support, all through WhatsApp (where Indian users actually live)
4. **Hindi + English locale-correct** — not English-with-translations; native Hindi UX (Devanagari script, INR with lakh/crore grouping)
5. **DPDP-aware compliance** — designed for Significant Data Fiduciary classification per [ADR-0098](../adr/0098-dpdp-act-compliance-posture.md); audit-ready
6. **GST-aware invoicing** — proper CGST/SGST/IGST split, HSN/SAC codes, GSTR-5A monthly automation per [ADR-0102](../adr/0102-gst-oidar-compliance-india.md)
7. **AI assistant in Hindi/English** — Sarvam AI for Indic-language paths per [ADR-0101](../adr/0101-multi-region-llm-routing-sarvam.md); Claude/GPT for reasoning-heavy
8. **"Find your sport, anywhere"** — Indian-in-SF finds cricket, foreigner-in-Mumbai finds petanque; the global narrative as a feature

## Pricing positioning

- Per-location monthly subscription in INR
- **Monthly tiers sit under the ₹15k RBI AFA cap** per [ADR-0093](../adr/0093-india-payment-providers.md) — monthly billing is the default precisely because those debits clear without a per-charge OTP. Quarterly at Growth and above crosses the cap and authenticates each debit; see [pricing-strategy.md](pricing-strategy.md) for why that is accepted rather than designed around
- Annual prepay available as **one-time charge** (not auto-renewing) for under-cap-friendly UX
- **Quarterly subscription** option (Indian "sweet spot" pricing pattern)
- 14-day free trial standard
- Aggressive referral-credit model — referrals are culturally expected in IN; whether ours convert is the thing the first campaign measures, and we have no result to cite yet
- White-glove onboarding for chains > 3 locations including DLT registration walkthrough per [ADR-0095](../adr/0095-trai-dlt-sms-msg91.md)

## Channel strategy (acquisition)

- **Google Ads**: Hindi + English creative; keywords around "gym software India", "जिम सॉफ्टवेयर", "fitness booking app India"
- **Instagram + YouTube**: short-form fitness content, partnerships with Indian fitness creators (Ranveer Allahbadia / BeerBiceps style influencers)
- **WhatsApp Business marketing**: opt-in subscribers via Cult.fit-style booking journey
- **Industry presence**: India Fitness Expo, NIDM (National Institute of Design Management), gym-owner forums
- **Content marketing**: blog in English + Hindi on operator topics (membership pricing, WhatsApp marketing for gyms, GST for fitness businesses)
- **Direct sales** for chains > 5 locations; partner-channel sales via local CPaaS (Gupshup) co-marketing
- **Partnerships**: Razorpay (payment co-marketing), Strava IN (wearable integration), regional sport bodies (PKL, Hockey India)

## Compliance obligations

- DPDP Act compliance (May 2027 enforcement) — design-ready per [ADR-0098](../adr/0098-dpdp-act-compliance-posture.md)
- CERT-In 6h breach reporting per [ADR-0099](../adr/0099-multi-jurisdiction-breach-response.md)
- TRAI DLT for SMS per [ADR-0095](../adr/0095-trai-dlt-sms-msg91.md)
- RBI e-mandate ₹15k cap respected in pricing tier design
- GST/OIDAR registration from first IN B2C transaction per [ADR-0102](../adr/0102-gst-oidar-compliance-india.md)
- 18+ universal age gate per [ADR-0097](../adr/0097-universal-18-plus-age-gate.md) — eliminates DPDP children's-data complexity

## Key competitors

- **Cult.fit (Cure.fit)** — incumbent operator+SaaS; conflict if competing as operator (we don't); platform-only positioning differentiates
- **Fittr** — fitness-coaching app, less booking
- **Squats** — gym chain + SaaS, smaller scale
- **Local SaaS players**: Wodify, Glofox-India presence, Mindbody-India presence (all light footprint)
- **DIY / WhatsApp-based** — informal "WhatsApp + spreadsheet" booking. No figure is put on how widespread this is, because we have not measured it and no source we would stand behind has. Sizing it is the first job of the first real campaign, not something to assert in a playbook; the segment is named here because it is the one the product is aimed at, not because its share is known

## Differentiator messaging (Hindi creative)

> **जहाँ भी जाएँ, अपना खेल पाएँ।** SportLegion से अपना जिम चलाएँ, अपने मेम्बरों को कहीं भी कनेक्टेड रखें — चाहे वो बैंगलोर में हों, सैन फ्रांसिस्को में हों, या कहीं और। Cult.fit जैसा अनुभव, ग्लोबल पहुँच।

(Translation: "Find your sport wherever you go. Run your gym with SportLegion, keep your members connected anywhere — whether they're in Bangalore, San Francisco, or elsewhere. Cult.fit-class experience, global reach.")

## See also

- [channel-matrix.md](channel-matrix.md) — IN-specific channel details
- [pricing-strategy.md](pricing-strategy.md) — IN pricing in INR with ₹15k cap
- [brand-guidelines.md](brand-guidelines.md) — Hindi + English voice
