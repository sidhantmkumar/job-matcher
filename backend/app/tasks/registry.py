"""Maps a TaskType to the function that runs it.

Handlers register themselves with a decorator, so adding a new kind of background work
means writing one function - the worker loop never changes.

    @task_handler(TaskType.crawl)
    def run_crawl(ctx: TaskContext) -> dict:
        ...
        return {"pages": 10, "jobs_saved": 42}   # stored as task.result
"""
from collections.abc import Callable

from app.models import TaskType
from app.tasks.context import TaskContext

Handler = Callable[[TaskContext], dict | None]
_HANDLERS: dict[TaskType, Handler] = {}


def task_handler(task_type: TaskType):
    def decorator(fn: Handler) -> Handler:
        _HANDLERS[task_type] = fn
        return fn

    return decorator


def get_handler(task_type: TaskType) -> Handler | None:
    return _HANDLERS.get(task_type)


def load_handlers() -> None:
    """Import the modules that define handlers so their decorators run.

    One module per task type: crawl, resume, match.
    """
    import importlib

    for module in ("app.crawler.task", "app.resumes.task", "app.matching.task"):
        importlib.import_module(module)
