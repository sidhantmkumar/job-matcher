"""The 'match' background task: re-score candidate x job pairs and report what changed."""
from app.db import SessionLocal
from app.matching.engine import rescore
from app.models import TaskType
from app.schemas import MatchParams
from app.tasks.registry import task_handler


@task_handler(TaskType.match)
def run_match(ctx) -> dict:
    params = MatchParams(**ctx.params)
    scope = []
    if params.candidate_ids is not None:
        scope.append(f"{len(params.candidate_ids)} candidate(s)")
    if params.job_ids is not None:
        scope.append(f"{len(params.job_ids)} job(s)")
    ctx.log(f"Scoring {' x '.join(scope) or 'all candidates x all jobs'}"
            + (f" ({params.reason})" if params.reason else ""))

    with SessionLocal() as db:
        result = rescore(
            db,
            candidate_ids=params.candidate_ids,
            job_ids=params.job_ids,
            on_progress=lambda done, total: ctx.set_progress(done, total=total),
            check_cancelled=ctx.check_cancelled,
        )
    # Candidate ids, not names, in logs: names are personal data.
    for c in result["biggest_changes"][:5]:
        ctx.log(f"Score change: candidate {c['candidate_id']} / '{c['job_title']}': {c['old']:g} -> {c['new']:g}")
    return result
