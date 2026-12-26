# Test Report: run-0160

**Test verdict:** failing

- **Reason:** none
- **Track:** Staging (shared) (`track-1`)
- **Rounds used:** 1

| Result | Cases |
|---|---|
| Passed | 1 |
| Passed after fixes | 1 |
| Failing | 1 |
| Flaky | 1 |
| Deferred | 1 |
| Human-only | 1 |
| Obsolete | 1 |

## Failing cases

- **M-1** Bundle discount totals (P0; requirements R1, R2)
  - Failure class: disputed-expectation
  - Tried:
    - pass 1 (fail): The total showed 20.00.
    - pass 2 (fail): The total showed 18.00.
  - Evidence: `evidence/M-1/p1-01-total-wrong.png`, `evidence/M-1/p1-02-observation.txt`
  - T-1 expectation-dispute: The expected total ignores the bundle rule — recommendation **amend** (high): The fictional amend keeps the cart total consistent with the receipt.

## Fixed cases

- **M-2** Gift message survives a promotion change (P1; requirements R3)
  - Fixed in round 1
  - Before: The message was cleared.
  - After: The message stayed.
  - Evidence: `evidence/M-2/p2-01-message-kept.png`

## Passed cases

- **M-3** Promotion badge shows on eligible items (P2; requirements R1)
  - Observed: The badge showed.
  - Evidence: `evidence/M-3/p1-01-badge.png`

## Flaky cases

- **M-4** Promotion list loads on a slow network (P2; requirements R4)
  - Observed: Passed on the second try.
  - Evidence: `evidence/M-4/p1-01-spinner.png`, `evidence/M-4/p1-02-console.txt`

## Deferred and human-only cases

- **M-5** Promotion applies in the partner store (P1; requirements R5)
  - deferred: The partner store is not reachable from the track.; human action: Check it on the partner sandbox.
- **M-6** Legacy coupon field (P2; requirements R6)
  - obsolete
- **M-7** Printed receipt lists the promotion (P2; requirements R2)
  - human-only: needs a physical printer
  - Evidence: `evidence/M-7/p1-01-printed-receipt.png`

## Disputed expectations

- **M-1**
  - T-1 expectation-dispute: The expected total ignores the bundle rule — recommendation **amend** (high): The fictional amend keeps the cart total consistent with the receipt.

## Fix rounds

### Round 1

- **Commits:** `c3d4e5f`
- **Targeted:** M-1, M-2
- **Progress:** yes
- **Self-check:**

- No finding
