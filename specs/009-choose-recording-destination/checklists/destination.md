# Requirements Quality Checklist: Destination Choice

**Purpose**: Check that the destination requirements are complete, clear and consistent before implementation
**Created**: 2026-12-18
**Feature**: [spec.md](../spec.md)

**Note**: This checklist is reviewer-owned. `[x]` means the reviewer judged the requirement quality acceptable; it does not mean code is done.

## Requirement Completeness

- [ ] CHK001 Are all three destination kinds and their required settings listed with defaults? [Completeness, Spec §FR-001, §FR-002]
- [ ] CHK002 Is the behavior when the chosen folder or remote is unreachable defined for a course and for a web clip? [Coverage, Spec §Edge Cases]
- [ ] CHK003 Are alert wording and frequency for failed uploads specified ("once per problem")? [Clarity, Spec §FR-011]

## Requirement Clarity

- [ ] CHK004 Is "verified" defined for every destination kind (size match)? [Clarity, Spec §FR-006]
- [ ] CHK005 Is the default of the local-copy policy stated for each destination kind, including the existing NAS case? [Clarity, Spec §FR-008, §FR-015]
- [ ] CHK006 Is "recording machine" defined unambiguously for the helper path and the Mac fallback path? [Ambiguity, Spec §Assumptions]

## Requirement Consistency

- [ ] CHK007 Do FR-008/FR-009/FR-010 agree on when deletion may happen? [Consistency]
- [ ] CHK008 Does FR-015 (NAS unchanged) conflict with the "keep" default in any scenario? [Conflict, Spec §FR-008]

## Acceptance Criteria Quality

- [ ] CHK009 Can each success criterion be measured without knowing the implementation? [Measurability, Spec §SC-001–SC-007]

## Non-Functional / Security

- [ ] CHK010 Are privacy rules for links, addresses and cloud credentials stated for logs, alerts and reports? [Coverage, Spec §FR-013]
- [ ] CHK011 Is the governance impact on the constitution's privacy principle recorded? [Dependency, Plan §Constitution Check]

## Dependencies & Assumptions

- [ ] CHK012 Is the dependency on rclone being installed and configured on the recording machine documented as the person's responsibility? [Assumption, Spec §FR-005]
- [ ] CHK013 Is moving old files after a destination change stated as out of scope? [Scope, Spec §Assumptions]
