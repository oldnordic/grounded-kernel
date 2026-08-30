# Distillation: "What Is a Tabular Foundation Model (and Why They're Becoming SOTA)" (Paolo Perrone, 2026-08-27)

Source: Medium, 11-min read. SPONSORED by Neuralk (author discloses; handled honestly — checked their 23-page report against the two canonical skeptic papers). Author credibility: leads with the decade of "deep learning beats trees" claims that all evaporated under tuned re-runs.

## The claim that survived scrutiny

Tabular foundation models (TFMs) = in-context learning for tables. Pre-train ONE network on millions of SYNTHETIC tables (prior-fitted network, PFN — random causal structures → sampled datasets → predict held-out values). At inference: labeled rows = context, unlabeled rows = queries, predictions in a single forward pass. No training loop, no tuning, per-table.

Architecture: column stage (preserves column identity — the thing Grinsztajn 2022 showed MLPs destroy), row stage (row embeddings), in-context stage (compare query rows to labeled rows). Timeline: TabPFN v1 2023 (1k rows, ignorable) → v2 Jan 2025 (Nature, 10k rows) → TabICL mid-2025 (500k rows) → 2026 gen (TabPFN v3, TabICL v2, Neuralk Seldon): million-row contexts, API-served.

## The benchmark with a stacked deck (TabBench)

189 OpenML classification datasets. Baselines (XGBoost/LightGBM/CatBoost/neural) got **100 Optuna trials each + bagged ensembles**. TFMs ran **zero-shot, defaults, once**. TFMs took top 7 of 14 slots, won 88.4% of head-to-heads; XGBoost mean rank 9. Top cluster (TabPFN v3 0.906, Seldon 0.904, TabICL v2 0.902) statistically tied.

Credibility detail: Neuralk's own model did NOT win its own benchmark (TabPFN v3 edges it, more outright wins 27.5% vs 14.8%). A vendor publishing a leaderboard it doesn't dominate is a trust signal. Also: LimiX and Amazon Mitra failed to RUN on 19%/28.6% of datasets (scores backfilled with XGBoost) — coverage matters.

## Where it gets honest: production data (the actual lesson)

22 real industrial problems (retail returns, churn at 1.5–30% base rates, equity returns under temporal splits, SNCF rail late-rates, energy certification). Properties OpenML lacks: high-cardinality IDs, informative missingness, delayed labels, temporal splits, sub-1% positive rates, proxy targets.

**The academic result inverted**: tuned XGBoost mean rank 2.27 > LightGBM 3.27 > TabICL v2 3.55 > TabPFN v3 3.71. The two academic co-champions fell behind trees on contact with dirty data. **Only Seldon held (2.21)** — because Neuralk designed its synthetic prior around industrial properties (informative missingness, extreme imbalance). Quote-worthy: "their fake data is too polite" — public TFMs trained on synthetic tables too clean to match production.

## Author's four worries

1. Industrial margin is thin: Seldon beats XGBoost 12/22 — barely better than a coin flip. No reason to rip out a trusted boosting pipeline. Case for TFMs: speed-to-first-model, cold-start/small data, breadth (tables > engineers).
2. Half the evidence is private (22 anonymized client problems, can't re-run).
3. Correlated rows break the i.i.d. prior — needs the same feature engineering (lags, rolling stats) you'd do for XGBoost, or a sequence model (Chronos/Moirai). Nobody has fused the families.
4. Nobody knows WHY synthetic priors work — field admits it. Leaderboard turned over 3× since 2023. Hold loosely.

## Mapping to our stack

1. **"Their fake data is too polite" is our house rule, independently arrived at.** AGENTS.md's synthetic-inputs rule (synthetic RGBA buffers prove non-crashing, not domain verification) is the same principle: a prior trained on clean synthetic data fails on real distributions. Seldon's fix — design the synthetic prior to match production properties — is the generalization of "test against real domain artifacts."
2. **BitReuse router training (memoria phase41)**: the 5M router failed from insufficient/unrealistic training data; GKH's self-evolving loop gathers REAL routing decisions. This article is the tabular-field proof of that bet: priors must match the deployment distribution, and real trace data > synthetic data when the real thing is available. The router is not a TFM (it trains on our data), but the lesson transfers: training-distribution realism decides production performance.
3. **Benchmark honesty patterns worth copying**: give the baseline every advantage (100 tuning trials vs zero-shot), publish a benchmark your own entry doesn't win, report coverage failures (X% of datasets unrunnable), separate open-reproducible results from private-trust results explicitly. Our discovery-loop Winner Library receipt requirements (formal certificate + bench receipt + source hash) are the same spirit applied to kernel discovery.
4. **Zero-shot vs tuning economics**: TFM value = collapsing per-task tuning cost. Analogous to our interest in amortized/certified artifacts (math brain golden answers, winner kernels) — pay once, reuse forever.

## Caveats

Sponsored piece (disclosed, and the author shows the sponsor's model LOSING the open benchmark — the strongest mitigating evidence). Industrial numbers unverifiable. Field is 3 years old and admits it doesn't understand its own mechanism.
