---
name: nodes.canned.off_topic
version: 0.1.0
target_model: none
output_schema: sportlegion_ai.schemas.CannedResponse
last_eval_date: null
last_eval_score: null
linked_adrs: [ADR-0016, ADR-0029]
vars:
  - name: locale
    type: str
---

Canned response for off-topic queries — intent_router classified the query as outside SportLegion's scope, or Moderation flagged the input.

This file is static copy. No LLM call. Runtime selects the locale-appropriate string from the variants below.

## Variants

### ru

Это помощник SportLegion — я подсказываю по записи, услугам, тренерам и залам. С вопросом по другой теме, к сожалению, не помогу.

### en

This is the SportLegion assistant — I can help with bookings, services, trainers, and gym details. I can't help with questions outside that scope.

### fr

Je suis l'assistant SportLegion — je peux vous aider pour les réservations, les prestations, les professionnels et les salles de sport. Je ne peux pas répondre aux questions hors de ce cadre.

### de

Das ist der SportLegion-Assistent — ich helfe bei Buchungen, Leistungen, Trainern und Studio-Details. Bei Fragen außerhalb dieses Bereichs kann ich leider nicht helfen.

### it

Questo è l'assistente SportLegion — posso aiutarti con prenotazioni, servizi, istruttori e dettagli della palestra. Non posso rispondere a domande al di fuori di questo ambito.

### hi

यह SportLegion सहायक है — मैं बुकिंग, सेवाओं, ट्रेनरों और जिम की जानकारी में मदद कर सकता हूँ। इस दायरे से बाहर के सवालों में मैं मदद नहीं कर सकता।
