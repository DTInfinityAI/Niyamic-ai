# Data flows

Every component that sends data out of the process, what it receives, whether it
is redacted, where it runs and how long it keeps data. `tests/test_data_flows.py`
fails if code gains an outbound network client that is not listed here.

This file covers the open-source `niyam` package. The commercial product
(telephony, STT, TTS, WhatsApp, storage) keeps its own DATA_FLOWS.md in its
repository with the same test.

<img src="diagrams/data-flows.png" alt="Outbound data flows: redacted turns to OpenJev or Anthropic, scores only to Langfuse and OTel" width="720">

Source: `docs/diagrams/data-flows.mmd`.

| Component | Code | Receives | Redacted | Region | Retention | Default |
|---|---|---|---|---|---|---|
| OpenJev signal provider | `niyam/signals/openjev.py` | The current turn and up to 12 earlier turns, plus typed questions | Not by the provider; callers redact first (the Guard records only redacted text). Run OpenJev inside your own network | Wherever you host it (Azure Central India for the product) | Set by your deployment; Niyam sends no identifiers | Off; needs `NIYAM_OPENJEV_URL` |
| Claude signal provider | `niyam/signals/claude.py` | The current turn and up to 6 earlier turns, plus typed questions | Yes, before sending (`niyam.redact`) | Anthropic API (US unless your contract or platform says otherwise) | Per your Anthropic data-retention terms | Off; needs explicit use and credentials |
| LLM-as-judge baseline | `niyam/baselines/llm_judge.py` | Whole synthetic transcripts and rule descriptions | Yes, before sending | Anthropic API | Per your Anthropic terms | Off; only `evaluate.py --judge` |
| Legacy authoring helpers | `niyam/llm.py`, `niyam/backends/scenesmith/prompts.py` | Robot scenario descriptions and ODD text (no personal data by design) | Secrets are redacted from errors; content is not personal | Anthropic API | Per your Anthropic terms | Off; only `niyam author` and SceneSmith |
| Langfuse exporter | `niyam/exporters/langfuse_exporter.py` | Rule ids, verdicts, margins, signal values, record hashes, remedies (redacted). No turn text | Yes (payload is redacted and carries no text) | Your Langfuse (self-hosted recommended) | Per your Langfuse settings | Off; needs `LANGFUSE_*` |
| OpenTelemetry exporter | `niyam/exporters/otel.py` | The same payload as Langfuse, as span events | Yes, no turn text | Your collector | Per your backend | Off |
| JSON exporter | `niyam/exporters/json_exporter.py` | The same payload, to a stream you choose | Yes, no turn text | Local | Yours | Off |
| Decision trace | `niyam/trace/chain.py` | Redacted turn text, signals, verdicts, model and prompt versions, tool calls (redacted) | Yes | Local file | Yours; keep per your retention policy | On when a trace path is given |
| MATLAB worker client | `niyam/backends/matlab_mcp/executor.py` | Simulation templates and parameters | No personal data | Your Azure tenant, TLS with pinned CA | Worker keeps run artefacts only | Off; needs `NIYAM_MATLAB_WORKER` |
| Foundry agent setup | `deploy/foundry/create_agent.py` | Agent definition (instructions, tool list) | No personal data | Your Azure AI Foundry project | Azure | Manual script |

Secrets (API keys, signing keys) are read from the environment or the secrets
file and are never written to traces, exports or logs (`niyam/secrets.py`).
