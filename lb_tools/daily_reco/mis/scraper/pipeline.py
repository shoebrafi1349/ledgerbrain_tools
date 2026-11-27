import os
import time
from datetime import datetime


def _capture_failure_diagnostics(ctx, task_name: str, attempt: int) -> None:
    """Best-effort browser-state dump on task failure, printed to stdout so it
    lands in the run's log_text (see lb_tools/daily_reco/runner.py's line streaming)
    and is visible from the run detail page. A bare chromedriver stack with an
    empty message gives no way to tell whether the browser was stuck on the
    login page, redirected somewhere unexpected, or never got past a
    connection timeout -- current_url/title plus a screenshot answer that
    immediately without needing a live repro.

    Must never raise: a dead driver or a failed screenshot here would replace
    the *real* exception (the one the caller is about to re-raise) with a
    diagnostics-only error, which is strictly worse than no diagnostics.
    Never print credentials -- only current_url/title/screenshot path, none
    of which can contain Config.advancetrack_password or the Ascendum
    password."""
    driver = getattr(ctx, "driver", None)
    if driver is None:
        print(f"    (no diagnostics: {task_name} has no live driver)")
        return
    try:
        print(f"--- {task_name} failure diagnostics (attempt {attempt}) ---")
        print(f"    current_url: {driver.current_url}")
        print(f"    title: {driver.title}")
        # Screenshots go under MIS_ROOT_DIR, not the repo: the scraper runs as
        # the SYSTEM service account, which may not have write access to the
        # repo checkout, and writing there would pollute `git status` on the
        # host anyway.
        shots_dir = ctx.config.path("Files", "ScraperFailures")
        os.makedirs(shots_dir, exist_ok=True)
        stamp = datetime.now().strftime("%d-%m-%Y_%H%M%S")
        shot_path = os.path.join(shots_dir, f"{task_name}_attempt{attempt}_{stamp}.png")
        driver.save_screenshot(shot_path)
        print(f"    screenshot: {shot_path}")
    except Exception as diag_exc:
        print(f"    (failure diagnostics could not be captured: {diag_exc})")


class Pipeline:
    """Runs an ordered list of Task objects against a shared TaskContext.
    Add, remove or reorder tasks to change what runs - that's the
    plug-and-play surface of this package.

    Each task gets a few retries (a fresh re-run of the whole task, not just
    its last failed click -- every task starts with its own driver.get(...)
    navigation, so a retry re-navigates cleanly rather than resuming from
    wherever the previous attempt got stuck) before its exception is allowed
    to propagate and end the run.

    Retries back off (60s, then 180s, then 480s by default) instead of firing
    back-to-back, because the observed failure mode isn't a healthy task
    hiccuping once -- it's the Ascendum/AdvanceTrack portal being down for a
    multi-minute stretch (see the 13:41-13:49 IST failure windows on
    08/09/10/12 Aug 2026). Three retries a few seconds apart all land inside
    the same outage; a longer spread gives the portal a real chance to come
    back before this task's attempts run out.

    `retry_budget_secs` caps *total* backoff sleep across the whole pipeline
    run (default 900s = 15 min), not per task. Without a cross-task cap, nine
    failing tasks at the full 60+180+480=720s schedule would add almost two
    hours, which would blow runner.py's 1800s per-subprocess timeout and turn
    a recoverable outage into a hard timeout instead of a clean "gave up"
    error with diagnostics. A normal run takes ~7.5 minutes, so a 15-minute
    budget keeps worst case (~22.5 min) comfortably under the 30-minute cap
    with margin, and once the budget is spent, remaining failures give up
    immediately rather than sleeping into the timeout."""

    DEFAULT_BACKOFF = (60, 180, 480)

    def __init__(self, tasks, backoff=DEFAULT_BACKOFF, retry_budget_secs=900):
        self.tasks = tasks
        self.backoff = list(backoff)
        self.retry_budget_secs = retry_budget_secs
        self._budget_used = 0.0

    def run(self, ctx):
        for task in self.tasks:
            print(f"--- Running task: {task.name} ---")
            last_exc = None
            max_attempts = len(self.backoff) + 1
            for attempt in range(1, max_attempts + 1):
                try:
                    task.run(ctx)
                    last_exc = None
                    break
                except Exception as e:
                    last_exc = e
                    _capture_failure_diagnostics(ctx, task.name, attempt)

                    out_of_retries = attempt > len(self.backoff)
                    if out_of_retries:
                        print(f"--- Task {task.name} failed after {attempt} attempt(s), giving up ---")
                        break

                    delay = self.backoff[attempt - 1]
                    remaining_budget = self.retry_budget_secs - self._budget_used
                    if remaining_budget <= 0:
                        print(
                            f"--- Task {task.name} failed (attempt {attempt}): {e} "
                            f"-- retry budget exhausted, giving up ---"
                        )
                        break

                    delay = min(delay, remaining_budget)
                    print(f"--- Task {task.name} failed (attempt {attempt}): {e} -- retrying in {delay}s ---")
                    time.sleep(delay)
                    self._budget_used += delay
            if last_exc is not None:
                raise last_exc
        print("--- Pipeline finished ---")
