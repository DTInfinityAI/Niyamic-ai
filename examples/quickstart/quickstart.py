from niyamic_ai import Guard, rule

guard = Guard.quick(
    [rule("no_upsell_after_no", "always(no > 0.5 -> not eventually[1:3](offer > 0.5))")],
    signals=lambda turn: {"no": "no thanks" in turn.text.lower(),
                          "offer": "upgrade" in turn.text.lower()})

for who, text in [("agent", "Want to upgrade your plan?"), ("customer", "No thanks."),
                  ("agent", "Are you sure? Upgrade today and save 20%!")]:
    print(f"{who:>8}: {text:<42} -> {guard.turn(text, speaker=who).explain()}")
