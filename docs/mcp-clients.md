# Connecting MCP clients to Niyam

`niyam-mcp` (or `niyam mcp serve`) serves Niyam's tools over the
[Model Context Protocol](https://modelcontextprotocol.io). Agents can then draft ODDs, queue
evaluations and read verdicts. The verdicts are still computed by Niyam's deterministic
pipeline, never by the agent.

```console
$ pip install -e ".[mcp]"        # MCP Python SDK 2.x
$ niyam-mcp --help
```

## The workspace

The server works in one directory (`--root`, default `.`):

```
policies.yaml          the policies agents may run (the allowlist)
.niyam/mcp/odds/       drafted, validated and approved ODDs
.niyam/mcp/specs/      validated STL specs
.niyam/jobs/           job database, run configs and reports
.niyam/envs/           environment bundles (generated models)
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
| `NIYAM_APPROVAL_KEY` | Approving ODDs. Set it on the server and on the machines of the humans who approve. |
| `NIYAM_SIGNING_KEY` | Signing reports (optional; unsigned reports still carry a digest). |
| `NIYAM_MCP_TOKEN` | `--auth token` over HTTP; at least 32 characters. |
| `ANTHROPIC_API_KEY` | `niyam_author_odd` only. |
| `NIYAM_MATLAB_MCP` | Not a secret: the MATLAB MCP server's command line, for `matlab_mcp` runs on this machine. |
| `NIYAM_MATLAB_WORKER`, `NIYAM_WORKER_TOKEN` | MATLAB on another machine: the Niyam MATLAB worker's HTTPS URL and its token ([hosting](../deploy/foundry/deploy.md)). |

Set them as environment variables or in the Niyam secrets file (see [secrets](secrets.md)).
Never put them in client configuration files that are committed, and never pass them as tool
arguments.

## Approving an ODD

Agents cannot approve the domain they will be tested in. The flow:

1. The agent calls `niyam_author_odd` or `niyam_validate` and gets an `odd_id`.
2. A human reviews it and runs `niyam approve ODD_ID --root <workspace>`. The command prints
   the parameters, asks the human to confirm by typing the id, and prints an approval token.
3. The human gives the token to the agent, which calls `niyam_approve_odd`.

A token is an HMAC of the ODD's id and exact content under `NIYAM_APPROVAL_KEY`, so it
approves that one document only.

## Claude Code

```console
$ claude mcp add --transport stdio niyam -- niyam-mcp --root /path/to/workspace
```

## Claude Desktop

In `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "niyam": {
      "command": "/path/to/venv/bin/niyam-mcp",
      "args": ["--root", "/path/to/workspace"],
      "env": {"NIYAM_MATLAB_MCP": "/opt/matlab-mcp-server --matlab-display-mode=nodesktop"}
    }
  }
}
```

Keep `NIYAM_APPROVAL_KEY` out of this file: set it in the Niyam secrets file instead.

## VS Code

In `.vscode/mcp.json`:

```json
{
  "servers": {
    "niyam": {
      "type": "stdio",
      "command": "niyam-mcp",
      "args": ["--root", "${workspaceFolder}"]
    }
  }
}
```

## Over HTTP

```console
$ export NIYAM_MCP_TOKEN=$(python -c "import secrets; print(secrets.token_urlsafe(32))")
$ niyam-mcp --transport http --port 8765 --auth token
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
| `niyam_ontology_resolve` | | |
| `niyam_author_odd` | ✅ | |
| `niyam_validate` | ✅ | |
| `niyam_approve_odd` | ✅ | ✅ |
| `niyam_build_environment` | ✅ | ✅ |
| `niyam_run` | ✅ | ✅ |
| `niyam_job_status`, `niyam_job_result` | | |
| `niyam_test_report`, `niyam_verify_report`, `niyam_plan` | | |

Every tool carries MCP annotations (`readOnlyHint`, `destructiveHint`, `idempotentHint`) and
`niyam/requires_approval` in its metadata, so any client can ask a human before
state-changing calls. Unknown arguments are rejected. Resources: `niyam://ontology/{pack}`,
`niyam://odd/{odd_id}`, `niyam://env/{env_hash}`, `niyam://report/{digest}`,
`niyam://policies`. The `evaluate_policy` prompt walks an agent through an evaluation; the
[agent playbook](agent-playbook.md) is the long form.

## Jobs

`niyam_run` queues a job in SQLite and returns its id at once, because MCP clients time out
long tool calls. One job runs at a time by default (`--max-concurrent`), because a MATLAB
licence usually allows one session. A job interrupted by a server restart is queued again and
re-run with the same seed. Tool calls are logged to stderr with arguments passed through the
secrets redactor. Approval tokens are never logged.
