# Reddit

## r/LocalLLaMA

**Title:** Niyamic-ai: temporal guardrails for agents ("never X within 3 turns of Y"), works with local models as the signal provider

**Body:**

I've been building an open-source (Apache-2.0) library for a class of agent rule that
LLM-as-judge handles poorly: rules about *order and timing*. Examples are "don't share
account details before identity is verified", "no upsell within 3 turns of a refusal" and
"hand off if frustration lasts 60s".

How it works:
- **Signals**: a model answers per-message questions ("is this an offer?") with a number
  in [0, 1].
- **Monitor**: a deterministic signal temporal logic (STL) monitor checks the rules online,
  in about 0.05 ms per turn. It gives a margin for how close each rule came to failing,
  and it can block a draft reply before it's sent.

Why this sub might care: the signal provider is pluggable. Out of the box it supports
keywords (offline), any Python function, Claude, and a self-hosted judge endpoint
(OpenJev contract: `GET /v1/info`, `POST /v1/judge`). The OpenJev provider only accepts
MIT- or Apache-2.0-licensed builds and refuses CC BY-NC weights. You can put a small
local model behind that endpoint. The rules don't change when you swap models, so it's
also a clean way to compare local models on a task that matters.

Honest numbers on synthetic data: the logic is exact (250/250 violations caught with true
labels). Keyword signals collapse on paraphrases (12/56), so the open question is which
small local model makes the best signal provider. I'd love results if anyone tries one.

Repo: https://github.com/DTInfinityAI/Niyamic-ai · Write-up: [link]

## r/MachineLearning

**Title:** [P] Niyamic-ai: online STL monitoring with robustness margins for conversational agents

**Body:**

Niyamic-ai applies signal temporal logic to dialogue. Each turn yields signals in [0, 1], which
come from a model, keywords or labels. Rules are STL formulas over turn-indexed or
time-indexed windows (`always`, `eventually`, `once`, `historically`, `until`, `since`,
`prev`).

The monitor is online and interval-based. Unknown future turns are treated as
(−∞, +∞). Each rule is reported as satisfied (lo ≥ 0), violated (hi < 0) or pending,
which gives earliest-turn detection and lets the monitor gate draft replies.
Quantitative semantics give a robustness margin per rule.

Implementation notes:
- Property tests (hypothesis) check the monitor against a reference offline robustness
  implementation.
- Per-turn cost is constant in conversation length. An early bug made unbounded `since`
  O(n) per turn; an exact early-exit fixed it, and a regression test counts evaluations.
- Decision records are hash-chained and can be replayed to re-derive every verdict.

Evaluation (synthetic BFSI calls in English, Hinglish and Kannada-English): oracle signals
give 250/250 violations caught at the exact turn. Keyword signals score 194/194 on the
in-distribution split but 12/56 with 79 false alarms on a paraphrase split, which puts the
error in perception, not in the temporal logic. The LLM-as-judge baseline (whole
transcript and per-turn) is implemented but not yet run; I'll update the post.

The write-up argues that judges conflate perception with temporal reasoning: [link].
Feedback welcome, especially pointers to related work on runtime verification for LLM
agents.

Code (Apache-2.0): https://github.com/DTInfinityAI/Niyamic-ai
