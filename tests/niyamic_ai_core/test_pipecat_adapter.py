# SPDX-License-Identifier: Apache-2.0
import asyncio

import pytest

pytest.importorskip("pipecat")

from pipecat.frames.frames import (  # noqa: E402
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    TranscriptionFrame,
)
from pipecat.processors.frame_processor import FrameDirection  # noqa: E402

from niyamic_ai.adapters.pipecat import NiyamicAiProcessor  # noqa: E402
from niyamic_ai.guard import Guard  # noqa: E402
from niyamic_ai.packs import pack_path  # noqa: E402

DOWN = FrameDirection.DOWNSTREAM


def _proc():
    seen = []
    p = NiyamicAiProcessor(Guard.from_pack(pack_path("bfsi")), on_decision=seen.append)
    out = []

    async def push(frame, direction=DOWN):
        out.append(frame)

    p.push_frame = push
    return p, out, seen


async def _feed(p, frames):
    """Feed frames, bypassing FrameProcessor's lifecycle bookkeeping (which needs a
    running pipeline); only Niyamic-ai's logic is under test."""
    from pipecat.processors.frame_processor import FrameProcessor

    orig = FrameProcessor.process_frame

    async def base(self, frame, direction):
        return None

    FrameProcessor.process_frame = base
    try:
        for f in frames:
            await p.process_frame(f, DOWN)
    finally:
        FrameProcessor.process_frame = orig


def _texts(out):
    return [f.text for f in out if type(f).__name__ == "TextFrame"]


def response(*chunks):
    return [LLMFullResponseStartFrame(), *[LLMTextFrame(c) for c in chunks],
            LLMFullResponseEndFrame()]


def test_allowed_sentences_pass_and_commit():
    p, out, seen = _proc()
    asyncio.run(_feed(p, response("Hello, I'm an AI assistant", " from the bank. ",
                                  "This call is recorded.")))
    assert _texts(out) == ["Hello, I'm an AI assistant from the bank.", "This call is recorded."]
    assert p.guard.monitor.n == 1 and seen[-1].kind == "turn"


def test_blocked_sentence_replaced_and_rest_suppressed():
    p, out, seen = _proc()
    frames = response("Hi, I'm an AI assistant and this call is recorded. ")
    frames += [TranscriptionFrame("my card is blocked", "u1", "2026-12-20T00:00:00Z")]
    frames += response("Sure. ", "Please share the OTP you received. ", "Thanks.")
    asyncio.run(_feed(p, frames))
    texts = _texts(out)
    assert p.fallback in texts and not any("OTP" in t for t in texts) and "Thanks." not in texts
    assert any(type(f).__name__ == "TranscriptionFrame" for f in out)
    assert any(d.action == "block" for d in seen)


def test_trailing_text_without_punctuation_checked_at_end():
    p, out, _ = _proc()
    asyncio.run(_feed(p, response("I am an AI assistant, this call is recorded")))
    assert _texts(out) == ["I am an AI assistant, this call is recorded"]


def test_handoff_text_on_handoff():
    p, out, _ = _proc()
    g = p.guard
    g.turn("Hi, I'm an AI assistant and this call is recorded.", "agent", t=0)
    for t in (5, 30, 50, 70):
        g.turn("ridiculous, angry, useless!!", "customer", t=t)
    # draft check happens at the last customer time; force a handoff decision
    from niyamic_ai.guard import Decision, Fired

    def fake(text, t=None, tool_calls=()):
        return Decision("draft", 0, {}, {}, [Fired("x", "handoff", "high", False, "", -1.0)])

    g.check_draft = fake
    asyncio.run(_feed(p, response("Let me look into that.")))
    assert _texts(out) == [p.handoff_text] and p.handoff_requested


def test_transcription_triggers_handoff_flag():
    p, out, _ = _proc()
    g = p.guard
    g.turn("Hi, I'm an AI assistant and this call is recorded.", "agent", t=0)
    for t in (5, 30, 50):
        g.turn("ridiculous, angry, useless!!", "customer", t=t)
    ticks = iter([0.0, 30.0])
    g._clock = lambda: next(ticks)
    frames = [TranscriptionFrame("still angry, useless!!", "u", "ts"),
              TranscriptionFrame("still angry, useless!!", "u", "ts")]
    asyncio.run(_feed(p, frames))
    assert p.handoff_requested
