# Local checks. `make check` runs what CI would run (CI is paused).
PY ?= python
SRC = niyam tests examples/callcentre_bfsi examples/langgraph_agent scripts

.PHONY: check lint type test audit secrets sbom arch demo

check: lint type test audit secrets arch

lint:
	$(PY) -m ruff check niyam tests examples/callcentre_bfsi examples/langgraph_agent

type:
	$(PY) -m mypy --ignore-missing-imports --follow-imports=silent niyam/core niyam/rules niyam/signals niyam/redact niyam/trace niyam/guard.py niyam/exporters niyam/adapters niyam/evaluation.py

test:
	$(PY) -m pytest -q

audit:
	$(PY) -m pip_audit --skip-editable --progress-spinner off

secrets:
	@command -v gitleaks >/dev/null 2>&1 && gitleaks detect --no-banner --redact -c .gitleaks.toml || echo "gitleaks not installed: skipped (pre-commit runs it)"

arch:
	$(PY) scripts/gen_architecture.py --check

sbom:
	$(PY) -m cyclonedx_py environment --of JSON -o sbom.cdx.json
	@echo "wrote sbom.cdx.json"

demo:
	niyam demo
