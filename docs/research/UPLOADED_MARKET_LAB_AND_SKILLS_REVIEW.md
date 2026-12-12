# MARKET-MIND-AI — Uploaded Source Review

**Inputs reviewed**
- `Market_Lab_Detailed_Reverse_Engineering.pdf` (11 pages; generated 2026-12-03)
- `all_skills.zip` (50 project-oriented `SKILL.md` directories, plus 6 general document/media skill directories)
- MARKET-MIND-AI `AGENTS.md`, `.agents/skills/rea/README.md`, four vendored REA playbooks, and `PROJECT_STATUS.md` on the public `main` branch as inspected during this review.

## 1. Market Lab report — source-derived findings

The report describes `heysanjeevv/market-lab` as a local-first, single-process NSE research workstation. It separates three areas:

- `sm/`: Smart Money live tape, 1-minute Yahoo spark input, 5-minute OHLC construction and Smart Money Concepts.
- `sx/`: sector universe, classification, relative-strength and sector ranking.
- `lab/`: historical bars, feature engineering, named strategy registry, backtesting, research notes and swing radar.
- `web/`: three independent browser panels mounted using Shadow DOM.

The report documents a Python standard-library threaded HTTP server on loopback, local calculations, a small dependency set (`numpy`, `pandas`, `tzdata`), sequential cache-friendly external data access, an in-process time cache, and explicit `/api/*` endpoints.

The report's main technical patterns:

1. **Separation of concerns:** live snapshot acquisition, research/backtest computation and presentation are independent modules.
2. **Explicit timeframe construction:** one-minute values are aggregated into five-minute OHLC bars with first open, max high, min low, last close and summed volume where available.
3. **Reusable feature pipeline:** indicator and market-context arrays are computed once and passed to pure strategy functions.
4. **Pure strategy registry:** strategy functions return signal and stop arrays; the engine owns shared session, trend, exit and cost rules.
5. **Research context:** company notes combine business descriptions, NSE filings/results, peer and valuation context, macro drivers and numerical strengths/weaknesses.
6. **Polite data handling:** sequential downloads, rate-limit waiting on HTTP 429, session filtering and incremental local history merge.
7. **Frontend isolation:** Shadow DOM prevents the three large panels from colliding in CSS and DOM selection.

The report's SMC descriptions include three-candle FVG, order-block search backward up to 15 bars following structure breaks, symmetric swing detection (default k=2), BOS/CHoCH, liquidity sweeps of previous-day/opening-range levels, and session VWAP.

The strategy table on page 6 groups opening/breakout, VWAP/MA/momentum, candlestick and Smart Money patterns. Page 7 describes an Indian cash/index-futures round-trip cost model and trend masks. Those are documented features of the subject software, not validated investment performance or instructions to copy trading behavior.

### Limitations explicitly stated by the PDF

- It is a local workstation, not a deployed multi-user SaaS backend.
- Yahoo spark values are described as delayed by approximately 2–3 seconds and unsuitable for latency-sensitive execution.
- There is no native broker WebSocket; true tick data requires a user-supplied feed.
- The report calls the strategy registry 35+ in its summary, while the upstream README describes 23 swing strategies; this review treats the detailed report's exact count as an estimate, not as an acceptance criterion.
- Company research depends on NSE public page structure and Wikipedia.
- It uses public Yahoo/NSE/Google News/Wikipedia sources for the user's own computer, and the README says to check each source's terms before other use.

## 2. Upstream license and data-use distinction

The upstream GitHub README says the Market Lab code is MIT licensed. That software license does not itself grant redistribution rights for Yahoo Finance or NSE data. The README specifically says to check each source's terms before using data for anything other than the described personal/local use. No provider data license was established by this review.

## 3. Skills archive inventory

The ZIP contains 50 project-oriented skill directories plus six general document/media skill directories (`pdf`, `docx`, `pptx`, `xlsx`, `ffmpeg`, `skill-creator`). It is not one single licensed software package: no general archive-level LICENSE/NOTICE file was found. A separate `LICENSE.txt` exists under `brand-guidelines`; that does not license the entire archive.

### Relevant engineering skills

- `advanced-skill-integration`: ordered lifecycle and quality gates.
- `planning-and-task-breakdown`: small, verifiable implementation tasks.
- `spec-driven-development`: specification and acceptance criteria before coding.
- `api-and-interface-design`: stable API boundaries and error contracts.
- `test-driven-development`: red/green/refactor implementation discipline.
- `incremental-implementation`: thin, testable delivery slices.
- `observability-and-instrumentation`: structured logs, metrics, traces and correlation IDs.
- `security-and-hardening`: secure input boundaries, auth, dependencies and third-party integrations.
- `code-review-and-quality`: review before merge.
- `ci-cd-and-automation`: CI quality gates and deploy strategy.
- `browser-testing-with-devtools`: browser-level runtime checks when the server is configured.
- `debugging-and-error-recovery`: root-cause analysis.
- `constraint-driven-development`: quality standards as an enforced contract.
- `git-workflow-and-versioning`: branch/commit/PR hygiene.
- `documentation-and-adrs`: architectural decision records and docs drift control.
- `reverse-engineer-anything`: relevant only to shipped binary/package/runtime evidence, not ordinary source repo analysis.

### Existing overlap in MARKET-MIND-AI

The repo already contains four vendored REA playbooks: `reverse-engineer-anything`, `rea-analysis-optimization`, `rea-ci-tests-audit`, and `rea-tool-design`, documented in `.agents/skills/rea/README.md` under an upstream MIT license. The repo `AGENTS.md` instructs agents to load only relevant playbooks, prefer static/read-only analysis, never execute unknown binaries, and preserve research/simulation boundaries. It says REA guidance does not install REA tools, and actual tool availability must be confirmed.

The repository also has a MARKET-MIND-specific research skill catalog, a Yahoo historical-data skill, a Tredye-inspired market-structure research skill, an AutoHedge-derived research methodology and an n8n workflow checker. This means several concepts in the upload are already represented in the codebase and should not be duplicated without a clear capability gap.

### Skills excluded from integration

The archive includes `trader-broker`, `trader-entry`, `trader-exit`, `trader-budget`, `trader-risk`, `trader-scanner`, `trader-alerts`, `trader-timemachine`, and related trading-oriented content. They should not be wired to live broker operations or production execution. For MARKET-MIND-AI's current research-only scope, do not enable or copy broker, order-entry, order-exit, live sizing, or execution workflows. Historical research and simulation-only material would need a separate explicit review and safe adaptation.

Also exclude irrelevant skills such as brand-specific Anthropic guidelines, social keyword boosting, video watcher, and general document/media tooling from the core software worker catalog unless there is a concrete product task that calls for them.

## 4. Proposed integration map for MARKET-MIND-AI

| MARKET-MIND-AI concern | Reusable design/skill | Application boundary |
|---|---|---|
| Feed/provider provenance | Market Lab's explicit source and timestamp model + API design + observability | Source, event time, receive time, freshness and provider status must remain explicit; do not relabel delayed/historical data as LIVE. |
| Multi-market terminal | Market Lab's independent panel architecture + frontend engineering | Reuse panel isolation ideas only; do not transplant local-server assumptions into the existing Vercel/Cloudflare architecture. |
| Sector research | `sx/` conceptual separation + data interface design | Use provider-verified sector data and show coverage/method; avoid fabricated constituents or unavailable values. |
| OHLC/timeframe transforms | Pure feature pipeline + TDD | Add interval alignment, gaps, duplicate, timezone and OHLCV consistency tests; never represent 1h data as 4h. |
| SMC research calculations | Explicit BOS/CHoCH/FVG/order-block/sweep definitions + test discipline | Keep deterministic, input-driven research calculations; no execution or trade recommendation. |
| Company research notes | Market Lab research-note composition + provenance controls | Cite sources and timestamp the data; label unverified narrative/metrics clearly. |
| CI and security | Existing REA CI audit + archive TDD/security/review/CI skills | Reuse existing REA skills rather than duplicate the same upstream instructions. |
| Production diagnosis | Observability skill | Emit structured provider state, API status, last successful timestamp, age, errors and correlation ID; avoid logging secrets. |

## 5. Recommended staged work

1. **Data correctness:** inspect existing MARKET-MIND-AI feed adapters and validate source/status/freshness semantics. Keep LIVE labels unavailable until real provider events are observed and licensing/attestation gates pass.
2. **Market Lab-inspired research modules:** consider modular sector map and company research panels, adapting only the useful separation concepts to the existing backend/frontend architecture.
3. **Calculation reliability:** add independent tests for timeframe aggregation, SMC boundaries, missing candles, duplicate bars, timezone boundaries and consistent OHLCV.
4. **Observability:** standardize per-provider health and data-age surfaces so the deployed terminal can explain exactly why a market is unavailable or stale.
5. **Skill catalog alignment:** add references to existing relevant skills in the appropriate worker templates only after verifying the template files; do not bulk-copy the archive.
6. **Review, security, deployment:** run the repo's own defined test/build/security checks, then staged deployment verification. No deploy is included in this source review.

## 6. Verification boundaries

This document review did not execute Market Lab code, install the ZIP's skills, enable n8n workflows, connect to market-data providers, or change MARKET-MIND-AI production. The source report is reverse-engineering documentation, not independent runtime verification of Market Lab's behavior. The bundle's skills are instruction files, not installed capabilities or tool registrations.
