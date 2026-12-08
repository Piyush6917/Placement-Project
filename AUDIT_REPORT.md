# InsightIQ Research Performance and Quality Audit

**Scope:** Latest completed Microsoft run in `backend/company_intelligence.db`, run `8b830feb-d1b0-42a4-a5d2-f5a3343dfa94` (completed, non-partial). This is a read-only audit of persisted run, source, claim, evidence, trace, and usage rows plus the existing backend code. The report JSON, conflict payload, and background-job timings are not retained in the database, so quality counts below are derived from persisted claims/evidence and this limitation is called out explicitly.

## A. Performance breakdown

| Measure | Finding | Evidence quality |
|---|---:|---|
| Total execution | **101.48 s** (ResearchRun `started_at` → `completed_at`) | Measured, but this is the executor/source-collection interval, not the complete POST-to-report job. Identity and planning happen before the run row is started; claim verification, conflicts, and report generation happen after it is completed. End-to-end time is unavailable. |
| Identity resolution | **Not measurable**; code path makes 4 advanced Tavily searches and 1 Gemini candidate comparison for this input. | Inferred request count from website + country branches in identity resolver; no stage timer/trace. |
| Planning | **Not measurable**; deterministic local Python plan construction, 8 sections / 17 queries. | No timer. Planner does not call an LLM. |
| Tavily search | **17 traced requests; 48.908 s summed service time** | Measured by ResearchTrace. Searches are sequential in ResearchExecutor. Identity resolver adds 4 untraced requests, making **21 logical requests / 42 advanced-search credits** total before retries. |
| Page scraping | **51 pages attempted; 40 succeeded, 11 unsuccessful** | Counts measured in run checkpoint/traces. Duration is **not measurable**: fetch traces are explicitly written with `duration_ms=0`. Scraper timeout is 20 s and executor uses up to 4 workers. |
| Gemini | **43 logical requests inferred:** 1 identity + 40 successful-source claim extraction/verification + 2 conflict batches. | No request usage or durations persisted; SDK retries are not observable. |
| Claim verification | **Not measurable** | `process_source` measures and returns per-source seconds, but orchestrator only keeps this in transient job output/logs. No persisted stage aggregate. |
| Conflict detection | **Not measurable** | Service returns `duration_seconds`; not persisted. It compares only the first 60 included claims, in two 30-claim batches. |
| Report generation | **Not measurable** | Service returns `generation_time_seconds`; report JSON and duration are only in the transient job result. |
| Database overhead | **Not separately measurable** | Executor code has about **190 commit boundaries** across this run’s source/trace/checkpoint path (51 pages × 3, 17 search trace commits, 17 query checkpoint commits, and lifecycle/final commits); claim orchestration adds 40 per-source commits. Claim verification also performs per-claim duplicate lookups and flushes. This is a code-path count, not a measured DB duration. |

The executor’s 101.48 s minus the 48.91 s of search time leaves **52.58 s** for scraping, database work, checkpointing, and Python overhead combined. It cannot be apportioned further. The persisted ResearchRun timer does not cover all pipeline stages.

## B. Research quality audit

### Claims and sources

- **295 total persisted claims**, all included and labeled `supported`; each has one evidence row and one source.
- **291 exact-normalized unique claims**: 4 exact duplicate pairs (8 rows) remain across sections. A fuzzy string scan found **13 candidate near-duplicate pairs** at a 0.88 similarity threshold; these need adjudication and are not counted as confirmed duplicates.
- Claims by section: overview **47**; products & services **25**; business model & customers **40**; founders & leadership **48**; funding & financials **37**; recent news **21**; competitors **30**; risks & red flags **47**.
- **46 distinct domains** were collected; claims cite **36 distinct domains**. Only **30 claims** cite Microsoft-owned `microsoft.com` / `news.microsoft.com` domains; 265 cite third-party domains. Third-party is not automatically weak, but the system has no source trust scores, so a defensible weak-source count is unavailable.
- **295/295 evidence quotes** pass the service’s normalized verbatim substring check (case-insensitive, whitespace-collapsed, at least 20 characters). This verifies quote presence only; it does not establish semantic support.
- **295/295 cited sources lack publication dates** in the persisted Source rows. No claim can be reliably aged from the stored schema.
- **At least 3 claims** in `risks_red_flags` use Microsoft’s 1999 annual report as their evidence. Nine business-model claims cite the FY2023 annual report. The 1999 items are clearly historical and unsuitable as current risk evidence; the full count of claims whose facts are now outdated cannot be established from missing dates alone.
- **Claims whose cited source does not logically entail the statement:** no defensible full-run count exists. The stored `supported` value is Gemini’s uncalibrated label, and the quote check only checks textual presence. No independent entailment annotation was saved. Do not read 295 exact quote matches as 295 semantically verified claims.

### Employee-count conflict

The report’s stored claims say **223,000 employees** (TickerLandia) and **over 181,000 employees** (NewsDailyNation). Neither stored quote gives an as-of date. These values plausibly refer to different fiscal year ends: Microsoft’s official SEC filings report 181,000 employees as of June 30, 2021 and approximately 223,000 as of June 30, 2026 ([2021 Form 10-K](https://www.sec.gov/Archives/edgar/data/789019/000156459021039151/msft-10k_20210630.htm), [2026 Form 10-K](https://www.sec.gov/Archives/edgar/data/789019/000119312526323660/msft-20260630.htm)). So the apparent conflict is likely a period mismatch, but the report’s NewsDailyNation citation does not establish that 181,000 is the FY2021 figure. The actual conflict explanation is not persisted, so it cannot be confirmed whether the service recognized the period distinction.

## C. Confidence audit

All 295 persisted claims have `confidence = 1.0`, which displays as **100%**. The code does not derive confidence from evidence: it parses Gemini’s `confidence` field and clamps it to `[0, 1]`. Quote matching separately gates whether a citation is verbatim and does not set confidence. The model response itself is not retained, so the precise reason Gemini returned 1.0 for every claim cannot be proven. The current prompt asks for confidence but supplies no calibration rubric, making self-reported values unreliable.

A defensible model should retain separate evidence dimensions and calibrate the overall probability against a reviewed validation set:

1. **Quotation match:** binary citation-integrity check; required for a quote to be attributed to a source, never semantic confidence.
2. **Semantic support:** independent entailment/contradiction assessment of the statement against the quoted passage, preserving uncertainty and qualification.
3. **Source quality:** primary/official status, authority, editorial controls, and known source reliability.
4. **Recency:** publication/as-of date compared with the claim’s volatility and the research’s “current” requirement.
5. **Independent corroboration:** number and quality of genuinely independent sources, discounting syndicated copies and shared underlying sources.

Only expose a combined confidence after calibrating these features on human-reviewed claims; retain the components and contradiction flags so a single score does not conceal weak evidence.

## D. Cost and usage

**Measured billing usage is absent:** `usage_metrics` has 0 rows for the run; every ResearchTrace has `tokens_used=0` and `estimated_cost_usd=0`. Therefore the following are estimates, not recorded charges.

- **Gemini:** 43 logical requests. Reconstructed prompt lengths and persisted claim/evidence output, with a rough 3–5 characters/token conversion and allowance for non-persisted reason/identity/conflict text, imply about **90.7k–151.1k input tokens** and **18.9k–31.4k output tokens** (central estimate: **113k in / 24.1k out**). At the published Gemini 3.5 Flash-Lite paid rates of $0.30/M input and $2.50/M output, estimated Gemini cost is **$0.07–$0.13**, central **about $0.09**. Actual token counts, tier, and billed cost are unknown. [Google Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing)
- **Tavily:** 17 traced advanced searches + 4 identity searches inferred from code = **21 requests × 2 credits = 42 credits**. At the public PAYG rate of $0.008/credit, estimated cost is **$0.336**; if covered by monthly/free credits, incremental cash cost can be $0. Actual account usage is not available. [Tavily pricing](https://www.tavily.com/pricing), [advanced search credit usage](https://help.tavily.com/articles/8298987937-billing-credits-usage-limits)
- **Estimated paid-tier total:** **$0.41–$0.47/report**, central about **$0.43/report** (Gemini + Tavily; excludes SDK retries and any other account-specific billing). That is about **$0.0014–$0.0016 per persisted supported claim**, central **$0.00146**. Gemini-only cost is about **$0.00032 per claim** at the central estimate.
- The run’s configured `$0.50` budget is a limit/config value, not measured spend; current code has no persisted actual-cost accounting.

## E. Bottlenecks, responsible files, and recommendations

### Bottlenecks ranked by evidenced impact

1. **Sequential Tavily searches — measured 48.9 s.** `backend/app/agents/research_executor.py` runs each query in order; `backend/app/services/tavily_service.py` always requests `search_depth="advanced"`. Four more identity searches are outside the run timer.
2. **Unmeasured scrape + persistence window — 52.6 s combined residual in the executor.** `backend/app/agents/research_executor.py` hardcodes fetch trace duration to zero. `backend/app/services/scraping_service.py` allows a 20 s timeout; 11/51 page attempts were unsuccessful. The residual also includes DB commits/checkpoints, so scraper time alone is unknown.
3. **Serial Gemini post-processing — 40 claim calls plus two conflict calls, unmeasured.** `backend/app/agents/research_orchestrator.py` loops successful sources and calls `process_source` one at a time. This work occurs after ResearchRun completion, outside the 101.48 s timer.
4. **Frequent database writes — overhead unmeasured.** `backend/app/agents/research_executor.py` commits after each source save, checkpoint, and trace; `backend/app/agents/research_orchestrator.py` commits after each source’s claims. The 295 per-claim duplicate lookups add query overhead.

### Priority recommendations and risks (not implemented)

1. **Instrument first:** end-to-end/stage timers, scrape wall and worker time, database query/commit timings, Gemini token/latency usage, Tavily usage, and persisted job/report results. Risk: schema/storage growth and small instrumentation overhead; keep raw prompts/secrets out of telemetry.
2. **Reduce serial search latency:** bounded query concurrency, avoid redundant queries, and use basic search where appropriate. Risk: rate limits, higher transient failure/retry rates, or lower recall/source diversity.
3. **Batch persistence and checkpoint writes safely:** preserve recovery checkpoints while grouping trace/source commits; replace per-claim lookup with indexed/batched deduplication. Risk: larger rollback/replay window and more duplicate handling complexity.
4. **Use bounded concurrency or carefully designed batching for Gemini verification.** Risk: provider throttling, prompt context overflow, mixed source attribution, and quality changes; measure against a reviewed benchmark first.
5. **Fix evidence quality before surfacing confidence:** persist source publication/as-of dates and source-quality dimensions; evaluate semantic support; compare conflicts across all claims and normalize reporting periods. Current conflict detection is capped at 60 claims and skips cross-batch comparisons. Risk: more model/API cost and false positives if source independence, dates, and periods are inferred incorrectly.

### Exact backend files involved

- [ResearchExecutor](<C:/Users/piyus/OneDrive/Desktop/placement project/backend/app/agents/research_executor.py:81>) — search/fetch traces, duration gap, checkpoint and commit cadence.
- [ResearchOrchestrator](<C:/Users/piyus/OneDrive/Desktop/placement project/backend/app/agents/research_orchestrator.py:96>) — stage order and serial claim processing; ends ResearchRun before later stages.
- [ClaimVerificationService](<C:/Users/piyus/OneDrive/Desktop/placement project/backend/app/services/claim_verification_service.py:88>) — quote-substring validation, Gemini confidence passthrough, one request/source, transient processing time.
- [ConflictDetectionService](<C:/Users/piyus/OneDrive/Desktop/placement project/backend/app/services/conflict_detection_service.py:25>) — 60-claim cap, 30-claim batches, unpersisted duration.
- [IdentityResolver](<C:/Users/piyus/OneDrive/Desktop/placement project/backend/app/agents/identity_resolver.py:64>) and [ResearchPlanner](<C:/Users/piyus/OneDrive/Desktop/placement project/backend/app/agents/research_planner.py:5>) — unmeasured identity and planning.
- [TavilySearchService](<C:/Users/piyus/OneDrive/Desktop/placement project/backend/app/services/tavily_service.py:25>) and [ScrapingService](<C:/Users/piyus/OneDrive/Desktop/placement project/backend/app/services/scraping_service.py:15>) — advanced search and untimed 20 s page fetches.
- [entities.py](<C:/Users/piyus/OneDrive/Desktop/placement project/backend/app/models/entities.py:176>) — trace/usage fields exist, but no UsageMetric writer is used; source date/trust fields remain null.
- [SourceRepository](<C:/Users/piyus/OneDrive/Desktop/placement project/backend/app/repositories/source_repository.py>) — source persistence does not populate publication date/trust score.
- [ReportGenerationService](<C:/Users/piyus/OneDrive/Desktop/placement project/backend/app/services/report_generation_service.py:228>) and [BackgroundJobService](<C:/Users/piyus/OneDrive/Desktop/placement project/backend/app/services/background_job_service.py>) — report timing/result is transient rather than persisted.

**Verification performed:** read-only SQLite inspection and source-code trace-through. No tests were run because the missing timing and usage fields are directly visible in persisted records and code; a test run would not recover historical measurements. No implementation changes were made.
