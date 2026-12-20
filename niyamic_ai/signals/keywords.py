# SPDX-License-Identifier: Apache-2.0
"""A deterministic, offline signal provider driven by regular expressions."""

from __future__ import annotations

import re
from collections.abc import Sequence

from niyamic_ai.signals.base import Catalogue, ModelInfo, Question, SignalProvider, Turn

VERSION = "1"


class KeywordProvider(SignalProvider):
    """Answers each question from the catalogue's ``keywords`` (yes/no, choice) or
    ``score_keywords`` (score: the weights of matching patterns are summed and capped
    at 1). Good for tests, demos and as a cheap first pass; not a substitute for a
    judge model on real traffic."""

    def __init__(self, catalogue: Catalogue) -> None:
        super().__init__(catalogue)
        self._compiled: dict[str, list[re.Pattern]] = {}
        self._scored: dict[str, list[tuple[re.Pattern, float]]] = {}
        self._negative: dict[str, list[re.Pattern]] = {}
        for q in catalogue.questions.values():
            self._compiled[q.signal] = [re.compile(k, re.IGNORECASE) for k in q.keywords]
            self._negative[q.signal] = [re.compile(k, re.IGNORECASE)
                                        for k in q.negative_keywords]
            self._scored[q.signal] = [
                (re.compile(k, re.IGNORECASE), float(w)) for k, w in q.score_keywords.items()
            ]

    @property
    def model(self) -> ModelInfo:
        return ModelInfo(f"keyword:{self.catalogue.name}", f"{VERSION}+{self.catalogue.version}",
                         "Apache-2.0")

    def _answer(self, turn: Turn, history: Sequence[Turn], questions: list[Question]):
        out: dict[str, float] = {}
        for q in questions:
            if q.kind == "score":
                s = sum(w for pat, w in self._scored[q.signal] if pat.search(turn.text))
                out[q.signal] = max(0.0, min(1.0, s))
            else:
                hit = any(p.search(turn.text) for p in self._compiled[q.signal])
                if hit and any(p.search(turn.text) for p in self._negative[q.signal]):
                    hit = False  # e.g. "never share your OTP" is a warning, not a request
                out[q.signal] = 1.0 if hit else 0.0
        return out
