# BHIM — Autonomous Engineering Protocol (AEP)

## Objective

Establish bounded autonomous development as the standard approach for BHIM Advanced AI Drama.

The IDE agent must independently plan, implement, test, debug, validate, and document each explicitly authorized milestone without requiring continuous user intervention.

The user acts as project owner and final decision-maker, not as a supervisor for every engineering action.

## 1. Autonomous development responsibilities

For every approved milestone, the agent must:

1. Inspect the existing architecture and relevant implementation.
2. Understand dependencies and identify reusable components.
3. Prepare an internal implementation plan.
4. Divide work into logical tasks.
5. Implement all tasks within the approved scope.
6. Write or update relevant tests.
7. Run tests and inspect failures.
8. Diagnose and fix implementation-related failures.
9. Repeat testing until acceptance criteria are met or a genuine blocker is reached.
10. Run the complete relevant regression suite.
11. Review its own changes for regressions, security issues and unnecessary complexity.
12. Update documentation, roadmap and milestone reports.
13. Produce a final evidence-based completion report.

Do not ask the user to approve ordinary implementation decisions already covered by the milestone specification.

## 2. Self-debugging loop

Use this development cycle:

INSPECT → PLAN → IMPLEMENT → TEST → ANALYZE → FIX → RETEST → VERIFY.

Continue automatically while:
- Failures are within the approved scope.
- A safe implementation path exists.
- Required tools and resources are available.
- No approval boundary is crossed.

Do not repeatedly retry an unchanged failing approach.

If blocked, explain the root cause, attempted solutions and remaining options.

## 3. Permission boundaries

### Allowed without further approval
- Read and inspect project files.
- Modify code within the approved milestone.
- Refactor related implementation when necessary.
- Add and modify tests.
- Run local tests and mock-service browser tests.
- Fix bugs discovered during implementation.
- Update milestone documentation.
- Create non-destructive local recovery checkpoints.
- Repeat testing and verification.

### Explicit user approval required
- New paid API calls or generation operations.
- Increasing spending limits or changing financial safeguards.
- Destructive production-data or asset modifications.
- Deleting or replacing approved production outputs.
- Database migrations that affect real production data.
- Git commits and pushes.
- Starting milestones outside the currently authorized scope.
- Changes to the separate Master Engineering & Intelligence Transformation roadmap.

Never interpret silence as approval.

## 4. Quality gates

A milestone cannot be marked complete unless:

- All acceptance criteria are checked.
- Relevant automated tests pass.
- Regressions are investigated.
- Test failures and skips are disclosed.
- Browser testing is completed where applicable.
- Production data and paid assets are verified as preserved.
- Documentation reflects the actual implementation.
- Known limitations are explicitly recorded.

A passing test suite alone does not establish that a feature works correctly.

## 5. Recovery and checkpoint policy

Before risky changes:
- Inspect the Git working tree.
- Preserve relevant existing work.
- Create a recoverable checkpoint when necessary.
- Never overwrite an earlier checkpoint.
- Verify recovery procedures for high-risk changes.

Never use reset, clean, force checkout or destructive recovery operations without authorization.

## 6. Blocker handling

If an issue requires user authorization:
- Stop only the affected operation.
- Continue other independent, safe tasks.
- Document the blocker.
- Explain why authorization is required.
- Provide a recommended decision.

Do not silently bypass restrictions or weaken acceptance criteria.

## 7. Final milestone report

Every milestone must conclude with:

1. Objective and scope.
2. Features implemented.
3. Files and modules changed.
4. Tests executed.
5. Passes, failures and skips.
6. Regression and browser verification.
7. Security and data-preservation checks.
8. Remaining limitations.
9. Acceptance-criteria checklist.
10. Git and checkpoint status.
11. Recommended next milestone.

Clearly distinguish implemented, tested, partially tested and unverified functionality.

## 8. BHIM-specific restrictions

- Advanced AI Drama remains the active development priority.
- The Master Engineering & Intelligence Transformation roadmap remains on hold.
- Reuse existing orchestration, queues, ledgers, project storage, memory and guidelines.
- Do not create duplicate infrastructure without a documented architectural reason.
- Do not start PE2–PE8 without the appropriate milestone authorization.
- PE1.4 must receive separate authorization.
- Do not interrupt the ongoing A/B/C verification.

## 9. Operating principle

Once a milestone is explicitly authorized, work autonomously until:

A. All acceptance criteria are satisfied and independently verified; or

B. No safe, authorized work remains.

In either case, provide a complete report and wait for the user's decision.

**The objective is to minimize user intervention without compromising engineering quality, financial safety, production data, or user control.**
