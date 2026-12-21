# Data flows

Every component that sends data out of the process, what it receives, whether it
is redacted, where it runs and how long it keeps data. `tests/test_data_flows.py`
fails if code gains an outbound network client that is not listed here.

This file covers the open-source `niyamic-ai` package. The commercial product
(telephony, STT, TTS, WhatsApp, storage) keeps its own DATA_FLOWS.md in its
repository with the same test.

<img src="diagrams/data-flows.png" alt="Outbound data flows: redacted turns to OpenJev or Anthropic, scores only to Langfuse and OTel" width="720">

Source: `docs/diagrams/data-flows.mmd`.

| Component | Code | Receives | Redacted | Region | Retention | Default |
|---|---|---|---|---|---|---|
| OpenJev signal provider | `niyamic_ai/signals/openjev.py` | The current turn and up to 12 earlier turns, plus typed questions | Not by the provider; callers redact first (the Guard records only redacted text). Run OpenJev inside your own network | Wherever you host it (Azure Central India for the product) | Set by your deployment; Niyamic-ai sends no identifiers | Off; needs `NIYAMIC_AI_OPENJEV_URL` |
| Claude signal provider | `niyamic_ai/signals/claude.py` | The current turn and up to 6 earlier turns, plus typed questions | Yes, before sending (`niyamic_ai.redact`) | Anthropic API (US unless your contract or platform says otherwise) | Per your Anthropic data-retention terms | Off; needs explicit use and credentials |
| LLM-as-judge baseline | `niyamic_ai/baselines/llm_judge.py` | Whole synthetic transcripts and rule descriptions | Yes, before sending | Anthropic API | Per your Anthropic terms | Off; only `evaluate.py --judge` |
| Legacy authoring helpers | `niyamic_ai/llm.py`, `niyamic_ai/backends/scenesmith/prompts.py` | Robot scenario descriptions and ODD text (no personal data by design) | Secrets are redacted from errors; content is not personal | Anthropic API | Per your Anthropic terms | Off; only `niyamic-ai author` and SceneSmith |
| Langfuse exporter | `niyamic_ai/exporters/langfuse_exporter.py` | Rule ids, verdicts, margins, signal values, record hashes, remedies (redacted). No turn text | Yes (payload is redacted and carries no text) | Your Langfuse (self-hosted recommended) | Per your Langfuse settings | Off; needs `LANGFUSE_*` |
| PDP OPA backend | `niyamic_ai/pdp/engine.py` | Each action intent: principal, on-behalf-of, action, resource, environment, the policy's declared context attributes and temporal results. Never a prompt or message text | The intent schema admits identifiers and typed values only | Your OPA server (run it next to the PDP) | Per your OPA decision-log settings | Off; only when `OpaPolicy` is configured |
| OpenTelemetry exporter | `niyamic_ai/exporters/otel.py` | The same payload as Langfuse, as span events | Yes, no turn text | Your collector | Per your backend | Off |
| JSON exporter | `niyamic_ai/exporters/json_exporter.py` | The same payload, to a stream you choose | Yes, no turn text | Local | Yours | Off |
| Decision trace | `niyamic_ai/trace/chain.py` | Redacted turn text, signals, verdicts, model and prompt versions, tool calls (redacted) | Yes | Local file | Yours; keep per your retention policy | On when a trace path is given |
| MATLAB worker client | `niyamic_ai/backends/matlab_mcp/executor.py` | Simulation templates and parameters | No personal data | Your Azure tenant, TLS with pinned CA | Worker keeps run artefacts only | Off; needs `NIYAMIC_AI_MATLAB_WORKER` |
| Foundry agent setup | `deploy/foundry/create_agent.py` | Agent definition (instructions, tool list) | No personal data | Your Azure AI Foundry project | Azure | Manual script |

Secrets (API keys, signing keys) are read from the environment or the secrets
file and are never written to traces, exports or logs (`niyamic_ai/secrets.py`).
