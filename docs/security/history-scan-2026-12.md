# Secret scan of the full git history (December 2026)

Run before the repository is made public, across every ref (`--all`, 20 commits).

| Tool | Version | Result |
| --- | --- | --- |
| gitleaks | 8.21.2, default rules | 5 matches, all reviewed false positives (below); 0 with `.gitleaks.toml` |
| trufflehog | 3.100.2, `git file://.` | 0 verified, 0 unverified (1,167 chunks, 1.8 MB) |

## Reviewed false positives

| Where | What it is |
| --- | --- |
| `docs/diagrams/manifest.json` (2 commits) | SHA-256 digests of diagram sources |
| `tests/mcp/test_mcp_core.py`, `tests/mcp/test_mcp_transports.py`, `tests/gui/test_gui_api.py` | `approval-key-for-tests-0123456789`, a fixed key used only by the test suite |

Both are allowlisted in `.gitleaks.toml`.

## Other findings

- **Commit author metadata.** 16 of 20 commits record the author email
  `consulting@<former-venture-domain>`. This is metadata, not file content, so it survives in
  the history. Removing it needs a history rewrite (for example
  `git filter-repo --mailmap`). This is **not done**: it needs the owner's approval, and it
  changes every commit hash.
- **Real data.** None found. The only data-like files are synthetic:
  `examples/home_robot/demos/operator.jsonl` (written by `make_demos.py`) and
  `examples/log_replay/logs/*.json` (written by `make_logs.py`). There is no audio, no
  transcripts, no model weights and no customer names.

## Reproduce

```console
$ gitleaks detect --source . --log-opts="--all" --config .gitleaks.toml --redact
$ trufflehog git file://. --no-update --results=verified,unverified,unknown
```
