# Connecting MCP clients to Niyamic-ai

`niyamic-ai-mcp` (or `niyamic-ai mcp serve`) serves Niyamic-ai's tools over the
[Model Context Protocol](https://modelcontextprotocol.io). Agents can then draft ODDs, queue
evaluations and read verdicts. The verdicts are still computed by Niyamic-ai's deterministic
pipeline, never by the agent.

```console
$ pip install -e ".[mcp]"        # MCP Python SDK 2.x
$ niyamic-ai-mcp --help
```

## The workspace

The server works in one directory (`--root`, default `.`):

```
policies.yaml          the policies agents may run (the allowlist)
.niyamic-ai/mcp/odds/       drafted, validated and approved ODDs
.niyamic-ai/mcp/specs/      validated STL specs
.niyamic-ai/jobs/           job database, run configs and reports
.niyamic-ai/envs/           environment bundles (generated models)
```

`policies.yaml` is written by a human. A tool call names a policy, never a file or module:

```yaml
policies:
  bms-tuned:
    factory: policies/bms.py:tuned      # relative to policies.yaml
    version: 1.1.0
    description: CC-CV charge controller, retuned
  home-nav:
    factory: policies/nav.py:make_policy
    args: {cruise: 0.8}
```

## Secrets

| Variable | Needed for |
| --- | --- |
| `NIYAMIC_AI_APPROVAL_KEY` | Approving ODDs. Set it on the server and on the machines of the humans who approve. |
| `NIYAMIC_AI_SIGNING_KEY` | Signing reports (optional; unsigned reports still carry a digest). |
| `NIYAMIC_AI_MCP_TOKEN` | `--auth token` over HTTP; at least 32 characters. |
| `ANTHROPIC_API_KEY` | `niyamic_ai_author_odd` only. |
| `NIYAMIC_AI_MATLAB_MCP` | Not a secret: the MATLAB MCP server's command line, for `matlab_mcp` runs on this machine. |
| `NIYAMIC_AI_MATLAB_WORKER`, `NIYAMIC_AI_WORKER_TOKEN` | MATLAB on another machine: the Niyamic-ai MATLAB worker's HTTPS URL and its token ([hosting](../deploy/foundry/deploy.md)). |

Set them as environment variables or in the Niyamic-ai secrets file (see [secrets](secrets.md)).
Never put them in client configuration files that are committed, and never pass them as tool
arguments.

## Approving an ODD

Agents cannot approve the domain they will be tested in. The flow:

1. The agent calls `niyamic_ai_author_odd` or `niyamic_ai_validate` and gets an `odd_id`.
2. A human reviews it and runs `niyamic-ai approve ODD_ID --root <workspace>`. The command prints
   the parameters, asks the human to confirm by typing the id, and prints an approval token.
3. The human gives the token to the agent, which calls `niyamic_ai_approve_odd`.

A token is an HMAC of the ODD's id and exact content under `NIYAMIC_AI_APPROVAL_KEY`, so it
approves that one document only.

## Claude Code

```console
$ claude mcp add --transport stdio niyamic-ai -- niyamic-ai-mcp --root /path/to/workspace
```

## Claude Desktop

In `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "niyamic-ai": {
      "command": "/path/to/venv/bin/niyamic-ai-mcp",
      "args": ["--root", "/path/to/workspace"],
      "env": {"NIYAMIC_AI_MATLAB_MCP": "/opt/matlab-mcp-server --matlab-display-mode=nodesktop"}
    }
  }
}
```

Keep `NIYAMIC_AI_APPROVAL_KEY` out of this file: set it in the Niyamic-ai secrets file instead.

## VS Code

In `.vscode/mcp.json`:

```json
{
  "servers": {
    "niyamic-ai": {
      "type": "stdio",
      "command": "niyamic-ai-mcp",
      "args": ["--root", "${workspaceFolder}"]
    }
  }
}
```

## Over HTTP

```console
$ export NIYAMIC_AI_MCP_TOKEN=$(python -c "import secrets; print(secrets.token_urlsafe(32))")
$ niyamic-ai-mcp --transport http --port 8765 --auth token
```

The server binds to `127.0.0.1` by default. It refuses to serve a non-loopback address
without auth, and with `--auth none` it serves loopback only. Clients send
`Authorization: Bearer <token>`. For Entra ID (Microsoft Foundry), use `--auth entra` with
`--entra-tenant`, `--entra-audience` and `--entra-role`. Behind a TLS proxy, also set
`--public-url` and `--allowed-host`. See
[deploy/foundry/deploy.md](../deploy/foundry/deploy.md).

## Tools

| Tool | Changes state | Needs approval in Foundry |
| --- | :---: | :---: |
| `niyamic_ai_ontology_resolve` | | |
| `niyamic_ai_author_odd` | ✅ | |
| `niyamic_ai_validate` | ✅ | |
| `niyamic_ai_approve_odd` | ✅ | ✅ |
| `niyamic_ai_build_environment` | ✅ | ✅ |
| `niyamic_ai_run` | ✅ | ✅ |
| `niyamic_ai_job_status`, `niyamic_ai_job_result` | | |
| `niyamic_ai_test_report`, `niyamic_ai_verify_report`, `niyamic_ai_plan` | | |

Every tool carries MCP annotations (`readOnlyHint`, `destructiveHint`, `idempotentHint`) and
`niyamic_ai/requires_approval` in its metadata, so any client can ask a human before
state-changing calls. Unknown arguments are rejected. Resources: `niyamic-ai://ontology/{pack}`,
`niyamic-ai://odd/{odd_id}`, `niyamic-ai://env/{env_hash}`, `niyamic-ai://report/{digest}`,
`niyamic-ai://policies`. The `evaluate_policy` prompt walks an agent through an evaluation; the
[agent playbook](agent-playbook.md) is the long form.

## Jobs

`niyamic_ai_run` queues a job in SQLite and returns its id at once, because MCP clients time out
long tool calls. One job runs at a time by default (`--max-concurrent`), because a MATLAB
licence usually allows one session. A job interrupted by a server restart is queued again and
re-run with the same seed. Tool calls are logged to stderr with arguments passed through the
secrets redactor. Approval tokens are never logged.
