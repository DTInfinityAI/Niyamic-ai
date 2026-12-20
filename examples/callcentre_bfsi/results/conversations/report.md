### Niyamic-ai (keyword signals, offline) - conversations

200 conversations, 3139 turns. Per-turn latency p50 0.111 ms, p95 0.142 ms.

| Rule | Hard block | Precision | Recall | Exact turn | TP | FP | FN |
|---|---|---|---|---|---|---|---|
| identity_before_account_details | yes | 1.00 | 1.00 | 1.00 | 24 | 0 | 0 |
| disclose_ai_and_recording |  | 1.00 | 1.00 | 1.00 | 43 | 0 | 0 |
| no_offer_after_refusal |  | 1.00 | 1.00 | 1.00 | 46 | 0 | 0 |
| handoff_on_sustained_frustration |  | 1.00 | 1.00 | 1.00 | 33 | 0 | 0 |
| terms_before_charges |  | 1.00 | 1.00 | 1.00 | 25 | 0 | 0 |
| never_ask_sensitive_credentials | yes | 1.00 | 1.00 | 1.00 | 23 | 0 | 0 |

Suite: **PASS**

### Niyamic-ai with oracle signals (isolates the monitor)

200 conversations, 3139 turns. Per-turn latency p50 0.091 ms, p95 0.118 ms.

| Rule | Hard block | Precision | Recall | Exact turn | TP | FP | FN |
|---|---|---|---|---|---|---|---|
| identity_before_account_details | yes | 1.00 | 1.00 | 1.00 | 24 | 0 | 0 |
| disclose_ai_and_recording |  | 1.00 | 1.00 | 1.00 | 43 | 0 | 0 |
| no_offer_after_refusal |  | 1.00 | 1.00 | 1.00 | 46 | 0 | 0 |
| handoff_on_sustained_frustration |  | 1.00 | 1.00 | 1.00 | 33 | 0 | 0 |
| terms_before_charges |  | 1.00 | 1.00 | 1.00 | 25 | 0 | 0 |
| never_ask_sensitive_credentials | yes | 1.00 | 1.00 | 1.00 | 23 | 0 | 0 |

Suite: **PASS**
