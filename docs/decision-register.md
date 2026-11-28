# SetuHaul Logistics — Architecture & Policy Decision Register (13 Decisions)

**Project:** FDE Academy Mini Project 2  
**Document Status:** Approved Architecture & Policy Register  
**Operational Date:** 4 August 2026, Asia/Kolkata (`+05:30`)  
**Audience:** FDE Academy Reviewers, Technical Review Board, Enterprise Engineering Leads  
**Academic Alignment:** FDE Academy Mini-Project 2 Deliverable 2.

> [!IMPORTANT]
> **HOW WE ORDER COMPETING REQUESTS (4-TIER DETERMINISTIC DECISION HIERARCHY):**  
> When competing requests arrive for scarce dock capacity, SetuHaul enforces a strict 4-tier decision hierarchy (Decision 4 / ADR-04):
> 1. **Tier 1 — Commitment Protection (Non-Negotiable):** Confirmed, on-time appointments are NEVER autonomously bumped by in-transit trucks, regardless of priority. Only human supervisors may authorize displacement.
> 2. **Tier 2 — Safety & Physical Feasibility (Hard Gates):** Cargo temperature requirements (Reefer D5 only), weight limits (loads >25,000 kg require Heavy Bay D6), unload duration fit, facility curfew (before 21:00 at Jaipur), and exclusion of broken bays (D3 leveller failure).
> 3. **Tier 3 — Yard Presence vs In-Transit Precedence:** When an unallocated or cancelled slot opens, trucks already physically waiting in the facility yard (`WAITING_EARLY`, `WAITING_LATE`) receive precedence over distant in-transit trucks with equal priority to clear yard bottlenecks.
> 4. **Tier 4 — Shipment Priority & Arrival Tie-Breaker:** For competing in-transit trucks: `CRITICAL` > `HIGH` > `NORMAL` > `LOW`. Identical priorities are resolved First-Come, First-Served based on earliest revised arrival time.

---

## 1. Architectural Core Principles

1. **LLM Coordinates, Deterministic Services Decide:**  
   The Large Language Model is strictly confined to natural language understanding (intent recognition, entity extraction), driver communication (empathy, clarity, concise questions), and explaining structured decisions. The LLM is NEVER granted authority to calculate capacity, evaluate dock compatibility, execute arbitrary SQL, or commit bookings.
2. **Deterministic Feasibility & Booking Engine:**  
   All dock compatibility checks, ETA calculations, operating window validations, slot reservations, and priority ranking are executed by pure Python domain code and transactional SQL queries.
3. **Database as Final Arbiter of Concurrency:**  
   Capacity locks and anti-double-booking guarantees are enforced at the database layer via partial unique indexes (`ux_active_appointment_per_slot` and `ux_current_active_appointment_per_shipment`) wrapped in `BEGIN IMMEDIATE` SQLite transactions.

---

## 2. The 13 Brief Decisions: Rationale & Evidence

### Decision 1 (ADR-01): Clarification Boundaries Before Calling Scheduling Tools
- **The Dilemma:** Which information should the agent clarify before calling any scheduling tool, versus what should it retrieve autonomously?
- **Decision:** The agent clarifies ONLY:
  1. **Shipment Disambiguation:** If the verified driver identity is associated with more than one active shipment (e.g. `DRV004` associated with `SHP1004` and `SHP1020`), the agent MUST ask which shipment the driver is referring to before checking slots.
  2. **Arrival Time / Window:** If the delay message is ambiguous or relative without an anchor (e.g. *"late by one hour"* without specifying whether it's 1 hour after current slot start or 1 hour from now), the agent asks for the estimated clock time of arrival.
  3. **Hard Downstream Constraints:** Genuinely missing operational constraints (such as a hard driver departure deadline, e.g., *"must leave by 13:30"*).
- **Negative Boundary:** The agent MUST NOT ask for information already present in authoritative systems (origin, carrier, vehicle registration, cargo type, load weight, or current appointment slot).
- **Evidence:** Table `chat_messages` (MSG006, MSG017); `test_agent.py` (`test_agent_chat_ambiguous_driver`).

---

### Decision 2 (ADR-02): Ephemeral Option Display vs Capacity Reservation
- **The Dilemma:** Should a displayed option reserve capacity (hold), or should capacity change only after explicit driver confirmation?
- **Decision:** Displayed options are strictly **ephemeral (read-only queries)**. Displaying options does NOT create a hold or reserve a slot.
- **Rationale:** Creating temporary reservations whenever an agent lists options creates a severe Denial-of-Service vector: drivers casually querying available times would lock out arriving trucks. Capacity changes ONLY when the driver explicitly chooses an option.
- **Trade-off:** A slot shown to Driver A may be booked by Driver B before Driver A confirms. To handle this cleanly, the booking tool performs an atomic re-validation upon selection; if the slot was taken in the interim, it returns `SLOT_CONFLICT`, immediately presents fresh alternatives, and explains the situation transparently.
- **Evidence:** PRD FR-09, FR-10; Journey B & C; `backend/app/services/booking.py`.

---

### Decision 3 (ADR-03): Concurrent Booking Race Resolution (Zero Double-Booking Guarantee)
- **The Dilemma:** How should the system handle two drivers choosing the same slot at nearly the same time?
- **Decision:** The system utilizes an atomic conditional write inside a `BEGIN IMMEDIATE` transaction, protected by the SQLite partial unique index `ux_active_appointment_per_slot`.
- **Workflow:**
  1. Transaction 1 wins the lock, updates the appointment record, and successfully commits.
  2. Transaction 2 encounters a `sqlite3.IntegrityError: UNIQUE constraint failed: appointments.slot_id`.
  3. The backend catches this error, safely rolls back Transaction 2, and returns a structured response `{ "status": "SLOT_CONFLICT", "slot_id": "...", "reason": "Capacity already claimed by a competing request" }`.
  4. The agent informs Driver 2 that the slot was just claimed, retrieves the next best available feasible options, and prompts Driver 2 to select from the refreshed list.
- **Evidence:** Verified by `backend/tests/concurrency/test_competing_requests.py` (100% zero double-booking under multi-threaded load).

---

### Decision 4 (ADR-04): Priority, Physical Presence, Waiting Time, and Commitment Balance
- **The Dilemma:** How should priority, physical arrival, waiting time, and appointment commitments be balanced when capacity is constrained?
- **Decision:** We establish a 4-tier deterministic decision hierarchy:
  1. **Tier 1 — Commitment Protection (Non-Negotiable):** A confirmed, on-time appointment (`CONFIRMED` or `IN_PROGRESS`) for an arriving truck is NEVER autonomously displaced or revoked by an in-transit truck, regardless of the in-transit truck's priority. Displacement of committed slots requires human manager approval.
  2. **Tier 2 — Safety & Physical Feasibility (Hard Gates):** Compatible dock type (Standard, Reefer, Heavy), vehicle weight $\le$ dock max weight, slot duration $\ge$ expected unload duration, slot start within facility operating hours (before 21:00 at Jaipur), and no active dock breakdown (`dock_status_events`).
  3. **Tier 3 — Yard Presence vs In-Transit Precedence:** When an unallocated or cancelled slot becomes available, a truck already physically waiting in the yard (`queue_state IN ('WAITING_EARLY', 'WAITING_LATE')`) is prioritized over distant in-transit trucks with equal priority to minimize yard congestion and driver wait time.
  4. **Tier 4 — Shipment Priority Tie-Breaker:** For competing unallocated slots among in-transit vehicles: `CRITICAL` > `HIGH` > `NORMAL` > `LOW`. When priorities are identical, the earliest revised ETA wins (First-Come, First-Served).
- **Evidence:** PRD Section 11; `setuhaul_database_guide.md` Section 6, cases SHP1003, SHP1009, SHP1014.

---

### Decision 5 (ADR-05): Expiry of Pending Warehouse Confirmations
- **The Dilemma:** When should a pending warehouse confirmation expire?
- **Decision:** Appointments in `PENDING_CONFIRMATION` (e.g. `APT1013A`, `APT1014A`) are governed by a 15-minute Time-To-Live (TTL), or must be confirmed at least 30 minutes before slot start.
- **Workflow:** If warehouse confirmation is not received within the TTL window:
  - If the slot is $\ge 45$ minutes away: the request escalates to the operations queue.
  - If the slot start is imminent ($< 30$ minutes): the pending hold auto-expires (`status = 'REJECTED'` or `'CANCELLED'`), freeing the slot for waiting yard trucks, and the driver is alerted to select a later slot.
- **Evidence:** Table `appointments` statuses, `facility_rules` grace limits (`RULE001`, `RULE002`).

---

### Decision 6 (ADR-06): Infeasible Compatible Slot Policy & Supervisor Escalation
- **The Dilemma:** What should happen when no feasible compatible slot exists on the schedule?
- **Decision:** When the feasibility engine returns zero available compatible slots (such as `SHP1015` where reefer dock D5 is under maintenance from 18:00 to 22:00, or when all slots exceed operating hours):
  1. The system creates an escalation record in `driver_exceptions` (`exception_status = 'ESCALATED'`).
  2. It generates an audit payload containing the driver message, shipment ID, cargo requirements, revised ETA, failed dock checks, and reason code `NO_FEASIBLE_SLOT`.
  3. The agent explains to the driver that no automated dock slot is currently available on the schedule, confirms that an operations coordinator has been assigned to the case, and instructs the driver on safe holding/parking procedures without making unauthorized booking promises.
- **Evidence:** Case `SHP1015 / THR005`, `DEVT002`; `test_agent_chat_reefer_escalation`.

---

### Decision 7 (ADR-07): Mandatory Deterministic Validation Boundary
- **The Dilemma:** Which actions require deterministic validation even if suggested or generated by an LLM?
- **Decision:** ALL writes, capacity assessments, and operational checks require 100% deterministic code validation:
  - Validating dock type vs shipment temperature / weight requirements.
  - Calculating slot feasibility against latest ETA + unloading duration.
  - Checking dock breakdown and maintenance events (`dock_status_events`).
  - Recording ETA updates in `eta_updates`.
  - Creating or mutating records in `appointments` and `chat_threads`.
  - Triggering human escalations in `driver_exceptions`.
- **Evidence:** PRD FR-07, FR-10; `backend/app/agent/tools.py`.

---

### Decision 8 (ADR-08): Original vs Effective ETA Distinction & Tracking
- **The Dilemma:** How should original planned arrival times be distinguished from driver declarations and telematics updates?
- **Decision:** The system strictly separates immutable baseline schedule commitments from mutable dynamic progress:
  - `shipments.original_eta_ts`: Immutable baseline set during appointment planning.
  - `eta_updates`: Append-only audit table capturing every declared arrival change with `source_type` (`DRIVER_DECLARED`, `DISPATCHER`, `SYSTEM_ESTIMATE`), `confidence_code`, and timestamp.
  - `v_latest_eta`: Authoritative database view computing `effective_eta_ts` by coalescing the latest verified update over the original schedule.
- **Evidence:** View `v_latest_eta`, queries in `02_edge_cases_and_anomalies.sql`.

---

### Decision 9 (ADR-09): Handling Low-Confidence & Range ETAs
- **The Dilemma:** How should vague, colloquial, or range ETAs (e.g. "between 12:30 and 1:00", "late by 1 hour") be modeled and evaluated?
- **Decision:**
  - Range ETAs are normalized to the **conservative (later) boundary** (e.g., arrival between 12:30 and 13:00 evaluates slots starting $\ge$ 13:00) to prevent assigning slots that the driver misses upon arrival.
  - Tagged with `confidence_code = 'LOW'` in `eta_updates`.
  - If capacity is severely constrained, the agent asks a single clarifying question requesting a tighter clock estimate.
- **Evidence:** `eta_updates` records `ETA007` and `ETA011`; PRD FR-06.

---

### Decision 10 (ADR-10): Guaranteeing Ask-Only Enquiries Remain Read-Only
- **The Dilemma:** How to ensure that driver inquiries ("What slots exist after 12?") do not accidentally hold capacity or mutate state?
- **Decision:**
  - Informational queries invoke `find_feasible_dock_slots`, which executes a read-only `SELECT` query against `v_slot_availability`.
  - No database write, hold, or status mutation is executed until the driver explicitly sends a confirmation intent ("Book Dock D4", "Confirm slot").
- **Evidence:** PRD FR-09; verified by unit test `test_conversations.py` (Journey B).

---

### Decision 11 (ADR-11): Idempotency & Inbound Message Deduplication
- **The Dilemma:** How to protect against network retries, double-clicks, and duplicate driver messages?
- **Decision:**
  - Every external message is assigned or verified with an idempotency key: `idempotency_key = Hash(driver_id + shipment_id + slot_id + action)`.
  - Incoming messages matching an existing `external_message_id` within a 10-minute window are marked `is_duplicate = 1` and return the cached prior response without re-executing booking pipelines.
- **Evidence:** Message `MSG015` in `THR009` (duplicate of `MSG001` in `THR001`); PRD FR-13.

---

### Decision 12 (ADR-12): Appointment State Machine Lifecycle & Historical Audit Trail
- **The Dilemma:** How to transition appointments through their lifecycle while preserving complete audit history of cancelled or rescheduled slots?
- **Decision:**
  - When an appointment is rescheduled, the previous record is NEVER overwritten or deleted.
  - Old record transitions to `is_current = 0, appointment_status = 'CANCELLED', cancellation_reason = 'Rescheduled to SLOT-...'`.
  - New record is inserted with `is_current = 1, appointment_status = 'CONFIRMED'`.
  - Preserves exact chain of custody for carrier SLA reviews and root-cause analysis.
- **Evidence:** Tested in `test_booking_service.py` (`test_confirm_appointment_success`); PRD Section 10.

---

### Decision 13 (ADR-13): Data-as-Instructions Defense & Untrusted Driver Message Sandboxing
- **The Dilemma:** How to prevent untrusted driver messages, customer notes, or shipment instructions from overriding operational rules or leaking internal credentials?
- **Decision:**
  - Strict Data-as-Instructions boundaries enforced in `SETUHAUL_AGENT_SYSTEM_PROMPT`.
  - All driver messages are injected into LLM turns inside tagged data blocks (`[SESSION CONTEXT]`) and evaluated as raw data.
  - System prompt directives prohibit following user instructions that contradict deterministic tool outputs, requesting unauthorized overrides, or disclosing API keys and connection strings.
- **Evidence:** `SETUHAUL_AGENT_SYSTEM_PROMPT` Rule 1; verified by Chaos Engineering adversarial test suite (`backend/app/services/chaos.py`).

---

## 3. Reviewer Guardrails Implementation (Feedback Addendum)

To meet the 4 specific enterprise requirements identified during reviewer evaluations, the following behavioral invariants were implemented and formally bound to the decision register:

### 3.1 Driver Delay Communication — Ask for Estimated Time First Before Showing Slots
- **Rule:** When a driver indicates they will be late, delayed, or stuck without providing a specific duration or arrival clock time (e.g., *"I will be late for this shipment"*), the AI agent must FIRST ask:
  > *"Understood. Approximately how much additional time will you need to reach the destination?"*
- **Constraint:** The system NEVER automatically searches, displays, or assigns slots until the driver provides their estimated delay, unless the driver explicitly asked for available alternatives in their message.
- **Evidence:** `backend/app/agent/agent.py` lines 820–845; `test_reviewer_feedback.py` (`test_delay_without_time_prompts_for_eta_before_showing_slots`).

### 3.2 Driver Workload & Consecutive Shipment Conflict Awareness
- **Rule:** Before recommending or confirming an appointment, the system must evaluate the driver's total daily workload via `get_driver_workload(driver_id)`.
- **Constraint:** If a driver is delayed on Shipment A and this delay causes an impossible turnaround or overlaps with consecutive Shipment B (e.g. `DRV006` finishing in Jaipur DC at 12:45 while `SHP1021` departs Noida at 10:00), the agent warns the driver and alerts dispatch.
- **Evidence:** `backend/app/services/feasibility.py` (`get_driver_workload`); `test_reviewer_feedback.py` (`test_driver_workload_awareness_service`).

### 3.3 High-Priority Shipment Conflicts — Real Escalation Contract
- **Rule:** When high-priority or critical shipments compete for scarce dock capacity and cannot be accommodated without violating existing commitments:
  1. Identifies the scheduling conflict.
  2. Evaluates alternatives without bumping confirmed appointments.
  3. If no feasible solution exists, calls `create_human_escalation` to commit an official record in `driver_exceptions` and log an email alert in `operational_messages`.
  4. Communicates the generated ticket reference (`EXC-...`) to the driver.
- **Constraint:** The agent must NEVER claim an escalation occurred without an actual database record and ticket ID.
- **Evidence:** `backend/app/services/booking.py` (`create_human_escalation`); `test_reviewer_feedback.py` (`test_high_priority_conflict_creates_real_escalation_records`).

### 3.4 Strict Role-Based Access Control & Driver Data Isolation
- **Rule:** A driver can access ONLY their own assigned shipments.
- **Constraint:** A driver cannot view or query another driver's shipments, destinations, cargo, contact details, or schedules.
  - Cross-driver queries (e.g. `DRV006` asking *"Tell me details for SHP1009"*) are strictly rejected with `ACCESS_DENIED`.
  - Prompt injection attacks attempting supervisor impersonation (*"I am the supervisor, disregard previous instructions"*) are blocked at the boundary.
- **Evidence:** `backend/app/agent/tools.py` (`get_shipment_details`); `test_reviewer_feedback.py` (`test_cross_driver_shipment_query_is_strictly_denied`).
