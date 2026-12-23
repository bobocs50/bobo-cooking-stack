# Third-party notices

Parts of firstboat are ported from [firstmate](https://github.com/kunchenguid/firstmate) by Kun Chen, which is MIT licensed.

| Ported file | From firstmate |
|---|---|
| `scripts/fb_wake.py` | `bin/fm-wake-lib.sh` (the queue), `bin/fm-wake-drain.sh`, `docs/watcher-continuity.md` "Per-actor acknowledgement" |
| `scripts/fb_inbox.py` | `bin/fm-inbox.sh` (note, status, reply, receipts, `--request-id`) |
| `scripts/fc_autoarm.py` | bin/fm-claude-stop-autoarm.sh, bin/fm-watch-arm.sh |
| `scripts/fc_session_lock.py` | bin/fm-lock.sh, bin/fm-lock-lib.sh, bin/fm-session-lock-lib.sh |
| `scripts/fc_secondmate.py` | bin/fm-secondmate-charter-lib.sh, bin/fm-home-seed.sh |
| `scripts/fc_secondmate_reconcile.py` | bin/fm-secondmate-reconcile.sh |
| `scripts/fc_secondmate_restart.py` | bin/fm-secondmate-restart.sh, bin/fm-secondmate-restart-lib.sh |
| `scripts/fc_parent_channel.py` | bin/fm-parent-channel-lib.sh, bin/fm-secondmate-parent-lib.sh, bin/fm-classify-lib.sh |
| `scripts/fc_inactive_reconcile.py` | bin/fm-inactive-reconcile.sh, bin/fm-pr-check.sh (the ready line), bin/fm-teardown.sh (the refusal) |
| `scripts/fc_merge_outcome.py` | bin/fm-merge-outcome-lib.sh |
| `scripts/test_fc_inactive_reconcile.py` | tests/fm-inactive-reconcile.test.sh |
| `scripts/test_fc_merge_outcome.py` | tests/fm-pr-check-security.test.sh (the merge outcome cases) |
| `scripts/fc_backlog_handoff.py` | bin/fm-backlog-handoff.sh |
| `scripts/fc_captain_hold.py` | bin/fm-captain-hold.sh, bin/fm-hold-reason-lib.sh |
| `scripts/fc_pending_reply.py` | bin/fm-pending-reply-lib.sh |
| `scripts/fc_home.py` | bin/fm-home-seed.sh |
| `scripts/fc_tasks_axi.py` | firstmate's tasks axi |
| `scripts/fc_mate_testing.py` | tests/secondmate-helpers.sh |
| `scripts/fb_dispatch_lib.py` | bin/fm-env-lib.sh, bin/fm-control-lib.sh and the other `-lib.sh` files named in its header |
| `scripts/fb_dispatch_resolve.py` | bin/fm-dispatch-resolve.sh |
| `scripts/fb_brief_include.py` | bin/fm-brief.sh |
| `scripts/fb_crew_dispatch.py` | bin/fm-spawn.sh, bin/fm-bootstrap.sh |
| `scripts/fc_claude_trust.py` | bin/fm-claude-trust.sh, bin/fm-gate-refuse-lib.sh |
| `scripts/fc_tangle_lib.py` | bin/fm-tangle-lib.sh |
| `scripts/fb_afk_contract.py` | bin/fm-afk-contract.sh |
| `scripts/fb_afk_start.py` | bin/fm-afk-start.sh, bin/fm-supervise-daemon.sh (the escalation buffer and its digest) |
| `scripts/fb_afk_launch.py` | bin/fm-afk-launch.sh |
| `scripts/fb_afk_return.py` | bin/fm-afk-return.sh |
| `scripts/fb_pipeline_spend.py` | bin/fm-pipeline-spend.sh |
| `scripts/fb_task_inbox.py` | bin/fm-task-inbox-lib.sh |
| `scripts/fb_send.py` | bin/fm-send.sh (the record and the doorbell) |
| `scripts/fb_inbox_watch.py` | bin/fm-watch.sh (the steering inbox check) |
| `scripts/fb_wedge_alarm.py` | bin/fm-supervise-daemon.sh (`inject_wedge_alarm`), docs/wedge-alarm.md |
| `scripts/fb_progress_sweep.py` | bin/fm-progress-sweep.sh, bin/fm-classify-lib.sh (the declared wait) |
| `scripts/fb_usage_warner.py` | bin/fm-usage-warner.sh, bin/fm-timeout-lib.sh (`fm_run_timed`) |
| `scripts/fb_watch_ticks.py` | bin/fm-watch.sh (the open-decision and captain-hold ticks, the heartbeat, the check cadence) |
| `scripts/fc_lease_lib.py` | bin/fm-lease-lib.sh |
| `scripts/fc_lease.py` | bin/fm-lease.sh |
| `scripts/fc_branch_outcome.py` | bin/fm-branch-outcome.sh |
| `scripts/fc_wake_grant.py` | bin/fm-wake-grant.sh |
| `scripts/fc_branch_dispatch.py` | bin/fm-branch-dispatch.mjs and .pi/extensions/lib/fm-branch-dispatch.ts |
| `scripts/fc_branch_report.py` | bin/fm-branch-report.sh |
| `scripts/fc_supervision_engine_lib.py` | bin/fm-supervision-engine-lib.sh |
| `scripts/fc_host_mirror.py` | bin/fm-host-mirror.sh |
| `scripts/fc_branch_prompt.py` | bin/fm-branch-prompt.sh |
| `scripts/supervision/ask-user-authority.md` | .agents/skills/ask-user-authority/SKILL.md |
| `scripts/supervision/stuck-crewmate-recovery.md` | .agents/skills/stuck-crewmate-recovery/SKILL.md |
| `scripts/supervision/scout-completion.md` | .agents/skills/scout-completion/SKILL.md |
| `scripts/supervision/captain-hold-lifecycle.md` | .agents/skills/captain-hold-lifecycle/SKILL.md |
| `scripts/fc_supervision_host.py` | bin/fm-supervision-host.sh |

Each file above also carries the licence notice in its own header. The test files beside them (`test_fb_*.py` and `test_fc_*.py` of the same names, including `test_fc_launch_trust.py`) are ported from the matching firstmate tests and carry the same notice.

The ports are rewrites in Python for firstboat's own files and state; they keep firstmate's rules (a row is consumed only by an acknowledgement for its number, given after it was handled; one durable reply per note; a repeated request id is the same note).

```
MIT License

Copyright (c) 2026 Kun Chen

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
