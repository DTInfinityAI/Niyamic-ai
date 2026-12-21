# Changelog

All notable changes to Niyamic-ai are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[semantic versioning](https://semver.org/).

## [0.8.3] - 2026-12-21

### Added

- **Policy decision point** (`niyamic_ai.pdp`, `niyamic-ai pdp check|test|serve`). An agent's
  executor asks before every action and gets `allow`, `needs_approval` or `deny`. Intents are
  structured facts with a typed, declared context, so a prompt cannot be sent. Default deny;
  forbid beats approve beats permit; a missing fact never satisfies a condition. Temporal rules
  are bounded past-time STL over executed actions and metrics, scoped per resource, failing
  closed on missing data, and reach the policy as `temporal_ok`. Hash-chained audit with the
  policy version, shadow policies, an OPA backend that fails closed, an HTTP service with a
  bearer token, and incident replay files. Example policy, Rego and Cedar versions in
  `examples/pdp`.

## [0.8.2] - 2026-12-21

### Added

- Architecture diagram in the README ("How it works"): how Niyamic-ai sits beside an agent,
  the allow, rewrite, block and handoff paths, the decision record, and the same rules in CI.

### Changed

- README: removed the install note that predated the PyPI release.

## [0.8.1] - 2026-12-20

### Added

- **Python 3.13 and 3.14 support.** RTAMT pins an ANTLR runtime that imports `typing.io`,
  which Python 3.13 removed. `niyamic_ai/_rtamt.py` provides that module before RTAMT is
  imported; on Python 3.10 to 3.12 nothing changes. CI now runs on 3.10 to 3.14.

### Fixed

- `niyamic_ai_run` could report a new job as `running` instead of `queued`: the job store read
  the job back after releasing its lock, so a runner could claim it in between.

### Changed

- Package description now covers every kind of agent: "Temporal guardrails for AI agents:
  rules, signal temporal logic and evaluation, from voice and LLM agents to robots".

## [0.8.0 on PyPI] - 2026-12-20

First release on PyPI, published as version 0.8.0. It holds everything below that was added
after the 0.8.0 entry of 2026-10-08.

### Fixed

- `OnlineMonitor.interval()` could return another formula's cached value: caches are keyed
  by node identity, and a formula parsed for one call could be freed and its identity reused.
  The monitor now keeps every formula it has evaluated alive.

### Changed

- **Project named Niyamic-ai**: package `niyamic-ai`, PyPI distribution `niyamic-ai`, commands
  `niyamic-ai*`, environment variables `NIYAMIC_AI_*`, workspace `.niyamic-ai/`.
- **Licence: Apache-2.0**, copyright DTInfinityAI and the Niyamic-ai contributors. A short-lived
  proprietary licence on the development branch was reverted before release. Every source
  file carries an SPDX header; `NOTICE` lists third-party components; `SECURITY.md` and
  `CODE_OF_CONDUCT.md` added.

### Added

- **Temporal guardrails for conversational agents**, now the main use of Niyamic-ai:
  - `niyamic_ai.core`, an online STL monitor with interval robustness. Each rule is satisfied,
    violated or pending, and violations are detected at the earliest turn. Windows are in
    turns or seconds.
  - YAML rule packs (`niyamic-ai rules` validates and lints them).
  - Signal providers: mock, keyword, OpenJev (with a licence guard) and Claude.
  - Redaction for Indian identifiers.
  - Hash-chained decision traces (`niyamic-ai verify` replays them).
  - `Guard` and `niyamic-ai demo`.
- `Guard.quick`, `niyamic_ai.rule` and `MockProvider`: a 10-line quickstart with no API keys.
- `niyamic_ai.testing.assert_holds` and `assert_violates`, for testing agent conversations in
  pytest.
- Adapters: LangGraph `NiyamicAiNode`, Pipecat `NiyamicAiProcessor`, Claude Agent SDK
  `NiyamicAiHooks`.
- Exporters: Langfuse, OpenTelemetry and JSON. None of them send message text.
- `examples/callcentre_bfsi`: six rules, a synthetic dataset (main and paraphrase splits),
  a red-team suite, an evaluation with an LLM-judge baseline harness, and a notebook.
- `examples/langgraph_agent` and `examples/quickstart`.
- New documents:
  - `ARCHITECTURE.md`, with a generated graph diagram;
  - `docs/DATA_FLOWS.md`, `docs/THREAT_MODEL.md`, `docs/INCIDENT_RESPONSE.md` and
    `docs/MODEL_CARD.md`;
  - `docs/BENCHMARK.md` and `docs/blog/stl-vs-llm-judge.md`;
  - launch drafts in `docs/launch/` (not posted).
- `make check`, a pre-commit config with gitleaks, a CycloneDX SBOM target,
  `.env.example`, and optional extras (`langgraph`, `langfuse`, `otel`, `pipecat`,
  `redact`).

### Changed

- The README now leads with conversational guardrails. The robot-policy README moved to
  `docs/physical-ai.md`.

### Added (physical AI)

- Web GUI (`niyamic-ai gui`, `niyamic-ai-gui`, `[gui]` extra). It is a single-page app with no
  third-party scripts and a strict CSP. It can:
  - upload ODDs, specs and reports (tampered reports are rejected);
  - approve ODDs with a reviewer's token;
  - build MATLAB environments;
  - queue runs of registered policies and follow their jobs;
  - view reports: the verdict, bounds, a per-spec interval chart against the target, every
    run, and digest and signature checks.

  It has light and dark themes, binds to localhost by default and needs `NIYAMIC_AI_GUI_TOKEN`
  elsewhere. It shares the MCP server's workspace and rules.
- GUI **Documents** library: upload files or whole folders (structure kept, drag and drop or
  folder picker), browse a folder tree, preview, download, delete, and search full text.
  - Every PDF is inspected in an isolated, time- and memory-limited process (pypdf), then
    labelled as text, scanned (no text layer), password protected, owner-locked, with form
    fields, containing JavaScript (never run), or damaged.
  - Text, images, Office and CAD files are accepted; executables, scripts, HTML and SVG are
    refused.
  - Paths are validated, previews use short-lived signed links, and downloads are sandboxed
    attachments.
  - New test corpus: `tests/fakes/pdfs.py`.

- `model: simscape_battery` for the `matlab_mcp` backend. It uses Simscape Battery's
  *Battery Equivalent Circuit* block in a Simulink model built in memory. The model is
  stepped in fast restart, with the same controller, measurements and noise as the ECM.
- The Simscape plant reads every toolbox identifier from a validated `simscape_names` data
  map (defaults in `niyamic_ai/envbuild/simscape.py`). It is **unverified**: two model tests gate
  every run on it:
  - preflight checks all names against the installed blocks and lists what they offer;
  - the plant must agree with the ECM reference within tolerance.
- `examples/battery_bms/run_tuned_simscape.yaml`, and an opt-in real-MATLAB test
  (`NIYAMIC_AI_MATLAB_SIMSCAPE=1 pytest -m matlab`).
- CI job `matlab-templates`: GNU Octave parses every generated `.m` file and runs the ECM
  model, which must match the Python reference to machine precision.

### Changed

- ECM thermal model: the RC branch now dissipates `V1²/R1` (V1 averaged over the step),
  not `I²·R1`. Only transients change; the example verdicts and margins are unchanged.
- Environment template version 2: the controller and load profiles moved to their own files
  (`niyamic_ai_bms_controller.m`, `niyamic_ai_load_shape.m`), shared by both plants. Bundles carry
  both models' templates, and `params.json` names its model tests (`model_tests`).
  Rebuilt bundles get new hashes.

## [0.8.0] - 2026-10-08

### Changed

- Branding: authors, copyright, NOTICE and repository URLs updated. Schema `$id`s are now URNs (`urn:niyamic-ai:spec:...`). CI runs
  `scripts/check_branding.sh`, which fails on previous names in tracked files.
- ODD spec 0.5.0 (additive): top-level `ontology` (a bundled pack or a path), parameter
  `ontology_ref`, and `grounding` keys for any backend. Validation gains an ontology pass.
  The entry must exist and not be a signal, the type and unit must match, and ranges or
  values must lie within the entry's.
- Ontology spec 0.3.0 (additive): `signal` entries (runtime trace channels), `runtime_signal`
  on parameters, `provenance`, and ids that allow upper case (`ambient_temp_C`).
- Backends may implement `prepare(scenarios, policy)` to run a batch in bulk.

### Added

- `battery` ontology pack: 11 BMS test parameters grounded to the MATLAB model, and 6
  signals. Its rendered skill is in `skills/ontology-battery/`.
- **MCP server** (`niyamic-ai-mcp`, `niyamic-ai mcp serve`):
  - tools: `niyamic_ai_ontology_resolve`, `niyamic_ai_author_odd`, `niyamic_ai_validate`,
    `niyamic_ai_approve_odd`, `niyamic_ai_build_environment`, `niyamic_ai_run`, `niyamic_ai_job_status`,
    `niyamic_ai_job_result`, `niyamic_ai_test_report`, `niyamic_ai_verify_report` and `niyamic_ai_plan`;
  - resources: `niyamic-ai://ontology|odd|env|report/...` and `niyamic-ai://policies`;
  - the `evaluate_policy` prompt.
- How the MCP server works:
  - transports: stdio, and streamable HTTP on 127.0.0.1 with a bearer token or Entra ID auth;
  - async jobs in SQLite that survive restarts, one at a time by default;
  - a `policies.yaml` allowlist;
  - out-of-band ODD approval with HMAC tokens (`niyamic-ai approve`);
  - unknown arguments rejected, state-changing tools annotated for approval, and redacted
    logging.
- `niyamic_ai/envbuild`: content-hashed environment bundles generated from templates (MATLAB ECM
  cell model, batch driver, model unit tests), and `niyamic-ai env build`.
- `matlab_mcp` backend: an MCP client to the MATLAB MCP server.
  - Runs scenarios in batches and records the MATLAB release and toolboxes.
  - Runs model unit tests before the policy, and records per-scenario errors.
  - Passes only allowlisted environment variables to the server.
- Niyamic-ai MATLAB worker (`niyamic-ai-matlab-worker`), for MATLAB on another machine. It serves a
  data-only HTTPS API, rebuilds bundles from its own templates, and refuses hash mismatches.
  The MATLAB MCP server itself is never on the network.
- `examples/battery_bms`: a BMS charge controller with three configs:
  - the baseline, which FAILs;
  - the retuned controller, which PASSes;
  - a rare-event config with importance sampling.
- A fake MATLAB MCP server in `tests/fakes/` for CI.
- `niyamic-ai test` (expected verdicts, JUnit XML, signing), `niyamic_ai/ledger/junit.py`, and
  `niyamic_ai.testing.assert_verdict` for pytest.
- `niyamic_ai/runner.py`: the single evaluation path behind `niyamic-ai run`, `niyamic-ai test` and MCP
  jobs.
- `.github/workflows/niyamic-ai-gate.yml`: a reusable CI gate that writes JUnit, the evidence
  artifact and a job summary.
- `deploy/foundry`, for hosting option (b): Container Apps plus a MATLAB VM worker.
  - a Dockerfile and a Container Apps spec;
  - a systemd unit for the worker;
  - `create_agent.py`, using azure-ai-projects 2.x, with approval required for run, build
    and approve;
  - `deploy.md`.
- Extras: `[mcp]`, `[matlab]`, `[azure]`.
- Docs: `mcp-server.md`, `mcp-clients.md` and `agent-playbook.md`; the `matlab_mcp`
  sections in `backends.md` and `cli.md`.

## [0.7.0] - 2026-10-03

### Added

- Tree-shaped ontology (ontology spec 0.2.0). Nodes have an id, a label, a one-line
  definition, aliases, a parent and a status (`draft` or `approved`). Leaves are parameters
  with units, bounds, a distribution and grounding. Roots are the ODD categories. The
  bundled `core` ontology is now a tree of 31 parameters in 18 groups. Flat 0.6 ontologies
  still load.
- `niyamic-ai ontology validate` enforces at most 15 children per node (`max_children`), which
  leaves room for "none" in Laya's option budget. CI runs it on the core ontology.
- `niyamic-ai ontology regroup`: when a node has more than 15 children, Claude proposes
  intermediate groups. Niyamic-ai validates the proposal and sends problems back for a retry
  (taken ids, a child in two groups, groups of fewer than 2 or more than 15 children, still
  over the limit). It then writes the groups as `status: draft`, with their members moved
  under them, for a human to approve.
- `niyamic-ai ontology render` generates an LLM skill from the ontology: `SKILL.md` (naming
  conventions, units, distributions, grounding, branches, worked examples) and
  `references/<branch>.md`. The rendered core skill is committed in
  `skills/ontology-core/`, and CI fails if it is stale. `niyamic-ai author` sends `SKILL.md` with
  extraction and only the touched branches' references with miss authoring, and records
  `skill_sha256` in the ODD.
- `laya-tree` resolver: Laya walks the tree level by level with a beam (keeps the
  runner-up when close), the path probability is the product of its steps, and "none"
  below a group becomes the new entry's placement (`resolution.path`,
  `resolution.placement`, `provenance.ontology_parent`). Loads fine-tuned checkpoints from
  a directory.
- Approval log (`niyamic-ai ontology log`, also written by `niyamic-ai ontology add`): phrase → leaf
  records with the resolver's original decision. New entries are logged as "none" at their
  group, with a snapshot of the options shown at the time. `niyamic-ai ontology paraphrase` adds
  synthetic paraphrases tagged `source: synthetic`.
- Laya fine-tuning (`niyamic_ai.finetune`, see `docs/laya-finetuning.md`):
  - `niyamic-ai laya dataset`: one example per tree level from the current tree, with a stable
    train/held-out split, held-out data from human approvals only, and no paraphrase of a
    held-out phrase in training.
  - `niyamic-ai laya items`: tokenizes rows into the training-item format of Laya's fine-tuning
    script.
  - `niyamic-ai laya eval`: a promotion gate on per-level accuracy and calibration.
  - `niyamic-ai laya due`: says when retraining is due.

### Changed

- ODD spec 0.4.0 (additive): `provenance.ontology_parent`, and `resolution.path`,
  `resolution.placement` and `resolution.unit`.
- Miss authoring places each new entry under an existing group.

## [0.6.0] - 2026-10-03

### Added

- Ontology-resolved ODD authoring. `niyamic-ai author` runs LLM → shortlist → resolver → LLM:
  Claude extracts candidate parameters with ranges, an embedding shortlist keeps the top-k
  ontology entries per candidate, a resolver picks the matching entry or `none` with a
  probability, and Claude writes definitions only for the misses (flagged
  `new_ontology_entry`). Matched parameters take the ontology's name, unit, bounds,
  distribution and grounding. See [docs/ontology.md](docs/ontology.md).
- Resolver plug-ins (`niyamic_ai.odd.resolve`): `exact` (string match on names and synonyms),
  `laya` (the open-weight Laya decision model run locally, `pip install "niyamic-ai[laya]"`, no
  API key), `llm` (Claude, one call for all candidates), or `module:attribute`.
- Parameter ontologies (`niyamic_ai.odd.ontology`): a versioned schema
  (`niyamic-ai schema ontology`), a bundled `core` ontology with 31 entries, and
  `niyamic-ai ontology list` / `niyamic-ai ontology add` to grow the ontology from approved ODDs.
- Shortlist embedders: `hashing` (local, no dependencies) or
  `sentence-transformers[:MODEL]`.

### Changed

- ODD spec 0.3.0 (additive): provenance `source: ontology`, `resolution` (resolver, model,
  decision, probability, phrase, shortlist, ontology), `new_ontology_entry` and
  `also_mentioned_as`. Reports embed the ODD, so the evidence shows why "murky water"
  became `turbidity`.
- Parameters with `source: ontology` need human approval, like `source: llm`.
- `niyamic-ai author` resolves against the `core` ontology with the `exact` resolver by default;
  `--ontology none` restores the 0.5 behaviour (Claude writes every parameter).

## [0.5.0] - 2026-10-02

### Added

- Batched trace files: many traces per Parquet file in `.niyamic-ai/store/batches/`, one row per
  trace and signal, sorted by address with small row groups, content-addressed batch
  names. Addresses are unchanged (`trace_sha256`), so reports and the index need no
  change. In the home-robot example: 3 files and 7.5 MB instead of 2,962 files holding
  16.4 MB (35 MB of disk blocks).
- `niyamic-ai store stats` and `niyamic-ai store compact` (packs Niyamic-ai 0.4 single-file traces into
  batches, verifying every trace before deleting its file).
- `Store.flush()`; `niyamic-ai run --store` writes traces before the report that references them.

### Changed

- The trace store writes batches by default; single-file traces remain readable and can
  still be written with `layout="single"`.

## [0.4.0] - 2026-10-02

### Added

- Evidence store (`pip install "niyamic-ai[store]"`, `niyamic_ai.store`): traces saved as Parquet in
  a content-addressed store at the `trace_sha256` reports already record, verified on
  read; a `Store` interface with a local filesystem + DuckDB implementation.
- Evidence index: a versioned star schema (`niyamic_ai/spec/index_v1.sql`) derived from
  reports, with dimensions for ODD, policy version, spec, backend and scenario, and facts
  for verdicts, rollouts, per-spec robustness and feedback. Rebuildable from reports;
  modified reports are rejected and cannot displace genuine ones.
- `niyamic-ai run --store`, `niyamic-ai index [--rebuild]`, `niyamic-ai history` (verdicts per policy
  version, grouped by test suite, regressions flagged, `--fail-on-regression` for CI) and
  `niyamic-ai query`.
- Run config keys `policy_name`, `policy_version` and `store`; `--policy-name` and
  `--policy-version` on `niyamic-ai run`.
- `trace_sink` option on `niyamic_ai.evaluate`.
- Home-robot release 1.2.0 config for the history demo.

## [0.3.0] - 2026-10-02

### Added

- Improvement loop (`niyamic-ai improve`, `niyamic_ai.improve`): diagnose, collect feedback, build
  a failure-focused curriculum, train, and re-certify candidate and incumbent on fresh
  held-out scenarios, promoting only when the candidate is no worse (with optional
  no-regression guards on specs such as task completion). Writes a sealed loop report
  linking every evidence report.
- Safety-margin reward from STL robustness, and a bounded preference reward.
- Human feedback: pair selection, file, CLI and scripted labelers, and a Bradley-Terry
  reward model over run features.
- Expert demonstrations: recording and loading, and behavior-cloning pretraining.
- Plug-in trainers: built-in parameter search, an external-command trainer that exports
  each cycle's data for any RL/RLHF framework, or any Python class.
- `FixedScenarioSampler`.
- Home-robot improvement example with a simulated operator and recorded sessions.
- README: SceneSmith setup steps and the improvement loop.

### Changed

- Modules loaded from run configs can import modules next to them.

## [0.2.0] - 2026-10-02

### Added

- SceneSmith integration (`backend: scenesmith`): per-scenario scene prompts, scene
  generation with SceneSmith (cached), the policy contract from SceneSmith's robot
  evaluation, and task validation with SceneSmith's validator, exposed as `task_score`,
  `task_success` and `requirements_met` signals.
- Scene prompt writers: template, and Claude (cached, recorded in the report).
- `niyamic_ai.secrets`: keys from environment variables or a private secrets file; `Secret`
  values that never print; fingerprints (`sha256`, `hmac`, `none`) in reports; redaction
  of logs, errors, subprocess output and reports; minimal subprocess environments.
- `niyamic-ai secrets status` and `niyamic-ai secrets scan`; CI scans the repository for keys.
- Run configs: `credentials.fingerprint`; configs containing credentials are rejected.
- Reports record backend settings, per-run backend details and credential fingerprints.
- SceneSmith pick-and-place example.

### Changed

- The step-by-step simulator bridge is now `SceneClientBackend`; `SceneSmithBackend` is
  the SceneSmith pipeline.
- HMAC signing and verification keys are read through `niyamic_ai.secrets`.
- Python modules referenced from run configs are loaded from the config's directory by
  path, so two configs with a same-named `policy.py` no longer collide.

## [0.1.0] - 2026-10-02

### Added

- ODD meta-schema `0.2.0` with semantic validation, safe constraint expressions, nominal
  distributions and provenance tracking.
- LLM-assisted ODD authoring with Claude (`niyamic-ai author`, optional `llm` extra).
- STL safety-spec files with schema validation and RTAMT robustness scoring.
- Samplers: Monte Carlo, stratified (Latin hypercube), cross-entropy importance sampling
  with a defensive mixture, and log replay.
- Backends: built-in 2D home-robot simulator, log replay, SceneSmith bridge, and a
  function adapter for custom simulators and HIL rigs.
- Statistical verdicts: Clopper-Pearson and weighted failure-probability bounds, ODD
  coverage, and the PASS / FAIL / INCONCLUSIVE decision rule.
- Evidence ledger: canonical digests, HMAC-SHA256 and Ed25519 signatures, verification.
- Runtime monitors using past-time STL.
- `niyamic-ai` command-line tool: `validate`, `sample`, `run`, `verify`, `plan`, `author`,
  `schema`.
- Home-robot and log-replay examples, documentation, tests, and CI.

### Changed

- Packaging moved to the repository root; `pip install .` now works.
