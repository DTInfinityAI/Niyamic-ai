# Command-line reference

```console
$ niyamic-ai --help
```

| Command | Purpose |
| --- | --- |
| `niyamic-ai validate FILE...` | Validate ODD and STL spec files (detected by content). `--strict` rejects unapproved drafted (`llm` or `ontology`) parameters. |
| `niyamic-ai sample ODD [-n 10] [--sampler stratified] [--seed 0] [--json]` | Print scenarios sampled from an ODD. |
| `niyamic-ai run CONFIG` | Run an evaluation and write the evidence report. |
| `niyamic-ai test CONFIG... [--expect PASS\|FAIL\|INCONCLUSIVE] [--junit OUT.xml] [--runs N] [--seed S] [--sign hmac\|ed25519]` | Run configs as tests. Exits 0 only if every verdict equals `--expect` (default `PASS`). `--junit` writes one test suite per config: a `verdict` case plus one case per spec. |
| `niyamic-ai approve ODD_ID [--root DIR] [-y]` | Show an ODD stored by the MCP server, ask for confirmation, and print its approval token (needs `NIYAMIC_AI_APPROVAL_KEY`). |
| `niyamic-ai gui [--root DIR] [--host H] [--port 8770] [--allowed-host HOST]` | The web GUI (also `niyamic-ai-gui`; needs `[gui]`). Off localhost it needs the `NIYAMIC_AI_GUI_TOKEN` secret. See [web GUI](gui.md). |
| `niyamic-ai mcp serve [--transport stdio\|http] [--host H] [--port P] [--auth none\|token\|entra] [--root DIR] [--max-concurrent N]` | The MCP server (also installed as `niyamic-ai-mcp`). See [MCP server](mcp-server.md). |
| `niyamic-ai env build ODD [--options YAML] [--backend matlab_mcp] [--envs-dir DIR]` | Generate (or reuse) an environment bundle; `--options` is environment options or a cell constants file. |
| `niyamic-ai matlab-worker [--host IP] [--port 8766] [--tls-cert C --tls-key K] [--auth token\|entra]` | Serve MATLAB batches to a remote Niyamic-ai (also `niyamic-ai-matlab-worker`). TLS required off loopback. |
| `niyamic-ai verify REPORT [--key-env VAR \| --public-key PEM]` | Check a report's digest, and its signature if a key is given. |
| `niyamic-ai plan --max-failure-prob P [--confidence C]` | Number of failure-free runs needed to show failure probability ≤ P. |
| `niyamic-ai author "DESCRIPTION" [-o odd.draft.yaml] [--resolver exact\|laya\|laya-tree\|llm\|module:attr] [--ontology core\|FILE\|none]` | Draft an ODD: Claude extracts candidate parameters, a resolver matches them to the ontology, Claude writes only the new entries (`pip install "niyamic-ai[llm]"`, uses the `ANTHROPIC_API_KEY` secret). See [ontology and resolvers](ontology.md) for every option. |
| `niyamic-ai ontology list [ONTOLOGY]` | Print the tree of a bundled ontology (default `core`) or an ontology file. |
| `niyamic-ai ontology validate ONTOLOGY... [--max-children N]` | Check structure and the children-per-node limit (default 15); exits 1 on any error. |
| `niyamic-ai ontology render ONTOLOGY -o DIR [--check]` | Render `SKILL.md` and `references/<branch>.md`. `--check` exits 1 if `DIR` is stale (for CI). |
| `niyamic-ai ontology regroup ONTOLOGY [NODE...] [-o OUT]` | Claude proposes intermediate groups for nodes over the limit (default: all of them); written as `status: draft` groups for a human to approve. Needs `niyamic-ai[llm]`. |
| `niyamic-ai ontology log ODD [--ontology O] [--log FILE]` | Append the ODD's approved resolutions to the approval log (phrase → leaf; default `.niyamic-ai/ontology/approvals.jsonl`). |
| `niyamic-ai ontology add ODD --ontology FILE [-o OUT] [--no-log]` | Log approvals, then add the ODD's approved `new_ontology_entry` parameters under their `ontology_parent`. |
| `niyamic-ai ontology paraphrase [-n 3] [--log FILE]` | Add synthetic Claude paraphrases of approved phrases to the log (`source: synthetic`). |
| `niyamic-ai laya dataset [--ontology O] [--log FILE] [-o DIR] [--holdout 0.2]` | Per-level Laya training rows (`train.jsonl`), held-out human approvals (`heldout.jsonl`) and `manifest.json`. |
| `niyamic-ai laya items TRAIN --model-dir DIR [-o train_items.pt]` | Tokenize training rows for Laya's fine-tuning script (needs `niyamic-ai[laya]`). |
| `niyamic-ai laya eval HELDOUT --checkpoint C [--baseline B] [-o report.json]` | Per-level accuracy and calibration. With `--baseline`, exits 0 only if the checkpoint should be promoted. |
| `niyamic-ai laya due [--manifest M] [--every 300]` | Exits 0 when enough new human approvals have accumulated to retrain. |
| `niyamic-ai pdp check POLICY INTENT_JSON` | One policy decision as JSON (`-` reads the intent from stdin). See [policy decision point](policy-decision-point.md). |
| `niyamic-ai pdp test POLICY CASES` | Replay incident timelines and compare decisions; exits 1 on a mismatch. |
| `niyamic-ai pdp serve POLICY [--host 127.0.0.1] [--port 8282] [--audit FILE] [--shadow POLICY]` | Run the decision service. Requires a bearer token when `NIYAMIC_AI_PDP_TOKEN` is set. |
| `niyamic-ai secrets status [NAME...] [--fingerprint sha256\|hmac\|none]` | Which secrets are set and where from, with fingerprints. Never prints values. |
| `niyamic-ai secrets scan PATH...` | Find credential-shaped strings in files; exits 1 if any are found. |
| `niyamic-ai schema {odd,stl_specs,ontology}` | Print a bundled JSON Schema. |

## `niyamic-ai run`

| Option | Description |
| --- | --- |
| `--runs N` | Override the number of runs. |
| `--seed S` | Override the seed. |
| `--max-failure-prob P` | Override `verdict.max_failure_prob`. |
| `-o, --output PATH` | Report path (default: the config's `output`). |
| `--traces` | Save traces of failed runs next to the report. |
| `--sign {hmac,ed25519}` | Sign the report. HMAC reads the secret named by `--key-env` (default `NIYAMIC_AI_SIGNING_KEY`) from the environment or the secrets file; Ed25519 needs `--key PEM`. |
| `--store [PATH]` | Save every run's trace in the store (default `.niyamic-ai/store`; batched Parquet) and index the report. Needs `pip install "niyamic-ai[store]"`. |
| `--policy-name NAME`, `--policy-version VERSION` | Policy identity for `niyamic-ai history` (override `policy_name` / `policy_version` in the config). |
| `-q, --quiet` | No progress output. |

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | `PASS` (or command succeeded). For `niyamic-ai improve`: the final certified verdict. |
| 1 | `FAIL` (or report did not verify) |
| 2 | Invalid input: bad file, config or arguments |
| 3 | `INCONCLUSIVE` |

These make `niyamic-ai run` usable as a CI gate:

```yaml
- run: niyamic-ai run tests/safety/run.yaml --sign hmac
  env:
    NIYAMIC_AI_SIGNING_KEY: ${{ secrets.NIYAMIC_AI_SIGNING_KEY }}
```

## Run config

See the [`niyamic_ai.config`](../niyamic_ai/config.py) docstring for every field. Relative paths are
resolved against the config file, and its directory is importable, so `policy:make_policy`
loads `policy.py` next to the config.

```yaml
name: home_robot_tuned
odd: odd.yaml
specs: specs.yaml
policy:
  factory: policy:make_policy
  args: {cruise: 0.8, slow_radius: 2.5}
backend:
  type: sim2d
  options: {dt: 0.1, horizon: 20.0}
sampler: stratified                  # or {type: importance, options: {...}}
runs: 1000
batch_size: 100                      # adaptive samplers update after each batch
seed: 7
verdict: {max_failure_prob: 0.05, confidence: 0.95, min_coverage: 0.9}
keep_traces: failures                # false | true | failures
output: reports/home_robot_tuned.report.json
credentials:
  fingerprint: sha256                # sha256 | hmac | none
policy_name: home-navigator          # identity for niyamic-ai history
policy_version: 1.1.0
store: .niyamic-ai/store                  # optional; same as --store
```

Configs name secrets but never contain them: a config with a credential-shaped value is
rejected. See [credentials](secrets.md).
