# Battery BMS charge controller on a MATLAB cell model

A battery management system charges an underwater vehicle's cell while the vehicle keeps
drawing a hotel load. The policy under test is the BMS's CC-CV charge controller. It runs on
the BMS's measurements, which are noisy, biased and sometimes stale. The safety requirements
are the cell's voltage, temperature and cold-charging limits.

| File | What it is |
| --- | --- |
| [`odd.yaml`](odd.yaml) | Operating domain: 11 parameters, each an `ontology_ref` into the bundled `battery` ontology, which also says which model input each one drives |
| [`specs.yaml`](specs.yaml) | Four critical STL specs (overvoltage, undervoltage, thermal, cold charging) and one minor (charge progress) |
| [`cell.yaml`](cell.yaml) | Cell model constants. **Placeholders** for a generic 5 Ah cell |
| [`policy.py`](policy.py) | Controller settings: `baseline` (as first tuned) and `tuned` |
| [`run.yaml`](run.yaml) | The baseline. Expected verdict: `FAIL` (overvoltage in every scenario) |
| [`run_tuned.yaml`](run_tuned.yaml) | The retuned controller. Expected verdict: `PASS` |
| [`run_tuned_simscape.yaml`](run_tuned_simscape.yaml) | The tuned controller on the Simscape Battery plant. **Unverified** until its model tests pass on your MATLAB (see [backends](../../docs/backends.md#models-ecm_thevenin-and-simscape_battery)) |
| [`run_rare.yaml`](run_rare.yaml) | Adaptive importance sampling to hunt rare failures of the tuned controller |

## How it runs

1. On the first run, the `matlab_mcp` backend builds an environment bundle in
   `.niyamic-ai/envs/<hash>/`. The bundle holds the MATLAB model, copied verbatim from Niyamic-ai's
   templates, plus a `params.json` made from the ODD, the ontology and `cell.yaml`. The hash
   covers all of them, so a changed input gives a new bundle.
2. It starts the MATLAB MCP server and records the MATLAB release and toolboxes. It then runs
   the model's own unit tests (`test_niyamic_ai_ecm.m`), which check the model, not the controller.
3. Scenarios are simulated in batches of 50, with one `run_matlab_file` call per batch. MATLAB
   writes one CSV trace per scenario.
4. Niyamic-ai scores every trace against `specs.yaml` and computes the verdict in Python. MATLAB
   never decides PASS or FAIL.

## Run it

With MATLAB, install the [MATLAB MCP server](https://github.com/matlab/matlab-mcp-server) and
point Niyamic-ai at it:

```console
$ pip install -e ".[mcp]"
$ export NIYAMIC_AI_MATLAB_MCP="matlab-mcp-server --matlab-root /usr/local/MATLAB/R2025b --matlab-session-mode=new --matlab-display-mode=nodesktop --disable-telemetry=true"
$ cd examples/battery_bms
$ niyamic-ai run run.yaml          # FAIL
$ niyamic-ai run run_tuned.yaml    # PASS
```

Without MATLAB, the fake server in `tests/fakes/` serves the same tools. It runs the Python
reference of the same model (`niyamic_ai/backends/matlab_mcp/ecm.py`):

```console
$ export NIYAMIC_AI_MATLAB_MCP="python ../../tests/fakes/matlab_mcp_server.py"
$ niyamic-ai test run.yaml --expect FAIL
$ niyamic-ai test run_tuned.yaml --junit reports/junit.xml
```

If MATLAB is on another machine, run `niyamic-ai-matlab-worker` there and set
`NIYAMIC_AI_MATLAB_WORKER=https://<host>:8766` and `NIYAMIC_AI_WORKER_TOKEN` here instead of
`NIYAMIC_AI_MATLAB_MCP` (see [deploy/foundry/deploy.md](../../deploy/foundry/deploy.md)).

The MATLAB MCP server only ever receives paths that Niyamic-ai generated. Its command line comes
from `NIYAMIC_AI_MATLAB_MCP` or the run config, never from an agent. Licence and display variables
(`MLM_LICENSE_FILE`, `LM_LICENSE_FILE`, `DISPLAY`) are passed through. Other environment
variables, including API keys, are not passed.

## What the verdict means, and what it does not

The cell constants, OCV curve and limits are placeholders. A `PASS` here means the tuned
controller keeps *this model* inside *these limits* across *this ODD*. Before a verdict says
anything about a real pack:

- fit the model to the cell's datasheet or test data;
- take the limits from the cell datasheet and the pack's safety case;
- narrow the ODD to the real operating envelope.

`charge_progress` is informational. With a two-hour session, some low-SOC, heavily loaded
scenarios cannot reach 80 % at a derated, cold-limited current.
