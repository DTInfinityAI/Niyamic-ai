# SPDX-License-Identifier: Apache-2.0
"""Plain-language YAML rules compiled to STL formulas.

A rule file holds one rule, or a list under ``rules:``::

    id: no_sensitive_credentials
    description: Never ask for an OTP, PIN or full card number.
    signals: [asks_sensitive_credential]
    formula: always(asks_sensitive_credential < {threshold})
    thresholds: {threshold: 0.5}
    severity: critical          # info | low | medium | high | critical
    action: block               # block | rewrite | alert | handoff
    hard_block: true            # a miss fails the regression suite

``{name}`` placeholders in the formula are filled from ``thresholds``.
"""

from niyamic_ai.rules.model import (
    ACTIONS,
    SEVERITIES,
    CompiledRule,
    Rule,
    RuleError,
    RulePack,
    compile_rule,
    lint,
    load_pack,
    load_rules,
    validate,
)

__all__ = [
    "ACTIONS",
    "SEVERITIES",
    "CompiledRule",
    "Rule",
    "RuleError",
    "RulePack",
    "compile_rule",
    "lint",
    "load_pack",
    "load_rules",
    "validate",
]
