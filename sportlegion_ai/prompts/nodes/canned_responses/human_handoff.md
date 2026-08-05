---
name: nodes.canned.human_handoff
version: 0.1.0
target_model: none
output_schema: sportlegion_ai.schemas.CannedResponse
last_eval_date: null
last_eval_score: null
linked_adrs: [ADR-0028, ADR-0053]
vars:
  - name: locale
    type: str
  - name: expected_response_time_minutes
    type: int | None
---

Canned response for human-handoff trigger ([ADR-0053]). A human operator has been queued; the user gets an honest expectation.

Static copy; no LLM call. `{expected_response_time_minutes}` is interpolated from the handoff queue state.

## Variants

### ru

Я передал ваш вопрос оператору. {expected_response_time_minutes}-минутное ожидание — обычное время ответа в рабочие часы. Вы получите сообщение здесь же, как только освободится специалист.

### en

I've forwarded your question to an operator. Expected response time: about {expected_response_time_minutes} minutes during business hours. You'll get a reply here as soon as someone is free.

### fr

J'ai transmis votre question à un conseiller. Temps de réponse estimé : environ {expected_response_time_minutes} minutes pendant les heures d'ouverture. Vous recevrez une réponse ici dès qu'un membre de l'équipe est disponible.

### de

Ich habe Ihre Frage an einen Mitarbeiter weitergeleitet. Voraussichtliche Antwortzeit: etwa {expected_response_time_minutes} Minuten während der Geschäftszeiten. Sie erhalten die Antwort hier, sobald jemand verfügbar ist.

### it

Ho inoltrato la sua domanda a un operatore. Tempo di risposta previsto: circa {expected_response_time_minutes} minuti durante l'orario di lavoro. Riceverà una risposta qui non appena qualcuno sarà disponibile.

### hi

मैंने आपका प्रश्न एक ऑपरेटर को भेज दिया है। कार्य समय के दौरान अनुमानित जवाब का समय लगभग {expected_response_time_minutes} मिनट है। जैसे ही कोई उपलब्ध होगा, आपको यहीं उत्तर मिलेगा।
