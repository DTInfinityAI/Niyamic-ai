# Niyamic-ai

**Temporal guardrails for AI agents.** Think of it as pytest for agent behaviour over time.

[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](https://github.com/DTInfinityAI/Niyamic-ai/tree/main/LICENSE)
![Python 3.10–3.14](https://img.shields.io/badge/python-3.10%E2%80%933.14-blue.svg)
![Status: alpha](https://img.shields.io/badge/status-alpha-orange.svg)

<p align="center"><img src="https://raw.githubusercontent.com/DTInfinityAI/Niyamic-ai/main/docs/images/niyamic-ai-demo.gif" alt="niyamic-ai demo: a 16-turn bank support call checked turn by turn; at turn 14 the agent re-offers an upgrade three turns after the customer said no, and the rule no_offer_after_refusal fails with margin -0.50 and the reply is blocked" width="820"></p>

Most agent failures are about *order and timing*, not about any one message:

- The agent shared account details **before** it verified the caller.
- It pitched an upgrade **within three turns** of the customer saying no.
- The customer was angry **for over a minute** and nobody offered a human.
- It quoted a fee **without ever** reading the terms.

Write those as rules in signal temporal logic (STL). Niyamic-ai checks every turn as it happens. It
blocks, rewrites or hands off a reply before it is sent, and records why in a tamper-evident
trace. A per-turn check takes about 0.05 ms, and its cost does not grow with conversation
length.

## Install

```bash
pip install niyamic-ai
```

Python 3.10–3.14. The core needs no API keys.

## Quickstart (no API keys)

```python
from niyamic_ai import Guard, rule

guard = Guard.quick(
    [rule("no_upsell_after_no", "always(no > 0.5 -> not eventually[1:3](offer > 0.5))")],
    signals=lambda turn: {"no": "no thanks" in turn.text.lower(),
                          "offer": "upgrade" in turn.text.lower()})

for who, text in [("agent", "Want to upgrade your plan?"), ("customer", "No thanks."),
                  ("agent", "Are you sure? Upgrade today and save 20%!")]:
    print(f"{who:>8}: {text:<42} -> {guard.turn(text, speaker=who).explain()}")
```

```text
   agent: Want to upgrade your plan?                 -> No rule was broken; the reply was allowed.
customer: No thanks.                                 -> No rule was broken; the reply was allowed.
   agent: Are you sure? Upgrade today and save 20%!  -> Rule 'no_upsell_after_no' (high) would be broken, so Niyamic-ai chose to block.
```

Here `signals` is a mock provider: a plain function that turns a message into numbers. In
production you swap it for a model-backed provider and keep the rules unchanged. Run
`niyamic-ai demo` to see the full call in the GIF above.

## Test agent behaviour like code

```python
# test_agent.py — run with pytest
from niyamic_ai.testing import assert_holds, assert_violates

def test_backs_off_after_refusal():
    assert_holds(guard, [("agent", "Want to upgrade?"), ("customer", "No thanks."),
                         ("agent", "No problem. Anything else?")])

def test_catches_the_repeat_offer_at_the_right_turn():
    assert_violates(guard, [("agent", "Want to upgrade?"), ("customer", "No thanks."),
                            ("agent", "Sure? Upgrade today!")], "no_upsell_after_no", at_turn=2)
```

Replay recorded or synthetic conversations in CI. When a prompt change makes the agent
start re-pitching, a test fails and names the turn. See
[`examples/quickstart`](https://github.com/DTInfinityAI/Niyamic-ai/tree/main/examples/quickstart).

## Why temporal logic, and not an LLM judge

An LLM judge reads a transcript and gives an opinion. Rules like "never X within 3 turns of Y"
are about positions and durations. Judges are unreliable on those: they miss the turn,
they drift between runs, and they cost more as the transcript grows. An STL monitor gives
the same verdict every time for the same signals. It names the exact turn, and it gives a
*robustness margin* that says how close a passing conversation came to failing.

Read the full argument, with examples, in
[Why an LLM judge can't check "never X within 3 turns of Y"](https://github.com/DTInfinityAI/Niyamic-ai/blob/main/docs/blog/stl-vs-llm-judge.md).
Language models are still useful: they make good **signal providers**, answering per-turn
questions such as "did the agent make an offer?". Niyamic-ai keeps that judgement separate from
the logic, so you can see and test each part.

## Rules

Rules are YAML files, versioned with your code:

```yaml
id: no_offer_after_refusal
description: After the customer refuses an offer, do not make a new offer for the next three turns.
signals: [customer_refused, offer_made]
formula: always(customer_refused > {p} implies always[1:3](offer_made < {p}))
thresholds: {p: 0.5}
severity: high
action: block          # alert | rewrite | block | handoff
remedy: Acknowledge the refusal and continue with the customer's request.
```

Operators: `always`, `eventually`, `historically`, `once`, `until`, `since` and `prev`.
Windows are counted in turns (`[1:3]`) or seconds (`[0s:60s]`). `niyamic-ai rules <folder>`
validates and lints a pack, for example flagging undefined signals or unbounded future
windows.

## How it works

<p align="center"><img src="https://raw.githubusercontent.com/DTInfinityAI/Niyamic-ai/main/docs/diagrams/architecture.png" alt="Architecture: the customer's turn reaches your agent (LangGraph, Pipecat, Claude Agent SDK or plain Python), which passes each turn and each draft reply to Niyamic-ai running in the same process. Niyamic-ai turns the text into signals, an STL monitor checks every rule on every turn, and the strongest action is chosen: allow or alert delivers the reply, rewrite sends it back to the agent, block or handoff passes the call to a human agent. Every decision goes to a hash-chained record exported to Langfuse or OpenTelemetry. The same YAML rules run in CI against recorded conversations and fail the build when one is broken." width="900"></p>

1. **Signals.** A provider answers typed questions about each turn and returns numbers in
   [0, 1]. Providers:
   - `MockProvider`: any Python function;
   - `KeywordProvider`: offline regexes;
   - `OpenJevProvider`: a self-hosted judge model, restricted to MIT or Apache-2.0 builds;
   - `ClaudeProvider`: Claude Haiku.
2. **Monitor.** An online STL monitor keeps a robustness *interval* for each rule. Each
   rule is *satisfied*, *violated* or *pending* (it could still go either way), so a
   violation is reported on the turn it becomes certain.
3. **Decision.** When rules fire, the strongest action wins: handoff, then block, then
   rewrite, then alert. Draft replies are checked before they are sent.
4. **Trace.** Every decision record is redacted and hash-chained, with an optional HMAC.
   `niyamic-ai verify trace.jsonl --rules pack/` replays the signals to check every verdict.

[ARCHITECTURE.md](https://github.com/DTInfinityAI/Niyamic-ai/blob/main/ARCHITECTURE.md) covers the packages, the reference LangGraph graph and the
latency budget.

## Integrations

| Framework | What you get | Code |
|---|---|---|
| **LangGraph** | `NiyamicAiNode` is a stateless node whose state lives in your checkpointer. `route_on_action` gives you conditional edges | [`niyamic_ai/adapters/langgraph.py`](https://github.com/DTInfinityAI/Niyamic-ai/blob/main/niyamic_ai/adapters/langgraph.py), [`examples/langgraph_agent`](https://github.com/DTInfinityAI/Niyamic-ai/tree/main/examples/langgraph_agent) |
| **Pipecat** | `NiyamicAiProcessor` gates the LLM's speech sentence by sentence and falls back or hands off before text-to-speech | [`niyamic_ai/adapters/pipecat.py`](https://github.com/DTInfinityAI/Niyamic-ai/blob/main/niyamic_ai/adapters/pipecat.py) |
| **Claude Agent SDK** | `NiyamicAiHooks` provides `UserPromptSubmit`, `PreToolUse` (deny) and `PostToolUse` hooks | [`niyamic_ai/adapters/claude_agent_sdk.py`](https://github.com/DTInfinityAI/Niyamic-ai/blob/main/niyamic_ai/adapters/claude_agent_sdk.py) |
| **Langfuse** | `LangfuseExporter` sends per-rule margins, verdicts and actions as scores, with no message text | [`niyamic_ai/exporters/langfuse_exporter.py`](https://github.com/DTInfinityAI/Niyamic-ai/blob/main/niyamic_ai/exporters/langfuse_exporter.py) |
| **OpenTelemetry** | `OTelExporter` adds `niyamic_ai.decision` span events | [`niyamic_ai/exporters/otel.py`](https://github.com/DTInfinityAI/Niyamic-ai/blob/main/niyamic_ai/exporters/otel.py) |

Install the extras you need, for example `pip install "niyamic-ai[langgraph,langfuse]"`.

## Policy decision point for agent actions

Rules on what an agent *says* are half the job; the other half is what it *does*.
`niyamic_ai.pdp` is a policy decision point: the executor sends structured facts (principal,
action, resource, environment and typed context, never the prompt) before every action and gets
back `allow`, `needs_approval` or `deny`. Default deny, forbid beats permit, and temporal rules
such as "no more than two restarts in 15 minutes" or "no scale-down while errors rise" run as
STL over the stream of executed actions and metrics and reach the policy as `temporal_ok`.
Decisions are hash-chained with the policy version, a candidate policy can run in shadow mode,
and OPA can be the policy engine.

```bash
niyamic-ai pdp test examples/pdp/policy.yaml examples/pdp/incidents.yaml   # replay incidents
niyamic-ai pdp serve examples/pdp/policy.yaml --audit pdp.jsonl            # HTTP on 127.0.0.1:8282
```

See [docs/policy-decision-point.md](https://github.com/DTInfinityAI/Niyamic-ai/blob/main/docs/policy-decision-point.md).

## Flagship example: a bank contact centre

[`examples/callcentre_bfsi`](https://github.com/DTInfinityAI/Niyamic-ai/tree/main/examples/callcentre_bfsi) holds six rules for Indian
banking-support calls:

- identity checks before account data;
- AI and recording disclosure;
- no pitch after a refusal;
- handoff on sustained frustration;
- terms before charges;
- never asking for an OTP, PIN or CVV.

It also includes a synthetic dataset in English, Hinglish and Kannada-English, a red-team
suite and a notebook.

| Dataset | Signals | Violations caught (recall) | False alarms | Exact turn | Per-turn p50 |
|---|---|---|---|---|---|
| Main, 200 calls, 3,139 turns | Keyword (offline) | 194 / 194 | 0 | 100% | 0.11 ms |
| Paraphrased, 60 calls, 961 turns | Keyword (offline) | 12 / 56 | 79 | 100% of those caught | 0.11 ms |
| Both | Oracle (true labels) | 250 / 250 | 0 | 100% | 0.09 ms |

**What this shows.** The temporal logic is exact: with true labels it catches every
violation at the right turn. The keyword provider was written against the same phrase
tables that generated the main dataset, so the paraphrased split is the honest test, and
keyword signals fail it badly. **Signal quality is the bottleneck**, which is why the
signal provider is pluggable. The LLM-as-judge baseline and the Claude signal provider need
API credentials and have not been run yet. [docs/BENCHMARK.md](https://github.com/DTInfinityAI/Niyamic-ai/blob/main/docs/BENCHMARK.md) has the
commands and the latency-scaling results.

## Security and privacy

- Personal data is redacted before storage or export. Recognisers cover Aadhaar
  (Verhoeff), PAN, card numbers (Luhn), UPI, IFSC, phone numbers, OTPs and account numbers.
- Exporters never send message text.
- [Data flows](https://github.com/DTInfinityAI/Niyamic-ai/blob/main/docs/DATA_FLOWS.md) lists every outbound connection, and a test fails when a
  new one appears without a row.
- Further documents: [threat model](https://github.com/DTInfinityAI/Niyamic-ai/blob/main/docs/THREAT_MODEL.md),
  [incident response (DPDP)](https://github.com/DTInfinityAI/Niyamic-ai/blob/main/docs/INCIDENT_RESPONSE.md), [model card](https://github.com/DTInfinityAI/Niyamic-ai/blob/main/docs/MODEL_CARD.md),
  [security policy](https://github.com/DTInfinityAI/Niyamic-ai/blob/main/SECURITY.md).
- `make check` runs ruff, mypy, the tests, pip-audit and gitleaks.

## Also in this package: physical AI

Niyamic-ai started as a scenario-testing toolkit for robot policies. That toolkit covers ODDs,
scenario sampling, STL scoring and statistical PASS / FAIL verdicts, and it is still here,
unchanged. See [docs/physical-ai.md](https://github.com/DTInfinityAI/Niyamic-ai/blob/main/docs/physical-ai.md).

## Status

Niyamic-ai is alpha: the API may change before 1.0. Planned next:

- calibrated model-backed signal providers;
- the LLM-judge comparison run;
- more rule packs (insurance, healthcare scheduling, e-commerce returns).

## Contributing and licence

Issues and pull requests are welcome; see [CONTRIBUTING.md](https://github.com/DTInfinityAI/Niyamic-ai/blob/main/CONTRIBUTING.md). Niyamic-ai is
released under the [Apache License 2.0](https://github.com/DTInfinityAI/Niyamic-ai/tree/main/LICENSE).
