# Hosting Niyamic-ai for Microsoft Foundry agents (option b)

**Decision (GATE 2):** the Niyamic-ai MCP server runs in Azure Container Apps. MATLAB runs on a
separate licensed VM, behind a Niyamic-ai MATLAB worker.

```
Foundry agent ──HTTPS + Entra token──▶ Container Apps: niyamic-ai-mcp            (internal ingress)
                                          │  .niyamic-ai/ on Azure Files
                                          │  HTTPS + NIYAMIC_AI_WORKER_TOKEN (private VNet)
                                          ▼
                                       MATLAB VM: niyamic-ai-matlab-worker        (private IP, TLS)
                                          │  stdio only
                                          ▼
                                       matlab-mcp-server ──▶ MATLAB
```

**The MATLAB MCP server is never on the network.** It runs any MATLAB code it is given, so
only the worker on the same VM talks to it, over stdio. The worker accepts data only:
scenario values and the bundle's parameter file, never MATLAB code. Its rules:

- It rebuilds each bundle from its own installed templates.
- It refuses a request whose template or parameter hashes differ from what it rebuilt.
- It checks every field.
- It runs one batch at a time.

A caller that holds the worker token can therefore run the battery model on chosen inputs,
and nothing else.

## What runs where

| | Container Apps (`niyamic-ai-mcp`) | MATLAB VM (`niyamic-ai-matlab-worker`) |
| --- | --- | --- |
| Software | `deploy/foundry/Dockerfile` (Niyamic-ai + MCP SDK, no MATLAB) | MATLAB, the [MATLAB MCP server](https://github.com/matlab/matlab-mcp-server), `pip install "niyamic-ai[mcp]"` |
| Listens on | internal ingress, port 8765 | VM private IP, port 8766, TLS |
| Accepts | Entra tokens with app role `Niyamic-ai.Run` (Foundry) | bearer `NIYAMIC_AI_WORKER_TOKEN` (or Entra role `Niyamic-ai.Worker`) |
| Secrets | `NIYAMIC_AI_APPROVAL_KEY`, `NIYAMIC_AI_SIGNING_KEY`, `NIYAMIC_AI_WORKER_TOKEN` | `NIYAMIC_AI_WORKER_TOKEN` |
| State | `/workspace` on Azure Files: policies, ODDs, jobs, bundles, reports | rebuilt bundles and batch files (scratch; safe to delete) |
| Scale | exactly 1 replica | 1 VM; one batch at a time (one MATLAB session) |

The MATLAB licence limits throughput to one batch at a time, so both tiers stay at one
instance. More replicas would not run anything faster. They would also share one SQLite job
database over SMB, which is not safe.

## Steps

### 1. Network

- One VNet with two subnets: one delegated to the Container Apps environment, one for the
  MATLAB VM.
- An NSG on the VM subnet allows **only** TCP 8766, **only** from the Container Apps subnet.
- No public IPs. Give Foundry private access to the Container Apps environment (private
  endpoint, or Foundry's network injection into the VNet), following your Foundry project's
  networking setup.

### 2. MATLAB VM and worker

1. Create the VM (e.g. Ubuntu 22.04, 8 vCPU / 32 GB) in the VM subnet. Install MATLAB with
   your licence and the MATLAB MCP server binary. Check the server with
   `matlab-mcp-server --help`.
2. Create a `niyamic-ai` user, then a virtualenv in `/srv/niyamic-ai-worker` with
   `pip install "niyamic-ai[mcp] @ git+https://github.com/DTInfinityAI/Niyamic-ai@<tag>"`.
   **Install the same Niyamic-ai version as the container image.** The worker refuses bundles whose
   templates differ from its own.
3. TLS: issue a certificate for the worker's private DNS name from your private CA. Install it
   at `/etc/niyamic_ai/worker.crt` and `/etc/niyamic_ai/worker.key` (key mode 0600, owner `niyamic-ai`).
4. Store `NIYAMIC_AI_WORKER_TOKEN` in Key Vault: at least 32 random characters, e.g.
   `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Write it at boot to
   `/etc/niyamic_ai/worker-secrets.env` (mode 0600). One way is a small script using the VM's
   managed identity.
5. Install `deploy/foundry/worker/niyamic-ai-matlab-worker.service`, fill in its `<...>`, and start
   it. The worker starts MATLAB at launch and logs the MATLAB MCP tools it found.

### 3. Container Apps

1. Build and push the image:
   `az acr build -r <registry> -t niyamic-ai-mcp:<version> -f deploy/foundry/Dockerfile .`
2. Create an Azure Files share (e.g. `niyamic-ai-workspace`) and register it with the environment:
   `az containerapp env storage set -g <rg> -n <environment> --storage-name niyamic-ai-workspace
   --azure-file-account-name <account> --azure-file-account-key <key>
   --azure-file-share-name niyamic-ai-workspace --access-mode ReadWrite`.
   Pass the key from your shell, never from a file in the repository.
3. Put on the share:
   - `policies.yaml` and the policy files it names: the allowlist of runnable policies,
     reviewed by a human;
   - `ca/worker-ca.pem`: the private CA that signed the worker's certificate.
4. Store `niyamic-ai-approval-key`, `niyamic-ai-signing-key` and `niyamic-ai-worker-token` in Key Vault.
   Grant the app's managed identity *Key Vault Secrets User* and *AcrPull*.
5. Register an Entra app for the server (Application ID URI `api://niyamic-ai`) with app role
   `Niyamic-ai.Run`. Assign the role to the Foundry project's managed identity.
6. Fill in `deploy/foundry/containerapp.yaml` and create the app:
   `az containerapp create -g <rg> -n niyamic-ai-mcp --yaml deploy/foundry/containerapp.yaml`.

The share is mounted with `nobrl`, so SQLite's file locks are not used. Niyamic-ai serialises
job-database access inside its single process instead, which is why the app is pinned to one
replica. Back up the share: it holds the evidence (reports and their inputs).

### 4. Foundry agent

Create a project connection for the Niyamic-ai server that authenticates with the project's
managed identity for audience `api://niyamic-ai`. Then:

```console
$ pip install -e ".[azure]"
$ python deploy/foundry/create_agent.py --endpoint <project-endpoint> \
    --model <deployment> --server-url https://<app-fqdn>/mcp --connection <connection-id>
```

Every `niyamic_ai_run`, `niyamic_ai_build_environment` and `niyamic_ai_approve_odd` call needs a human's
approval in Foundry.

## Checks before go-live

- From the Container Apps console: `curl https://<worker>:8766/v1/info` without a token
  returns 401, and with the token returns the MATLAB release.
- From any other subnet the worker is unreachable (NSG), and `ss -ltnp` on the VM shows only
  the worker's 8766: the MATLAB MCP server has no port.
- `https://<app-fqdn>/mcp` without an Entra token returns 401.
- `niyamic-ai approve` works from an engineer's machine with the shared `NIYAMIC_AI_APPROVAL_KEY`.
- One battery evaluation end to end from the Foundry playground:
  - the run asks for approval;
  - the job finishes, and the report's `backend_config.executor` is `remote` with the
    worker's host;
  - `niyamic_ai_verify_report` reports a valid signature.
- Restart the container during a job. The job is queued again and finishes.

## What has been verified, and what has not

| Verified, by the test suite | Not verified |
| --- | --- |
| The worker over real HTTP and HTTPS (TLS with a private CA) | Any Azure deployment |
| Token auth | `containerapp.yaml`, the `az` commands, and the systemd unit, which are templates |
| Rejection of tampered templates, parameters and scenario values | The worker against real MATLAB |
| Full evaluations through the worker, from `niyamic-ai run` and from the MCP server, on the fake MATLAB server | `create_agent.py` against a live Foundry project |
| | Foundry's private-network access to Container Apps |
| `create_agent.py` request objects against `azure-ai-projects` 2.8.0 | |
