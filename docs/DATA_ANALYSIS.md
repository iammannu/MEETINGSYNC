# Data Analysis

This analysis was written **before** any reconciliation code. Its purpose was to understand the 42 source records, list the edge cases a generic algorithm must handle, and establish a proposed reconciliation that I used to direct the implementation and later check it against. The proposed outcomes are my engineering judgment, not ground truth: nobody has labelled this dataset.

Notation: **Fact** = directly observable in the data. **Assumption** = a decision I made to proceed. **Uncertain** = we cannot tell from the data.

---

## 1. Source schemas

### CRM (`crm_events.json`, 20 records)

| Field | Type observed | Notes |
|---|---|---|
| `crm_id` | string `CRM-10NN` | Unique within source. |
| `subject` | string | Business-oriented title ("Due Diligence Review"). |
| `client_name` | string / `null` | `null` on all 4 `Internal` meetings. `"Multiple"` on CRM-1017 is a placeholder, not a person. |
| `client_company` | string / `null` | `"Fund VII Investors"` on CRM-1017 is a group label, not a company. |
| `relationship_owner` | string (full name) | Only "Sarah Chen" and "James Wu" appear. |
| `meeting_date` | string | `YYYY-MM-DD`, except CRM-1008 `03-15/2025`. |
| `meeting_time` | string `HH:MM` / `null` | No timezone. `null` on CRM-1007. |
| `meeting_type` | `In-Person` / `Virtual` / `Internal` | Mixes two concepts: modality (in-person vs virtual) and audience (internal). |
| `location` | string / `null` | `null` on 4 virtual meetings. |
| `notes` | string | Empty string on CRM-1010. |
| `status` | `Completed` / `Confirmed` / `Scheduled` / `Tentative` / `Cancelled` | Business lifecycle. |
| `created_at` | ISO-8601 UTC (`Z`) | Record creation time, **not** meeting time. |

There's no end time or duration, and no attendee list.

### Calendar (`calendar_events.json`, 22 records)

| Field | Type observed | Notes |
|---|---|---|
| `event_id` | string `CAL-AN` | Unique within source. |
| `title` | string | Often prefixed with the company ("Meridian Capital - Follow-up"). |
| `organizer` | email | Always `@firma.com`. |
| `attendees` | list of strings | Mostly emails. `[]` on CAL-A11. `raj.patel[at]atlasvc.com` (CAL-A16) and `external-guests` (CAL-A20) aren't valid emails. |
| `start_time` / `end_time` | ISO-8601 | Naive (no offset) everywhere **except** CAL-A4 (`Z`). CAL-A11 `end_time` has no seconds (`2025-03-14T20:00`). |
| `location` | string / `null` | Free text. Sometimes includes a Zoom URL. |
| `description` | string / `null` | `null` on CAL-A11. |
| `is_recurring` | bool | `true` on CAL-A3, CAL-A7, CAL-A18. |
| `status` | `confirmed` / `tentative` | Invitation state. No `cancelled` values appear. |
| `created_at` | ISO-8601 UTC | Record creation time. |

### Field mapping

| Concept | CRM | Calendar | Comparable? |
|---|---|---|---|
| Title | `subject` | `title` | Fuzzy only. Naming conventions differ. |
| Client person | `client_name` | external attendee emails | Name ↔ email local part (`David Park` ↔ `david.park@`). |
| Client company | `client_company` | external attendee domains, title prefix | Company ↔ domain is abbreviated (`Granite Point Capital` ↔ `granitepointcap.com`). |
| Internal owner | `relationship_owner` (name) | `organizer` (email) | Related but **different concepts**: owner ≠ organizer is not a contradiction (CRM-1013 vs CAL-A14). |
| Start | `meeting_date` + `meeting_time` | `start_time` | After timezone normalization. |
| End | — | `end_time` | Calendar only. |
| Location | `location` | `location` | Fuzzy. One side is often a subset of the other. |
| Modality | `meeting_type` (In-Person/Virtual) | inferred from `location` (Zoom/Teams → virtual) | Derived. |
| Audience | `meeting_type == Internal`, null client | all attendees internal | Derived. |
| Status | lifecycle | invitation state | Different vocabularies. See §6. |
| Free text | `notes` | `description` | Topic overlap only. |
| Recurrence | — | `is_recurring` | Calendar only. |

---

## 2. Data quality issues

| Record | Issue | My handling rule |
|---|---|---|
| CRM-1007 | `meeting_time` is `null` | Keep the record. Time is unknown, not midnight. Time can't count as evidence for or against a match. |
| CRM-1008 | `meeting_date` = `03-15/2025` | Recover as 2025-03-15: the 4-digit year is unambiguous and 15 can't be a month. Keep the original value and show a warning. A value like `03-04/2025` would be ambiguous and must **not** be recovered. |
| CRM-1010 | `notes` = `""` | Treat as missing, not as "no notes". |
| CRM-1017 | `client_name` = `"Multiple"`, company `"Fund VII Investors"` | Treat `"Multiple"` as an unknown client placeholder, so it isn't used as identity evidence. Keep the company text as-is. |
| CRM-1003/1007/1014/1018 | `location` `null` (virtual meetings) | Missing. Don't invent a location. |
| CAL-A4 | Timezone-aware UTC timestamps while every other record is naive | Convert to the reference zone, taking DST into account (see §3). |
| CAL-A11 | `attendees: []`, `location`/`description` `null`, `end_time` without seconds | Parse the shortened ISO time (valid ISO-8601). Flag the event as sparse. With no identity evidence it can't be matched with confidence. |
| CAL-A16 | Attendee `raj.patel[at]atlasvc.com` | Narrow recovery: `[at]` → `@` only when the result is a valid email. Keep the original and show a warning. |
| CAL-A20 | Attendee `external-guests` | Not an email. Keep it as an unresolved placeholder, exclude it from identity matching, and show a warning. |
| CAL-A15 | `location` `null` | Missing. |

No record is so broken that it has to be dropped.

---

## 3. Timestamps and timezones

**Facts**

- CRM times and almost all calendar times are naive (no offset).
- CAL-A4 is the only offset-aware meeting timestamp: `2025-03-13T19:00:00Z`.
- Every firm location mentioned is on US Eastern time (NYC Office, DC Office, Boston Office, HQ).
- US daylight saving time began on **9 March 2025**. Every meeting in the data (10 March – 2 April) falls in **EDT (UTC−4)**, not EST (UTC−5).
- For 14 of the other clearly matching pairs, the CRM naive time and the calendar naive time are identical (for example CRM-1001 14:00 ↔ CAL-A1 14:00). The exceptions are CRM-1007 (no time) and CRM-1016 (2 hours apart). That strongly suggests both systems record naive times in the same local zone.

**Assumption.** Naive meeting timestamps are wall-clock times in `America/New_York`. I designed this to be configurable (`DEFAULT_TIMEZONE`) and use `zoneinfo` so DST is applied by date, never as a fixed offset.

**Consequence for CRM-1004 / CAL-A4.** `19:00Z` = **15:00 EDT**. CRM says **14:00**. So after correct conversion this pair disagrees by **one hour**. A naive "UTC minus 5 hours" conversion would have hidden the disagreement. The 5-hour gap equals the *standard-time* offset, so one plausible explanation is that an upstream system converted 14:00 local to UTC with a fixed −5 offset and ignored DST. That's a hypothesis we can't verify, so I required the service to **report a 1-hour time conflict** and not silently pick a side.

**CRM-1016 / CAL-A17.** CRM 13:00, calendar 15:00, both naive. Nothing in either record (no offsets, no city) explains a 2-hour difference. Mountain time would fit numerically, but nothing in the data supports that. **Uncertain.** Report it as a conflict.

`created_at` is a record-creation audit timestamp and is never used as a meeting time. It's only shown as context for duplicates (CAL-A6 was created 8 days after CAL-A5).

---

## 4. Proposed cross-source reconciliation

Candidate pairs considered: every CRM/calendar pair on the same local date. I also reviewed different-date pairs by eye. None looked like the same meeting, apart from rescheduling that isn't represented (CRM-1009's note says "rescheduled to 3/26", but no 3/26 board prep record exists in either source).

| CRM | Calendar | Proposed | Key evidence | Conflicts / uncertainty |
|---|---|---|---|---|
| CRM-1001 | CAL-A1 | Match (high) | Same date/time, David Park ↔ `david.park@meridiancap.com`, owner = organizer, near-identical title | Location "HQ - Conference Room B" vs "Conference Room B" is compatible (calendar is less specific). Status Completed vs confirmed is compatible (different lifecycle concepts). |
| CRM-1002 | CAL-A2 | Match (high) | Same date/time, Mark Johnson ↔ email, Summit ↔ `summitadv.com`, "Portfolio" in both titles | **Location/modality conflict**: CRM In-Person "NYC Office - 30th Floor" vs calendar Zoom link. This is the brief's example conflict. |
| CRM-1003 | — | CRM only | Rachel Torres. No calendar event involves Lakeshore. | 3/14 has calendar events at 16:00 (internal) and 18:00 (reception), and neither is a plausible match. |
| CRM-1004 | CAL-A4 | Match | Same date, Patricia Langley ↔ email, identical location, "Due Diligence" ↔ "DD", descriptions agree (Fund VII DD deep-dive) | **Start time conflict 14:00 vs 15:00 EDT** (see §3). |
| CRM-1005 | CAL-A5 | Match (high) | Same date/time 11:00, identical title stem "Investor Update", Kevin O'Brien ↔ `kevin.obrien@`, Boston Office | CAL-A6 is a competing candidate (see below). |
| — | CAL-A6 | Calendar only, **potential duplicate of CAL-A5** | Same day, same organizer, same client, Boston Office, overlapping windows (11:00–12:00 vs 11:30–12:30), created 8 days later | **Uncertain**: duplicate booking, or a reschedule where the old invite wasn't removed? A6 adds Sandra Mills (CIO), which fits CRM-1005's note "Kevin may bring CIO". That supports A6 being related to the CRM meeting, but A5 matches CRM on exact time and title. Keep both, link them, flag for review. |
| CRM-1006 | CAL-A7 | Match (high) | Internal both, same date/time, identical location "HQ - Room 4A", "Pipeline Review" in both titles, both created 2025-01-15 | CAL-A7 is a recurring series. The CRM record describes the 3/14 occurrence. |
| CRM-1007 | CAL-A8 | Match | Same date, David Park ↔ email, "Meridian Capital - Follow-up", notes ↔ description both about the fee schedule | **CRM time missing.** No time evidence either way. The time comes only from the calendar. |
| CRM-1008 | CAL-A9 | Match (high) | Recovered date 3/15 + 12:00, Lisa Tran ↔ email, identical location, lunch / infrastructure fund | Depends on date recovery. Show a recovery warning. |
| CRM-1009 | CAL-A10 | Match (high) | Internal both, same date/time, HQ - Boardroom, "Board Prep" in both titles, Q1 board materials | **Cancellation disagreement**: CRM Cancelled ("rescheduled to 3/26") vs calendar confirmed. The calendar invite was probably never removed, but we can't be sure. Never hide this. |
| CRM-1010 | — | CRM only | Alan Whitfield 3/20. No calendar event that day. | Same client as CRM-1020 (4/2), but that's a different meeting, not a duplicate. |
| CRM-1011 | CAL-A12 | Match (high) | Same date/time, Elena Marcos ↔ email, Horizon ↔ `horizonwp.com`, descriptions agree (allocation, alternatives exposure) | Titles share almost nothing ("Annual Allocation Review" vs "Year-End Review"): a title-only matcher would miss this. Location "NYC Office" vs "NYC Office - 12th Floor" is compatible. |
| CRM-1012 | CAL-A13 | Match (high) | Same date/time, Thomas Grant ↔ email, Zoom, co-invest Fund VII | — |
| CRM-1013 | CAL-A14 | Match | Internal both, same date/time, HQ - Boardroom, "LP Advisory Committee" ↔ "LPAC" | Owner Sarah Chen ≠ organizer Priya Sharma (Sarah is an attendee). Different concepts, so not a contradiction. |
| CRM-1014 | CAL-A15 | Match (high) | Same date/time 08:30, Michael Reeves ↔ `michael.reeves@evergreencap.com` | Internal `michael.ross@firma.com` shares the first name. Identity matching must use the full name. |
| CRM-1015 | CAL-A16 | Match (high) | Same date/time, Lisa Tran ↔ email, "Conference Room A", Raj Patel in both | Malformed attendee email recovered. |
| CRM-1016 | CAL-A17 | **Probable match, needs review** | Same date, Karen White ↔ email, "ESG Compliance" in both titles, both Teams, descriptions agree | **Start time 13:00 vs 15:00.** Identity evidence is strong, but a 2-hour gap is a real contradiction. Merge as a *proposed* match and flag it. |
| CRM-1017 | CAL-A20 | Match | Same date/time 19:00, "Closing Dinner" / "Fund VII", owner = organizer, The Palm, identical description opening | Client identity can't be used ("Multiple"). Calendar has 3 named investors + `external-guests`. |
| CRM-1018 | CAL-A21 | Match (high) | Same date/time 16:30, Patricia Langley ↔ email, side letter / DD follow-up | Same client as CRM-1004 on a different date. Not a duplicate. |
| CRM-1019 | CAL-A22 | Match | Internal both, same date/time, identical location, "Quarterly Business Review" ↔ "QBR", CRM notes say "Q1 wrap" = calendar title "Q1 Wrap" | Needs acronym handling, or a title matcher scores this near zero. The other evidence alone is fairly strong. |
| CRM-1020 | — | CRM only | Northwind 4/2. No calendar event that day. | — |
| — | CAL-A3 | Calendar only | Weekly Team Sync 3/11, internal, recurring | **Not** a duplicate of CAL-A18: same series, different occurrence. |
| — | CAL-A11 | Calendar only | Client Reception 3/14 18:00. No attendees, location or description. | Too sparse to match. CRM has no reception record. |
| — | CAL-A18 | Calendar only | Weekly Team Sync 3/18 | Same series as CAL-A3. On the same date as CRM-1007 but unrelated (internal vs client). |
| — | CAL-A19 | Calendar only | Fund VII Roadshow Prep 3/28 14:00 | Same date as the Fund VII Closing Dinner and shares the words "Fund VII", but it's a different meeting (different time, place and audience). |

**Expected totals if the engine behaves as I designed:** 17 cross-source matches (one of them, CRM-1016/CAL-A17, as "needs review"), 3 CRM-only, 5 calendar-only, **25 unified meetings**, 1 potential duplicate pair (CAL-A5/CAL-A6), 1 recurring series with 2 occurrences in the data (CAL-A3/CAL-A18). CAL-A7 is also flagged recurring, but only one occurrence is present.

*Post-implementation note (added after I directed Claude to build the engine):* the engine produces exactly this pairing and these totals. One decision label differs: CRM-1007/CAL-A8 also came out as "needs review" (score 67, because the CRM time is missing), so the final result has 2 probable matches, not 1. See README "Judgment calls". This section is otherwise left as written before coding.

---

## 5. Same-source duplicate candidates

| Pair | Same date? | Overlap? | Shared participants | Verdict |
|---|---|---|---|---|
| CAL-A5 / CAL-A6 | yes | 30 min overlap | organizer + Kevin O'Brien | **Potential duplicate / reschedule.** |
| CAL-A3 / CAL-A18 | no (7 days apart) | — | identical | Recurring occurrences, **not** duplicates. |
| CAL-A7 / CAL-A11 | yes | no (17:00 end vs 18:00 start) | none | Unrelated. |
| CAL-A19 / CAL-A20 | yes | no | internal only | Unrelated (both mention Fund VII). |
| CRM-1001 / CRM-1007 | no | — | same client | Follow-up meeting, not a duplicate. |
| CRM-1004 / CRM-1018 | no | — | same client | Follow-up meeting. |
| CRM-1008 / CRM-1015 | no | — | same client | Follow-up meeting ("Follow-up from March lunch"). |
| CRM-1010 / CRM-1020 | no | — | same client | Separate meetings. |

The problem statement says "one source has a record that looks like a duplicate of another record in the same source". CAL-A5/CAL-A6 is the only pair that fits.

---

## 6. Status semantics

The two systems describe different things. CRM status is the **business lifecycle** of the meeting. Calendar status is the **invitation state**. My compatibility rules:

| CRM | Calendar | Interpretation |
|---|---|---|
| Completed | confirmed | Compatible: the confirmed invite was held. Show *Completed*. |
| Confirmed | confirmed | Agree. |
| Scheduled | confirmed | Compatible: the calendar is more specific. Show *Confirmed*. |
| Tentative | confirmed | Minor disagreement (no instance in the data). |
| Cancelled | confirmed | **Significant conflict.** Show *Cancelled*, keep both values, flag for review. |

---

## 7. Internal vs external meetings

- Internal domain: every organizer is `@firma.com`, so `firma.com` is the organization's own domain. I designed the engine to infer internal domains from organizer addresses (a calendar organizer is by definition internal), with a config override.
- CRM `Internal` meetings (1006, 1009, 1013, 1019) have no client. They can only be matched on time, location, title and owner. Identity evidence for them is "both sides internal-only" (consistent) and nothing more.
- Internal attendees (`sarah.chen@`, `james.wu@`) appear in almost every event, so they must not count as shared client identity. Otherwise every meeting on a given day would look related.

---

## 8. Assumptions carried into implementation

1. Naive meeting times are `America/New_York` wall-clock times. Aware times are converted with DST.
2. Records can only match when they fall on the same local date (or when a date is unknown). We have no evidence model for reschedules across days.
3. A missing value is *unknown*: it never counts as agreement or disagreement.
4. Owner ≠ organizer is weak evidence, not a contradiction.
5. Titles are weak, positive-only evidence. Generic words ("review", "follow-up", "sync") don't count.
6. A different external party (CRM client not among the calendar's external attendees, when the calendar has external attendees) is a contradiction.
7. Ambiguous or uncertain cases are flagged and kept as separate records. They're never silently merged or dropped.
8. Field selection follows a documented source-preference policy. Every selected value keeps both original values and the reason it was chosen.