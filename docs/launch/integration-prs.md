# Integration pull requests (drafts)

Each target is another project's repository. Before opening anything:

1. Read the project's CONTRIBUTING guide, and check whether it accepts third-party
   integration examples. Many projects prefer an issue or a docs listing first.
2. Get the maintainer's (your) explicit go-ahead for each one.
3. Open the issue or discussion first where the project asks for that.

## 1. LangGraph: an example or an integrations listing

- **Where:** first check whether LangChain/LangGraph keeps a community integrations page
  or an examples repository that takes third-party examples; open an issue there before
  any PR.
- **Title:** Add example: temporal guardrails with Niyamic-ai (verify-before-disclose, no upsell after refusal)
- **Body:**

  > This adds a small example graph (ingest → niyamic_ai_check → answer → output_gate →
  > respond/rewrite/handoff) that uses `niyamic_ai.adapters.langgraph.NiyamicAiNode` to enforce
  > rules about order and timing in a support agent. The node keeps no state of its
  > own: its state lives in the graph's checkpointer, so it works with
  > `MemorySaver` and the Postgres checkpointer. It runs offline with no API keys
  > (scripted responder and keyword signals). Niyamic-ai is Apache-2.0.
  >
  > Happy to adapt it to your examples format, or to turn it into a docs page instead.

## 2. Pipecat: an example processor

- **Where:** first check whether `pipecat-ai/pipecat` (or its examples repo) takes
  community examples; open an issue first.
- **Title:** Example: gate LLM speech with temporal compliance rules before TTS (Niyamic-ai)
- **Body:**

  > A minimal pipeline (transport → STT → user aggregator → LLM → **NiyamicAiProcessor**
  > → TTS) where the processor checks each sentence of the LLM's reply against rules
  > like "never ask for an OTP" and "no upsell within three turns of a refusal". It
  > replaces a violating sentence with a fallback, or hands off. The check takes about
  > 0.05 ms per turn. It works with any LLM service; the example uses a fake LLM so it
  > runs without keys. Niyamic-ai is Apache-2.0.

## 3. Langfuse: an integrations docs page

- **Where:** check whether the Langfuse docs repository has an integrations section
  that accepts community entries; follow its template.
- **Title:** Docs: Niyamic-ai integration (temporal-rule scores for agent traces)
- **Body:**

  > Niyamic-ai checks agent conversations against temporal rules and can export each
  > decision to Langfuse as scores: `niyamic-ai.<rule>` (the robustness margin),
  > `niyamic-ai.<rule>.verdict`, `niyamic_ai.action`, and optionally the signal values. No message
  > text is sent. This page shows setup (`pip install "niyamic-ai[langfuse]"`,
  > `LangfuseExporter()`), and how to chart the margins and filter traces to near misses.

## 4. Claude Agent SDK: hooks example

- **Where:** check whether Anthropic's Agent SDK repositories accept community examples
  or keep a showcase list. If they don't, publish the example in the Niyamic-ai repository
  only and skip the PR.
- **Title:** Example: enforcing conversation rules with PreToolUse / UserPromptSubmit hooks (Niyamic-ai)
- **Body:**

  > `NiyamicAiHooks` provides `UserPromptSubmit` (it records the customer turn and adds
  > context about which rules are pending), `PreToolUse` (it denies a reply-sending tool
  > call whose text would break a rule, and gives the reason) and `PostToolUse`. It follows
  > the documented hook input and output contract and doesn't import the SDK. The
  > example uses the Python SDK. Apache-2.0.
