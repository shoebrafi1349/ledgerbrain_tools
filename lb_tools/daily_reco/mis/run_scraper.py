"""Plug-and-play entry point for the MIS scraper.

Runs every task in the same order as the original Scrapping.py, but each
step is an independent Task that can be enabled, disabled, reordered or run
in isolation.

Examples:
    python run_scraper.py
    python run_scraper.py --tasks ascendum_login,ascendum_delivery_report
    python run_scraper.py --list
"""
import argparse

from scraper.browser import create_driver
from scraper.config import Config
from scraper.context import TaskContext
from scraper.pipeline import Pipeline
from scraper.tasks.advancetrack_incoming_jobs import AdvanceTrackIncomingJobsTask
from scraper.tasks.advancetrack_login import AdvanceTrackLoginTask
from scraper.tasks.advancetrack_my_jobs import AdvanceTrackMyJobsTask
from scraper.tasks.advancetrack_partner_jobs import AdvanceTrackPartnerJobsTask
from scraper.tasks.advancetrack_returned_jobs import AdvanceTrackReturnedJobsTask
from scraper.tasks.advancetrack_ratings import AdvanceTrackRatingsTask
from scraper.tasks.advancetrack_waiting_closure_jobs import AdvanceTrackWaitingClosureJobsTask
from scraper.tasks.ascendum_conversion_jobs import AscendumConversionJobsTask
from scraper.tasks.ascendum_delivery_report import AscendumDeliveryReportTask
from scraper.tasks.ascendum_login import AscendumLoginTask
from scraper.tasks.ascendum_missing_delivery import AscendumMissingDeliveryTask
from scraper.tasks.ascendum_track_jobs import AscendumTrackJobsTask
from scraper.tasks.cleanup import CleanupYesterdayTodayFolders
from scraper.tasks.close_driver import CloseDriverTask
from scraper.tasks.excel_reconciliation import CopyStatsTemplatesTask


def build_task_list():
    """Ordered list matching the original script's exact sequence. Add,
    remove, or reorder entries here to change what a run does."""
    return [
        CleanupYesterdayTodayFolders(),
        AscendumLoginTask(),
        AscendumDeliveryReportTask(),
        AscendumTrackJobsTask(),
        AscendumConversionJobsTask(),
        AscendumMissingDeliveryTask(),
        AdvanceTrackLoginTask(),
        AdvanceTrackMyJobsTask(),
        AdvanceTrackIncomingJobsTask(),
        AdvanceTrackPartnerJobsTask(),
        AdvanceTrackWaitingClosureJobsTask(),
        AdvanceTrackReturnedJobsTask(),
        AdvanceTrackRatingsTask(),
        CloseDriverTask(),
        CopyStatsTemplatesTask(),
    ]


def parse_args():
    parser = argparse.ArgumentParser(description="Run the MIS scraper pipeline.")
    parser.add_argument(
        "--tasks",
        help="Comma-separated list of task names to run instead of the full pipeline.",
    )
    parser.add_argument(
        "--list", action="store_true", help="List available task names and exit."
    )
    parser.add_argument(
        "--headless", action="store_true",
        help="Run Chrome without a visible window (used by the LedgerBrain Reports trigger).",
    )
    parser.add_argument(
        "--scrape-only", dest="scrape_only", action="store_true",
        help="Download reports + copy templates (incl. User_List.xlsx). Accepted "
             "for backward compatibility with runner.py -- the pipeline no longer "
             "has any VBA macro tasks to skip, so this is now a no-op.",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    all_tasks = build_task_list()

    if args.list:
        for task in all_tasks:
            print(task.name)
        return

    if args.tasks:
        wanted = [name.strip() for name in args.tasks.split(",") if name.strip()]
        tasks_by_name = {task.name: task for task in all_tasks}
        missing = [name for name in wanted if name not in tasks_by_name]
        if missing:
            raise SystemExit(f"Unknown task name(s): {', '.join(missing)}")
        selected_tasks = [tasks_by_name[name] for name in wanted]
    else:
        selected_tasks = all_tasks

    config = Config()
    ctx = TaskContext(config)
    ctx.driver = create_driver(
        config.driver_path,
        headless=args.headless,
        download_dir=config.download_folder,
        page_load_timeout=300,
    )

    try:
        Pipeline(selected_tasks).run(ctx)
    finally:
        # If any task raises, make sure the browser doesn't stay orphaned -
        # CloseDriverTask may never have run.
        if ctx.driver is not None:
            try:
                ctx.driver.quit()
            except Exception as e:
                print(f"Error quitting driver: {e}")


if __name__ == "__main__":
    main()
