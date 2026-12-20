"""Rules are testable like code. Run: pytest examples/quickstart"""
from niyamic_ai import Guard, rule
from niyamic_ai.testing import assert_holds, assert_violates

guard = Guard.quick(
    [rule("no_upsell_after_no", "always(no > 0.5 -> not eventually[1:3](offer > 0.5))")],
    signals=lambda turn: {"no": "no thanks" in turn.text.lower(),
                          "offer": "upgrade" in turn.text.lower()})


def test_backs_off_after_refusal():
    assert_holds(guard, [("agent", "Want to upgrade?"), ("customer", "No thanks."),
                         ("agent", "No problem. Anything else?")])


def test_catches_a_repeat_offer_at_the_right_turn():
    assert_violates(guard, [("agent", "Want to upgrade?"), ("customer", "No thanks."),
                            ("agent", "Sure? Upgrade today!")], "no_upsell_after_no", at_turn=2)


def test_offer_after_the_window_is_fine():
    assert_holds(guard, [("customer", "No thanks."), ("agent", "Okay."), ("customer", "Hm."),
                         ("agent", "Okay."), ("agent", "By the way, upgrade?")])
