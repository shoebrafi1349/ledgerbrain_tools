class Task:
    """Base class every plug-and-play step implements. Subclasses set
    `name` and override `run(ctx)`."""

    name = "task"

    def run(self, ctx):
        raise NotImplementedError
