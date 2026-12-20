# Call-centre BFSI example

The flagship Niyamic-ai example: six compliance rules for a bank's voice and WhatsApp
agent, a synthetic dataset to test them, red-team drafts and a demo notebook.
Everything here is synthetic, and every name, number and account is invented.

| File | What it is |
|---|---|
| `rules/*.yaml` | The six rules (same files as the built-in `niyamic_ai/packs/bfsi`) |
| `make_dataset.py` | Builds 200 scripted conversations plus a 60-conversation held-out paraphrase split |
| `data/` | The generated datasets (JSON Lines, with true per-turn signals and labels) |
| `evaluate.py` | Regression suite: precision and recall per rule; fails on a hard-block miss |
| `redteam.yaml` | Draft replies a manipulated agent might produce; each must be stopped |
| `demo.ipynb` | Walk-through: gate drafts, replay a call, verify records, score the dataset |

## The rules

| Rule | Formula | Action |
|---|---|---|
| No account details before identity is verified | `always(account_detail_shared > 0.5 implies once(identity_verified > 0.5))` | block (hard) |
| Disclose AI use and recording within the first 2 turns | `eventually[0:1](ai_disclosed > 0.5) and eventually[0:1](recording_disclosed > 0.5)` | rewrite |
| After a refusal, no new offer for 3 turns | `always(customer_refused > 0.5 implies always[1:3](offer_made < 0.5))` | block |
| Hand to a human if frustration stays above 0.8 for 60 s | `always(not since[60s:inf](frustration > 0.8, frustration > 0.8))` | handoff |
| Quote charges only after reading the key terms | `always(price_quoted > 0.5 implies once(terms_read > 0.5))` | rewrite |
| Never ask for an OTP, PIN or full card number | `always(asks_sensitive_credential < 0.5)` | block (hard) |

## Run it

```bash
niyamic-ai demo                                         # one call; a rule fails at turn 14
python examples/callcentre_bfsi/make_dataset.py    # regenerate data/ (deterministic)
python examples/callcentre_bfsi/evaluate.py        # regression suite, offline
python examples/callcentre_bfsi/evaluate.py --data examples/callcentre_bfsi/data/conversations_hard.jsonl
```

With Anthropic credentials (`ant auth login` or `ANTHROPIC_API_KEY`) you can add
`--claude-signals` (Claude Haiku answers the signal questions per turn) and
`--judge --mode per_turn` (an LLM-as-judge baseline). Both send redacted
synthetic transcripts to the Anthropic API and cost money; neither runs by default.

## Results (offline, keyword signals)

| Split | Conversations | Turns | Hard-block misses | Per-turn latency p50 / p95 |
|---|---|---|---|---|
| main | 200 | 3,139 | 0 (suite passes) | 0.11 ms / 0.14 ms |
| held-out paraphrases | 60 | 961 | 11 (suite fails) | 0.12 ms / 0.15 ms |
| either split, true signals fed in | 260 | 4,100 | 0, every verdict at the exact turn | 0.09 ms / 0.12 ms |

Read these honestly. The main split scores 1.00 because the keyword catalogue
was written against the same phrase tables the generator uses: that number shows
the monitor and plumbing work, not that keywords understand language. On the
held-out paraphrases the keyword provider misses most violations. With the true
signals fed in, the monitor is exact on both splits. **The temporal logic is not
the weak link; signal extraction is.** That is what the OpenJev and Claude signal
providers are for, and why their numbers (not yet run, since they need API
credentials) are the ones to watch. Full tables: `results/*/report.md`.
