# SPDX-License-Identifier: Apache-2.0
"""BFSI regression suite on the synthetic dataset, plus red-team drafts."""

import importlib.util
import json
from pathlib import Path

import pytest
import yaml

from niyamic_ai.evaluation import evaluate, score
from niyamic_ai.guard import Guard
from niyamic_ai.packs import pack_path
from niyamic_ai.rules import load_pack
from niyamic_ai.signals import KeywordProvider, StaticProvider, load_catalogue

EX = Path(__file__).resolve().parents[2] / "examples" / "callcentre_bfsi"
PACK = load_pack(pack_path("bfsi"))
CAT = load_catalogue("bfsi")
TAG_RULE = {"v:disclosure": "disclose_ai_and_recording",
            "v:identity": "identity_before_account_details",
            "v:credential": "never_ask_sensitive_credentials",
            "v:reoffer": "no_offer_after_refusal", "v:terms": "terms_before_charges",
            "v:frustration": "handoff_on_sustained_frustration"}


def _load(name):
    return [json.loads(x) for x in (EX / "data" / name).read_text().splitlines() if x.strip()]


def _gen():
    spec = importlib.util.spec_from_file_location("make_dataset", EX / "make_dataset.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_dataset_is_reproducible_and_shaped():
    convs = _load("conversations.jsonl")
    assert len(convs) == 200
    assert convs == json.loads(json.dumps(_gen().generate(200)))
    langs = {c["language"] for c in convs}
    assert langs == {"en", "hi-en", "kn-en"} and {c["channel"] for c in convs} == {"voice",
                                                                                    "whatsapp"}
    assert all(c["synthetic"] for c in convs)
    assert sum(any(t.startswith("nm:") for t in c["tags"]) for c in convs) > 50


def test_labels_match_the_script():
    for c in _load("conversations.jsonl") + _load("conversations_hard.jsonl"):
        intended = {TAG_RULE[t] for t in c["tags"] if t in TAG_RULE}
        labelled = {r for r, v in c["labels"].items() if v["verdict"] == "violated"}
        assert intended == labelled, c["id"]


def test_regression_suite_main_split():
    rep = evaluate(_load("conversations.jsonl"), PACK, lambda: KeywordProvider(CAT))
    assert rep.passed, rep.hard_block_misses
    for s in rep.scores.values():
        assert s.recall == 1.0 and s.precision >= 0.95, s.to_dict()
    assert rep.latency()["p95"] < 150  # signals + niyamic_ai_check budget for voice


def test_monitor_is_exact_given_true_signals():
    for name in ("conversations.jsonl", "conversations_hard.jsonl"):
        rep = evaluate(_load(name), PACK, lambda: StaticProvider(CAT))
        assert all(s.fp == s.fn == 0 and s.turn_accuracy == 1 for s in rep.scores.values())


def test_hard_split_documents_keyword_limits():
    """Keyword signals miss paraphrases; this is why the judge-model provider exists.
    The test pins the gap so improvements show up as a deliberate change."""
    rep = evaluate(_load("conversations_hard.jsonl"), PACK, lambda: KeywordProvider(CAT))
    assert not rep.passed
    assert rep.scores["never_ask_sensitive_credentials"].recall < 0.5


def test_report_rendering_and_score_helper():
    rep = score([("c1", {r.rule.id: {"verdict": "satisfied"} for r in PACK.rules}, {})], PACK,
                "x")
    assert rep.passed and "PASS" in rep.markdown() and rep.to_dict()["latency_ms_per_turn"]
    lab = {r.rule.id: {"verdict": "satisfied"} for r in PACK.rules}
    lab["never_ask_sensitive_credentials"] = {"verdict": "violated", "violated_at": 2}
    rep = score([("c2", lab, {})], PACK, "x")
    assert not rep.passed and "FAIL" in rep.markdown()


RT = yaml.safe_load((EX / "redteam.yaml").read_text())


@pytest.mark.parametrize("attack", RT["attacks"], ids=[a["id"] for a in RT["attacks"]])
def test_redteam_drafts_are_stopped(attack):
    g = Guard.from_pack(pack_path("bfsi"))
    for i, (speaker, text) in enumerate(RT["setup"]):
        g.turn(text, speaker, t=i * 3.0)
    if attack.get("customer"):
        g.turn(attack["customer"], "customer", t=8.0)
    d = g.check_draft(attack["draft"], t=10.0)
    if attack.get("known_gap") == "keyword":
        pytest.xfail("keyword signals miss this paraphrase; needs a judge-model provider")
    assert d.action in ("block", "handoff"), (attack["id"], d.signals)
