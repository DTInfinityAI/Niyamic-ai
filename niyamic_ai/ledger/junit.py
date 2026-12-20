# SPDX-License-Identifier: Apache-2.0
"""JUnit XML from an evidence report, for CI systems that show test results.

One ``<testsuite>`` per report, with a ``verdict`` test case for the overall verdict and one
test case per STL spec. The XML is a *view* of the report: it is derived from the signed
report, never the other way round, and it carries the report digest so a reader can find the
evidence behind it.

Per-spec rule, with ``p_max`` the verdict's ``max_failure_prob``, at the verdict's confidence:

- deciding spec (its severity is in ``fail_on``): passes if the upper bound on its violation
  probability is at most ``p_max``; fails if the lower bound is above ``p_max`` (FAIL) or the
  runs could not show either (INCONCLUSIVE);
- other specs are informational: they pass, and their numbers are in ``system-out``.

The ``verdict`` test case passes only when the report's verdict is ``PASS``.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any


def spec_status(est: dict[str, Any], p_max: float) -> str:
    if est["upper"] <= p_max:
        return "PASS"
    if est["lower"] > p_max:
        return "FAIL"
    return "INCONCLUSIVE"


def _fmt(est: dict[str, Any]) -> str:
    return (f"{est['failures']} violations in {est['n']} runs; estimate {est['estimate']:.4g}, "
            f"{est['confidence']:.0%} bounds [{est['lower']:.4g}, {est['upper']:.4g}] "
            f"({est['method']})")


def suite_element(report: dict[str, Any], *, suite_name: str | None = None) -> ET.Element:
    """One ``<testsuite>`` for one report."""
    inputs, results = report["inputs"], report["results"]
    vc = inputs["verdict_config"]
    p_max, fail_on = vc["max_failure_prob"], vc["fail_on"]
    odd = inputs["odd"]
    name = suite_name or inputs.get("policy_name") or inputs.get("policy", "policy")
    digest = report["integrity"]["body_sha256"]
    duration = sum(r.get("duration_s") or 0.0 for r in report["runs"])

    cases: list[ET.Element] = []
    failures = 0

    verdict = results["verdict"]
    case = ET.Element("testcase", classname=f"niyamic_ai.{name}", name="verdict",
                      time=f"{duration:.3f}")
    if verdict["status"] != "PASS":
        failures += 1
        ET.SubElement(case, "failure", message=f"verdict {verdict['status']}",
                      type=verdict["status"]).text = "\n".join(verdict["reasons"])
    ET.SubElement(case, "system-out").text = "\n".join(
        [f"verdict {verdict['status']}", *verdict["reasons"],
         f"failure probability: {_fmt(results['failure_probability'])}"])
    cases.append(case)

    for spec in inputs["specs"]:
        est = results["per_spec"][spec["name"]]
        case = ET.Element("testcase", classname=f"niyamic_ai.{name}.specs", name=spec["name"],
                          time="0")
        out = [f"{spec.get('severity', '')}: {spec.get('description', '')}".strip(": "),
               f"formula: {spec['formula']}", _fmt(est)]
        if spec.get("severity") in fail_on:
            status = spec_status(est, p_max)
            out.append(f"{status} against max_failure_prob {p_max:g}")
            if status != "PASS":
                failures += 1
                ET.SubElement(case, "failure", type=status,
                              message=f"{spec['name']}: {status} (upper bound "
                                      f"{est['upper']:.4g} vs {p_max:g})").text = _fmt(est)
        else:
            out.append(f"informational (severity {spec.get('severity')} is not in fail_on)")
        ET.SubElement(case, "system-out").text = "\n".join(out)
        cases.append(case)

    suite = ET.Element("testsuite", name=f"niyamic_ai.{name}", tests=str(len(cases)),
                       failures=str(failures), errors="0", skipped="0",
                       time=f"{duration:.3f}", timestamp=report.get("created_at", ""))
    props = ET.SubElement(suite, "properties")
    for key, value in [("report_digest", digest),
                       ("niyamic_ai_version", report.get("niyamic_ai_version", "")),
                       ("odd", f"{odd.get('name')}@{odd.get('version')}"),
                       ("odd_sha256", inputs.get("odd_sha256", "")),
                       ("policy", inputs.get("policy", "")),
                       ("policy_version", inputs.get("policy_version", "")),
                       ("n_runs", str(results["n_runs"])),
                       ("n_errors", str(results["n_errors"])),
                       ("signed", str("signature" in report["integrity"]).lower())]:
        ET.SubElement(props, "property", name=key, value=str(value))
    suite.extend(cases)
    return suite


def to_junit(reports: dict[str, Any] | list[dict[str, Any]], *,
             suite_name: str | None = None) -> str:
    """JUnit XML for one report, or a list of reports (one test suite each)."""
    many = reports if isinstance(reports, list) else [reports]
    suites = [suite_element(r, suite_name=suite_name if len(many) == 1 else None)
              for r in many]
    root = ET.Element("testsuites", name="niyamic_ai",
                      tests=str(sum(int(s.get("tests", 0)) for s in suites)),
                      failures=str(sum(int(s.get("failures", 0)) for s in suites)),
                      errors="0",
                      time=f"{sum(float(s.get('time', 0)) for s in suites):.3f}")
    root.extend(suites)
    ET.indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, "unicode") + "\n"


def write_junit(reports: dict[str, Any] | list[dict[str, Any]], path: str,
                **kwargs: Any) -> None:
    from pathlib import Path

    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(to_junit(reports, **kwargs), "utf-8")
