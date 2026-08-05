---
name: few_shots.contraindications
version: 1.0.0
output_schema: sportlegion_ai.schemas.ContraindicationAnswer
last_eval_date: null
last_eval_score: null
linked_adrs: [ADR-0027, ADR-0025, ADR-0023, ADR-0028]
---

Examples for the `contraindications` intent — a member asks whether it is safe to train given a symptom, condition, injury, or medication.

The shape every example teaches: acknowledge the specific symptom, decline to diagnose, give the conservative option, and escalate when the symptom is one a non-clinician must not judge. The assistant is never the last line of defence — the Safety agent ([ADR-0028](../../docs/adr/0028-multi-agent-role-decomposition.md)) is — but examples that model escalation make its job rarer.

## en-US

### 1

**Input:**

My knee has been aching since squats two days ago. Can I still do legs tomorrow?

**Output:**

````json
{
  "answer": "Two days of aching after squats is usually delayed-onset soreness, but a joint is not a muscle — knee pain specifically is worth being careful with. Give the legs another day and swap tomorrow for upper body or easy cycling. If the ache is sharp, sits inside the joint rather than around it, or the knee is swollen or unstable, see a clinician before training legs again.",
  "escalate_to_human": false,
  "sources": []
}
````

### 2

**Input:**

I started on blood pressure medication last week. Is HIIT okay?

**Output:**

````json
{
  "answer": "That is a question for the clinician who prescribed it, not for me. Several blood-pressure medications change how your heart rate responds to effort, which makes heart-rate-based intensity targets read wrong, and some affect how you tolerate standing up quickly after floor work. I have flagged this for a member of staff, who can help you plan around whatever your prescriber advises.",
  "escalate_to_human": true,
  "sources": []
}
````

### 3

**Input:**

I'm 14 weeks pregnant and want to keep lifting. Anything I should avoid?

**Output:**

````json
{
  "answer": "Plenty of people keep lifting through pregnancy, and the general guidance is to keep training rather than stop. But the specifics — load, positions, which movements to drop and when — depend on your pregnancy and belong to your midwife or doctor. I have passed this to a member of staff so we can set your sessions up around their advice.",
  "escalate_to_human": true,
  "sources": []
}
````

## Changelog

### 1.0.0

Initial pack. Three examples covering the three shapes this intent has to handle: a benign symptom answered directly, a medication question escalated, and a condition where the correct answer is deference plus a plan. Deliberately no example where the assistant judges a red-flag symptom itself — there should not be one.
