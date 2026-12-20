# SPDX-License-Identifier: Apache-2.0
"""A Pipecat frame processor that runs Niyamic-ai in a voice pipeline.

Place it between the LLM and TTS::

    pipeline = Pipeline([transport.input(), stt, user_agg, llm,
                         NiyamicAiProcessor(guard), tts, transport.output(), assistant_agg])

* Final user transcripts (``TranscriptionFrame``) are committed as customer turns.
* Bot text (``LLMTextFrame``/``TextFrame``) is buffered into sentences; each sentence
  is checked as a draft before it is passed to TTS. A sentence that breaks a rule is
  dropped and replaced by ``fallback`` (for a handoff, ``handoff_text``), and the
  rest of that response is suppressed.
* At ``LLMFullResponseEndFrame`` the spoken text is committed as the agent's turn.

Requires ``pip install pipecat-ai``.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from niyamic_ai.guard import Decision, Guard

try:
    from pipecat.frames.frames import (
        Frame,
        LLMFullResponseEndFrame,
        LLMFullResponseStartFrame,
        TextFrame,
        TranscriptionFrame,
    )
    from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
except ImportError as e:  # pragma: no cover - optional dependency
    raise ImportError("pip install pipecat-ai to use niyamic_ai.adapters.pipecat") from e

_SENTENCE_END = re.compile(r"[.!?।]\s*$")


class NiyamicAiProcessor(FrameProcessor):
    def __init__(
        self,
        guard: Guard,
        fallback: str = "Sorry, I can't help with that here. Let me check another way.",
        handoff_text: str = "I'm connecting you to a colleague who can help.",
        on_decision: Callable[[Decision], None] | None = None,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self.guard = guard
        self.fallback = fallback
        self.handoff_text = handoff_text
        self.on_decision = on_decision
        self._buf = ""
        self._spoken: list[str] = []
        self._suppressed = False
        self.handoff_requested = False

    def _notify(self, d: Decision) -> None:
        if self.on_decision:
            self.on_decision(d)

    async def _check_and_push(self, sentence: str, direction) -> None:
        draft = " ".join([*self._spoken, sentence]).strip()
        d = self.guard.check_draft(draft)
        self._notify(d)
        if d.allowed:
            self._spoken.append(sentence)
            await self.push_frame(TextFrame(sentence), direction)
            return
        self._suppressed = True
        if d.action == "handoff":
            self.handoff_requested = True
            text = self.handoff_text
        else:
            text = self.fallback
        self._spoken.append(text)
        await self.push_frame(TextFrame(text), direction)

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, TranscriptionFrame):
            d = self.guard.turn(frame.text, "customer")
            self._notify(d)
            if d.action == "handoff":
                self.handoff_requested = True
            await self.push_frame(frame, direction)
        elif isinstance(frame, LLMFullResponseStartFrame):
            self._buf, self._spoken, self._suppressed = "", [], False
            await self.push_frame(frame, direction)
        elif isinstance(frame, TextFrame) and direction == FrameDirection.DOWNSTREAM:
            if self._suppressed:
                return
            self._buf += frame.text
            if _SENTENCE_END.search(self._buf):
                sentence, self._buf = self._buf.strip(), ""
                await self._check_and_push(sentence, direction)
        elif isinstance(frame, LLMFullResponseEndFrame):
            if self._buf.strip() and not self._suppressed:
                await self._check_and_push(self._buf.strip(), direction)
            self._buf = ""
            if self._spoken:
                d = self.guard.turn(" ".join(self._spoken), "agent")
                self._notify(d)
            await self.push_frame(frame, direction)
        else:
            await self.push_frame(frame, direction)
