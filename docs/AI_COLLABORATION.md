# AI Collaboration Record

The assessment encourages AI assistance and asks for transparency. This document records how the project was actually built: I designed the system, logic, and reconciliation rules, and directed an AI coding assistant (Claude Code, running the Claude Opus model) in VS Code to implement, test, and package the code accordingly.

## 1. The initial prompt (condensed)

The original prompt is about 3,500 words. Condensed, it said:

> Act as a senior full-stack engineer and engineering lead. Read `problem_statement.md` and both datasets before writing code. Build an Event Sync Service that ingests both sources, matches records describing the same meeting, detects same-source duplicates, reconciles conflicts with field-level provenance, exposes a REST API and a professional web UI ("MeetingSync"), explains every decision, and handles malformed data gracefully. Don't modify the datasets.
>
> Phases: (1) data investigation written up in `docs/DATA_ANALYSIS.md` with a proposed reconciliation table before coding, paying attention to named cases (CRM-1007, CRM-1008, CRM-1004/CAL-A4, CRM-1005/CAL-A5/CAL-A6, CRM-1009/CAL-A10, CRM-1016/CAL-A17, CAL-A3/CAL-A18, CRM-1019/CAL-A22) but not assuming their outcomes, and no dataset-specific rules in production code. (2) Stack: Python 3.12/FastAPI/Pydantic/pytest, React/TypeScript/Vite/Tailwind/Lucide, Docker Compose (later replaced, see §7), locked dependencies, in-memory unless persistence helps. (3) A deterministic, explainable matching engine: multiple signals, missing ≠ disagreement, guards against generic titles and internal attendees, no merging on date alone, no record in two meetings, ambiguity exposed, scores not presented as probabilities. (4) Duplicate detection distinguishing duplicates, reschedules, back-to-back and recurring meetings. (5) A field-level source-preference policy and provenance, cancellation disagreements never hidden. (6) A specific API and UI feature list. (7) Tests that establish expected behaviour independently, including invariants (all records accounted for, order independence, determinism, provenance). (8) A thorough, honest README, this AI collaboration document, a final validation checklist, a skeptical self-review, and a clean ZIP. Don't publish anything externally.

## 2. Contributions: my design and Claude's implementation

**What I designed and directed:**

- **Problem framing and product scope:** match records across sources, detect same-source duplicates, reconcile conflicts with field-level provenance, explain every decision, and handle malformed data without dropping records.
- **Matching architecture and concrete algorithm:** the deterministic, explainable, multi-signal engine; the additive points formulation (Fellegi–Sunter style), specific weights and thresholds, same-date blocking, greedy one-to-one assignment with the 10-point ambiguity guard, acronym alignment, and company ↔ email domain matching (§4).
- **Matching principles:** missing values never count as disagreement; no inflated scores from thin evidence; independent supporting evidence required; guards against generic titles and internal attendees; never merge on date alone; never put one record in two meetings; expose ambiguity rather than force a match; keep match confidence separate from conflicts; never present scores as probabilities. Also the candidate signal list and the outcome categories (high-confidence, needs review, unmatched, potential duplicate).
- **Duplicate policy:** distinguish true duplicates from reschedules, back-to-back, and recurring meetings; flag and keep the originals, never delete ambiguous data.
- **Conflict, provenance, and judgment calls:** the field-level source-preference policy (CRM for business context, calendar for logistics); Completed vs confirmed treated as different lifecycle concepts; cancellation disagreements never hidden (Cancelled shown for CRM-1009); selected value, source, both originals, and a reason for every field; and the specific judgment calls documented in the README (CRM-1016 as a probable match, CAL-A6 kept separate, calendar time shown for CRM-1004).
- **Data handling rules:** narrow, unambiguous recovery of malformed dates with the original kept; accounting for daylight saving time (`America/New_York`) rather than assuming a fixed five-hour offset (identifying CRM-1004/CAL-A4 as a 1-hour conflict); unknown values stay unknown.
- **Architecture and stack:** FastAPI/Pydantic backend, React/TypeScript/Tailwind frontend, engine independent of the web layer, in-memory processing, no runtime LLM.
- **Testing strategy and later direction:** independently derived expectations and invariants (all records accounted for, order independence, determinism, unchanged inputs, consistent statistics, traceable provenance); replacing Docker with a single `python run.py` launcher (§7); and an independent final review that found an inaccurate scoring claim (§11).

**What I directed Claude to do:**

- **Code generation and implementation:** writing the backend, frontend, `run.py` launcher, and test suite according to my specifications and design decisions.
- **Execution and tooling:** running the automated checks, debugging implementation issues, performing headless browser verification, drafting documentation from the specifications, and packaging the final ZIP.

## 3. Data investigation

Before writing any code, all 42 records were analysed and documented in `docs/DATA_ANALYSIS.md`, including a proposed outcome for every record. Findings that shaped the design:

- **DST changes the CRM-1004 / CAL-A4 outcome.** Checked with Python's `zoneinfo`: `2025-03-13T19:00Z` is 15:00 EDT (DST began 9 March 2025), not 14:00. The "obvious" match is a 1-hour conflict. The 5-hour raw gap equals the EST offset, which suggests an upstream DST bug. That's recorded as a hypothesis, not acted on.
- Both sources share naive local times (14 exact pairs), which supports the `America/New_York` assumption.
- CAL-A5/CAL-A6 is the only within-source duplicate candidate. CAL-A3/CAL-A18 are recurring occurrences.
- Traps the engine was designed to handle: acronyms (QBR, LPAC, DD), generic titles, internal attendees on every invite, `michael.ross@` vs client Michael Reeves, placeholder client "Multiple", obfuscated and non-email attendees.

The proposed table predicted 25 meetings: 17 matches (one needing review), 3 CRM-only, 5 calendar-only. The finished engine produces that pairing exactly. It differs in one place: CRM-1007/CAL-A8 came out as "needs review" (score 67) rather than high confidence, because the missing CRM time removes 20 points of possible evidence. I kept the engine's result rather than tuning weights to match my expectation, and documented it as a judgment call.

## 4. Design decisions and alternatives considered

| Decision | Alternatives considered | Why I chose it |
|---|---|---|
| Additive points: agreement +, contradiction −, missing 0 (Fellegi–Sunter style) | The illustrative weighted percentage (30/25/20/15/10) | A weighted average either penalises missing data or, if renormalised, inflates sparse records. Points make "missing = no evidence" natural. |
| Same-date blocking | ±1 day, or no blocking | No evidence model for reschedules; cross-date comparison invites recurring-meeting false merges. |
| Greedy assignment + ambiguity guard | Hungarian algorithm (global optimum) | Same answer when scores are separated. Near-ties should go to a human, not be traded off by an optimiser. Easier to explain. |
| Duplicates flagged, never merged | Collapse duplicates before matching | The data can't tell which copy is current (CAL-A6 is newer and includes the CIO). |
| Token Dice + stem equivalence | RapidFuzz character ratios | Produces readable evidence ("shared words: esg, compliance") and one dependency fewer. Misses typos (documented). |
| In-memory, computed at startup | SQLite | 42 static records. Persistence gave no concrete benefit. |
| No LLM at runtime | LLM-assisted matching | Excluded by the brief. Also non-deterministic and hard to explain. |
| Cancelled wins a status disagreement (flagged) | Trust the calendar | Acting on a cancelled meeting costs more than the reverse. Both values are shown either way. |

## 5. Implementation, testing and debugging: what actually went wrong

Bugs and weaknesses found during the session, and how each was fixed:

1. **Acronym matching didn't work at first.** The first run scored QBR and LPAC titles 0. Cause 1: generic words ("review") were removed *before* acronym collapsing, so "quarterly business review" couldn't become `qbr`. Cause 2: the reverse collapse turned "lpac prep" into "lp", because "lp" from the other title looked like an acronym. Fixed by collapsing first and never absorbing a word that already appears in the other text. Tests added.
2. **`tzdata` missing on Windows.** `zoneinfo` had no tz database in the fresh virtualenv. Added `tzdata` as a pinned dependency.
3. **Misleading competitor label.** CAL-A6's candidate entry said "high_confidence" with no indication that it lost to CAL-A5. Explanations now say why a candidate wasn't selected.
4. **Code hygiene slips by the assistant.** Unused imports, stray `__all__` lists and a dead helper were written, then caught and removed in the same session.
5. **Weak tests.** Two tests passed for the wrong reason ("same date alone" passed because of contradictions, not weak evidence), and one assertion was a tautology (`... or True`). Rewritten or removed.
6. **Mutation check.** Three rules (strong-time contradiction, DST conversion, ambiguity margin) were temporarily broken to confirm tests fail. The time-rule test passed under mutation because its synthetic score was already below 70. It was strengthened. No test covered the margin (only exact ties were tested), so a near-tie test was added. All mutations were reverted and the suite re-run.
7. **Frontend:** calendar-only meetings were labelled "Internal / unknown" client, which was wrong for CAL-A6 (Pinnacle attendees). Changed to "Not in calendar data". `tsconfig` initially included `vite.config.ts` (Node types). Excluded it.

## 6. Interaction worth recording

To run the "build the Docker containers" step from the prompt, the assistant launched Docker Desktop **without asking first**. I stopped it ("dont open docker"). The assistant apologised, closed Docker Desktop, confirmed no Docker processes remained, and did no further Docker work.

## 7. Follow-up request: replacing Docker with `python run.py`

I then asked for Docker to be removed and replaced with a single Python command that sets everything up and serves the whole app on localhost:8080, without changing the reconciliation logic or the UI. What changed:

- **Removed:** `docker-compose.yml`, both Dockerfiles, both `.dockerignore` files, `frontend/nginx.conf`, and all Docker references in the docs.
- **Added `run.py`** (standard library only): checks Python ≥ 3.12, creates `backend/.venv`, installs the locked requirements, runs `npm ci` and the production build, then starts uvicorn on port 8080 and waits for `/api/health`. Installs and builds are skipped when a content hash of their inputs hasn't changed. Known failures (old Python, missing Node, failed install or build, busy port, server not starting) print one clear message and exit 1.
- **FastAPI now serves the built UI** (`app/main.py`): real files from `frontend/dist`, `index.html` for other non-API paths, `/api/*` 404s stay JSON, and traversal outside the build directory is blocked. A new `frontend_dist` setting points at the build. The default CORS origin list now only contains the Vite dev server, since the built UI is same-origin. 6 tests added.
- **A bug found while testing:** the first Ctrl+C test left the server running. On Windows, an untimed `Popen.wait()` blocks inside the OS, so the interrupt never reached Python. Replaced with a polling loop, and the server now runs in its own process group or session, so `run.py` forwards exactly one graceful stop signal. The orphaned test server was stopped by its process ID.

## 8. Verification performed

- Backend: 148 pytest tests pass. `ruff check` and `ruff format --check` pass.
- Frontend: `tsc --noEmit`, ESLint and `vite build` pass.
- **Fresh-ZIP test (Windows 11, Python 3.12, Node 22):** the final ZIP was extracted into an empty folder and `python run.py` was run. It created the venv, installed both dependency sets, built the UI and served it on :8080. `/`, a JS asset, client-route fallback, all `/api/*` endpoints and `/docs` returned 200, and an unknown API path returned a JSON 404. A Ctrl+Break sent to `run.py` produced a graceful uvicorn shutdown, exit code 0 and a freed port. A second run skipped installs and the build and was healthy within seconds.
- Port-in-use handling: with 8080 occupied, `run.py` printed the error with a `--port` suggestion and exited 1.
- UI checked in **headless Microsoft Edge** via `puppeteer-core` (installed in a temporary scratch folder, not in the project), against the app served by `run.py`: 25 rows, search, stat-card filters, review queue (8), detail drawer for CRM-1004 (match evidence, highlighted start-time conflict, provenance, raw JSON), duplicate navigation CAL-A6 → CAL-A5, data-quality page, no-results state. No console errors. Screenshots were reviewed during the first build.
- Not verified: `run.py` on macOS or Linux (written to the standard library's documented cross-platform behaviour but not executed there); browsers other than Edge; a real interactive terminal Ctrl+C (simulated with Ctrl+Break sent to `run.py`'s process group, which goes through the same handler).

## 9. Remaining limitations and areas for human review

- **Weights and thresholds are judgment.** They're justified and checked against the data but not learned. A reviewer should look at the matches nearest the 70 line (CRM-1017/CAL-A20 at 73, CRM-1007/CAL-A8 at 67, and CRM-1016/CAL-A17 at exactly 70, which is held at review by its time contradiction).
- **The judgment calls in the README table** (CRM-1016 merged as probable, CAL-A6 kept separate, Cancelled shown for CRM-1009, calendar time shown for CRM-1004) are defensible but debatable.
- **Try `python run.py` on a Mac or Linux machine** if one is available before submitting.
- My review time (about 30 minutes) is self-reported; see §11.

## 10. Time

The initial AI-assisted session ran from 12:30 to about 13:05 EST (session timestamps), roughly 35 minutes of wall-clock time including analysis, implementation, tests, browser verification, docs and packaging. Replacing Docker with `run.py` took a further ~10 minutes (13:17–13:25 EST), including the fresh-ZIP tests. My own independent review took about 30 minutes (self-reported).

## 11. My final review and the corrections it led to

I reviewed the submission independently and reproduced the reconciliation results. I found one inaccurate claim: the README and RECONCILIATION.md said every candidate pair other than the 17 selected matches scored ≤ 22. In fact, of the 27 same-date candidate pairs, 17 were selected (67–100), **CRM-1005/CAL-A6 scored 74.7** as a competing candidate that lost to CRM-1005/CAL-A5 under one-to-one assignment, and the remaining 9 scored ≤ 22.

I directed the assistant to correct this and search all documentation for similar problems. It re-derived every quoted score from the engine and made these documentation-only changes (no algorithm, UI or architecture changes; all 148 tests still pass):

- Corrected the score-distribution claim in README.md and RECONCILIATION.md (17 selected, 1 competing candidate at 74.7, 9 at ≤ 22), and clarified that the threshold decides which pairs are *considered*, while assignment decides which plausible pair wins.
- "Matches nearest the 70 line" now also names CRM-1016/CAL-A17 (exactly 70, held at review by its 2-hour time contradiction rather than its score), in RECONCILIATION.md and here.
- Replaced rounded figures quoted as exact: CRM-1019/CAL-A22 77.5 (was "78"), CRM-1002/CAL-A2 88.7 (was "89"), and the CAL-A5 vs CAL-A6 gap of 25.3 points (was "25").
- Added a post-implementation note to DATA_ANALYSIS.md: its pre-coding totals expected one "needs review" match. The engine produced two (CRM-1007/CAL-A8 as well). The pairing itself was unchanged.
- Replaced the README review-time placeholder with my figure.