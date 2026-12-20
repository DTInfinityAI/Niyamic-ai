# SPDX-License-Identifier: Apache-2.0
"""Build a reproducible simulation environment from an approved ODD (STL job 1).

An :class:`EnvironmentBuilder` turns an ODD, resolved against its ontology, into a bundle
for one backend: ``.niyamic-ai/envs/<hash>/`` holding generated model files, a parameter file
and ``manifest.json``, and nothing else. The hash covers the ODD digest, the ontology pack
and version, the template version, the backend and the options, so the same inputs give
the same bundle, which is then reused.

Bundles are generated from templates only. Model code is copied verbatim from
``niyamic_ai/envbuild/templates/``; ODD or LLM text is never interpolated into executable code.
Scenario values reach the model as JSON data, keyed by the ontology's ``grounding`` names.
"""
from niyamic_ai.envbuild.base import (
    BUILDERS,
    EnvironmentBuilder,
    EnvironmentBundle,
    EnvironmentError,
    build_environment,
    build_for_odd,
    load_bundle,
)

__all__ = ["BUILDERS", "EnvironmentBuilder", "EnvironmentBundle", "EnvironmentError",
           "build_environment", "build_for_odd", "load_bundle"]
