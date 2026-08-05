---
name: nodes.canned.grounding_fallback
version: 0.1.0
target_model: none
output_schema: sportlegion_ai.schemas.CannedResponse
last_eval_date: null
last_eval_score: null
linked_adrs: [ADR-0016, ADR-0050]
vars:
  - name: locale
    type: str
---

Canned response for grounding failures — retrieval returned no strong evidence and the Self-RAG critic gave up ([ADR-0050]). We tell the user honestly that we don't have precise info and offer the handoff path.

Static copy; no LLM call.

## Variants

### ru

У меня нет точной информации по этому вопросу. Хотите, чтобы я передал ваш запрос оператору? Или попробуйте сформулировать вопрос иначе — например, уточнив услугу или зал.

### en

I don't have precise information on that. Would you like me to forward your question to an operator? You can also try rephrasing — for example, specifying the service or gym.

### fr

Je n'ai pas d'information précise à ce sujet. Souhaitez-vous que je transmette votre question à un conseiller ? Vous pouvez aussi reformuler — par exemple, en précisant la prestation ou le centre de sport.

### de

Dazu habe ich keine genauen Informationen. Soll ich Ihre Frage an einen Mitarbeiter weiterleiten? Sie können sie auch umformulieren — zum Beispiel mit Angabe der Leistung oder des Studios.

### it

Non ho informazioni precise al riguardo. Vuole che inoltri la sua domanda a un operatore? Può anche riformularla — ad esempio specificando il servizio o la palestra.

### hi

मेरे पास इस बारे में सटीक जानकारी नहीं है। क्या मैं आपका प्रश्न किसी ऑपरेटर को भेज दूँ? या आप अपना सवाल दोबारा बता सकते हैं — जैसे सेवा या जिम का नाम बताकर।
