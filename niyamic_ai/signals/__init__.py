# SPDX-License-Identifier: Apache-2.0
"""Signal providers: turn a conversation turn into numbers the monitor can check.

* :class:`KeywordProvider` - regular expressions from a catalogue; no network, no
  keys. Used by the quickstart, the tests and as a fallback.
* :class:`OpenJevProvider` - asks an OpenJev judge model typed questions about the
  turn (yes/no, choice, score) in one batched call and returns probabilities. A
  licence guard refuses builds that are not MIT or Apache-2.0.
* :class:`StaticProvider` - replays values given in advance (labelled data).
"""

from niyamic_ai.signals.base import (
    Catalogue,
    ModelInfo,
    Question,
    SignalProvider,
    SignalResult,
    StaticProvider,
    Turn,
    load_catalogue,
)
from niyamic_ai.signals.keywords import KeywordProvider
from niyamic_ai.signals.openjev import LicenceError, OpenJevError, OpenJevProvider, check_licence

__all__ = [
    "Catalogue",
    "KeywordProvider",
    "LicenceError",
    "ModelInfo",
    "OpenJevError",
    "OpenJevProvider",
    "Question",
    "SignalProvider",
    "SignalResult",
    "StaticProvider",
    "Turn",
    "check_licence",
    "load_catalogue",
]
