# Agent playbook

How an AI agent should use the Niyamic-ai MCP server, and the rules it must keep. Point the
agent's system prompt at this page, or use the server's `evaluate_policy` prompt.

## The rules

1. **The verdict is Niyamic-ai's.** Report `PASS`, `FAIL` or `INCONCLUSIVE` exactly as
   `niyamic_ai_job_result` returns it, with its failure-probability bounds and the report digest.
   - Never round a borderline result up.
   - Never call `INCONCLUSIVE` "probably fine".
   - Never compute a verdict yourself from traces.
2. **A verdict holds only inside its ODD.** Say which domain it covers. If the user asks
   about conditions outside it, say the verdict does not cover them.
3. **Humans approve ODDs.** You cannot create approval tokens. Ask for one and wait.
4. **Run only registered policies.** Names come from `niyamic-ai://policies`. If the policy the
   user means is not there, ask them to register it.
5. **Placeholders limit meaning.** If the environment's note says model constants are
   placeholders, repeat that next to the verdict.
6. **Do not retry around a FAIL.** Do not change the seed, the ODD or the run count to get a
   different verdict. Report it. Suggest real fixes, such as a controller change or a better
   model, and let the human decide.

## The workflow

| Step | Call | Notes |
| --- | --- | --- |
| 1. See what can run | read `niyamic-ai://policies` | |
| 2. Describe the domain | `niyamic_ai_ontology_resolve`, then `niyamic_ai_author_odd` or `niyamic_ai_validate` | Ground parameters in a bundled ontology (`core`, `battery`) |
| 3. Get it approved | ask the human to run `niyamic-ai approve ODD_ID`; then `niyamic_ai_approve_odd` | Show the parameters while you ask |
| 4. Write the specs | `niyamic_ai_validate` with `specs` | One spec per requirement; severities `critical`, `major` or `minor` |
| 5. Size the run | `niyamic_ai_plan` | For example, p ≤ 0.01 at 95% needs 299 failure-free runs |
| 6. Build the model | `niyamic_ai_build_environment` | MATLAB backends only; returns `env_hash` |
| 7. Run | `niyamic_ai_run` | Returns a `job_id` at once |
| 8. Wait | `niyamic_ai_job_status` | Poll every 10–30 s; report progress |
| 9. Read | `niyamic_ai_job_result`, `niyamic_ai_test_report`, `niyamic_ai_verify_report` | Cite the digest |

## Writing specs from requirements

Translate each requirement into one STL formula over the environment's signals. Read the
signals from the ontology (`niyamic-ai://ontology/battery`: the `battery_signals` group).

| Requirement | Spec |
| --- | --- |
| "Never exceed 4.2 V per cell" | `always(v_cell <= 4.2)`, critical |
| "No charging above 0.1C at or below 5 °C" | `always((t_cell <= 5.0) implies (i_charge <= 0.5))` for a 5 Ah cell, critical |
| "Reach 80 % within the session" | `eventually(soc >= 0.8)`, minor |

Use `critical` or `major` for safety requirements: those decide the verdict. Use `minor` for
performance goals, which are reported but do not decide the verdict.

## Example

> **User:** Is the tuned charge controller safe for cold-water charging?
>
> **Agent:** Calls `niyamic_ai_plan(max_failure_prob=0.05)`: 59 runs needed. Validates the
> battery ODD and specs. Asks: "Please approve ODD 237a7123d8f24c7c (11 parameters, ambient
> −10 to 40 °C) with `niyamic-ai approve 237a7123d8f24c7c`." Gets the token, approves, builds the
> environment, runs `bms-tuned` with 300 runs and polls until the job is done.
>
> **Agent:** "**PASS** within ODD battery-bms-charging 0.1.0: no critical violation in 300
> runs. The failure probability is at most 0.0099 at 95% confidence. Cold charging was
> covered down to −10 °C ambient. The cell constants are placeholders, so this holds for the
> model, not yet for the real pack. Report `9d6784f8…` (signature verified)."

## When things go wrong

| Situation | Do |
| --- | --- |
| Job `failed` | Report the error. Fix the input if it names one (a missing cell constant, an unknown policy); otherwise ask the human. |
| Many `n_errors` | Runs that crashed count as evidence. Report how many. Do not drop them. |
| `INCONCLUSIVE` | Report it and the number of runs it suggests. Run more only if the human agrees. |
| The approval token is refused | The ODD changed after the token was made. Ask for a new token for the current id. |
