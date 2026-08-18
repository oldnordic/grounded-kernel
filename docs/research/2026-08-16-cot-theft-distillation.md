# Researchers steal one of AI's biggest secrets — When you create a backdoor to your own data

**Author**: Ignacio de Gregorio (TheWhiteBox newsletter)
**Date**: ~Aug 16, 2026 ("2 days ago" as of 2026-08-18)
**Saved**: 2026-08-18 by Luiz (pasted into session) — relevant to GKH: CoT is extractable; CoT is steerable (prefill shifts style); guided-CoT spec builds on this

## Summary of content (full text was pasted; key structure preserved)

AI's most closely-guarded secret besides the frontier model itself is its 'chain of thought'. Closed labs (OpenAI, Anthropic) hide reasoning traces; APIs return the final output + a plaintext 'thought summary' + the actual CoT encrypted (stored client-side so the AI remembers earlier reasoning while the lab saves storage costs).

**The fatal error**: encrypted reasoning blobs were accepted across models, sessions, and even users — the same encryption key or shared decryption system across huge numbers of users, with decryption domains not bound to conversation/user identity. Feeding an encrypted trace from one conversation into another session (or a weaker model from the same lab) made the server decrypt it, and the weaker model could be convinced to write out the contents word-for-word. Researchers scraped public agent logs from GitHub/HuggingFace and decoded 300,000+ reasoning blocks, recovering API keys, passwords, personal emails.

**Distillation evidence**: appending real Opus 4.8 / GPT-5.6 Sol reasoning traces as prefill to Kimi K3 reasoning collapses K3's response to near-identical style/content with Opus; Kimi K3 and GLM-5.2 are much more likely to generate those traces than Inkling or DeepSeek-V4-Flash; Opus prefill shifts K3/GLM-5.2 reasoning style toward Opus, Sol prefill shifts K3 toward Sol; DeepSeek-V3.1 and Inkling show no comparable change. Circumstantial but strong evidence of training on US model outputs (distillation).

**Cornell surrogate-trace result**: training a model on (input, summary, output) tuples regenerates surrogate reasoning traces that recover much of the original performance — sometimes beating the original. Even perfectly protected CoT doesn't prevent distillation.

**Conclusion**: models aren't moats; distillation makes frontier training economically indefensible; the labs' cybersecurity posture failed on the one thing they had to protect.

## GKH-relevant takeaways (added at save time)

1. **CoT is a real, steerable channel**: prefill with a trace measurably redirects reasoning style (K3 experiment) — direct evidence for the guided-CoT spec (docs/design/2026-08-18-guided-cot.md).
2. **Summaries leak capability**: surrogate traces trained from (input, summary, output) recover performance — the "safe" summary is not safe; treat any visible-reasoning channel as capability-relevant.
3. **Client-held encrypted state is a liability pattern**: don't ship security-relevant state to the client and trust encryption without identity binding (applies to GKH session/ledger design).
