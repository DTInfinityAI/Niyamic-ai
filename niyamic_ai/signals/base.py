# SPDX-License-Identifier: Apache-2.0
"""Provider interface, turns, typed questions and signal catalogues."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

import yaml

KINDS = ("yes_no", "choice", "score")
SPEAKERS = ("agent", "customer", "any")


@dataclass(frozen=True)
class Turn:
    """One utterance in a conversation."""

    speaker: str  # "agent" or "customer"
    text: str
    t: float = 0.0  # seconds since the conversation started
    meta: Mapping[str, object] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"speaker": self.speaker, "text": self.text, "t": self.t, **(
            {"meta": dict(self.meta)} if self.meta else {})}


@dataclass(frozen=True)
class Question:
    """A typed question about a turn whose answer becomes one signal."""

    signal: str
    text: str
    kind: str = "yes_no"  # yes_no | choice | score
    choices: tuple[str, ...] = ()
    positive: str = ""  # for "choice": the choice whose probability is the signal
    speaker: str = "any"  # only asked about turns by this speaker; else 0
    sticky: bool = False  # once true, stays at its maximum (e.g. identity verified)
    hold: bool = False  # on other speakers' turns, keep the last value (e.g. frustration)
    keywords: tuple[str, ...] = ()  # regexes for the keyword provider
    negative_keywords: tuple[str, ...] = ()  # a match here cancels a keyword hit
    score_keywords: Mapping[str, float] = field(default_factory=dict)

    def to_wire(self) -> dict:
        d: dict = {"id": self.signal, "type": self.kind, "text": self.text}
        if self.kind == "choice":
            d["choices"] = list(self.choices)
        return d


@dataclass(frozen=True)
class ModelInfo:
    name: str
    version: str
    licence: str

    def to_dict(self) -> dict:
        return {"name": self.name, "version": self.version, "licence": self.licence}


@dataclass(frozen=True)
class SignalResult:
    values: dict[str, float]
    model: ModelInfo
    latency_ms: float = 0.0
    prompt_version: str = ""


@dataclass
class Catalogue:
    """Questions keyed by signal name, with a version recorded in decision records."""

    name: str
    version: str
    questions: dict[str, Question]

    def subset(self, signals: Sequence[str] | set[str]) -> list[Question]:
        missing = set(signals) - self.questions.keys()
        if missing:
            raise KeyError(f"catalogue {self.name!r} does not define {sorted(missing)}")
        return [self.questions[s] for s in sorted(signals)]


def _question(sig: str, d: Mapping) -> Question:
    kind = d.get("kind", "yes_no")
    if kind not in KINDS:
        raise ValueError(f"{sig}: kind must be one of {KINDS}")
    speaker = d.get("speaker", "any")
    if speaker not in SPEAKERS:
        raise ValueError(f"{sig}: speaker must be one of {SPEAKERS}")
    choices = tuple(d.get("choices") or ())
    if kind == "choice" and (not choices or d.get("positive") not in choices):
        raise ValueError(f"{sig}: a choice question needs choices and a positive choice")
    return Question(
        signal=sig,
        text=str(d["question"]).strip(),
        kind=kind,
        choices=choices,
        positive=d.get("positive", ""),
        speaker=speaker,
        sticky=bool(d.get("sticky", False)),
        hold=bool(d.get("hold", False)),
        keywords=tuple(d.get("keywords") or ()),
        negative_keywords=tuple(d.get("negative_keywords") or ()),
        score_keywords=dict(d.get("score_keywords") or {}),
    )


def load_catalogue(source: str | Path = "bfsi") -> Catalogue:
    """Load a catalogue by built-in name (``"bfsi"``) or from a YAML path."""
    p = Path(source)
    if p.suffix in (".yaml", ".yml") and p.exists():
        text = p.read_text(encoding="utf-8")
    else:
        text = (
            resources.files("niyamic_ai.signals") / "catalogues" / f"{source}.yaml"
        ).read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    qs = {sig: _question(sig, d) for sig, d in data["signals"].items()}
    return Catalogue(data.get("name", str(source)), str(data.get("version", "1")), qs)


class SignalProvider(ABC):
    """Turns a turn (plus history) into signal values in [0, 1] (scores may exceed)."""

    def __init__(self, catalogue: Catalogue) -> None:
        self.catalogue = catalogue
        self._sticky: dict[str, float] = {}
        self._last: dict[str, float] = {}

    @property
    @abstractmethod
    def model(self) -> ModelInfo: ...

    @abstractmethod
    def _answer(
        self, turn: Turn, history: Sequence[Turn], questions: list[Question]
    ) -> dict[str, float]: ...

    def reset(self) -> None:
        """Forget sticky values; call between conversations."""
        self._sticky.clear()
        self._last.clear()

    def restore(self, last: Mapping[str, float]) -> None:
        """Continue from previously recorded values (for stateless callers that keep
        the signal series in their own state, such as a LangGraph checkpoint)."""
        self._last = {k: float(v) for k, v in last.items()}
        self._sticky = {k: float(v) for k, v in last.items()
                        if k in self.catalogue.questions and self.catalogue.questions[k].sticky}

    def signals(
        self, turn: Turn, history: Sequence[Turn], wanted: Sequence[str] | set[str]
    ) -> SignalResult:
        import time

        questions = self.catalogue.subset(wanted)
        asked = [q for q in questions if q.speaker in ("any", turn.speaker)]
        t0 = time.perf_counter()
        raw = self._answer(turn, history, asked) if asked else {}
        ms = (time.perf_counter() - t0) * 1000
        out: dict[str, float] = {}
        for q in questions:
            if q in asked:
                v = float(raw.get(q.signal, 0.0))
            else:
                v = self._last.get(q.signal, 0.0) if q.hold else 0.0
            self._last[q.signal] = v
            if q.sticky:
                v = max(v, self._sticky.get(q.signal, 0.0))
                self._sticky[q.signal] = v
            out[q.signal] = v
        return SignalResult(out, self.model, ms, f"{self.catalogue.name}@{self.catalogue.version}")

    def peek(
        self, turn: Turn, history: Sequence[Turn], wanted: Sequence[str] | set[str]
    ) -> SignalResult:
        """Like :meth:`signals` but leaves sticky state unchanged (for draft replies)."""
        saved = dict(self._sticky), dict(self._last)
        try:
            return self.signals(turn, history, wanted)
        finally:
            self._sticky, self._last = saved


class StaticProvider(SignalProvider):
    """Returns values attached to the turn as ``turn.meta["signals"]`` (labelled data)."""

    def __init__(self, catalogue: Catalogue) -> None:
        super().__init__(catalogue)

    @property
    def model(self) -> ModelInfo:
        return ModelInfo("static", "1", "Apache-2.0")

    def _answer(self, turn, history, questions):
        given = turn.meta.get("signals", {})
        if not isinstance(given, Mapping):
            raise ValueError("turn.meta['signals'] must be a mapping")
        return {q.signal: float(given.get(q.signal, 0.0)) for q in questions}
