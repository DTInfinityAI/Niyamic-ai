// Reference translation of ../policy.yaml's static rules to Cedar.
// Not run in this repository's CI (there is no Cedar engine here).
//
// Entities: principals of type Agent; resources carry an `env` attribute. The PDP keeps
// the temporal rules and passes their outcome as context.temporal_ok.
//
// Cedar answers only Allow or Deny. "Needs approval" is modelled as a forbid that an
// approval lifts: the caller asks again with context.approved = true once a human has
// signed off.

permit (principal is Agent, action in [Action::"restart_pod", Action::"scale_up"], resource)
  when { resource.env != "prod" };

permit (principal is Agent, action in [Action::"restart_pod", Action::"scale_up"], resource)
  when { resource.env == "prod" && ["SEV1", "SEV2"].contains(context.severity) };

permit (principal, action == Action::"scale_down", resource)
  when { resource.env == "prod" && context.error_budget_left.greaterThanOrEqual(decimal("0.2")) };

permit (principal, action == Action::"delete_data", resource)
  when { context has approvals && context.approvals >= 2 };

permit (principal, action == Action::"rollout_undo", resource);

// forbid always overrides permit.
forbid (principal, action == Action::"delete_data", resource)
  unless { context has approvals && context.approvals >= 2 };

forbid (principal, action == Action::"rollout_undo", resource)
  when { resource.env == "prod" }
  unless { context has approved && context.approved };

forbid (principal, action, resource)
  when { resource.env == "prod" && context has change_freeze && context.change_freeze };

forbid (principal, action, resource)
  unless { context has temporal_ok && context.temporal_ok };
