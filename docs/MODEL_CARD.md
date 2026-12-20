# Model card

Niyamic-ai itself contains no trained model: the monitor is deterministic STL
evaluation, and the same signals always give the same verdict. Models appear only
as **signal providers** (turning text into numbers) and, in the commercial
product, as the conversational agent. This card lists each one.

| Model | Provider | Version recorded | Licence | Used for | Data sent | Known limits |
|---|---|---|---|---|---|---|
| Keyword provider | Niyamic-ai (built in) | `keyword:bfsi` + catalogue version | Apache-2.0 | Offline signals, tests, demo, fallback | Nothing leaves the process | Misses paraphrases: recall on held-out paraphrases is far below the main split (see `examples/callcentre_bfsi/README.md`). Romanised Hindi and Kannada patterns cover common phrases only |
| OpenJev (judge) | Self-hosted OpenJev build | Name, version and licence from `/v1/info` and every response, written to each decision record | MIT or Apache-2.0 only (licence guard refuses CC BY-NC and anything else) | Per-turn typed questions (yes/no, choice, score) in one batched call | Redacted turn plus up to 12 earlier turns | Not yet evaluated on this dataset; probabilities need calibration on labelled data |
| Claude Haiku 5.5 (`claude-haiku-5-5`) | Anthropic | Model id and prompt version `claude-signals/1` | Proprietary API | Optional signal provider; live agent turns in the product | Redacted turn plus up to 6 earlier turns | Stated probabilities are not calibrated; refusals raise an error so the gate can fail closed |
| Claude Sonnet 5.5 (`claude-sonnet-5-5`) | Anthropic | Model id | Proprietary API | LLM-as-judge baseline; escalations, summaries and QA in the product | Redacted synthetic transcripts | Judges whole transcripts; cannot by itself guarantee ordering or timing constraints, which is what the STL monitor is for |

Model and prompt versions are written into every decision record, so a verdict
can always be traced to the exact models that produced its signals.

## Rule card

The active rules are plain YAML; `niyamic-ai rules <folder>` validates and lints them,
and each decision record carries the rule-pack digest. The BFSI pack is listed in
`examples/callcentre_bfsi/README.md`.
