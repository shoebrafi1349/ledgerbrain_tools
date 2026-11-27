from ..file_utils import safe_copy
from .base import Task


class CopyStatsTemplatesTask(Task):
    """Copies 'User_List.xlsx' (maintained by hand directly under Files\\)
    into today's 4 Stats day folder for the stats reco step."""

    name = "excel_copy_stats_templates"

    def run(self, ctx):
        config = ctx.config
        folder_path = config.today_stats_day_folder()

        safe_copy(config.user_list_template(), folder_path)
