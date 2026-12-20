# Contributing to Niyamic-ai

Thanks for helping make robot policies safer to deploy.

## Set up

```bash
git clone https://github.com/DTInfinityAI/Niyamic-ai.git
cd Niyamic-ai
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,sign]"
```

## Before opening a pull request

```bash
ruff check .
pytest
```

Both run in CI on Python 3.10, 3.11 and 3.12.

## Guidelines

- Keep changes focused, and add tests for new behaviour and bug fixes.
- Statistical changes need a test that checks the numbers against a known result or a
  large Monte Carlo baseline.
- Changes to `niyamic_ai/spec/*.schema.json` are format changes: update
  [`docs/odd-spec.md`](docs/odd-spec.md) or [`docs/stl-specs.md`](docs/stl-specs.md) and
  bump the spec version.
- Update the docs and [`CHANGELOG.md`](CHANGELOG.md) for user-visible changes.

## Reporting issues

Open a GitHub issue with the Niyamic-ai version (`niyamic-ai --version`), the command or code you
ran, and what you expected. For evaluation results, attach the report JSON if you can.

## Licence and sign-off

Niyamic-ai is licensed under the [Apache License 2.0](LICENSE). By contributing you agree that
your contribution is licensed under the same terms (Apache-2.0, section 5).

Sign off every commit (`git commit -s`) to certify the
[Developer Certificate of Origin](https://developercertificate.org/): that you wrote the
change or have the right to submit it under Apache-2.0. Do not add third-party code unless
its licence is compatible with Apache-2.0 (MIT, BSD, Apache-2.0, ISC); record it in
[NOTICE](NOTICE).

Every source file starts with an SPDX header:
`# SPDX-License-Identifier: Apache-2.0` (or the comment syntax of its language).

## Conduct and security

Follow the [Code of Conduct](CODE_OF_CONDUCT.md). Report vulnerabilities privately, never in
a public issue: see [SECURITY.md](SECURITY.md).
