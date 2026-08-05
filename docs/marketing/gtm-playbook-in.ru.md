# GTM playbook — India

**Язык:** [English](gtm-playbook-in.md) · Русский

## Positioning для IN tenants

**Primary message**: "Первая booking platform built для India и connected to the world. Cult.fit-class member experience, plus your members find your facility wherever they travel — and global members find you when they come to India."

**Differentiator vs Cult.fit (IN incumbent)**: Cult.fit — это fitness *operator* (они run gyms) plus SaaS layer для partner gyms. SportLegion — **только** SaaS layer — pure platform, без competitive vertical conflict с operator-tenants. Plus global angle: travelling-Indian и incoming-foreigner use cases которые Cult.fit не addresses.

## ICP (Ideal Customer Profile)

- **Primary**: independent fitness chains (3-30 locations) в Tier-1 городах (Бангалор, Мумбаи, Дели-NCR, Хайдерабад, Ченнаи, Пуна)
- **Secondary**: yoga studio chains, особенно urban premium-tier (Akshar, The Yoga Institute style)
- **Tertiary**: cricket academies, kabaddi training centres, badminton-court operators, 5/7-a-side football turf operators
- **Quaternary**: corporate wellness programs (большие IT компании в Бангалоре/Пуне)

## Value proposition pillars

1. **Cult.fit-class member experience** — slot booking, freeze/pause memberships, referral codes, PT credits separate, waitlist, всё что Indian users expect
2. **UPI AutoPay native** — recurring payments через UPI, dominant rail (~80% digital transactions IN); без fighting card-payment friction
3. **WhatsApp-first communication** — booking confirmations, reminders, support, всё через WhatsApp (где Indian users actually live)
4. **Hindi + English locale-correct** — не English-with-translations; native Hindi UX (Devanagari script, INR с lakh/crore grouping)
5. **DPDP-aware compliance** — designed для Significant Data Fiduciary classification по [ADR-0098](../adr/0098-dpdp-act-compliance-posture.md); audit-ready
6. **GST-aware invoicing** — proper CGST/SGST/IGST split, HSN/SAC codes, GSTR-5A monthly automation по [ADR-0102](../adr/0102-gst-oidar-compliance-india.md)
7. **AI assistant в Hindi/English** — Sarvam AI для Indic-language paths по [ADR-0101](../adr/0101-multi-region-llm-routing-sarvam.md); Claude/GPT для reasoning-heavy
8. **"Find your sport, anywhere"** — Indian-in-SF находит крикет, foreigner-in-Mumbai находит petanque; global narrative как feature

## Pricing positioning

- Per-location monthly subscription в INR
- **Месячные тарифы сидят под ₹15k RBI AFA cap** по [ADR-0093](../adr/0093-india-payment-providers.md) — monthly billing стоит по умолчанию именно потому, что эти списания проходят без per-charge OTP. Quarterly на Growth и выше пробивает кап и аутентифицирует каждое списание; почему это принято, а не обойдено — в [pricing-strategy.ru.md](pricing-strategy.ru.md)
- Annual prepay available как **one-time charge** (не auto-renewing) для under-cap-friendly UX
- **Quarterly subscription** option (Indian "sweet spot" pricing pattern)
- 14-day free trial standard
- Aggressive referral-credit model — рефералы в IN культурно ожидаемы; конвертят ли наши, это то, что измеряет первая кампания, и результата, на который можно сослаться, у нас пока нет
- White-glove onboarding для chains > 3 locations включая DLT registration walkthrough по [ADR-0095](../adr/0095-trai-dlt-sms-msg91.md)

## Channel strategy (acquisition)

- **Google Ads**: Hindi + English creative; keywords around "gym software India", "जिम सॉफ्टवेयर", "fitness booking app India"
- **Instagram + YouTube**: short-form fitness content, partnerships с Indian fitness creators (Ranveer Allahbadia / BeerBiceps style influencers)
- **WhatsApp Business marketing**: opt-in subscribers через Cult.fit-style booking journey
- **Industry presence**: India Fitness Expo, NIDM (National Institute of Design Management), gym-owner forums
- **Content marketing**: blog в English + Hindi на operator topics (membership pricing, WhatsApp marketing для gyms, GST для fitness businesses)
- **Direct sales** для chains > 5 locations; partner-channel sales через local CPaaS (Gupshup) co-marketing
- **Partnerships**: Razorpay (payment co-marketing), Strava IN (wearable integration), regional sport bodies (PKL, Hockey India)

## Compliance obligations

- DPDP Act compliance (May 2027 enforcement) — design-ready по [ADR-0098](../adr/0098-dpdp-act-compliance-posture.md)
- CERT-In 6h breach reporting по [ADR-0099](../adr/0099-multi-jurisdiction-breach-response.md)
- TRAI DLT для SMS по [ADR-0095](../adr/0095-trai-dlt-sms-msg91.md)
- RBI e-mandate ₹15k cap respected в pricing tier design
- GST/OIDAR registration from first IN B2C transaction по [ADR-0102](../adr/0102-gst-oidar-compliance-india.md)
- 18+ universal age gate по [ADR-0097](../adr/0097-universal-18-plus-age-gate.md) — eliminates DPDP children's-data complexity

## Key competitors

- **Cult.fit (Cure.fit)** — incumbent operator+SaaS; conflict если competing as operator (мы не); platform-only positioning differentiates
- **Fittr** — fitness-coaching app, less booking
- **Squats** — gym chain + SaaS, smaller scale
- **Local SaaS players**: Wodify, Glofox-India presence, Mindbody-India presence (all light footprint)
- **DIY / WhatsApp-based** — informal "WhatsApp + spreadsheet" booking. Долю не называем: мы её не измеряли, и источника, за который готовы отвечать, у нас нет. Оценить размер — задача первой реальной кампании, а не строчка в плейбуке; сегмент назван потому, что продукт целится в него, а не потому, что его доля известна

## Differentiator messaging (Hindi creative)

> **जहाँ भी जाएँ, अपना खेल पाएँ।** SportLegion से अपना जिम चलाएँ, अपने मेम्बरों को कहीं भी कनेक्टेड रखें — चाहे वो बैंगलोर में हों, सैन फ्रांसिस्को में हों, या कहीं और। Cult.fit जैसा अनुभव, ग्लोबल पहुँच।

(Translation: "Find your sport wherever you go. Run your gym с SportLegion, keep your members connected anywhere — whether they're in Bangalore, San Francisco, or elsewhere. Cult.fit-class experience, global reach.")

## См. также

- [channel-matrix.ru.md](channel-matrix.ru.md) — IN-specific channel details
- [pricing-strategy.ru.md](pricing-strategy.ru.md) — IN pricing in INR с ₹15k cap
- [brand-guidelines.ru.md](brand-guidelines.ru.md) — Hindi + English voice
