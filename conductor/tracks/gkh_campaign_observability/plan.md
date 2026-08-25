# Plan: GKH Campaign Observability Pack

1. **Fail-first tests** — `tests/test_campaign_observability.py` covering FR1-FR4 as specced.
2. **FR1** — transcript dump in supervisor generation loop (driver exposes `messages`); compaction markers from ContextPager; .gitignore entry.
3. **FR2** — `RecallEvent(origin=...)`; driver passes origin="driver" context for turn-start recall; receipt fields in efficiency.py.
4. **FR3** — campaign scoping in receipt queries; `--live` flag reading learning log mid-campaign.
5. **FR4** — mandate directive in page_messages (compaction path only, env-toggleable); `detect_post_compaction_amnesia` in detectors.py with duplicate-read tracking from campaign state; telemetry counters.
6. **Gate** — full unittest discovery green, log saved, numbers quoted from log tail only.
