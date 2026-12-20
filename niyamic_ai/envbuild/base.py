# SPDX-License-Identifier: Apache-2.0
"""Environment builders and bundles."""
from __future__ import annotations

import json
import shutil
import tempfile
from abc import ABC, abstractmethod
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any

from niyamic_ai.ledger import sha256_file, sha256_of
from niyamic_ai.odd.model import ODD
from niyamic_ai.odd.ontology import Ontology

MANIFEST = "manifest.json"
PARAMS = "params.json"


class EnvironmentError(ValueError):  # noqa: A001 - module-scoped name
    """The ODD, ontology or options cannot produce this environment."""


@dataclass
class EnvironmentBundle:
    path: Path
    hash: str
    manifest: dict[str, Any]

    @property
    def params(self) -> dict[str, Any]:
        return json.loads((self.path / PARAMS).read_text("utf-8"))

    def file(self, name: str) -> Path:
        return self.path / name


class EnvironmentBuilder(ABC):
    """Generates one backend's environment from templates and data."""

    name = "builder"
    backend = ""
    template_version = "1"

    @abstractmethod
    def params(self, odd: ODD, ontology: Ontology | None,
               options: dict[str, Any]) -> dict[str, Any]:
        """The parameter file's content: data only (JSON), never code."""

    @abstractmethod
    def template_files(self) -> list[str]:
        """Template file names, copied verbatim into the bundle."""

    def template_dir(self) -> Any:
        return resources.files("niyamic_ai.envbuild").joinpath("templates", self.name)


def bundle_hash(odd: ODD, ontology: Ontology | None, builder: EnvironmentBuilder,
                options: dict[str, Any]) -> str:
    return sha256_of({
        "odd_sha256": sha256_of(odd.to_dict()),
        "ontology": ontology.ref if ontology else None,
        "ontology_sha256": ontology.sha256 if ontology else None,
        "builder": builder.name,
        "template_version": builder.template_version,
        "backend": builder.backend,
        "options": options,
    })[:24]


def build_environment(odd: ODD, ontology: Ontology | None, backend: str,
                      options: dict[str, Any], envs_dir: str | Path) -> EnvironmentBundle:
    """Build (or reuse) the bundle for ``backend``; return it."""
    from niyamic_ai import __version__

    if backend not in BUILDERS:
        raise EnvironmentError(f"no environment builder for {backend!r} "
                               f"(available: {', '.join(BUILDERS)})")
    builder = BUILDERS[backend]()
    digest = bundle_hash(odd, ontology, builder, options)
    target = Path(envs_dir) / digest
    if (target / MANIFEST).is_file():
        return load_bundle(target)
    params = builder.params(odd, ontology, options)
    Path(envs_dir).mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f".{digest}-", dir=envs_dir))
    try:
        files: dict[str, str] = {}
        for name in builder.template_files():
            source = builder.template_dir().joinpath(name)
            (tmp / name).write_bytes(source.read_bytes())
            files[name] = sha256_file(tmp / name)
        (tmp / PARAMS).write_text(json.dumps(params, indent=2, sort_keys=True) + "\n", "utf-8")
        files[PARAMS] = sha256_file(tmp / PARAMS)
        manifest = {
            "bundle_hash": digest,
            "builder": builder.name,
            "backend": builder.backend,
            "template_version": builder.template_version,
            "niyamic_ai_version": __version__,
            "odd": {"name": odd.name, "version": odd.version,
                    "sha256": sha256_of(odd.to_dict())},
            "ontology": ({"ref": ontology.ref, "sha256": ontology.sha256}
                         if ontology else None),
            "options": options,
            "files": files,
            "tools": {},  # filled in by the backend when it detects tool versions
        }
        (tmp / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", "utf-8")
        try:
            tmp.rename(target)
        except OSError:  # built concurrently by someone else: use theirs
            shutil.rmtree(tmp, ignore_errors=True)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return load_bundle(target)


def build_for_odd(odd: ODD, options: dict[str, Any], envs_dir: str | Path,
                  base_dir: str | Path, backend: str = "matlab_mcp") -> EnvironmentBundle:
    """Build the bundle for ``odd`` against the ontology it names (relative to ``base_dir``).

    ``options["cell"]`` may name a YAML file (relative to ``base_dir``) of cell constants.
    """
    import yaml

    from niyamic_ai.odd.ontology import resolve_ontology

    options = dict(options)
    cell = options.get("cell")
    if isinstance(cell, str):
        path = Path(cell) if Path(cell).is_absolute() else Path(base_dir) / cell
        data = yaml.safe_load(path.read_text("utf-8")) or {}
        options["cell"] = data.get("cell", data)
    ontology = resolve_ontology(odd.ontology, base_dir) if odd.ontology else None
    return build_environment(odd, ontology, backend, options, envs_dir)


def load_bundle(path: str | Path) -> EnvironmentBundle:
    path = Path(path)
    manifest = json.loads((path / MANIFEST).read_text("utf-8"))
    for name, digest in manifest["files"].items():
        if sha256_file(path / name) != digest:
            raise EnvironmentError(f"bundle {path.name}: {name} was modified after it was built")
    return EnvironmentBundle(path=path, hash=manifest["bundle_hash"], manifest=manifest)


def record_tools(bundle: EnvironmentBundle, tools: dict[str, Any]) -> None:
    """Record detected tool versions (e.g. MATLAB release and toolboxes) in the manifest."""
    bundle.manifest["tools"] = tools
    (bundle.path / MANIFEST).write_text(json.dumps(bundle.manifest, indent=2) + "\n", "utf-8")


from niyamic_ai.envbuild.matlab_ecm import MatlabECMBuilder  # noqa: E402

BUILDERS: dict[str, type[EnvironmentBuilder]] = {"matlab_mcp": MatlabECMBuilder}
