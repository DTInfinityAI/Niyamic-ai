# The Niyamic-ai MCP server

`niyamic-ai-mcp` serves Niyamic-ai over the [Model Context Protocol](https://modelcontextprotocol.io),
so an AI agent can run a safety evaluation end to end:

1. resolve terms against an ontology;
2. draft an ODD, then validate and approve it;
3. build a simulation environment;
4. queue runs and read signed verdicts.

The agent orchestrates. Niyamic-ai decides. Verdicts come from the same deterministic pipeline as
`niyamic-ai run`: seeded sampling, simulation, STL robustness computed in Python, and Clopper-Pearson
or importance-weighted bounds. No language model, and no ontology resolver, influences PASS or
FAIL. The signed report is the source of truth. Tool results are summaries of it.

Setup for specific clients is in [MCP clients](mcp-clients.md). How agents should behave is in
the [agent playbook](agent-playbook.md). Hosting for Microsoft Foundry is in
[deploy/foundry/deploy.md](../deploy/foundry/deploy.md).

```console
$ pip install -e ".[mcp]"                                   # MCP Python SDK 2.x
$ niyamic-ai-mcp --root ./workspace                              # stdio
$ niyamic-ai-mcp --transport http --port 8765 --auth token       # streamable HTTP on 127.0.0.1
```

## Architecture

```
agent ──MCP──▶ niyamic-ai-mcp ──▶ NiyamicAiService ──▶ workspace (.niyamic-ai/: ODDs, specs, envs, jobs)
                                 │
                                 └─▶ JobRunner (SQLite queue, 1 worker) ──▶ niyamic_ai.runner.execute
                                                                              │
                                     sim2d / replay ◀──────────────────────────┤
                                     matlab_mcp ──▶ MATLAB MCP server (stdio, same machine)
                                                └─▶ Niyamic-ai MATLAB worker (HTTPS) ──▶ MATLAB MCP (stdio, worker VM)
```

| Module | Role |
| --- | --- |
| `niyamic_ai/mcp/server.py` | Builds the MCPServer: tools, resources, prompt, argument checks, logging, auth, transports |
| `niyamic_ai/mcp/service.py` | What each tool does, independent of MCP (tested directly too) |
| `niyamic_ai/mcp/workspace.py` | On-disk state and the `policies.yaml` allowlist |
| `niyamic_ai/mcp/jobs.py` | SQLite job queue and the worker threads |
| `niyamic_ai/mcp/approval.py` | HMAC approval tokens |
| `niyamic_ai/mcp/auth.py` | Static bearer token and Entra ID JWT verifiers |
| `niyamic_ai/mcp/models.py` | Strict input models (unknown fields rejected) |
| `niyamic_ai/runner.py` | The single evaluation path behind `niyamic-ai run`, `niyamic-ai test` and jobs |

## Tools

| Tool | Arguments | Returns |
| --- | --- | --- |
| `niyamic_ai_ontology_resolve` | `phrases` (1–50), `ontology` (`core`\|`battery`), `top_k` | Per phrase: the exact name or alias match (or none), and ranked candidates with unit and grounding |
| `niyamic_ai_author_odd` | `description`, `ontology`, `resolver` (`exact`\|`llm`) | `odd_id`, the draft, warnings; `approved: false`. Needs `ANTHROPIC_API_KEY` on the server |
| `niyamic_ai_validate` | `odd` and/or `specs` (documents), `strict` | Errors and warnings; `odd_id` / `specs_id` when valid. The ODD's `ontology` must be a bundled pack, not a path |
| `niyamic_ai_approve_odd` | `odd_id`, `approval_token` | `approved: true`; the approved ODD passes strict validation |
| `niyamic_ai_build_environment` | `odd_id` (approved), `backend` (`matlab_mcp`), `options` (`model`, `cell` constants, `dt_s`, `horizon_s`) | `env_hash`, file list, and the model's caveat note |
| `niyamic_ai_run` | `odd_id` (approved), `specs_id`, `policy` (a name in `policies.yaml`), `config` (backend `sim2d`\|`matlab_mcp` with allowed options only, sampler, runs, seed, batch size, verdict thresholds) | `job_id` at once (queued) |
| `niyamic_ai_job_status` | `job_id` | State (`queued`, `running`, `succeeded`, `failed`), progress, attempts, error |
| `niyamic_ai_job_result` | `job_id` | Verdict and reasons, failure probability with bounds, per-spec violations, coverage, `report_digest`, whether it was signed |
| `niyamic_ai_test_report` | `report_digest`, `format` (`junit`\|`json`) | JUnit XML (one test case per spec plus the verdict) or a JSON summary |
| `niyamic_ai_verify_report` | `report_digest` | Digest check and, with `NIYAMIC_AI_SIGNING_KEY`, signature check |
| `niyamic_ai_plan` | `max_failure_prob`, `confidence` | Failure-free runs needed |

Resources:
- `niyamic-ai://ontology/{pack}` (YAML)
- `niyamic-ai://odd/{odd_id}` (approved version if any, with its approval record)
- `niyamic-ai://env/{env_hash}` (bundle manifest, including the MATLAB release and toolboxes once
  detected)
- `niyamic-ai://report/{digest}` (the full report)
- `niyamic-ai://policies`

Prompt: `evaluate_policy(policy, requirements, max_failure_prob)`.

## Security model

| Threat | Control |
| --- | --- |
| Agent runs arbitrary code | Tools take data only. Policies come only from the human-written `policies.yaml`. Backend options are allowlisted per backend (`env_hash`, `batch_size`, `timeout_s` for `matlab_mcp`), and server commands and paths come from server configuration, never from arguments. Unknown arguments are rejected. |
| ODD or LLM text becomes code | Environments are generated from templates copied verbatim. Scenario values reach MATLAB as JSON. Fuzz tests check that hostile strings never appear in generated code. |
| Agent approves its own domain | Approval needs an HMAC token from `niyamic-ai approve`, under `NIYAMIC_AI_APPROVAL_KEY`, which the server never reveals. A token approves one ODD's exact content. |
| Unreviewed state changes | State-changing tools carry `readOnlyHint: false` and `niyamic_ai/requires_approval: true`. The Foundry deployment requires a human's approval for run, build and approve. |
| Credential leaks | Tool calls are logged with redacted arguments, and approval tokens never. Job errors and reports are redacted, and configs that contain credentials are rejected. |
| Network exposure | HTTP binds to 127.0.0.1 by default and refuses a public bind without auth. It supports a bearer token (constant-time HMAC compare) or Entra ID JWTs (signature, issuer, audience, expiry, required role or scope), with Host and Origin checks behind a proxy. |
| MATLAB MCP server misuse | Never on the network: stdio only, started by Niyamic-ai or by the Niyamic-ai MATLAB worker on the MATLAB machine. The worker accepts data only, rebuilds bundles from its own templates, and refuses hash mismatches. |
| Client timeouts | Runs are async jobs, so `niyamic_ai_run` returns in well under a second, and jobs survive restarts. |

## Jobs

- Jobs are rows in `.niyamic-ai/jobs/jobs.sqlite`. Each job has its own directory with its
  `run.yaml` (written from validated inputs) and `report.json`.
- `--max-concurrent` (default 1) sets how many run at once: a MATLAB licence usually allows
  one session.
- A job left `running` by a stopped server is queued again on start and re-run with the same
  seed, so it reaches the same verdict.
- Reports are signed with HMAC when `NIYAMIC_AI_SIGNING_KEY` is set.

## What a verdict means

A PASS says that the policy meets the specs, with the stated confidence, *on this model*
and *across this ODD*. The built-in simulators and the battery ECM are teaching and testing
models. A verdict on them says nothing about a real robot or battery pack until the model is
calibrated to test data. The battery environment's `note`, which every build returns,
repeats this.
