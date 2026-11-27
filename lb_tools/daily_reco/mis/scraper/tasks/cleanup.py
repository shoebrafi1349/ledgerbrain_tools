from ..file_utils import delete_files_in_folder_no_subdirs
from .base import Task


class CleanupYesterdayTodayFolders(Task):
    """Clears out any stale files from previous runs before downloading
    fresh ones into the same day folders."""

    name = "cleanup_folders"

    def run(self, ctx):
        config = ctx.config
        delete_files_in_folder_no_subdirs(config.yesterday_delivered_day_folder())
        delete_files_in_folder_no_subdirs(config.today_stats_day_folder())
        delete_files_in_folder_no_subdirs(config.today_missing_delivery_day_folder())
        delete_files_in_folder_no_subdirs(config.today_incoming_day_folder())
