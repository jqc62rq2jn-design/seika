# PV Only Parallel Plan

## Base Branch

- Base branch: `codex/pv-parallel-base`
- Remote repo: `jqc62rq2jn-design/project_diva_mac`
- Current local branch remains `codex/repo-bootstrap` until a human decides merge order.

## Worktree Layout

| Lane | Issue | Branch | Worktree | Primary Goal |
| --- | --- | --- | --- | --- |
| 10 | #10 | `codex/pv-lane-10-isolation` | `/Users/tamakuwa/project_diva_mac_worktrees/lane10-isolation` | worker isolation と targeted run 基盤の分離 |
| 11 | #11 | `codex/pv-lane-11-inventory` | `/Users/tamakuwa/project_diva_mac_worktrees/lane11-inventory` | offline actual mesh inventory と破綻 mesh 棚卸し |
| 12 | #12 | `codex/pv-lane-12-role-material` | `/Users/tamakuwa/project_diva_mac_worktrees/lane12-role-material` | role/material 補正案の offline 整理 |
| 13 | #13 | `codex/pv-lane-13-uv-triangle` | `/Users/tamakuwa/project_diva_mac_worktrees/lane13-uv-triangle` | UV/triangle 整合検証と runtime proof 設計 |
| 14 | #14 | `codex/pv-lane-14-integration` | `/Users/tamakuwa/project_diva_mac_worktrees/lane14-integration` | PV Only renderer integration |

## Ownership Rules

- Lane 10 owns runtime/build isolation plumbing and may run `ProjectDivaPVOnly`.
- Lane 11 is analysis-first and should avoid changing runtime/build scripts unless strictly needed for inventory export.
- Lane 12 is analysis-first and should prefer docs, fixtures, or narrowly scoped helper code over renderer integration.
- Lane 13 is analysis-first and should focus on validation rules, diagnostics, and proof design.
- Lane 14 owns renderer integration and may touch PV renderer code, but should treat lanes 11-13 as upstream inputs.

## Shared Safety Rules

- Do not edit the original migrated base directly outside the assigned worktree.
- Do not revert changes made by other lanes.
- Do not use broad `pkill`; terminate test apps by exact PID only.
- Until lane 10 lands isolation, only lane 10 may run build/runtime commands that write shared outputs.
- Prefer PR-ready commits per lane; merge judgment happens later.

## Suggested Output Namespaces

- Lane 10: `/Users/tamakuwa/project_diva_mac_parallel_runs/lane10`
- Lane 11: `/Users/tamakuwa/project_diva_mac_parallel_runs/lane11`
- Lane 12: `/Users/tamakuwa/project_diva_mac_parallel_runs/lane12`
- Lane 13: `/Users/tamakuwa/project_diva_mac_parallel_runs/lane13`
- Lane 14: `/Users/tamakuwa/project_diva_mac_parallel_runs/lane14`
