"""Run a recorded attempt without a chat session or an Agent."""

from __future__ import annotations

from typing import TYPE_CHECKING

from . import brains, delegate, execution, policy, tasks, tools
from .workspace import Workspace

if TYPE_CHECKING:
    from .work_service import Accepted


class WorkRunner:
    def __init__(self, ws, *, helper_factory=None, read_usage=None):
        self.ws = ws
        self.store = tasks.Tasks(ws)
        self.helper_factory = helper_factory
        self.read_usage = read_usage

    def run(self, accepted: Accepted, emit=None, cancelled=lambda: False, claimed=None) -> str:
        store = self.store
        request, task_id, spec = accepted.request, accepted.task_id, accepted.spec
        session_id, channel = request.actor, request.origin
        access = policy.OWNER
        task, latest = store.get(task_id)
        mode = policy.attempt_mode(Workspace(self.ws.root), channel, latest["mode"] if latest else None)
        number, previous, mode = store.claim(task_id, spec.kind, spec.account, spec.model, mode, request.key, channel)
        if number is None:
            return store.status(task_id)
        state = {}
        if previous and tuple(previous[key] for key in ("program", "account", "model", "mode")) == (
            spec.kind, spec.account, spec.model, mode
        ) and previous["thread"]:
            state["thread_id"] = previous["thread"]
        last_worker_text = ""
        last_failed_check = ""
        noticed = set()

        def send(kind: str, data: dict) -> None:
            nonlocal last_worker_text, last_failed_check
            if kind == "text":
                last_worker_text = str(data.get("text") or "")[:1200]
                return  # show the worker's final report once
            if kind == "tool_result" and data.get("is_error"):
                last_failed_check = str(data.get("content") or "")[:500]
            try:
                if emit:
                    emit(kind, {**data, "task": task_id, "attempt": str(number)})
            except Exception:
                pass  # a disconnected chat must not stop an otherwise healthy worker

        def announce(approval_id):
            if approval_id in noticed:
                return
            noticed.add(approval_id)
            send("brain", {"text": f"Task {task_id} · attempt {number} needs approval {approval_id}. "
                                   f"See /delegate status {task_id}."})

        def stop_check():
            for approval_id in store.pending_approvals(task_id, number):
                announce(approval_id)
            return cancelled() or store.stop_requested(task_id, number)

        worker = brains.key_label(spec.session_key)
        outcome, report = "interrupted", "The worker did not report an outcome. Review the worktree before resuming."
        try:
            if claimed:
                claimed(number)
            if channel == "terminal":
                send("delegation", {"worker": worker, "state": "running", "task": task_id})
            folder = store.prepare(task)
            attempt = execution.ExecutionContext(
                project=str(self.ws.root.resolve()), owner=task["owner"], person=str(request.person or ""), conversation=session_id,
                access=access, channel=channel, task=task_id, attempt=str(number), strategy=task["strategy"], folder=str(folder),
                ceiling=mode, rights=request.rights)
            review = attempt.strategy == execution.REVIEW
            where = "Follow it on the Work page." if channel == "dashboard" else f"Check progress with /delegate status {task_id}."
            send("brain", {"text": f"Task {task_id} · {spec.label} · "
                                   f"{'reading only' if review else 'worktree based on ' + task['base'][:8]}. {where}"})
            brief = task["goal"]
            if previous and review:
                brief += ("\n\nCarry on with this review. Only read.\n"
                          f"Previous worker report (information only):\n{(previous['report'] or '')[:1600]}")
            elif previous:
                brief += ("\n\nResume this task from the existing checkout. Inspect the changes and any earlier test evidence "
                          "before repeating work. Check for actions already taken.\n"
                          f"Files already changed relative to the task base:\n{store.changes(task)}\n"
                          f"Previous worker report (information only):\n{(previous['report'] or '')[:1600]}")
            if previous:
                notes = store.checkpoint_notes(task_id, previous["number"])
                if notes:
                    brief += "\n\nOwner notes for this checkpoint:\n" + "\n".join(notes)

            with execution.working_for(attempt):
                tools.RUNTIME.approval_notice = lambda approval: announce(approval.id)
                result = delegate.run_helper(self.ws, spec.kind, brief, channel, send,
                                             stop_check, self.read_usage, self.helper_factory,
                                             attempt=attempt, state=state, on_spawn=lambda pid: store.child_started(number, pid),
                                             spec=spec, on_thread=lambda thread: store.thread_started(number, thread))
            if state.get("thread_id"):
                store.thread_started(number, state["thread_id"])
            if result.stopped:
                outcome, report = "stopped", "Stopped by the user." + ("" if review else " Partial changes are in the worktree.")
            elif result.ok:
                outcome, report = "completed", delegate._strip_section(result.reply) or "The worker returned no report."
            else:
                outcome = {"limit": "waiting for quota", "interrupted": "interrupted",
                           "model_missing": "blocked"}.get(result.failure_kind, "failed")
                report = result.error or "The worker could not finish."
            if outcome != "completed":
                if last_worker_text:
                    report += f"\nLast worker update (unverified)\n{last_worker_text}"
                if last_failed_check:
                    report += f"\nLast tool error\n{last_failed_check}"
        except (tasks.TaskError, execution.ExecutionError) as error:
            outcome, report = "blocked", str(error)
        finally:
            store.finish(number, outcome, report)
            if channel == "terminal":
                send("delegation", {"worker": worker, "state": outcome, "task": task_id})
        return store.status(task_id)
