# ADR-038: Ubuntu CI and local Apple Silicon verification

- Status: Accepted
- Date: 2026-12-23
- Accepted by: Mauro Harretche on 2026-12-23, through the explicit CI-03 final candidate consolidation decision.
- Scope: Amends only the required CI job set and Darwin review location of ADR-018; all other delivery protections remain unchanged.

## Context

Four hosted macOS attempts for PR 40 were cancelled before a runner
acquired the job. The local engineering run passed on the reviewed source.
It did not test the hosted image or the PR integration checkout.

## Decision

Keep backend, frontend and Toolchain (ubuntu-latest) as the exact required
GitHub Actions jobs for PRs and main pushes. Retain strict checks from app
15368 and all other protections. Move Darwin ARM64 engineering verification
to the maintainer review described in the delivery runbook.

## Policy precedence and activation

This accepted decision replaces historical references to four required remote
jobs in ADR-018 and earlier ADRs or milestone plans with the three jobs above
and a separate local macOS ARM64 engineering review. Preserve those original
records, test outcomes and historical bootstrap requirements; they are not
instructions to require hosted macOS after the coordinated CI-03 transition.
Backend and frontend remain on Ubuntu; toolchain remains Ubuntu x64. No Ubuntu
ARM runner, personal runner, new service or additional infrastructure is added.

Acceptance approves this architecture, not publication, GitHub settings changes,
merge or deployment. Until the separately authorized transition is completed,
the existing main workflow, trusted delivery tool and live four-check ruleset
remain authoritative for their respective execution gates. Never select a
verifier or policy merely because it accepts the current state.

## Alternatives and consequences

Keeping hosted macOS retains clean-image coverage and the capacity dependency.
Linux ARM64 would require separate lock entries and cannot verify Darwin.
Manual verification loses remote enforcement and clean macOS provisioning.
Keep the existing macOS lock entries. Do not register a personal runner.

## Transition

Publish the reviewed migration through the accepted baseline tool while the
original rules still apply. Freeze other merges. Verify three green jobs on
the exact migration PR, local ARM64 evidence and the reviewed policy delta.
Obtain independent Gate B approval before removing only the macOS context.
Read back configured and effective protections. Use the separately approved
manual transition procedure for this PR because the old verifier expects four
jobs. Do not let the candidate authorize itself. Require explicit SHA-bound
squash approval, then verify parent, tree and fresh main CI. Validate enforcement
with a separately approved innocuous PR. Refresh outstanding PRs on the new base.
On drift, halt merges. Restore the reviewed previous policy under Gate B and
coordinate a reviewed workflow and verifier revert if already merged. Restoring
the old policy can block merges until hosted macOS is available again.
