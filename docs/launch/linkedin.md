# LinkedIn

Fill in the bracketed parts before posting. Nothing here should claim anything you can't
back up.

---

For [14] years I've worked on [contact-centre / formal methods / … — your words], and
I hold [N] patents in [area]. One problem kept coming back: the rules that matter most in
a customer conversation are about **order and timing**.

- Verify identity **before** sharing account details.
- Don't pitch again **within three turns** of a "no".
- Offer a human when someone has been frustrated **for a minute**.

Asking another AI to "judge" whether an AI agent followed rules like these is unreliable.
Judges miscount turns, give different answers on a re-run, and can't say "not yet" in the
middle of a live call.

So I've open-sourced **Niyamic-ai** (Apache-2.0). It checks agents against rules written in
signal temporal logic, a formal language from safety engineering. Niyamic-ai checks every turn
in a fraction of a millisecond, stops a non-compliant reply before the customer hears it,
and keeps a tamper-evident record that an auditor can replay.

It works with LangGraph, Pipecat, Langfuse and the Claude Agent SDK. The flagship example
is a bank contact centre with rules for identity checks, AI disclosure, fair selling and
never asking for an OTP. The data is synthetic and covers English, Hinglish and
Kannada-English.

I've been careful to publish where it falls short, too. The temporal logic is exact, but
how well each message is understood is still the hard part, and the benchmark shows it.

Code: https://github.com/DTInfinityAI/Niyamic-ai
Why LLM judges can't check "never X within 3 turns of Y": [link]

If you run voice or chat agents in a regulated industry, I'd like to hear which rules
you'd want to enforce.

#AI #AIagents #ConversationalAI #Compliance #FormalMethods #OpenSource
