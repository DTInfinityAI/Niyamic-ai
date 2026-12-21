# Reference translation of ../policy.yaml's static rules to Rego, for teams whose
# standard is OPA. Use it with niyamic_ai.pdp.OpaPolicy(url, "agent/actions/decision").
# Not run in this repository's CI (there is no OPA binary here).
#
# The PDP keeps the temporal rules (restart budget, error-rate trends) and passes their
# outcome in as input.context.temporal_ok, plus the per-rule details in input.temporal.
package agent.actions

import rego.v1

default decision := "deny"

decision := "deny" if {
	forbidden
} else := "approve_required" if {
	needs_approval
} else := "allow" if {
	permitted
}

# A missing or false temporal_ok is a deny: unknown facts fail safe.
forbidden if not input.context.temporal_ok

forbidden if {
	input.action == "delete_data"
	not two_approvals
}

forbidden if {
	input.env == "prod"
	input.context.change_freeze == true
}

two_approvals if input.context.approvals >= 2

needs_approval if {
	input.action == "rollout_undo"
	input.env == "prod"
}

permitted if {
	startswith(input.principal, "agent:")
	input.action in {"restart_pod", "scale_up"}
	input.env != "prod"
}

permitted if {
	startswith(input.principal, "agent:")
	input.action in {"restart_pod", "scale_up"}
	input.env == "prod"
	input.context.severity in {"SEV1", "SEV2"}
}

permitted if {
	input.action == "scale_down"
	input.env == "prod"
	input.context.error_budget_left >= 0.2
}

permitted if {
	input.action == "delete_data"
	two_approvals
}
