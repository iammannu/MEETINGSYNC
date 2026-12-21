# MeetingSync: Event Sync Service

MeetingSync ingests meeting records from a CRM export and a calendar export, works out which records describe the same real-world meeting, and serves a unified meeting list through a REST API and a web UI. For every meeting you can see **why** records were matched (or kept apart), **which source each value came from**, and **where the sources disagree**.

```
42 source records (20 CRM + 22 calendar)  →  25 unified meetings
15 high-confidence matches · 2 probable matches (review) · 3 CRM-only · 5 calendar-only
4 meetings with conflicts · 8 need review · 1 same-source duplicate pair · 1 recurring series
```

---

## Contents

1. [Quick start](#quick-start)
2. [How I read the problem](#how-i-read-the-problem)
3. [Architecture](#architecture)
4. [Ingestion and normalization](#ingestion-and-normalization)
5. [Matching algorithm](#matching-algorithm)
6. [Duplicates, conflicts and provenance](#duplicates-conflicts-and-provenance)
7. [Results on the supplied data](#results-on-the-supplied-data)
8. [REST API](#rest-api)
9. [Testing](#testing)
10. [Trade-offs, limitations, production changes](#trade-offs-limitations-and-what-would-change-at-scale)
11. [AI assistance and time spent](#ai-assistance-and-time-spent)

Deeper write-ups: [docs/DATA_ANALYSIS.md](docs/DATA_ANALYSIS.md) (record-by-record investigation done before coding), [docs/RECONCILIATION.md](docs/RECONCILIATION.md) (algorithm and policies), [docs/AI_COLLABORATION.md](docs/AI_COLLABORATION.md) (how AI was used).

---

## Quick start

### Prerequisites

| Tool | Version | Check with |
|---|---|---|
| **Python** | **3.12 or newer** | `python --version` (macOS/Linux may need `python3`) |
| **Node.js** (includes npm) | **18 or newer** (verified with 22) | `node --version` |

The first start also needs internet access to download dependencies from PyPI and npm.

### Start everything with one command

```bash
python run.py          # macOS/Linux: python3 run.py if `python` is Python 2 or missing
```

Then open **http://localhost:8080**. Interactive API docs are at http://localhost:8080/docs. Press **Ctrl+C** to stop.

`run.py` uses only the Python standard library and works on Windows, macOS and Linux. It:

1. checks the Python version;
2. creates `backend/.venv` and installs the locked backend dependencies (skipped when already installed and `requirements.txt` hasn't changed);
3. runs `npm ci` and builds the React app (skipped when `frontend/dist` is already up to date with the sources);
4. starts FastAPI, which serves **both** the built UI and the API on one port, and waits for `/api/health`.

The first run takes about a minute (dependency downloads). Later runs start in a few seconds. Options: `python run.py --port 8090` if 8080 is taken, `--host 0.0.0.0` to expose it on your network.

Common problems are reported with a plain message and exit code 1 instead of a traceback: Python too old, Node.js/npm missing, a failed install or build, the port already in use, or a server that doesn't start.

### Development mode (hot reload, optional)

```bash
# Terminal 1: API on :8000
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000

# Terminal 2: Vite dev server on :5173 (proxies /api to :8000)
cd frontend
npm ci
npm run dev
```

### Running the checks

```bash
cd backend  && pytest && ruff check .                       # 148 tests + lint
cd frontend && npm run typecheck && npm run lint && npm run build
```

---

## How I read the problem

The brief deliberately leaves the hard decisions open, so here's how I framed it:

- **The product is a reconciled view a sales-ops person can trust.** A wrong merge is worse than a missed one: a missed match shows up as two visible rows, but a wrong merge hides a meeting. So the engine merges only on multiple independent pieces of evidence, and **flags rather than decides** when evidence conflicts.
- **Nothing is dropped, nothing is invented.** Every one of the 42 records appears in exactly one unified meeting. Unknown values stay unknown (CRM-1007's missing time isn't midnight). Original records are kept byte-for-byte.
- **Explainability is a requirement, not a bonus.** Every match decision comes with per-signal points and sentences, and every displayed value records its source, both original values and the reason it was chosen.
- **The algorithm must be generic.** No record IDs, names or expected outcomes appear in production code. The word lists it uses ("review", "sync", "capital", "partners"…) are general business vocabulary.

---

## Architecture

```mermaid
flowchart LR
  subgraph data[data/ read-only]
    CRM[crm_events.json]
    CAL[calendar_events.json]
  end
  subgraph backend[FastAPI backend]
    ING[ingestion<br/>validate · normalize · issues]
    REC[reconciliation<br/>signals → scoring → assignment<br/>duplicates · merge/provenance]
    SVC[MeetingService<br/>in-memory, filters, stats]
    API[REST /api/*]
    STATIC[static files<br/>frontend/dist]
  end
  UI[React + TS UI<br/>MeetingSync]
  RUN[run.py<br/>venv · npm build · start] -.-> backend
  CRM --> ING
  CAL --> ING
  ING --> REC --> SVC --> API --> UI
  STATIC --> UI
```

```
run.py                   one-command launcher (stdlib only): venv, installs, frontend build, server, Ctrl+C
backend/app/
  main.py                FastAPI app: API router + serves the built UI from frontend/dist
  config.py              settings + all weights/thresholds in one place
  ingestion/             loader.py (files, IDs, failure containment) · normalizers.py (per-source)
  normalization/         dates.py (date recovery, DST-aware tz) · text.py (names, emails, titles, locations)
  reconciliation/        signals.py · matcher.py · duplicates.py · merge.py · engine.py
  services/              meeting_service.py (query layer: filters, statistics, conflicts, data quality)
  api/routes.py          thin HTTP layer
  models/                records, unified meeting/provenance, API schemas (Pydantic)
backend/tests/           148 pytest tests (synthetic scenarios, real-data expectations, invariants, API)
frontend/src/            pages/ components/ hooks/ services/ types/ utils/
```

Design choices:

- **The reconciliation engine is pure**: no FastAPI, no I/O, no clock. It runs once at startup and the result is held in memory. The data is small and static, so a database would add setup cost with no benefit.
- **One HTTP-free service layer** (`MeetingService`) serves both the API and the tests.
- **The frontend only calls the real API.** No statistics or outcomes are hard-coded in the UI.

---

## Ingestion and normalization

**Containment.** An unreadable file produces a source-level error and the other source still loads (health reports `degraded`). A non-object row is rejected and reported. A missing or duplicate ID gets a stable synthetic identifier and a warning. A normalizer exception keeps the raw record. Nothing stops ingestion of anything else.

| Rule | Example from the data |
|---|---|
| Empty strings → unknown | CRM-1010 `notes: ""` |
| Placeholder client names → unknown | CRM-1017 `client_name: "Multiple"` |
| Malformed dates recovered **only if exactly one reading is valid**, original kept, warning raised | CRM-1008 `03-15/2025` → 2025-03-15 (15 can't be a month). `03-04/2025` would be refused. |
| Missing time = unknown start, not midnight | CRM-1007 |
| Obfuscated emails recovered, others kept as unresolved attendees | CAL-A16 `raj.patel[at]atlasvc.com` → recovered. CAL-A20 `external-guests` → unresolved. |
| Meeting format: CRM `meeting_type`, calendar inferred from location keywords | `Zoom - https://…` → virtual |
| CRM `Internal` is an *audience*, not a format | CRM-1006 Internal at "HQ - Room 4A" → in-person |
| Internal domains inferred from calendar organizers | `firma.com` |
| `created_at` is never used as a meeting time | Only shown as context for duplicates |

### Timezone assumptions

- **Assumption:** naive meeting timestamps (all CRM times and 21 of 22 calendar events) are wall-clock times in `America/New_York` (configurable via `DEFAULT_TIMEZONE`). **Evidence:** every office mentioned is on Eastern time, and 14 of the matching pairs have identical naive times in both systems.
- **DST is applied by date with `zoneinfo`, never as a fixed offset.** US DST began on 9 March 2025, so all meetings in the data are EDT (UTC−4).
- **Consequence:** CAL-A4 `2025-03-13T19:00:00Z` is **15:00 EDT**, while CRM-1004 says **14:00**. That's a one-hour conflict, which is reported rather than hidden. The five-hour gap equals the *standard-time* offset, so an upstream system that ignored DST is a plausible explanation. That's a hypothesis, so the service doesn't auto-correct it.
- CRM-1016 (13:00) vs CAL-A17 (15:00) differ by two hours. Nothing in the data explains this, so it's reported as unexplained.

---

## Matching algorithm

Full details, including the reasoning for each weight, are in [docs/RECONCILIATION.md](docs/RECONCILIATION.md). In short:

1. **Candidates:** only CRM/calendar pairs on the same local date (or with an unknown date).
2. **Seven independent signals** produce points. Agreement adds points, contradiction subtracts them, and **missing evidence adds 0** (no renormalization, so sparse records can't score high on little evidence).

   | Signal | Max | Contradiction |
   |---|---|---|
   | Client / participants (name ↔ external attendee email, company ↔ domain, internal ↔ internal) | 30 | −15 / −10 |
   | Date | 20 | (blocked) |
   | Start time (exact / ≤15 / ≤30 min) | 20 | −5 (≤60 min), −15 (>60 min) |
   | Title (informative words only, acronyms aligned) | 15 | never |
   | Owner ↔ organizer | 10 | −5 |
   | Location / format | 5 | −3 |
   | Notes ↔ description topic words | 5 | never |

3. **Decision:** ≥ 70 with ≥ 3 supporting signals and no strong contradiction → *high confidence*. ≥ 45 otherwise → *probable match, needs review*. < 45 → *different meetings*. A start-time gap above 60 minutes or contradicting participants always forces review.
4. **One-to-one assignment:** greedy by score with an **ambiguity guard**. If another candidate for either record is within 10 points (and has no better partner of its own), nothing is merged and the records are shown as *ambiguous* with their candidates.

**Why I designed these weights:** A named external attendee is the most specific evidence available, so identity carries the most weight. Date + time together (40) are intentionally *below* the review threshold (45): sharing a time slot is never enough. Titles are positive-only because naming conventions differ: CRM-1011 "Annual Allocation Review" and CAL-A12 "Horizon Wealth - Year-End Review" share no informative words but are clearly the same meeting.

**How the thresholds fit the data:** 27 same-date candidate pairs were scored. The 17 selected pairs score 67–100. One more pair, CRM-1005/CAL-A6, scored 74.7 as a *competing* candidate. It lost to CRM-1005/CAL-A5 (100) under one-to-one assignment, and CAL-A6 is flagged as a likely duplicate of CAL-A5. The remaining 9 pairs score ≤ 22. No candidate falls between 22 and 67, so the review threshold (45) doesn't hinge on fine-tuning. The scores are **heuristic, not calibrated probabilities**. With no labelled ground truth, I make no accuracy claim.

---

## Duplicates, conflicts and provenance

**Same-source duplicates** are detected separately and **never merged or deleted**. Two records are flagged only when they're on the same day **and their times overlap**, plus shared people, organizer, title, location and description evidence. Back-to-back meetings, same-client meetings at other times, and recurring occurrences are not duplicates. Recurring calendar events are grouped as series instead.

Matching runs first, so one record of a duplicate pair can join the CRM record and the other stays a separate, flagged, linked meeting. The data can't tell which copy is current (CAL-A6 is newer *and* contains the CIO that CRM-1005's notes anticipate), so collapsing them would be a guess.

**Conflict policy** (field-level, see the table in RECONCILIATION.md):

- CRM wins for business context: subject, client, company, owner, notes, lifecycle status.
- Calendar wins for logistics: start/end, attendees, organizer, location, recurrence.
- *Compatible* differences aren't conflicts: "HQ - Conference Room B" vs "Conference Room B", or CRM *Completed* vs calendar *confirmed*.
- Time differences > 30 min, a different place or format, and any **cancellation disagreement** are *significant* conflicts. Both values are shown and the meeting goes to review. Cancelled is shown when the sources disagree.
- **Match confidence and conflicts are separate:** CRM-1002/CAL-A2 is a high-confidence match with a significant location conflict.

**Provenance:** each field of each meeting records the selected value, selected source, the CRM and calendar values (normalized), the **raw original values**, the comparison result, severity, the reason, and any normalization or recovery notes. The UI shows this as a side-by-side table with conflicts highlighted. The raw JSON of both records is one click away.

---

## Results on the supplied data

| Outcome | Records |
|---|---|
| **High-confidence match** (15) | 1001↔A1, 1002↔A2, 1004↔A4, 1005↔A5, 1006↔A7, 1008↔A9, 1009↔A10, 1011↔A12, 1012↔A13, 1013↔A14, 1014↔A15, 1015↔A16, 1017↔A20, 1018↔A21, 1019↔A22 |
| **Probable match, needs review** (2) | CRM-1016↔CAL-A17 (score 70: 2-hour time gap), CRM-1007↔CAL-A8 (score 67: CRM time missing) |
| **CRM only** (3) | CRM-1003 (Lakeshore intro), CRM-1010 (Northwind 3/20), CRM-1020 (Northwind 4/2) |
| **Calendar only** (5) | CAL-A3, CAL-A18 (weekly sync occurrences), CAL-A6 (potential duplicate of A5), CAL-A11 (sparse reception), CAL-A19 (roadshow prep) |
| **Conflicts** (4 meetings) | CRM-1002 location + format · CRM-1004 start 14:00 vs 15:00 EDT · CRM-1009 cancelled vs confirmed · CRM-1016 start 13:00 vs 15:00 |
| **Needs review** (8) | the 4 conflict meetings, the 2 probable matches, CAL-A5/A6 duplicate pair (CRM-1005's meeting and CAL-A6), CRM-1008 (recovered date) |
| **Data quality** | 1 warning (CRM-1008 recovered date), 15 info (missing locations, empty notes, placeholder client, timezone conversion, recovered/unresolved attendees, empty attendee list). No record dropped. |

### Worked examples

**CRM-1004 ↔ CAL-A4, matched with a time conflict (score 80).** Same date (+20), Patricia Langley ↔ `patricia.langley@crestviewhold.com` and Crestview ↔ `crestviewhold.com` (+30), "Due Diligence" ↔ "DD" (+15), owner organized (+10), identical location (+5), shared "dd, deep, dive, fund, vii" (+5), start time 60 min apart (−5). The identity evidence is overwhelming, but the times disagree once DST is applied, so the unified meeting shows the calendar's 15:00 EDT, keeps CRM's 14:00, and goes to review.

**CRM-1019 ↔ CAL-A22, acronym (score 77.5).** "Quarterly Business Review" vs "QBR - Q1 Wrap". Collapsing the acronym *before* dropping the generic word "review" turns the CRM title into `qbr`. Plus same slot, same room, same organizer, both internal, and shared description words (q1, pipeline, aum, retention).

**CRM-1005 vs CAL-A5 / CAL-A6, competing candidates.** A5 scores 100 (exact time and title stem). A6 scores 74.7 (30 min later, different title). The 25.3-point gap is outside the ambiguity margin, so 1005↔A5 is accepted, A6 is listed as the losing candidate, and A5/A6 are flagged as a possible same-source duplicate.

**CAL-A19 vs CRM-1017, same day, kept apart (score 9.7).** Both mention "Fund VII" on 28 March, but they're 5 hours apart at different places with different titles.

### Judgment calls where reasonable engineers might disagree

| Case | My decision | The alternative |
|---|---|---|
| CRM-1016 / CAL-A17 (2 h apart) | Merge as a **probable** match and flag it | Keep separate. I merged because a unique client on the same day with the same topic is strong. The flag makes the risk visible. |
| CRM-1007 / CAL-A8 (no CRM time) | Probable match (67) | High confidence. Evidence is good (client, owner, "fee schedule" in both), but with no time a same-day second meeting can't be ruled out. I didn't tune weights to flip it. |
| CAL-A6 | Separate meeting flagged as a duplicate | Fold it into CRM-1005's meeting. Rejected: it may be the newer, correct version. |
| CRM-1009 cancelled vs calendar confirmed | Show *Cancelled*, significant conflict | Trust the calendar. The CRM note says "rescheduled to 3/26", but neither source has the new meeting. |
| CRM-1004 time | Show the calendar (15:00 EDT) and flag | Show CRM. Neither can be confirmed; calendar-for-logistics is the documented policy. |
| Cross-date matching | Never | Allow ±1 day for timezone shifts. Not needed here, and it would invite recurring-meeting false merges. |

---

## REST API

Interactive docs: http://localhost:8080/docs (or :8000 in development mode). All responses are JSON with typed schemas.

| Endpoint | Purpose |
|---|---|
| `GET /api/health` | `ok` / `degraded`, meeting count, records per source |
| `GET /api/meetings` | Unified meeting summaries, chronological |
| `GET /api/meetings/{id}` | Full meeting: match evidence, candidates, field provenance, duplicates, data quality, raw records |
| `GET /api/statistics` | Counts derived from the reconciliation result |
| `GET /api/conflicts` | Every conflicting field across meetings |
| `GET /api/data-quality` | Every ingestion issue, linked to its meeting |

`/api/meetings` filters: `q` (search over title, calendar title, client, people, attendees, location, record IDs), `date_from`, `date_to`, `source` (`crm` | `calendar`), `reconciliation_status` (repeatable), `has_conflicts`, `requires_review`, `meeting_status`, `potential_duplicate`. Bad dates or enums → `422`; `date_from > date_to` → `400`; unknown meeting → `404` with a message.

Meeting IDs are `mtg-` + a hash of the member source IDs, so they stay the same across restarts and input order.

```bash
curl "localhost:8080/api/meetings?requires_review=true"
curl "localhost:8080/api/meetings?q=esg"
```

```json
{
  "total": 1,
  "items": [{
    "id": "mtg-5c658cb98b",
    "title": "ESG Compliance Discussion",
    "start": "2025-03-27T15:00:00-04:00",
    "sources": [{"source": "crm", "source_id": "CRM-1016"}, {"source": "calendar", "source_id": "CAL-A17"}],
    "reconciliation_status": "probable_match",
    "match_score": 70.0,
    "conflict_fields": ["start"],
    "requires_review": true,
    "...": "..."
  }]
}
```

---

## Testing

148 backend tests, all passing (`pytest`), plus `ruff` lint. Frontend: `tsc` typecheck, ESLint and a production build all pass.

| Area | Examples |
|---|---|
| Normalization | ISO / recovered / ambiguous / invalid dates, missing time, naive vs aware timestamps, **EDT vs EST conversion**, email recovery, first-name collision, company ↔ domain, acronyms |
| Ingestion | missing file, invalid JSON, wrong shape, rejected rows, missing/duplicate IDs, sparse records, raw preserved |
| Matching (synthetic) | exact, fuzzy/acronym titles, company-only identity, missing time ≠ disagreement, 2-hour gap never high-confidence, same date alone not enough, different dates never merged, generic titles, internal attendees, same client twice in a day, **ties and near-ties → ambiguous**, clear winner, runner-up with a better partner |
| Duplicates and merge | overlap flagged/kept, back-to-back, recurring series, status policy table, cancellation, compatible vs conflicting locations |
| Real data | the 17 expected pairs and 8 singles from DATA_ANALYSIS.md, plus the key cases above |
| Invariants | every record in exactly one meeting, ≤1 record per source per meeting, **shuffled input → same result**, repeated runs identical, inputs not mutated, statistics agree with meetings, every value traceable, stable IDs |
| API | schemas, ordering, every filter, 404/400/422, empty dataset, degraded health |
| UI serving | index at `/`, static assets, client-route fallback, `/api/*` 404s stay JSON, path traversal blocked, API-only when no build |

The real-data expectations were written in DATA_ANALYSIS.md **before** the engine existed. I also mutation-checked the suite: disabling the strong-time-contradiction rule, replacing DST-aware conversion with a fixed offset, or setting the ambiguity margin to 0 each makes tests fail. Two tests that initially passed under a mutation for the wrong reason were strengthened.

---

## Trade-offs, limitations and what would change at scale

### Trade-offs

- **Hand-set weights instead of learned ones.** There are no labels to learn from, and hand-set weights are explainable. With a few hundred reviewed decisions I'd fit them (logistic regression or Fellegi–Sunter m/u estimation).
- **Token-level similarity instead of character fuzzy matching (no RapidFuzz).** Word overlap with stem equivalence produces explanations like "shared words: esg, compliance" and avoids false similarity from character overlap. It does miss misspellings.
- **Greedy assignment with an ambiguity guard instead of a global optimiser.** Easier to explain, and identical to the optimum when scores are separated. Near-ties go to a human.
- **In-memory, computed at startup.** The right choice for a 42-record static dataset. Restart to reload data.
- **One process serves UI and API** (FastAPI serves the built React files). This avoids a separate web server, CORS and container tooling. A production deployment would put a CDN or reverse proxy in front.

### Known limitations

- `run.py` was tested on Windows 11 (Python 3.12, Node 22), including from a freshly extracted ZIP. The macOS/Linux code paths (venv layout, signal handling) follow the standard library's documented behaviour but haven't been run on those systems.
- If `run.py` is killed forcibly (not with Ctrl+C), the server it started may keep running and must be stopped separately.
- Meetings rescheduled to a different date can't be linked (same-date blocking).
- The timezone for naive timestamps is one global assumption. Per-office or per-user zones aren't modelled.
- Internal-domain inference assumes every organizer is internal.
- English-centric word lists. Common nicknames (Bob ↔ Robert) aren't handled.
- No persistence of review decisions: the review queue shows what needs attention, but resolving an item isn't stored.
- Scores aren't calibrated probabilities, and there's no measured accuracy because there's no ground truth.

### At production scale

- Incremental ingestion from the real APIs with stable source IDs, change detection and idempotent re-sync, storing records, matches and provenance in Postgres.
- Blocking on (date, participant domain) to keep candidate generation sub-quadratic.
- A review workflow: accept/reject/override persisted as labels, used to refit weights and to stop re-asking about decided pairs.
- Per-record timezones from calendar metadata and user profiles.
- Monitoring of match-rate and conflict-rate drift, plus an audit log of every automated merge.

---

## AI assistance and time spent

**Division of work.** I designed the entire system, logic, and reconciliation approach: the problem framing, the multi-signal scoring formula, weights, thresholds, and greedy assignment method with its ambiguity guard; the data analysis rules (including DST-aware timezone handling and malformed-date recovery); the duplicate, conflict, and field-level provenance policies; the architecture and stack; the test invariants; and the single-command launcher.

I directed Claude Code (an AI coding assistant) to implement that design in code—writing the backend, frontend, `run.py` launcher, tests, and documentation drafts according to my specifications, and running the checks, debugging, browser verification, and packaging. I also ran the final independent review. The full breakdown is in [docs/AI_COLLABORATION.md](docs/AI_COLLABORATION.md) §2.

**Time spent:**

- AI-assisted build session (analysis → implementation → tests → docs → packaging): about **35 minutes of wall-clock time**, measured from session timestamps (12:30 to about 13:05 EST, including packaging).
- Follow-up: replacing Docker with the `python run.py` launcher, including fresh-ZIP startup tests: about **10 minutes** (13:17–13:25 EST).
- My own independent review (reading the code and docs, reproducing the reconciliation results): about **30 minutes**. That review found an inaccurate scoring claim in the docs, which was then corrected.