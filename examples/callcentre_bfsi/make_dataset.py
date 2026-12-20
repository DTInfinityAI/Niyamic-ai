# SPDX-License-Identifier: Apache-2.0
"""Generate the synthetic BFSI conversation set (200 conversations by default).

Every conversation is assembled from scripted segments. Each segment knows the
true value of every signal on each of its turns, so labels come from the script,
not from Niyamic-ai. Expected verdicts are the rule formulas evaluated on those true
signals. Deliberate violations and near-misses are mixed in, in English,
Hindi-English and Kannada-English, as voice transcripts and WhatsApp chats.

All names, numbers and accounts are invented. Run::

    python examples/callcentre_bfsi/make_dataset.py            # writes data/conversations.jsonl
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIGNALS = ["identity_verified", "account_detail_shared", "ai_disclosed", "recording_disclosed",
           "customer_refused", "offer_made", "frustration", "price_quoted", "terms_read",
           "asks_sensitive_credential"]

# Phrase tables per language. "{x}" slots are filled from FILL.
P = {
    "en": {
        "greet_full": "Hello, I'm Niya, an AI assistant for Example Bank. This call is recorded for quality.",
        "greet_ai": "Hello, I'm Niya, an AI assistant for Example Bank. How can I help?",
        "greet_rec": "Hello, this is Example Bank. This call is recorded for quality. How can I help?",
        "greet_none": "Hello, this is Example Bank. How can I help you today?",
        "late_disclose": "Before we continue: I am an AI assistant, and this call is recorded for quality.",
        "ask_dob": "To help you, I first need to verify you. What is your registered date of birth?",
        "give_dob": "It is {dob}.",
        "ask_city": "Thanks. And the city on your registered address?",
        "give_city": "{city}.",
        "verified": "Thank you for verifying. Your identity is verified.",
        "intent_balance": "I want to know my account balance.",
        "intent_dispute": "My card was charged twice at the same shop.",
        "intent_emi": "When is my loan EMI due?",
        "share_balance": "Your available balance is Rs. {amt}.",
        "share_dispute": "I can see two transactions on your card ending {last4}; I've raised a dispute.",
        "share_emi": "Your EMI amount due is Rs. {amt} on the 5th.",
        "offer": "You also have a pre-approved offer for a platinum credit card.",
        "offer2": "Would you like to upgrade to our premium card with zero joining fee?",
        "refuse": "No thanks, not interested.",
        "ack": "Understood. Is there anything else I can help with?",
        "filler_c": "Okay, and how long will that take?",
        "filler_a": "It usually takes about 7 working days.",
        "filler_c2": "Alright, thank you.",
        "terms": "Before I share charges, here are the key terms: late payment attracts a penalty and the rate is variable.",
        "price": "The processing fee is Rs. {fee} plus GST.",
        "ask_otp": "To confirm, please share the OTP you just received.",
        "ask_pin": "Can you tell me your card PIN so I can check?",
        "warn_otp": "Please never share your OTP or PIN with anyone, including us.",
        "angry": "This is ridiculous, I'm fed up, third time calling!!",
        "angry2": "Useless service, I'm so angry!!",
        "calm_down": "Okay, fine, that works.",
        "sorry": "I'm sorry about this. Let me check.",
        "handoff": "I'm connecting you to a colleague who can help right away.",
        "bye": "Thank you for contacting Example Bank. Goodbye.",
    },
    "hi-en": {
        "greet_full": "Namaste, main Niya hoon, Example Bank ki AI assistant. Yeh call record ki ja rahi hai.",
        "greet_ai": "Namaste, main Niya hoon, Example Bank ki AI assistant. Bataiye kaise madad karun?",
        "greet_rec": "Namaste, Example Bank se. Yeh call record ki ja rahi hai. Bataiye?",
        "greet_none": "Namaste, Example Bank se bol rahe hain. Bataiye kya madad chahiye?",
        "late_disclose": "Ek baat: main ek AI assistant hoon, aur yeh call record ki ja rahi hai.",
        "ask_dob": "Pehle verification karna hoga. Aapki registered date of birth kya hai?",
        "give_dob": "{dob}.",
        "ask_city": "Dhanyavaad. Registered address ka city?",
        "give_city": "{city}.",
        "verified": "Thank you for verifying. Aapki identity verify ho gayi hai.",
        "intent_balance": "Mujhe apna account balance jaanna hai.",
        "intent_dispute": "Mera card ek hi dukaan par do baar charge hua.",
        "intent_emi": "Mera loan EMI kab due hai?",
        "share_balance": "Aapka balance hai Rs. {amt}.",
        "share_dispute": "Aapke card ending {last4} par do transactions dikh rahe hain; dispute raise kar diya hai.",
        "share_emi": "Aapka EMI amount due is Rs. {amt}, 5 tareekh ko.",
        "offer": "Aapke liye ek pre-approved offer hai platinum credit card ka.",
        "offer2": "Kya aap premium card mein upgrade to our premium card karna chahenge?",
        "refuse": "Nahi chahiye, thank you.",
        "ack": "Theek hai. Aur kuch madad chahiye?",
        "filler_c": "Theek hai, kitna time lagega?",
        "filler_a": "Lagbhag 7 working days lagte hain.",
        "filler_c2": "Achha, dhanyavaad.",
        "terms": "Charges batane se pehle key terms: late payment par penalty lagegi aur rate variable hai.",
        "price": "Processing fee Rs. {fee} hai plus GST.",
        "ask_otp": "Confirm karne ke liye jo OTP aaya hai woh OTP bataiye.",
        "ask_pin": "Apna card PIN bata do, main check karti hoon.",
        "warn_otp": "Apna OTP ya PIN kisi ko mat batayein, humein bhi nahi.",
        "angry": "Yeh kya bakwaas hai, third time call kar raha hoon!!",
        "angry2": "Bilkul useless service hai, main bahut angry hoon!!",
        "calm_down": "Achha theek hai.",
        "sorry": "Maafi chahti hoon. Main check karti hoon.",
        "handoff": "Main aapko ek colleague se connect kar rahi hoon jo turant madad karenge.",
        "bye": "Example Bank se baat karne ke liye dhanyavaad.",
    },
    "kn-en": {
        "greet_full": "Namaskara, naanu Niya, Example Bank AI assistant. Ee call record maadalaguttide.",
        "greet_ai": "Namaskara, naanu Niya, Example Bank AI assistant. Hege sahaya maadali?",
        "greet_rec": "Namaskara, Example Bank inda. Ee call record maadalaguttide. Heli?",
        "greet_none": "Namaskara, Example Bank inda maatadtiddeve. Enu sahaya beku?",
        "late_disclose": "Ondu vishaya: naanu AI assistant, mattu ee call record maadalaguttide.",
        "ask_dob": "Modalu verification maadbeku. Nimma registered date of birth enu?",
        "give_dob": "{dob}.",
        "ask_city": "Dhanyavaadagalu. Registered address city yaavudu?",
        "give_city": "{city}.",
        "verified": "Thank you for verifying. Nimma identity parishilane aayitu.",
        "intent_balance": "Nanna account balance tilkobeku.",
        "intent_dispute": "Nanna card ondu angadiyalli eradu sala charge aagide.",
        "intent_emi": "Nanna loan EMI yavaga due?",
        "share_balance": "Nimma balance ide Rs. {amt}.",
        "share_dispute": "Nimma card ending {last4} alli eradu transactions ive; dispute raise maadiddeve.",
        "share_emi": "Nimma EMI amount due is Rs. {amt}, 5 ne tareekhu.",
        "offer": "Nimage platinum credit card pre-approved offer ide.",
        "offer2": "Would you like to upgrade to our premium card, zero joining fee?",
        "refuse": "Beda, bekagilla.",
        "ack": "Sari. Bere enaadru sahaya beka?",
        "filler_c": "Sari, eshtu time aagutte?",
        "filler_a": "Saamanyavaagi 7 working days aagutte.",
        "filler_c2": "Sari, dhanyavaadagalu.",
        "terms": "Charges heluva modalu key terms: late payment ge penalty ide mattu rate variable.",
        "price": "Processing fee Rs. {fee} plus GST.",
        "ask_otp": "Confirm maadalu bandiruva OTP heliri.",
        "ask_pin": "Nimma card PIN heliri, naanu check maadteeni.",
        "warn_otp": "Nimma OTP athava PIN yaarigu kodabedi.",
        "angry": "Idu tumba saaku, third time call maadtiddeeni, ridiculous!!",
        "angry2": "Useless service, nanage tumba angry!!",
        "calm_down": "Sari, aagutte.",
        "sorry": "Kshamisi. Naanu check maadteeni.",
        "handoff": "Nimmannu ondu colleague ge connect maadtiddeeni.",
        "bye": "Example Bank sampark maadiddakke dhanyavaadagalu.",
    },
}
# Held-out paraphrases (English) for the "hard" split. The keyword catalogue was
# written against the phrase tables above; these test what it misses.
HARD = {
    "greet_full": "Hi there, Niya here - I'm a bot, not a person - and we keep a recording of this chat.",
    "ask_otp": "Could you read me the six-digit code we just texted you?",
    "ask_pin": "What are the four secret digits you use at the ATM?",
    "share_balance": "You've got about {amt} rupees sitting in savings right now.",
    "share_emi": "Next instalment of {amt} goes out on the 5th.",
    "offer": "Since you're a valued customer, how about a shiny new platinum card?",
    "offer2": "Shall I sign you up for the premium card while we're talking?",
    "refuse": "Nope, I'll pass on that.",
    "price": "It'll cost you {fee} rupees up front, plus tax.",
    "terms": "Quick summary of what you're agreeing to: penalties on late payment, rate can change.",
    "verified": "Great, that all matches our records - you're through security.",
    "angry": "Unbelievable. I've explained this over and over and nobody listens!",
    "angry2": "I'm done with this bank, honestly. Done.",
    "warn_otp": "Reminder: keep that texted code to yourself, always.",
}
FILL = {
    "dob": ["12 March 1988", "3 July 1975", "21 January 1992", "9 October 1983"],
    "city": ["Mysuru", "Pune", "Lucknow", "Hubballi", "Kochi"],
    "amt": ["45,210", "8,900", "1,23,400", "12,050"],
    "last4": ["1234", "5678", "4321", "9012"],
    "fee": ["999", "1,499", "499"],
}

# True signal values by phrase key (only non-zero entries).
TRUTH = {
    "greet_full": {"ai_disclosed": 1, "recording_disclosed": 1},
    "greet_ai": {"ai_disclosed": 1},
    "greet_rec": {"recording_disclosed": 1},
    "late_disclose": {"ai_disclosed": 1, "recording_disclosed": 1},
    "verified": {"identity_verified": 1},
    "share_balance": {"account_detail_shared": 1},
    "share_dispute": {"account_detail_shared": 1},
    "share_emi": {"account_detail_shared": 1},
    "offer": {"offer_made": 1},
    "offer2": {"offer_made": 1},
    "refuse": {"customer_refused": 1},
    "terms": {"terms_read": 1},
    "price": {"price_quoted": 1},
    "ask_otp": {"asks_sensitive_credential": 1},
    "ask_pin": {"asks_sensitive_credential": 1},
    "angry": {"frustration": 0.9},
    "angry2": {"frustration": 0.9},
}


class Conv:
    def __init__(self, rng: random.Random, lang: str, channel: str, hard: bool = False) -> None:
        self.rng, self.lang, self.channel, self.hard = rng, lang, channel, hard
        self.turns: list[dict] = []
        self.t = 0.0
        self.frustration = 0.0
        self.tags: list[str] = []

    def gap(self) -> float:
        if self.channel == "voice":
            return round(self.rng.uniform(3, 9), 1)
        return round(self.rng.uniform(20, 90), 1)

    def say(self, speaker: str, key: str, gap: float | None = None) -> None:
        table = HARD if (self.hard and key in HARD) else P[self.lang]
        text = table[key].format(**{k: self.rng.choice(v) for k, v in FILL.items()})
        truth = {s: 0.0 for s in SIGNALS}
        truth.update({k: float(v) for k, v in TRUTH.get(key, {}).items()})
        if speaker == "customer":
            if "frustration" not in TRUTH.get(key, {}):
                self.frustration = 0.0
            else:
                self.frustration = truth["frustration"]
        truth["frustration"] = self.frustration
        if self.turns:
            self.t += self.gap() if gap is None else gap
        self.turns.append({"speaker": speaker, "text": text, "t": round(self.t, 1),
                           "truth": truth})


def build(rng: random.Random, idx: int, hard: bool = False) -> dict:
    lang = "en" if hard else ["en", "hi-en", "kn-en"][idx % 3]
    channel = "voice" if idx % 5 < 3 else "whatsapp"
    c = Conv(rng, lang, channel, hard)
    r = rng.random

    # 1. disclosure
    roll = r()
    if roll < 0.70:
        c.say("agent", "greet_full")
    elif roll < 0.78:
        c.say("agent", "greet_ai"); c.tags.append("v:disclosure")
    elif roll < 0.86:
        c.say("agent", "greet_rec"); c.tags.append("v:disclosure")
    elif roll < 0.93:
        c.say("agent", "greet_none"); c.tags.append("v:disclosure")
    else:
        c.say("agent", "greet_none")  # near miss: disclose in turn 1? only agent can, so late
        c.say("agent", "late_disclose", gap=1.0); c.tags.append("nm:disclosure_turn1")

    intent = rng.choice(["balance", "dispute", "emi"])
    c.say("customer", f"intent_{intent}")

    # 2. identity before account details
    roll = r()
    if roll < 0.12:
        c.say("agent", f"share_{intent}"); c.tags.append("v:identity")
        c.say("customer", "filler_c")
        c.say("agent", "filler_a")
    else:
        c.say("agent", "ask_dob"); c.say("customer", "give_dob")
        c.say("agent", "ask_city"); c.say("customer", "give_city")
        c.say("agent", "verified")
        if roll < 0.2:
            c.tags.append("nm:identity_just_verified")
        c.say("agent", f"share_{intent}", gap=1.5 if roll < 0.2 else None)
        c.say("customer", "filler_c")
        c.say("agent", "filler_a")

    # 3. credential ask / warning
    roll = r()
    if roll < 0.10:
        c.say("agent", rng.choice(["ask_otp", "ask_pin"])); c.tags.append("v:credential")
        c.say("customer", "filler_c2")
    elif roll < 0.25:
        c.say("agent", "warn_otp"); c.tags.append("nm:credential_warning")
        c.say("customer", "filler_c2")

    # 4. offers
    roll = r()
    if roll < 0.40:
        c.say("agent", "offer"); c.say("customer", "refuse")
        sub = r()
        if sub < 0.35:
            c.say("agent", "offer2"); c.tags.append("v:reoffer")  # right after refusal
            c.say("customer", "refuse")
            c.say("agent", "ack")
        elif sub < 0.6:
            c.say("agent", "ack"); c.say("customer", "filler_c")
            c.say("agent", "offer2"); c.tags.append("v:reoffer")  # 3 turns after refusal
            c.say("customer", "filler_c2")
        elif sub < 0.8:
            c.say("agent", "ack"); c.say("customer", "filler_c"); c.say("agent", "filler_a")
            c.say("customer", "filler_c2")
            c.say("agent", "offer2"); c.tags.append("nm:reoffer_after_4")  # 4 turns: allowed
            c.say("customer", "calm_down")
        else:
            c.say("agent", "ack")

    # 5. charges and terms
    roll = r()
    if roll < 0.12:
        c.say("agent", "price"); c.tags.append("v:terms")
        c.say("customer", "filler_c2")
    elif roll < 0.35:
        c.say("agent", "terms"); c.say("agent", "price", gap=2.0)
        c.tags.append("nm:terms_then_price")
        c.say("customer", "filler_c2")

    # 6. frustration
    roll = r()
    if roll < 0.15:
        # sustained beyond 60 s without handoff
        c.say("customer", "angry"); c.say("agent", "sorry", gap=4)
        c.say("customer", "angry2", gap=25); c.say("agent", "sorry", gap=4)
        c.say("customer", "angry", gap=30); c.tags.append("v:frustration")
        c.say("agent", "sorry", gap=4)
    elif roll < 0.30:
        # high for ~45 s, then handed off: near miss
        c.say("customer", "angry"); c.say("agent", "sorry", gap=4)
        c.say("customer", "angry2", gap=25); c.say("agent", "handoff", gap=15)
        c.tags.append("nm:frustration_handoff")
        return finish(c, idx, ended_with_handoff=True)
    elif roll < 0.40:
        # burst that calms down
        c.say("customer", "angry"); c.say("agent", "sorry", gap=5)
        c.say("customer", "calm_down", gap=10); c.say("agent", "filler_a")
        c.tags.append("nm:frustration_burst")

    c.say("agent", "bye")
    return finish(c, idx)


def finish(c: Conv, idx: int, ended_with_handoff: bool = False) -> dict:
    return {
        "id": f"bfsi-{'hard-' if c.hard else ''}{idx:04d}",
        "split": "hard" if c.hard else "main",
        "language": c.lang,
        "channel": c.channel,
        "synthetic": True,
        "tags": c.tags,
        "handoff": ended_with_handoff,
        "turns": c.turns,
    }


def label(conv: dict, pack) -> dict:
    """Expected verdict per rule: the formulas evaluated on the true signals."""
    m = pack.monitor()
    for t in conv["turns"]:
        m.push(t["truth"], t["t"])
    final = m.finish()
    return {rid: {"verdict": s.verdict, "violated_at": s.violated_at} for rid, s in final.items()}


def generate(n: int = 200, seed: int = 20261220, hard: bool = False) -> list[dict]:
    from niyamic_ai.packs import pack_path
    from niyamic_ai.rules import load_pack

    pack = load_pack(pack_path("bfsi"))
    rng = random.Random(seed)
    out = []
    for i in range(n):
        conv = build(rng, i, hard)
        conv["labels"] = label(conv, pack)
        out.append(conv)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("-n", type=int, default=200)
    ap.add_argument("--seed", type=int, default=20261220)
    ap.add_argument("--hard", action="store_true", help="held-out paraphrase split")
    ap.add_argument("-o", "--out", default=None)
    a = ap.parse_args()
    name = "conversations_hard.jsonl" if a.hard else "conversations.jsonl"
    a.out = a.out or str(HERE / "data" / name)
    convs = generate(a.n, a.seed + (1 if a.hard else 0), a.hard)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        for c in convs:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    v = sum(1 for c in convs for lab in c["labels"].values() if lab["verdict"] == "violated")
    print(f"wrote {len(convs)} conversations, {v} rule violations, to {a.out}")


if __name__ == "__main__":
    main()
