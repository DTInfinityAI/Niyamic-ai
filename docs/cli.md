# Command-line reference

```console
$ niyam --help
```

| Command | Purpose |
| --- | --- |
| `niyam validate FILE...` | Validate ODD and STL spec files (detected by content). `--strict` rejects unapproved drafted (`llm` or `ontology`) parameters. |
| `niyam sample ODD [-n 10] [--sampler stratified] [--seed 0] [--json]` | Print scenarios sampled from an ODD. |
| `niyam run CONFIG` | Run an evaluation and write the evidence report. |
| `niyam test CONFIG... [--expect PASS\|FAIL\|INCONCLUSIVE] [--junit OUT.xml] [--runs N] [--seed S] [--sign hmac\|ed25519]` | Run configs as tests. Exits 0 only if every verdict equals `--expect` (default `PASS`). `--junit` writes one test suite per config: a `verdict` case plus one case per spec. |
| `niyam approve ODD_ID [--root DIR] [-y]` | Show an ODD stored by the MCP server, ask for confirmation, and print its approval token (needs `NIYAM_APPROVAL_KEY`). |
| `niyam gui [--root DIR] [--host H] [--port 8770] [--allowed-host HOST]` | The web GUI (also `niyam-gui`; needs `[gui]`). Off localhost it needs the `NIYAM_GUI_TOKEN` secret. See [web GUI](gui.md). |
| `niyam mcp serve [--transport stdio\|http] [--host H] [--port P] [--auth none\|token\|entra] [--root DIR] [--max-concurrent N]` | The MCP server (also installed as `niyam-mcp`). See [MCP server](mcp-server.md). |
| `niyam env build ODD [--options YAML] [--backend matlab_mcp] [--envs-dir DIR]` | Generate (or reuse) an environment bundle; `--options` is environment options or a cell constants file. |
| `niyam matlab-worker [--host IP] [--port 8766] [--tls-cert C --tls-key K] [--auth token\|entra]` | Serve MATLAB batches to a remote Niyam (also `niyam-matlab-worker`). TLS required off loopback. |
| `niyam verify REPORT [--key-env VAR \| --public-key PEM]` | Check a report's digest, and its signature if a key is given. |
| `niyam plan --max-failure-prob P [--confidence C]` | Number of failure-free runs needed to show failure probability ≤ P. |
| `niyam author "DESCRIPTION" [-o odd.draft.yaml] [--resolver exact\|laya\|laya-tree\|llm\|module:attr] [--ontology core\|FILE\|none]` | Draft an ODD: Claude extracts candidate parameters, a resolver matches them to the ontology, Claude writes only the new entries (`pip install "niyam[llm]"`, uses the `ANTHROPIC_API_KEY` secret). See [ontology and resolvers](ontology.md) for every option. |
| `niyam ontology list [ONTOLOGY]` | Print the tree of a bundled ontology (default `core`) or an ontology file. |
| `niyam ontology validate ONTOLOGY... [--max-children N]` | Check structure and the children-per-node limit (default 15); exits 1 on any error. |
| `niyam ontology render ONTOLOGY -o DIR [--check]` | Render `SKILL.md` and `references/<branch>.md`. `--check` exits 1 if `DIR` is stale (for CI). |
| `niyam ontology regroup ONTOLOGY [NODE...] [-o OUT]` | Claude proposes intermediate groups for nodes over the limit (default: all of them); written as `status: draft` groups for a human to approve. Needs `niyam[llm]`. |
| `niyam ontology log ODD [--ontology O] [--log FILE]` | Append the ODD's approved resolutions to the approval log (phrase → leaf; default `.niyam/ontology/approvals.jsonl`). |
| `niyam ontology add ODD --ontology FILE [-o OUT] [--no-log]` | Log approvals, then add the ODD's approved `new_ontology_entry` parameters under their `ontology_parent`. |
| `niyam ontology paraphrase [-n 3] [--log FILE]` | Add synthetic Claude paraphrases of approved phrases to the log (`source: synthetic`). |
| `niyam laya dataset [--ontology O] [--log FILE] [-o DIR] [--holdout 0.2]` | Per-level Laya training rows (`train.jsonl`), held-out human approvals (`heldout.jsonl`) and `manifest.json`. |
| `niyam laya items TRAIN --model-dir DIR [-o train_items.pt]` | Tokenize training rows for Laya's fine-tuning script (needs `niyam[laya]`). |
| `niyam laya eval HELDOUT --checkpoint C [--baseline B] [-o report.json]` | Per-level accuracy and calibration. With `--baseline`, exits 0 only if the checkpoint should be promoted. |
| `niyam laya due [--manifest M] [--every 300]` | Exits 0 when enough new human approvals have accumulated to retrain. |
| `niyam secrets status [NAME...] [--fingerprint sha256\|hmac\|none]` | Which secrets are set and where from, with fingerprints. Never prints values. |
| `niyam secrets scan PATH...` | Find credential-shaped strings in files; exits 1 if any are found. |
| `niyam schema {odd,stl_specs,ontology}` | Print a bundled JSON Schema. |

## `niyam run`

| Option | Description |
| --- | --- |
| `--runs N` | Override the number of runs. |
| `--seed S` | Override the seed. |
| `--max-failure-prob P` | Override `verdict.max_failure_prob`. |
| `-o, --output PATH` | Report path (default: the config's `output`). |
| `--traces` | Save traces of failed runs next to the report. |
| `--sign {hmac,ed25519}` | Sign the report. HMAC reads the secret named by `--key-env` (default `NIYAM_SIGNING_KEY`) from the environment or the secrets file; Ed25519 needs `--key PEM`. |
| `--store [PATH]` | Save every run's trace in the store (default `.niyam/store`; batched Parquet) and index the report. Needs `pip install "niyam[store]"`. |
| `--policy-name NAME`, `--policy-version VERSION` | Policy identity for `niyam history` (override `policy_name` / `policy_version` in the config). |
| `-q, --quiet` | No progress output. |

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | `PASS` (or command succeeded). For `niyam improve`: the final certified verdict. |
| 1 | `FAIL` (or report did not verify) |
| 2 | Invalid input: bad file, config or arguments |
| 3 | `INCONCLUSIVE` |

These make `niyam run` usable as a CI gate:

```yaml
- run: niyam run tests/safety/run.yaml --sign hmac
  env:
    NIYAM_SIGNING_KEY: ${{ secrets.NIYAM_SIGNING_KEY }}
```

## Run config

See the [`niyam.config`](../niyam/config.py) docstring for every field. Relative paths are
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
policy_name: home-navigator          # identity for niyam history
policy_version: 1.1.0
store: .niyam/store                  # optional; same as --store
```

Configs name secrets but never contain them: a config with a credential-shaped value is
rejected. See [credentials](secrets.md).
