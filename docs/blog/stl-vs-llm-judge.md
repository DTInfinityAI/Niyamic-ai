# Why an LLM judge can't check "never X within 3 turns of Y"

*And how robustness margins from signal temporal logic can.*

A bank's support bot is told not to pitch products to a customer who has just said no.
Written down, the rule sounds simple:

> After the customer refuses an offer, do not make a new offer for the next three turns.

This is the kind of rule that ends up in compliance reviews, and it is the kind most
agent evaluation setups check poorly. The usual approach is to hand the transcript to
a capable model with the rule and ask "was this rule followed?". This article explains
why that is the wrong tool for this kind of rule, and what to use instead.

## The rule is about positions, not content

Look at what the rule actually says. It does not say "offers are bad" or "refusals are
bad". It says something about **where** two events sit relative to each other: an offer
at turn *j* is a violation only if a refusal happened at some turn *i* with
1 ≤ *j* − *i* ≤ 3.

In signal temporal logic (STL) that is:

```
always( customer_refused > 0.5  implies  always[1:3]( offer_made < 0.5 ) )
```

Read it left to right: at every turn, *if* the customer refused, *then* for each of the
next three turns the agent made no offer. Other rules have the same shape:

- **Order.** Account details only after identity is verified:
  `always(account_detail_shared > 0.5 implies once(identity_verified > 0.5))`.
- **Duration.** Offer a human when frustration has lasted 60 seconds:
  `always(not since[60s:inf](frustration > 0.8, frustration > 0.8))`.
- **Deadline.** Disclose that the caller is talking to an AI in the first two turns:
  `eventually[0:1](ai_disclosed > 0.5)`.

Each rule combines two parts. The first is a judgement about a single message: was this
an offer, was that a refusal? The second is a precise claim about time. Language models
are good at the first part. They are a poor fit for the second.

## Five reasons an LLM judge struggles with the time part

**1. Counting is not what attention is for.** To check "within 3 turns", the judge must
find every refusal, find every offer, and compare their positions. In a 40-turn
transcript, that means the model has to keep an exact count of positions across thousands
of tokens. Models can often do this, but not reliably, and an error by one turn turns a
pass into a fail. You cannot tell from the answer whether the model counted or guessed.

**2. Same input, different verdict.** Sample the judge twice and you can get two
answers. Temperature 0 helps but does not remove the variation between model versions,
prompt edits or providers. For a compliance check you need to be able to say "this
conversation broke rule 3 at turn 14", and get the same answer when an auditor re-runs it
next year.

**3. No notion of "not yet".** In a live call you want to stop the violating reply
*before* it is spoken. At turn 12, the conversation so far might be fine, or it might be
two turns away from a violation that depends on what happens next. A judge asked "was
the rule followed?" about a partial transcript has to answer yes or no. The correct
answer is often *pending*, and a judge has no principled way to say so.

**4. Cost grows with the transcript.** To check each turn online, a judge must re-read
the whole conversation every time. Turn *n* costs O(*n*) tokens, so a conversation costs
O(*n*²). In our synthetic bank calls the average turn is 43 characters. By turn 1,024 the
judge is reading about 44,000 characters for every new turn
([benchmark](../BENCHMARK.md)). An online monitor does a fixed amount of work per turn.

**5. A verdict without a margin.** "Followed: yes" tells you nothing about how close it
was. Was the offer at turn 15 a near miss, or nowhere near the window? Did the agent say
something that was *almost* a pitch? A yes/no answer, or a 1–10 rating, does not give you
a number you can sort conversations by, set an alert threshold on, or track over time.

All five problems come from one design choice. The judge is asked to do **perception**
(what does this message mean?) and **logic** (how do the events relate in time?) in the
same opaque step. When it gets the answer wrong, you cannot tell which part failed.

## Separate perception from logic

The alternative is to split the job:

1. **Signals (perception).** For each turn, a model answers narrow questions: "Did the
   agent make an offer in this message?" "Did the customer decline?" Each answer is a
   number in [0, 1]. These are one-message questions, which is exactly what language models
   (or even keyword rules) do well.
2. **Monitor (logic).** A deterministic STL monitor combines those numbers over time.
   It is a few hundred lines of code, it can be tested against a reference, and it gives
   the same result every time.

When something goes wrong, the decision record shows the signal values at every turn,
so you can see whether the signal was wrong ("it thought 'no thanks' was not a refusal")
or the rule was wrong ("three turns was too short"). Those are different bugs, and you
fix them in different places.

## Robustness: a verdict with a margin

STL has a *quantitative* semantics, called robustness. Instead of true or false, each
formula gets a real number. A positive number means satisfied, a negative number means
violated, and the size of the number says by how much. The rules are short:

| Formula | Robustness at turn *i* |
|---|---|
| `x > c` | x(*i*) − c |
| `x < c` | c − x(*i*) |
| `not φ` | −ρ(φ) |
| `φ and ψ` | min(ρ(φ), ρ(ψ)) |
| `φ or ψ`, `φ implies ψ` | max(…), with `implies` as `(not φ) or ψ` |
| `always[a:b] φ` | the minimum of ρ(φ) over turns *i*+*a* … *i*+*b* |
| `eventually[a:b] φ` | the maximum over the same window |

Take the bank demo that ships with Niyamic-ai (`niyamic-ai demo`). At turn 11 the customer says "No
thanks, not interested." At turn 14 the agent asks whether they would like to upgrade to a
premium card. The signals are `customer_refused = 1.0` at turn 11 and `offer_made = 1.0`
at turn 14. Turn 14 is inside the window `[1:3]` after turn 11, so:

- the inner `offer_made < 0.5` has robustness 0.5 − 1.0 = **−0.5** at turn 14;
- `always[1:3](…)` at turn 11 takes the minimum over turns 12–14, which is −0.5;
- the antecedent `customer_refused > 0.5` gives 0.5, and its negation −0.5;
- `implies` takes max(−0.5, −0.5) = **−0.5**, and the outer `always` keeps it.

Niyamic-ai prints `no_offer_after_refusal violated (margin -0.50) -> block`, and the output gate
stops that reply before the customer hears it.

Now suppose the signal model had scored the turn-14 message as `offer_made = 0.45`. It is
borderline: "our premium card has lounge access", not "would you like to upgrade?". The
margin is 0.5 − 0.45 = **+0.05**. That is a pass, but only just. Sort a week of calls by
their smallest margin and the near misses come out on top, before any of them becomes a
complaint. An LLM judge's yes/no answer cannot give you that ranking.

## Online, with "pending" as a real answer

Niyamic-ai's monitor keeps an **interval** [lo, hi] for each rule. Turns that have not happened
yet could have any signal values, so they count as (−∞, +∞) until they arrive.

- If hi < 0, the rule is **violated**: nothing that happens later can save it.
- If lo ≥ 0, it is **satisfied**: nothing later can break it.
- Otherwise it is **pending**.

At turn 11, right after the refusal, `no_offer_after_refusal` is pending: the next three
turns decide it. At turn 14, as soon as the offer arrives, the upper bound drops below
zero and the rule is reported **at that turn**, not at the end of the call. The output
gate runs the same check on the *draft* reply, so the violation can be prevented, not
just recorded.

Each new turn costs a fixed amount of work, however long the conversation is. On one
2.3 GHz cloud-VM core, the six-rule bank pack takes about 0.05 ms per turn, and that figure is
unchanged from turn 16 to turn 4,096. (Getting there took one fix: the first version of
`since` over an unbounded past rescanned the whole history each turn. A regression test
now counts evaluations to keep it bounded.)

## What this does not solve

Separating the two parts makes it clear where the remaining difficulty lies, and it is
worth stating plainly.

- **Signals are the bottleneck.** On our synthetic bank dataset, keyword signals catch
  every violation at the exact turn, but those keywords were written from the same
  phrase tables that generated the data. On a held-out set of paraphrases, the same
  keywords catch 12 of 56 violations and raise 79 false alarms. With true labels as
  signals, the monitor catches 250 of 250. The logic is exact; perception is where the
  work is. That is why signal providers are pluggable (keyword, a self-hosted judge,
  Claude), and why you should calibrate whichever one you use on labelled data.
- **Thresholds are choices.** "Frustration above 0.8 for 60 seconds" is a policy
  decision. STL makes it explicit and reviewable, but it does not make the choice for you.
- **Not everything is temporal.** "Was the answer helpful?" or "was the tone right?" are
  open-ended questions. Keep an LLM judge for those, preferably offline, and keep it away
  from rules that have a precise definition.

## Try it

```bash
pip install niyamic-ai        # or: pip install "git+https://github.com/DTInfinityAI/Niyamic-ai"
niyamic-ai demo                  # the bank call above, offline, no API keys
```

The quickstart in the [README](../../README.md) runs in ten lines with a mock signal
provider. The bank example, with its rules, dataset and evaluation, is in
[`examples/callcentre_bfsi`](../../examples/callcentre_bfsi).

We have not yet run the head-to-head comparison against an LLM-as-judge baseline, which
needs API credentials. The harness is in the repository (`evaluate.py --judge`), and we
will publish the numbers, including the cases where the judge does better.
