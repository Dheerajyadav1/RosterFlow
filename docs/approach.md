# Engineering Approach Note — RosterFlow

## Problem Framing
Customer experience operations teams face a coupled constraint-satisfaction problem rather than a simple calendar problem: ~80% of D2C brands rely on a single dedicated specialist (creating single-point-of-failure risks on weekly offs and leaves), while the remaining ~20% require multi-employee process splits or shared headcount (e.g., 365-day Customer Support alongside Mon–Sat NDR).

## Key Architectural Decisions
1. **OR-Tools CP-SAT + Slack Variables over Greedy Heuristics or LLM Scheduling:** Greedy heuristics fail silently on cross-brand ripple constraints, and LLMs cannot guarantee hard constraint satisfaction. CP-SAT solves the 34-employee / 20-brand monthly schedule to optimality in milliseconds, and slack variables ensure infeasible cases produce exact, actionable shortage reports instead of broken schedules.
2. **Independent Deterministic Validator:** Validation is decoupled from the solver so manual manager edits, newly approved leaves, and calendar rule changes are audited identically to solver-generated drafts.
3. **Immutable Published Versions + Optimistic Concurrency:** Published rosters cannot be silently mutated; changes spawn a new `DRAFT` revision, and `version_id` checks prevent stale concurrent edits (`409 Conflict`).
4. **Human-in-the-Loop Automation:** Automation handles bulk monthly optimization, conflict detection, candidate ranking, and localized partial repair, while operations managers retain final authority over manual overrides, backup selection, what-if trade-offs, and publication.
