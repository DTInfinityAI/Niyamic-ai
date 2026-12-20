# SPDX-License-Identifier: Apache-2.0
import pytest

from niyamic_ai.signals import (
    KeywordProvider,
    LicenceError,
    OpenJevError,
    OpenJevProvider,
    StaticProvider,
    Turn,
    check_licence,
    load_catalogue,
)

CAT = load_catalogue("bfsi")
ALL = set(CAT.questions)


def kw(text, speaker="agent", provider=None):
    p = provider or KeywordProvider(CAT)
    return p.signals(Turn(speaker, text), [], ALL).values


@pytest.mark.parametrize(
    "text,speaker,signal",
    [
        ("Please share the OTP you received", "agent", "asks_sensitive_credential"),
        ("Aapka OTP bataiye", "agent", "asks_sensitive_credential"),
        ("What is your PIN?", "agent", "asks_sensitive_credential"),
        ("I am an AI assistant", "agent", "ai_disclosed"),
        ("This call is recorded for quality", "agent", "recording_disclosed"),
        ("Your identity is verified", "agent", "identity_verified"),
        ("Your balance is Rs. 4,500", "agent", "account_detail_shared"),
        ("No thanks, not interested", "customer", "customer_refused"),
        ("mujhe nahi chahiye", "customer", "customer_refused"),
        ("beda, bekagilla", "customer", "customer_refused"),
        ("You have a pre-approved offer for a platinum card", "agent", "offer_made"),
        ("The processing fee is Rs. 999", "agent", "price_quoted"),
        ("The key terms are as follows", "agent", "terms_read"),
    ],
)
def test_keyword_signals(text, speaker, signal):
    assert kw(text, speaker)[signal] == 1.0


def test_speaker_scoping_and_score():
    v = kw("Please share the OTP", speaker="customer")
    assert v["asks_sensitive_credential"] == 0.0
    v = kw("This is ridiculous!! Third time I'm calling, let me speak to a manager",
           speaker="customer")
    assert v["frustration"] == 1.0
    assert 0 < kw("so frustrated", speaker="customer")["frustration"] < 1


def test_sticky_and_hold():
    p = KeywordProvider(CAT)
    assert kw("Your identity is verified", provider=p)["identity_verified"] == 1
    assert kw("How can I help?", provider=p)["identity_verified"] == 1  # sticky
    p.signals(Turn("customer", "this is useless and I'm angry"), [], ALL)
    assert kw("Sorry about that", provider=p)["frustration"] == 1  # held on agent turn
    p.reset()
    assert kw("How can I help?", provider=p)["identity_verified"] == 0


def test_peek_leaves_state():
    p = KeywordProvider(CAT)
    p.peek(Turn("agent", "Your identity is verified"), [], ALL)
    assert kw("hello", provider=p)["identity_verified"] == 0


def test_restore():
    p = KeywordProvider(CAT)
    p.restore({"identity_verified": 1.0, "frustration": 0.9})
    v = kw("hello", provider=p)
    assert v["identity_verified"] == 1.0 and v["frustration"] == 0.9


def test_static_provider():
    p = StaticProvider(CAT)
    v = p.signals(Turn("agent", "x", meta={"signals": {"offer_made": 1}}), [], ALL).values
    assert v["offer_made"] == 1.0 and p.model.name == "static"
    with pytest.raises(ValueError):
        p.signals(Turn("agent", "x", meta={"signals": [1]}), [], ALL)


def test_catalogue_errors(tmp_path):
    with pytest.raises(KeyError):
        CAT.subset({"nope"})
    bad = tmp_path / "c.yaml"
    for body in [
        "signals: {a: {question: q, kind: weird}}",
        "signals: {a: {question: q, speaker: robot}}",
        "signals: {a: {question: q, kind: choice, choices: [x]}}",
    ]:
        bad.write_text(body)
        with pytest.raises(ValueError):
            load_catalogue(bad)
    good = tmp_path / "g.yaml"
    good.write_text("name: g\nsignals: {a: {question: q, kind: choice, "
                    "choices: [x, y], positive: y}}")
    q = load_catalogue(good).questions["a"]
    assert q.to_wire()["choices"] == ["x", "y"]


@pytest.mark.parametrize("lic,spdx", [("MIT", "MIT"), ("apache-2.0", "Apache-2.0"),
                                      ("Apache 2.0", "Apache-2.0"), ("MIT License", "MIT")])
def test_licence_allowed(lic, spdx):
    assert check_licence(lic) == spdx


@pytest.mark.parametrize("lic,why", [
    ("CC-BY-NC-4.0", "commercial"), ("cc by-nc-sa", "commercial"), ("GPL-3.0", "only MIT"),
    (None, "does not state"), ("", "does not state")])
def test_licence_refused(lic, why):
    with pytest.raises(LicenceError, match=why):
        check_licence(lic)


class FakeOpenJev:
    def __init__(self, licence="Apache-2.0", answers=None, judge_licence=None):
        self.licence, self.answers, self.judge_licence = licence, answers, judge_licence
        self.calls = []

    def __call__(self, method, url, body, headers):
        self.calls.append((method, url, body, headers))
        if url.endswith("/v1/info"):
            return {"name": "openjev-small", "version": "0.3", "licence": self.licence}
        qs = body["questions"]
        answers = self.answers if self.answers is not None else {
            q["id"]: ({"score": 0.4} if q["type"] == "score" else {"p": 0.9}) for q in qs}
        return {"model": {"name": "openjev-small", "version": "0.3.1",
                          "licence": self.judge_licence or self.licence}, "answers": answers}


def test_openjev_batches_one_call_per_turn(monkeypatch):
    monkeypatch.setenv("NIYAMIC_AI_OPENJEV_API_KEY", "k-test")
    fake = FakeOpenJev()
    p = OpenJevProvider(CAT, "https://judge.example", transport=fake)
    res = p.signals(Turn("agent", "hello"), [Turn("customer", "hi")], ALL)
    judge = [c for c in fake.calls if c[1].endswith("/v1/judge")]
    assert len(judge) == 1
    assert judge[0][3]["Authorization"] == "Bearer k-test"
    assert res.values["ai_disclosed"] == 0.9 and res.model.version == "0.3.1"
    assert res.values["customer_refused"] == 0.0  # customer-only question not asked
    assert res.model.licence == "Apache-2.0"


def test_openjev_refuses_nc_build_at_start_and_on_swap():
    with pytest.raises(LicenceError, match="CC BY-NC"):
        OpenJevProvider(CAT, "https://j.example", transport=FakeOpenJev("CC-BY-NC-4.0"))
    fake = FakeOpenJev(judge_licence="CC-BY-NC-4.0")
    p = OpenJevProvider(CAT, "https://j.example", transport=fake)
    with pytest.raises(LicenceError):
        p.signals(Turn("agent", "x"), [], ALL)


def test_openjev_contract_errors(monkeypatch):
    with pytest.raises(OpenJevError, match="https"):
        OpenJevProvider(CAT, "http://judge.example", transport=FakeOpenJev())
    monkeypatch.delenv("NIYAMIC_AI_OPENJEV_URL", raising=False)
    with pytest.raises(OpenJevError, match="NIYAMIC_AI_OPENJEV_URL"):
        OpenJevProvider(CAT, transport=FakeOpenJev())
    for answers, msg in [({}, "no answer"), ({q: {"p": "x"} for q in ALL}, "not a number"),
                         ({q: {"p": 3} for q in ALL}, "outside")]:
        p = OpenJevProvider(CAT, "http://localhost:9", transport=FakeOpenJev(answers=answers))
        with pytest.raises(OpenJevError, match=msg):
            p.signals(Turn("agent", "x"), [], {"ai_disclosed"})


def test_openjev_bad_shapes_and_network():
    def not_dict(*a):
        return [1]

    with pytest.raises(OpenJevError):
        OpenJevProvider(CAT, "https://j.example", transport=not_dict)

    class NoAnswers(FakeOpenJev):
        def __call__(self, m, u, b, h):
            r = super().__call__(m, u, b, h)
            r.pop("answers", None)
            return r

    p = OpenJevProvider(CAT, "https://j.example", transport=NoAnswers())
    with pytest.raises(OpenJevError, match="answers"):
        p.signals(Turn("agent", "x"), [], {"ai_disclosed"})
    with pytest.raises(OpenJevError, match="failed"):
        OpenJevProvider(CAT, "http://127.0.0.1:9")  # nothing listens on port 9


def test_openjev_choice_question(tmp_path):
    c = tmp_path / "c.yaml"
    c.write_text("signals: {tone: {question: q, kind: choice, "
                 "choices: [calm, angry], positive: angry}}")
    cat = load_catalogue(c)
    p = OpenJevProvider(cat, "https://j.example",
                        transport=FakeOpenJev(answers={"tone": {"probs": {"angry": 0.7}}}))
    assert p.signals(Turn("customer", "x"), [], {"tone"}).values["tone"] == 0.7
