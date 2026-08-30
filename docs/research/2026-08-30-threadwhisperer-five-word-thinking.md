# Distillation: "I Cut My Reasoning Tokens 92% by Making My Model Think in 5 Words" (The Thread Whisperer, 2026-08-22)

Source: Medium, 4-min read. Single-technique field report, self-measured (400 tickets, 9 buckets, 3 runs). Numbers are one operator's but the protocol is shown (scoring code included).

## The technique

Constrain the reasoning channel to a fixed shape with an enforced ceiling:

```
SYS: Reply in this exact shape:
think: <5 words max>
answer: <your answer>
```

Plus a parser guard: if `think:` exceeds 5 words, retry once with "5 words. Again." A ceiling nobody enforces is a wish — "be brief" in the prompt got only 611 avg tokens vs 148 with the enforced shape, because models treat brevity as a mood and a word ceiling as a rule.

## Results (his setup: ticket classification, 9 buckets)

| Setup | Avg reasoning tokens | Accuracy | p95 latency | Cost/1k |
|---|---|---|---|---|
| Full CoT | 1,842 | 94.1% | 4.8s | $6.20 |
| "Be brief" | 611 | 93.4% | 2.9s | $2.40 |
| 5-word think | 148 | 93.8% | 1.3s | $0.71 |

- Sweet spot is 5 words, not 3 or 10: 3 words dropped emotional signal (furious ≈ calm); 10 words is enough to begin a sentence, and a model that begins a sentence finishes the paragraph. Five forces nouns; nouns carry the signal.
- **Unexpected finding: consistency IMPROVED.** Self-contradiction across 3 runs: 5.8% (long CoT) → 1.9% (5-word). "Room to think is also room to wander."

## The hard fence (the most important part of the article)

Same constraint on multi-step math: accuracy 88% → 61%. **Anything where step 2 depends on step 1's output needs genuine room.** Applies to: classification, routing, tagging, intent, tone, triage, extraction. Does NOT apply to: derivation, debugging, multi-step reasoning.

## Mapping to our stack

Direct hit on two live systems:

1. **BitReuse routers (memoria, phase41)**: the 5M/50M CPU routers are classifiers — verb-label routing is exactly this article's sweet spot. When GKH's trace labeler (in flight) produces training data, router inference should use minimal/structured "thinking", not free CoT. Also relevant to agy's GKH_LLM_REASONING_EFFORT knob: this article is evidence that graded reasoning effort should default to near-zero for routing/classification calls and stay high only for derivation tasks.
2. **GKH self-evolving loop triage**: any classify/route/extract step in the loop (trace labeling, candidate triage) can carry the 5-word shape + enforced guard pattern. The retry-on-overflow guard is the mechanism, not the prompt.

Also connects to the Deepak three-layer map: this is output-channel compression, but relevance-aware (unlike Caveman's blanket brevity) — the ceiling applies to the reasoning channel only where the task type permits it.

Caveat: single operator, one task family, one model (Sonnet 4.6). The consistency improvement (5.8%→1.9%) is the most interesting claim and the least independently verified — worth a small replication if we adopt the pattern in the labeler.
