# SPDX-License-Identifier: Apache-2.0
"""Structural (JSON Schema) and semantic validation of ODD documents."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import jsonschema

from niyamic_ai.odd.constraints import ConstraintError, compile_constraints
from niyamic_ai.odd.model import ODD
from niyamic_ai.spec import load_schema

if TYPE_CHECKING:
    from niyamic_ai.odd.ontology import Ontology


class ODDValidationError(ValueError):
    """Raised when an ODD document is invalid."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("invalid ODD:\n  - " + "\n  - ".join(errors))
        self.errors = errors


@dataclass
class ValidationReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def check_odd(data: dict[str, Any], *, strict: bool = False,
              ontology: Ontology | None = None,
              base_dir: str | Path | None = None) -> ValidationReport:
    """Validate an ODD document and return all errors and warnings.

    With ``strict=True``, machine-drafted parameters (LLM or ontology) that a human has not
    approved are errors instead of warnings.

    Parameters with an ``ontology_ref`` are checked against the ontology: ``ontology`` if
    given, otherwise the document's ``ontology`` (a bundled pack name, or a path relative to
    ``base_dir``). The entry must exist, have a compatible type and unit, and the
    parameter's range or values must lie within the entry's.
    """
    from niyamic_ai.sampler.distributions import DistributionError, distribution_for

    report = ValidationReport()
    validator = jsonschema.Draft202012Validator(load_schema("odd"))
    for err in sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path)):
        where = "/".join(str(p) for p in err.absolute_path) or "<root>"
        report.errors.append(f"{where}: {err.message}")
    if report.errors:
        return report

    odd = ODD.from_dict(data)
    seen: set[str] = set()
    for p in odd.parameters:
        if p.name in seen:
            report.errors.append(f"parameters: duplicate parameter name {p.name!r}")
        seen.add(p.name)

        if p.is_numeric and p.values is not None:
            report.warnings.append(f"{p.name}: 'values' is ignored for {p.type} parameters")
        if not p.is_numeric and p.range is not None:
            report.warnings.append(f"{p.name}: 'range' is ignored for {p.type} parameters")
        if p.type == "categorical" and p.values and len(set(map(repr, p.values))) != len(p.values):
            report.errors.append(f"{p.name}: 'values' must be unique")
        try:
            distribution_for(p)
        except DistributionError as exc:
            report.errors.append(str(exc))
        if p.default is not None and not _in_domain(p, p.default):
            report.errors.append(f"{p.name}: default {p.default!r} is outside the domain")
        if not p.approved:
            source = p.provenance.get("source")
            msg = f"{p.name}: {source}-drafted parameter has not been approved by a human"
            (report.errors if strict else report.warnings).append(msg)

    try:
        for c in compile_constraints(odd.constraints):
            unknown = c.names - seen
            if unknown:
                report.errors.append(
                    f"constraint {c.expression!r} references unknown parameters: "
                    + ", ".join(sorted(unknown))
                )
    except ConstraintError as exc:
        report.errors.append(str(exc))
    _check_ontology_refs(odd, report, ontology, base_dir)
    return report


def _norm_unit(unit: str | None) -> str:
    return "".join((unit or "").lower().split())


def _check_ontology_refs(odd: ODD, report: ValidationReport, ontology: Ontology | None,
                         base_dir: str | Path | None) -> None:
    from niyamic_ai.odd.ontology import OntologyError, resolve_ontology

    refs = [p for p in odd.parameters if p.ontology_ref]
    if not refs:
        return
    onto = ontology
    if onto is None:
        if not odd.ontology:
            report.errors.append("parameters use ontology_ref, but the document names no "
                                 "'ontology'")
            return
        try:
            onto = resolve_ontology(odd.ontology, base_dir)
        except (OntologyError, FileNotFoundError) as exc:
            report.errors.append(f"ontology: {exc}")
            return
    for p in refs:
        ref = p.ontology_ref
        if ref not in onto:
            kind = "a runtime signal, not a parameter" if onto.has_node(ref) else "not an entry"
            report.errors.append(f"{p.name}: ontology_ref {ref!r} is {kind} of {onto.ref}")
            continue
        e = onto[ref]
        if e.type != p.type and not (e.is_numeric and p.is_numeric):
            report.errors.append(f"{p.name}: type {p.type} does not match {ref} ({e.type})")
            continue
        if e.unit and p.unit and _norm_unit(e.unit) != _norm_unit(p.unit):
            report.errors.append(f"{p.name}: unit {p.unit!r} does not match {ref} ({e.unit!r})")
        if p.is_numeric and p.range is not None and e.range is not None:
            lo, hi = e.range
            if p.range[0] < lo or p.range[1] > hi:
                report.errors.append(
                    f"{p.name}: range [{p.range[0]:g}, {p.range[1]:g}] is outside {ref}'s "
                    f"allowed range [{lo:g}, {hi:g}]")
        if p.type == "categorical" and p.values and e.values:
            extra = [v for v in p.values if v not in e.values]
            if extra:
                report.errors.append(f"{p.name}: values {extra} are not allowed by {ref}")


def _in_domain(p: Any, value: Any) -> bool:
    if p.is_numeric:
        return isinstance(value, (int, float)) and p.range[0] <= value <= p.range[1]
    return value in p.domain


def validate_odd(data: dict[str, Any], *, strict: bool = False,
                 ontology: Ontology | None = None,
                 base_dir: str | Path | None = None) -> ODD:
    """Validate an ODD document and return it as an :class:`ODD`, or raise."""
    report = check_odd(data, strict=strict, ontology=ontology, base_dir=base_dir)
    if not report.ok:
        raise ODDValidationError(report.errors)
    return ODD.from_dict(data)
