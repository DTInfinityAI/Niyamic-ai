# Discord

## LangChain server (#showcase or equivalent)

> **Niyamic-ai: temporal guardrails as a LangGraph node.** Open source, Apache-2.0.
>
> `NiyamicAiNode` checks each turn (or each draft reply) against rules like "no account
> details before identity is verified" or "no offer within 3 turns of a refusal". The
> rules are signal temporal logic, so you get a verdict at the exact turn plus a
> robustness margin.
>
> The node is stateless: Niyamic-ai's state lives in your checkpointer. `route_on_action` gives
> you conditional edges to `respond`, `rewrite` or `handoff`. There's a reference graph in
> `examples/langgraph_agent`, and ARCHITECTURE.md is generated from
> `graph.get_graph().draw_mermaid()`. Adds about 0.05 ms per turn on top of signal
> extraction.
>
> https://github.com/DTInfinityAI/Niyamic-ai. Feedback on the node API is very welcome.

## Pipecat server (#showcase or equivalent)

> **Niyamic-ai: a Pipecat processor that stops non-compliant speech before TTS.** Open source,
> Apache-2.0.
>
> Put `NiyamicAiProcessor` between your LLM and TTS. It commits user transcripts, checks the
> LLM's reply sentence by sentence against temporal rules ("never ask for an OTP", "no
> upsell within 3 turns of a no"), and replaces a violating sentence with a fallback or
> hands off to a human. The temporal check takes about 0.05 ms per turn; your signal
> provider is the latency that matters.
>
> Built for Indian contact-centre voice agents (Exotel and Plivo telephony) but works in
> any pipeline. https://github.com/DTInfinityAI/Niyamic-ai. Would love to hear how it behaves
> with interruptions in your setups.
