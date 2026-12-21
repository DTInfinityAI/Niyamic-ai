# Policy decision point

An agent that can act (restart a pod, refund a customer, delete data) should not decide for
itself whether it may. `niyamic_ai.pdp` is a small **policy decision point**: the executor asks
it before every action and acts only on `allow`.

```
agent ─▶ planner ─▶ executor ──intent──▶ PDP ──▶ allow | needs_approval | deny
                       │                  ▲
                       │ executed action  │ temporal_ok (STL over actions + metrics)
                       └──────────────────┘
```

## Rules of the design

- **Structured facts in, never the prompt.** An intent has `principal`, `on_behalf_of`,
  `action`, `resource`, `env` and a `context` of typed attributes that the policy declares.
  Every string must be an identifier (no spaces), unknown fields are refused, and an undeclared
  context attribute is refused. There is nowhere to put a prompt, so a prompt injection cannot
  reach the decision.
- **Default deny.** Precedence is `forbid` > `approve` (needs a human) > `permit` > deny.
- **A missing fact never satisfies a condition.** `{gte: 2}` on an absent `approvals` is false,
  so an `unless` cannot be met by leaving a field out.
- **Time is first class.** Rules about sequences ("no more than two restarts in 15 minutes",
  "no scale-down while errors rise", "a rollback after a recent deploy needs approval") are
  past-time STL formulas over the stream of executed actions and metrics. Their result reaches
  the policy as `context.temporal_ok`, which callers may not set.
- **Fails closed.** Missing metric data in a rule's window, an unreachable OPA server, an
  unknown answer or a bad request all give `deny`.
- **Every decision is evidence.** Decisions, executed actions and refused requests go to a
  hash-chained audit log (`niyamic-ai verify` checks it) with the policy name and version
  (`<version>+<sha256 prefix>` of the file). Refused requests are logged without their body.
- **Shadow mode.** Run a candidate policy beside the enforced one: its answer is logged with
  `agrees: true/false` and never enforced.

## A policy

[`examples/pdp/policy.yaml`](https://github.com/DTInfinityAI/Niyamic-ai/blob/main/examples/pdp/policy.yaml)
is a policy for an SRE agent. In short:

```yaml
name: sre-agent-actions
version: "1"
schema:
  context:
    severity: {type: string, enum: [SEV1, SEV2, SEV3, SEV4]}
    approvals: {type: integer}
rules:
  - id: prod_rollback_needs_approval
    effect: approve
    when: {action: rollout_undo, env: prod}
  - id: delete_needs_two_approvals
    effect: forbid
    when: {action: delete_data}
    unless: {context.approvals: {gte: 2}}
temporal:
  scope: resource            # each resource has its own history
  horizon_s: 3600
  on_missing: deny
  metrics: [error_rate]
  derived:
    restarts_15m: {count: {action: restart_pod}, window_s: 900}
    error_rate_change_5m: {change: error_rate, window_s: 300}
  rules:
    - id: restart_budget
      applies_to: {action: restart_pod}
      formula: restarts_15m <= 2
    - id: scale_down_after_quiet_period
      applies_to: {action: scale_down}
      formula: historically[0s:600s](error_rate < 0.02)
```

Conditions: a value means equals, a list means one of, or use an operator: `not`, `in`,
`not_in`, `prefix`, `gt`, `gte`, `lt`, `lte`. Keys are intent fields or `context.<name>`.

Temporal signals:

| Signal | Meaning |
|---|---|
| `act_<action>` | 1 at a sample where that action was executed (or is being asked for), else 0 |
| a metric | the last reported value, held until the next report |
| `count` derived | executed actions matching a condition in the last `window_s` seconds, plus the one being asked for |
| `change` derived | the metric now minus its value `window_s` seconds ago |

Temporal formulas may only look back (`once`, `historically`, `since`), every window needs
bounds in seconds, and no window may reach past `horizon_s`. Metrics can be tagged with intent
fields (`{"resource": "deploy/cart"}`) to apply to one scope; untagged metrics apply to every
scope.

## Running it

```bash
niyamic-ai pdp check examples/pdp/policy.yaml examples/pdp/intent.json   # one decision as JSON
niyamic-ai pdp test  examples/pdp/policy.yaml examples/pdp/incidents.yaml # replay incidents; exit 1 on a mismatch
NIYAMIC_AI_PDP_TOKEN=... niyamic-ai pdp serve examples/pdp/policy.yaml --audit pdp.jsonl --shadow candidate.yaml
```

The service listens on `127.0.0.1:8282` by default and needs `Authorization: Bearer <token>`
when `NIYAMIC_AI_PDP_TOKEN` is set (from the environment or the secrets file; see
[secrets](secrets.md)).

| Endpoint | Body | Returns |
|---|---|---|
| `POST /v1/decide` | an intent | `decision`, `reason`, `decision_id`, `intent`, `matched`, `temporal`, `temporal_ok`, `policy`, and `shadow` / `record_hash` when set |
| `POST /v1/executed` | `{"intent", "t"?, "decision_id"?}` | records the action in the temporal stream |
| `POST /v1/metrics` | `{"metrics": {...}, "t"?, "tags"?}` | records metric samples |
| `GET /v1/policy` | | enforced and shadow policy name and version |
| `GET /healthz` | | `{"ok": true}` |

A bad request returns 400 with `"decision": "deny"`, so a careless client still fails closed.

In Python:

```python
from niyamic_ai.pdp import Policy, PolicyDecisionPoint
from niyamic_ai.trace import TraceWriter

pdp = PolicyDecisionPoint(Policy.load("policy.yaml"), audit=TraceWriter("pdp.jsonl"))
d = pdp.decide({"principal": "agent:executor", "on_behalf_of": "user:oncall",
                "action": "restart_pod", "resource": "deploy/checkout", "env": "prod",
                "context": {"severity": "SEV2"}})
if d.allowed:
    run_the_action()
    pdp.executed(d.intent, decision_id=d.decision_id)
```

## Replaying incidents

A cases file replays a timeline of metrics, executed actions and decisions with the expected
answer, so a policy change is tested like code
([`examples/pdp/incidents.yaml`](https://github.com/DTInfinityAI/Niyamic-ai/blob/main/examples/pdp/incidents.yaml)):

```yaml
defaults:
  intent: {principal: "agent:executor", on_behalf_of: "user:oncall", resource: deploy/checkout, env: prod}
cases:
  - name: restart budget
    steps:
      - {t: 0,   executed: {action: restart_pod}}
      - {t: 60,  executed: {action: restart_pod}}
      - {t: 120, decide: {action: restart_pod, context: {severity: SEV2}}, expect: deny}
```

## OPA or Cedar instead of YAML rules

The built-in rules cover attribute checks. If you already run
[OPA](https://www.openpolicyagent.org/) or prefer [Cedar](https://www.cedarpolicy.com/), keep
your policy there and use the PDP for the intent schema, the temporal rules, audit and shadow
mode:

- `OpaPolicy(url, "agent/actions/decision", schema=..., temporal=...)` posts the intent, with
  `context.temporal_ok` and the per-rule temporal results, to OPA's data API. The answer must be
  `allow`, `deny` or `approve_required`; anything else, or no answer, is `deny`. A temporal
  `forbid` still wins over OPA's `allow`.
  [`examples/pdp/opa/agent_actions.rego`](https://github.com/DTInfinityAI/Niyamic-ai/blob/main/examples/pdp/opa/agent_actions.rego)
  is the same policy in Rego.
- [`examples/pdp/cedar/agent_actions.cedar`](https://github.com/DTInfinityAI/Niyamic-ai/blob/main/examples/pdp/cedar/agent_actions.cedar)
  shows the same rules in Cedar, with `temporal_ok` passed in the Cedar context. Cedar has no
  "needs approval" effect, so it is modelled as `forbid ... unless context.approved`.

Neither OPA nor Cedar handles sequences over time on its own; that is the part the temporal
rules add.

## Limits

- The temporal stream is in memory. Restarting the service forgets recent actions, which makes
  count rules more permissive until the window refills; replay the audit log, or put the PDP
  behind one long-lived process per scope.
- One PDP instance holds one stream. Run one instance per cluster, or route by scope.
- The PDP decides; it does not enforce. Pair it with a broker that issues a one-action
  credential only on `allow`, so an executor that skips the check cannot act.
