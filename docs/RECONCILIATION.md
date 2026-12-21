# Reconciliation Design

How MeetingSync decides which records describe the same meeting, how it flags duplicates, and how it chooses field values. I designed this pipeline and rule set, and directed Claude to implement it in `backend/app/`.

## Pipeline
raw JSON ──► ingestion (validate, assign IDs, contain failures)
──► normalization (dates/timezones, emails, names, formats, statuses; issues recorded)
──► candidate generation (same local date)
──► scoring (7 independent signals → points + explanations)
──► decision per pair (high confidence / needs review / below threshold)
──► one-to-one assignment with ambiguity guard
──► unified meetings (field-level merge + provenance)
──► same-source duplicate flags, recurring series, review reasons

Everything after ingestion is pure and deterministic: no I/O, no clock, no randomness. Ties break on source IDs.

## 1. Candidate generation (`reconciliation/matcher.py: is_candidate_pair`)

Only records on the **same local calendar date** are compared. If either date is unknown, the pair is still a candidate, but it gets no date points.

Why: neither source gives a way to tell a reschedule from a different meeting on another day. CAL-A3 and CAL-A18 (the same weekly sync, a week apart) show exactly the false merge that cross-date comparison would invite. The cost: a meeting that one system moved to another day won't be linked. It appears as two single-source meetings, which is visible and safe.

## 2. Scoring signals (`reconciliation/signals.py`)

Each signal returns points, the maximum it could earn, an outcome (`support` / `contradict` / `neutral` / `missing`) and a sentence of evidence. **Missing data scores 0.** Absence is never evidence against a match, and there's no renormalization, so a sparse record can't reach a high score on little evidence.

| Signal | Points | What it measures | Why this weight |
|---|---|---|---|
| Client / participants | up to **+30**; −15 or −10 on contradiction | CRM client name ↔ an *external* attendee's email local part (+22); company ↔ external email domain (+10) or company named in the title (+6); internal ↔ internal (+10) | A named external person on the invite is the most specific evidence available. It's what a person would check first. |
| Date | **+20** | Same local date | Necessary but weak: many meetings share a day. |
| Start time | **+20** exact, +14 ≤15 min, +8 ≤30 min, −5 ≤60 min, −15 >60 min | Gap after timezone normalization | Same reasoning as date. Date + time alone = 40, which is below the review threshold on purpose. |
| Title | up to **+15**, never negative | Dice similarity of *informative* words, after removing client/company words and generic meeting words and aligning acronyms | Naming conventions differ between systems (CRM-1011 "Annual Allocation Review" vs CAL-A12 "Year-End Review"), so a dissimilar title isn't evidence against a match. |
| Owner / organizer | **+10** owner organized, +6 owner attended, −5 neither | CRM relationship owner ↔ calendar organizer/attendees | Related but distinct roles (CRM-1013's owner Sarah is an attendee of Priya's invite), so a mismatch is only weakly negative. |
| Location / format | **+5** same/contained, +3 similar, +2 same format, −3 conflicting format or place | Token containment, shared distinctive words, virtual vs in-person | Corroborating only: location text is free-form and the sources disagree legitimately (CRM-1002). |
| Notes / description | up to **+5** | Count of shared topic words (stopwords and generic words removed) | Corroborating. Counting shared words rather than a ratio avoids penalising long CRM notes. |

The positive maxima add up to 105. The score is clamped to 0–100. **It's a heuristic ranking score, not a probability.** It hasn't been calibrated against labelled data, and the UI says so.

### Guards against false matches

- **Generic titles earn nothing.** "Weekly Team Sync", "Follow-up Call" and "Quick Check-in" consist only of generic words.
- **Internal attendees are excluded from identity.** `sarah.chen@firma.com` appears on most invites. Internal domains are inferred from organizer addresses (`INTERNAL_DOMAINS` overrides this).
- **First names never match.** Name ↔ email needs the full name (`first.last`, `firstlast`, `flast`), so Michael Reeves ≠ `michael.ross@firma.com`.
- **Generic company words can't match domains.** Only distinctive tokens (≥4 chars, not "capital", "partners", "group"…) count, so "Meridian Capital" ↔ `meridiancap.com` works and "capital" alone does nothing.
- **Placeholders aren't identities.** `client_name: "Multiple"` is treated as unknown.
- **Acronyms are aligned before generic words are dropped:** "Quarterly Business Review" → `qbr` (the R comes from "review"), "LP Advisory Committee" → `lpac`. A word that already appears in the other title is never absorbed into an acronym.

## 3. Decisions (`matcher.py: _decide`)

| Decision | Rule |
|---|---|
| High confidence | score ≥ **70**, ≥ **3** supporting signals with positive points, and **no strong contradiction** |
| Needs review | score ≥ **45** but any high-confidence condition fails |
| Below threshold | score < 45. Treated as different meetings. |

Strong contradictions: start times more than 60 minutes apart, or a contradicting participant list. A contradiction caps a match at "needs review" whatever the score.

**How the thresholds relate to the data.** On the supplied records, 27 same-date candidate pairs were scored:

- the **17 selected pairs** (the matches proposed in my manual analysis) scored **67–100**;
- **1 competing candidate**, CRM-1005/CAL-A6, scored **74.7**. It's a genuinely similar record. It lost to CRM-1005/CAL-A5 (100) under one-to-one assignment (§4), and CAL-A6 is flagged as a likely duplicate of CAL-A5 (§5);
- the **remaining 9 pairs** scored **≤ 22**.

No candidate scored between 22 and 67, so the review threshold (45) sits in an empty band. Small weight changes wouldn't change which pairs are *considered*. Which plausible pair wins is decided by assignment, not by the threshold. The high-confidence line (70) is closer to the data. CRM-1017/CAL-A20 (73, no usable client identity) and CRM-1007/CAL-A8 (67, CRM time missing) fall either side of it; these are the matches that rest on the least evidence. CRM-1016/CAL-A17 scored exactly 70, but it's held at "needs review" by the strong-contradiction rule (2-hour time gap), not by its score. I chose the thresholds from the weights' meaning ("date + time alone must never match"; "a confident match needs identity or several corroborating signals") and then checked them against the data rather than fitting them to it.

## 4. One-to-one assignment (`matcher.py: assign`)

Plausible pairs (≥ 45) are processed in descending score order. A pair is accepted only if neither record is already taken **and** there's no *rival*: another plausible pairing for either record within **10 points**, where the contested record is also that rival's own best option. If there's a rival, nothing is merged. All involved records become `ambiguous` meetings that list the candidates.

Why I chose greedy rather than a global optimiser (Hungarian algorithm): with the ambiguity guard, greedy agrees with the optimum whenever scores are well separated. Where they aren't, the guard hands the case to a human instead of letting an optimiser trade one marginal pairing against another. Greedy is also easier to explain.

On the supplied data, CRM-1005 has two plausible candidates: CAL-A5 (100) and CAL-A6 (74.7). The 25.3-point gap is outside the margin, so CRM-1005 ↔ CAL-A5 is accepted and CAL-A6 is reported as the losing candidate.

## 5. Same-source duplicate detection (`reconciliation/duplicates.py`)

Runs separately on each source after matching. **It never merges or deletes anything.**

A pair is only considered if both records fall on the same date **and their times overlap** (calendar: windows overlap; CRM, which has no end time: starts ≤ 30 min apart). Back-to-back or separate slots are distinct meetings, even with the same client. Then: overlap +35, same organizer/owner +15, shared external attendees or same client +25, title similarity up to +15, compatible location +10, shared description words up to +5. At **60 or more** the pair is flagged.

| Situation | Outcome |
|---|---|
| Overlapping, same people (CAL-A5 / CAL-A6) | Flagged on both meetings, linked to each other, review required. The explanation mentions which was created later and at what time. |
| Back-to-back | Not flagged. |
| Same client, different times (CRM-1001 / CRM-1007) | Not flagged (different dates; and different slots on the same date wouldn't overlap). |
| Recurring occurrences (CAL-A3 / CAL-A18) | Never compared (different dates). Grouped as a recurring series by title + organizer instead. |

**How it interacts with matching.** Matching runs first over all records, so a duplicate competes as a candidate like any other record. One-to-one assignment means only one of a duplicate pair can join the CRM record. The other remains a single-source meeting carrying the duplicate flag. A reviewer sees both meetings, linked, and decides. I chose this over collapsing duplicates first because collapsing is exactly the decision the data can't settle: CAL-A6 may be the *current* version of the meeting (it's newer and includes the CIO from CRM-1005's note).

## 6. Field merge and provenance (`reconciliation/merge.py`)

Every unified meeting carries one `FieldProvenance` per field: the selected value and source, both normalized values, both raw original values, a comparison (`agree` / `compatible` / `conflict` / single-source / `missing`), a severity for conflicts, the reason, and any normalization or recovery notes.

| Field | Preferred source | Rule |
|---|---|---|
| Title | CRM | Different wording is `compatible`, not a conflict. The calendar title is kept. |
| Client, company, owner, notes | CRM | Calendar has no equivalent field. |
| Date, start time | Calendar | Any difference is a conflict: ≤ 30 min minor, otherwise significant. |
| End time, attendees, organizer, description, recurrence | Calendar | CRM has no equivalent field. |
| Location | more specific if compatible; calendar if conflicting | Containment or a shared distinctive word = compatible. A different place or different format = significant conflict. |
| Meeting format | Calendar (inferred from location) | CRM In-Person/Virtual vs calendar Zoom/Teams/physical. |
| Status | see below | |

**Status.** CRM status is the business lifecycle and calendar status is the invitation state:

| CRM | Calendar | Result |
|---|---|---|
| equal | equal | agree |
| Completed | any non-cancelled | **Completed**, compatible |
| Scheduled | confirmed / tentative | the calendar value, compatible (more specific) |
| Tentative | confirmed (or similar) | the calendar value, **minor conflict** |
| Cancelled in either | not cancelled | **Cancelled**, **significant conflict**, review required |

Cancelled is shown when the sources disagree because acting on a cancelled meeting as if it were happening costs more than the reverse. The disagreement is never hidden.

**Match confidence and conflicts are separate.** CRM-1002/CAL-A2 is a high-confidence match (score 88.7) with two significant conflicts (location and format). CRM-1009/CAL-A10 is a high-confidence match with a cancellation conflict.

## 7. When a meeting requires review

Any of: a probable or ambiguous match; a significant field conflict; a same-source duplicate flag; a data-quality issue of severity warning or error (for example a recovered date). Each reason is listed on the meeting in plain language.

## 8. Configuration

All weights and thresholds are in `backend/app/config.py` (`MatchWeights`, `MatchThresholds`, `DuplicateThresholds`). Runtime settings: `DATA_DIR`, `CRM_FILE`, `CALENDAR_FILE`, `DEFAULT_TIMEZONE` (default `America/New_York`), `INTERNAL_DOMAINS`, `CORS_ORIGINS`.