"""Observable slicing phases, not estimates of native-engine work."""

from .models import SliceJob

PREPARING = "Preparing models and slicing profiles."
IN_WORKER = "Waiting for the slicer worker to generate G-code."
# Only probe families with an implemented percentage feed. The isolated
# worker is authoritative for the exact verified native version and job.
NATIVE_PROGRESS_ENGINES = frozenset({"orcaslicer", "bambustudio", "elegooslicer", "snapmakerorca"})

VALIDATING = "Checking and saving the generated G-code."


def report_phase(job_id, message):
    # Preserve the recovery clock: updated_at marks when execution started.
    # The status predicate also leaves terminal results and diagnostics intact.
    SliceJob.objects.filter(pk=job_id, status="running").update(message=message)


def describe_phase(job):
    """Return only measured elapsed time and known stage boundaries."""
    if job.status == "queued":
        return {"stage": 1, "stage_count": 4, "elapsed_seconds": None}
    if job.status != "running":
        return None

    from django.utils import timezone

    stage = {PREPARING: 2, IN_WORKER: 3, VALIDATING: 4}.get(job.message)
    elapsed = max(0, int((timezone.now() - job.updated_at).total_seconds()))
    return {"stage": stage, "stage_count": 4, "elapsed_seconds": elapsed}
