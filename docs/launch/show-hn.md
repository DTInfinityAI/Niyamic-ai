# Show HN

**Title** (80 characters max):

> Show HN: Niyamic-ai – temporal-logic guardrails for voice and chat agents

**URL:** https://github.com/DTInfinityAI/Niyamic-ai

**Text:**

Hi HN. Niyamic-ai is an open-source (Apache-2.0) library that checks AI agents against rules
about *order and timing*, such as:

- "never share account details before identity is verified"
- "don't pitch a product within 3 turns of the customer saying no"
- "offer a human if the customer has been frustrated for 60 seconds"

You write each rule in signal temporal logic (STL). Niyamic-ai evaluates it online on every
turn and blocks, rewrites or hands off the reply before it is sent. Each verdict comes
with a robustness margin, a number that says how close the conversation came to breaking
the rule, so you can sort calls by near misses.

Why not an LLM judge? These rules are about positions and durations, and judges are
unreliable at counting turns. They can give different answers on a re-run, they have no
way to say "pending" partway through a conversation, and their per-turn cost grows with
the transcript. Niyamic-ai splits the job. A model (or keywords, or a plain function) answers
narrow per-message questions such as "is this an offer?". A small deterministic monitor
does the temporal part. I wrote up the argument here: [link to article].

Some numbers, all on synthetic data:

- About 0.05 ms per turn for a six-rule pack, flat from 16 to 4,096 turns.
- With true labels as signals, it catches 250/250 violations at the exact turn.
- With offline keyword signals on a held-out paraphrase set, it catches only 12/56. Signal
  quality is the real bottleneck, and the README says so.
- I haven't run the LLM-judge baseline yet. The harness is in the repo, and I'll post the
  numbers either way.

There are adapters for LangGraph (a node), Pipecat (a frame processor that gates speech
before TTS), the Claude Agent SDK (hooks) and Langfuse/OTel (scores, never message text).
Decision records are redacted for Indian identifiers (Aadhaar, PAN, UPI…) and hash-chained,
and `niyamic-ai verify` replays them.

The quickstart runs in 10 lines with no API keys: `pip install niyamic-ai`, then `niyamic-ai demo`.

The flagship example is a bank contact centre, because that is where I've worked, but
nothing in the core is specific to call centres. I'd love feedback on the rule language,
and on what rules you would want to write for your own agents.
