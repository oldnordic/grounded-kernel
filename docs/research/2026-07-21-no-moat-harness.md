# Here's Why AI Labs Have No Moat — [schema], or why the harness can matter more

**Author**: Ignacio de Gregorio (TheWhiteBox newsletter)
**Date**: Jul 21, 2026
**Saved**: 2026-08-18 by Luiz (pasted into session) — relevant to GKH design (harness > model thesis)

---

With the two top AI model makers, Anthropic and OpenAI, commanding roughly one trillion-dollar valuations in private markets, larger than most countries' economies, people assume the ability to train and offer AI models to customers is the industry's moat. The competitive advantage.

But with every passing day, it's becoming clear that most people need to rethink their intuitions about "where value might accrue" in AI.

And the biggest threat might not be China, which is what most people assume, but the harness, the often-neglected component that has now taken our top AIs from single-digit scores to almost 100% in the world's hardest benchmark.

> Are OpenAI and Anthropic at the center of it all, or are they just another undifferentiated and commoditized piece in the puzzle that will soon fall out of fashion?

## Why We Mostly Evaluate AIs in the Wrong Way

To understand the role of harnesses and why they are so instrumental for AIs to progress nowadays, possibly even more than the AI itself, we need to go back to the roots of what makes something "intelligent."

Since the dawn of Classical Greece, intelligence has had a very strong correlation with knowledge. Knowing a lot was thought to be a key component of an "intelligent" person.

But is knowledge proof of intelligence? It's required, but does not prove it in itself. And importantly, it's a terrible mental model to evaluate AIs.

Let me explain.

### Why most benchmarks are flawed

To me, intelligence is about the process before the outcome, because the outcome can be cheated.

As Jean Piaget once said, "Intelligence is what you use when you don't know what to do." In other words, it's not about knowing something; it's about figuring out what to do when you don't know the answer. It's the process of intuitively choosing good plans and ideas that lead to the correct outcome.

However, most human intelligence benchmarks, like university exams, rarely make that distinction. Instead, we measure mostly by outcomes.

The harder the task you solve, the more "intelligence" I assume you have. This can make sense, but allows cheating.

If I give a hard maths problem to a PhD and to a teenager who has memorized the answer, by simply looking at the outcome both appear equally intelligent, despite only one of them actually having reasoned the response.

Yet, most exams today are not only strictly evaluated by outcomes, but can be gamed by memorizing the responses or the process; they are mostly around solving problems similar to what you've seen during your study sessions, not something entirely new to you.

They rarely test real ingenuity.

And while this might still make sense for humans, who have lossy memories and unequivocally non-perfect recall, and therefore need at least some certain level of reasoning capabilities to do the exam, this is a terrible way to evaluate AIs.

Because unlike humans, AIs do have near-perfect recall and can simply vomit the response. Even facts and knowledge that might not be "top of mind" to an AI can be retrieved with some prompting.

Worse, AI Labs abuse 'pass@k' metrics that give AIs multiple opportunities to solve the task, ensuring that if the AI can recall the answer, it is a matter of repetition before it "emerges."

Unsurprisingly, these types of benchmarks being the norm incentivizes Labs to do two things:

- Disregard real reasoning and instead optimize for memorization
- "Put everything into distribution." To ensure the AI model has seen the response at some point, we feed them the entire history of the written word plus invest billions of dollars into creating new data to ingest. If someone wrote about it, it's likely the AI has seen it.

And although modern AIs are capable of actual ingenuity (for instance, hours ago, an Anthropic employee showed how Fable presented an explicit counterexample in three-dimensional space of the Jacobian Conjecture), the temptation to have models memorize everything is one of the core reasons models get larger and larger: to allow them to store more information without corrupting what they already knew.

And this is why ARC-AGI, the benchmark I'm referring to today, is the hardest AI benchmark in the world, which makes today's protagonist, [schema], as impressive as they get.

### The memorization-resistant benchmark

ARC-AGI is a benchmark that tests models in an unconventional way, thereby being one of the most challenging, if not the most.

For reference, the highest frontier score is GPT-5.6 Sol with a 7% score and a benchmark cost of $21k. Not only are models really expensive to run on these tasks, but the scores are terrible.

And now, a company claims to have pushed those same models, GPT-5.6 and Fable, to 95% and 99% scores, respectively, with 0 fine-tuning, just running them on an improved harness.

> In other words, the sole act of placing the model inside this harness took it from single-digit to benchmark saturation.

But how does this 'harness' make a model so much better? What even is a harness?

Unbeknownst to most, the AI products you use these days are not just an AI; they are systems with AI models at the core but a wide range of additional components around them, components that, as I explained in my newsletter, not only enhance an AI's performance (mostly by improving the context they are given) but also allow them to execute actions.

> In short, the harness governs the context the AI receives, what it remembers, how it answers, and how it acts.

One of the most powerful components is the ability to write and run code, which enables the AI to execute actions, perform math operations deterministically, and more. For instance, an AI can call a software calculator to do calculations it might otherwise fail to do by itself.

But what's special about this solution, called [schema], is that it uses code to maintain state.

But what does that even mean?

All three ARC-AGI benchmarks share one design principle: they are designed to test models in situations they couldn't have memorized beforehand.

> To test whether AIs actually reason their responses, not retrieve them from memory.

ARC-AGI problems are therefore designed to be presented as unique to the AIs. This has not prevented AIs from beating ARC-AGI benchmarks one and two, but the third adds an extra layer of complexity: it lacks clear instructions or objectives.

As explained on the website:

> "ARC-AGI-3 is an interactive reasoning benchmark which challenges AI agents to explore novel environments, acquire goals on the fly, build adaptable world models, and learn continuously. A 100% score means AI agents can beat every game as efficiently as humans. Instead of solving static puzzles, agents must learn from experience inside each environment — perceiving what matters, selecting actions, and adapting their strategy without relying on natural-language instructions."

Tests look like the one below, which you can play too, by the way, like a game, but without clear instructions or goals.

Thus, the AI has to test the environment, familiarize itself with it on the fly, and solve an unstated problem by figuring out first what the problem and the constraints are.

For models trained on clear instructions and objectives, this is most likely very similar to hell, and unsurprisingly, it's hell for them.

Therefore, how does [schema] take a model struggling with these problems and turn it into one that can solve them, without actually changing the models?

Ironically, using the same pattern we've been using for agents for years now, ReAct, but with a twist.

### The ReAct pattern

The ReAct pattern is one where AIs solve problems by reasoning, acting, observing, and repeating.

The AI reasons what it thinks it should do, acts based on that, observes the result, and repeats, using the feedback to improve its reasoning-action chain. However, this is not new (it's years old actually), so what changed this time?

The key difference is that the usual approach is to remember everything in context, and this solution proposes maintaining a clear model of what is happening instead.

A standard ReAct agent (how standard models are run on these benchmarks) stores its understanding across the conversation history. Its "beliefs" are spread through many observations, actions, and pieces of reasoning. Each time it needs to act, it must effectively reread that history and reconstruct what it currently believes.

A [schema] agent instead turns that scattered understanding into a single, explicit object: a piece of code describing what it thinks is going on. When new evidence arrives, it updates the code. It can then run that code to predict what will happen next.

The advantage is similar to the difference between keeping every receipt from a business and maintaining up-to-date accounts. The receipts contain all the information, but the accounts turn that information into a usable state for the business. Yes, the entire invoice and receipt history intrinsically hides the state of your business, but the act of actually materializing that state using accounting reveals a much clearer picture.

And to be clear, this isn't only about making the model's ideas clearer; it's mostly about forcing it to explain 'what is going on' and 'what I'm seeing' into something tangible. That, in itself, improves performance.

It's like thinking you understood something but realizing you quite didn't once you put it into words; the act of forcing yourself to describe something improves understanding of that something.

And the key, what I need you to take away from this, is that the element that enables this behavior is not the AI, but the harness. It's this piece of the puzzle that guides the AI's thought process into one that is capable of solving problems it otherwise wouldn't.

And why does it matter so much? Well, because it explains my bearishness over the valuations of the top AI Labs.

## What if… AI models aren't the moat?

The overarching point is that we're about to see two of the largest public offerings ever from companies that lose a ton of money and that now have very credible threats to their business.

The fact that harnesses have ultimately become the defining performance factor is not something these companies need to see people saying because the harness is largely out of their control.

The reason is that anyone can build a harness on top of an AI. Worse, ironically, the official harnesses these Labs offer are most often beaten by third-party harnesses.

> Funnily enough, AI Labs are incapable of beating others at their own game.

There are multiple examples, but Databricks' recent agent analysis is one that stands out.

As shown in the graph below, the choice of harness (e.g., Claude Code from Anthropic, a third-party option called Pi, and Codex, OpenAI's harness) not only significantly impacts performance on the same underlying models but can considerably elevate the performance of inferior models.

The best example is GLM-5.2 using the Pi harness, which beats Opus 4.8 using Anthropic's own Claude Code. In this benchmark, you're better off using GLM-5.2, the Chinese model, than Anthropic's own product. Worse, Anthropic's models get better scores with third-party harnesses.

*(Source: Databricks)*

Frontier Lab harness inefficiency is even more palpable in the graph below, where the third-party harness running OpenAI and Anthropic models required between 2 and 4 times fewer tokens than those same models running in the "official" harnesses.

*(Source: Databricks)*

This result might be surprising, but this is actually perfectly reasonable; that third-party harnesses beat the harnesses of the model Labs, because the latter group has misaligned incentives.

Yes, they want to build good harnesses, but they also want to make as much money from you as possible. That is, they want their harnesses to push models into consuming as many tokens as possible, so it's perfectly normal to expect that if you're running your AIs on harnesses built by the same Lab that created the model, you're going to pay more.

> It's ironic, but frontier labs are incentivized to offer you suboptimal harness products.

These misaligned incentives (AI models make money from tokens; the best harnesses are those that achieve outcomes for the lowest cost possible) make it very clear to me that the harness layer won't be owned by the model Labs.

A notable example is model ensembles: running several models on a given task so that you minimize the use of the stronger model (and thus, pricier) only when required, despite being a proven method, is rarely offered by labs, with examples like OpenRouter's Fusion API.

Why? Because it gets you to the finish line with dramatically cheaper costs. If not, it looks like Cursor dropped the cost of rewriting SQLite entirely from scratch from $20k for Fable to $1.3k for a combination of Opus 4.8 and Composer.

One has to realize that the labs' fate is literally determined by how many tokens they generate for you and the price of those tokens. To make a payback on $50 billion per gigawatt data centers, every drop in token prices is one extra nail in the coffin.

Perhaps more concerningly, it seems we have built something (AIs) that we don't yet know how to squeeze performance from, as even the "creators" are outperformed by third parties made up of a bunch of Stanford dropouts.

This is an interesting finding and one that is also very dangerous for them, as they could soon find themselves selling the 'wrench' while the startups upstream of them sell the actual plumber.

Selling wrenches still makes money, but most value, most of the money paid, goes to the plumber, who might be the actual trillion-dollar product.

I insist, this is incredibly dangerous for the current mainstream narrative labs have somehow managed to instill; despite rampant losses, they have been able to build a narrative that has taken them to trillion-dollar valuations in the secondary private markets, enough to place them among the top 15 most valuable companies despite not only having smaller revenues than the other companies in the cohort, but also being aggressively unprofitable.

Can those private valuations sustain in public markets, now that the truth is coming out in that they aren't in control of the component that builds the moat?

The precedent is not particularly hopeful. SpaceXAI, once a push-stuff-into-space company but now unequivocally an AI company too (not just in the name; most of its future revenues are tied to AI, not space rockets), went public a month ago and, despite the initial highs that place it in the top five most valuable companies, is now trading 11% below its initial price and a staggering 46.6% down from its all-time highs.

And this is a company with a very profitable and growing non-AI business segment, Starlink, something neither OpenAI nor Anthropic have. They do have higher projected revenues for now, though.

> But their biggest concern should not be market volatility; it is the very reasonable doubt one can have about where will the most economic value accrue; to the model labs, or to the companies upstream or downstream from them?

These labs desperately need public market liquidity, but will the market be willing to provide it?

Worse, the harness realization adds to the long list of threats to their business, selling AI models:

- **Enterprises are saying bye-bye to "tokenmaxxing,"** this incredibly asinine idea that dominated for some time that productivity is proportional to token usage, which is now long despised.
- **Chinese models**, which have commoditized the non-frontier market completely, and with the latest models, Kimi K3 and Qwen 3.8, are directly challenging the very frontier of US models. They offer similar-ish performance at lower cost (although not as dramatically inferior as some believe), hard to beat for tasks that do not require the best models available. Not only are they losing control of the "product", even what they're selling, models, is being pressured down.
- **Enterprise fine-tuning**, led by Labs like Thinking Machines, which believe that the future of enterprise AI is not general, premium-priced models, but companies training open models on their proprietary data. More and more evidence piles in by the day confirming this is a very likely outcome. Worse, frontier AI Lab financiers, like Microsoft, and customers, Palantir, are both very vocal about this being the future too. I'll put this plainly; nobody actually likes working with the closed AI labs; they just tolerate them (for now).
- **Customer sophistication.** I deeply believe that most of the revenues from OpenAI and Anthropic are deeply correlated with 'frontier defaulting'; choosing the frontier option "just because", fueled by nothing but vagueness and unsophistication. The more customers control AI engineering, the less keen they'll be on "maximizing intelligence" and instead maximize performance per cost.

And what's likely the biggest one of them all right now: the next price war being pushed by Meta and SpaceXAI, which have dropped prices incredibly relative to what OpenAI and Anthropic charge.

Why? Because they can. Meta's AI business can remain insolvent way longer than OpenAI, and Anthropic can finance its losses.

SpaceXAI is much more reliant on financing, but they just raised $80 billion and have Elon Musk at the wheel, a man for whom raising cash will never be a problem.

> Once again, we confirm one of the biggest questions in AI: the only thing we know for sure is that we don't really know where the real money will be made.

And having these doubts ahead of two trillion-dollar IPOs from companies with the same profits as I have 100-meter sprint world records, basically relying on nothing but the hope that investors don't start having these doubts — and I can tell you from my own personal discussions with institutional investors that they are indeed having those doubts — is, well, a tad bit concerning.
