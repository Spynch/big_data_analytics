"""Reconcile the job registry with one successful Airflow observation."""

from datetime import timedelta
from pathlib import PurePosixPath

from croniter import croniter

from .airflow_api import segment
from .registry import utc_datetime


def import_error_for(job, dag, errors):
    dag = dag or {}
    filename = dag.get("relative_fileloc") or job.dag_file
    bundle = dag.get("bundle_name")
    for error in errors:
        path = PurePosixPath(error["filename"].replace("\\", "/"))
        if path.as_posix() != filename and not path.as_posix().endswith(f"/{filename}"):
            continue
        if bundle is None or bundle == error["bundle_name"]:
            return f"Airflow reported an import error in {filename}."
    if dag.get("has_import_errors"):
        return f"Airflow reported an import error for {job.dag_id}."
    return None


def schedule_rows(job, now, *, dag=None, tasks=None, import_error=None, observed=True):
    tasks = tasks or {}
    valid = croniter.is_valid(job.cron)
    dag_exists = dag is not None and not dag["is_stale"]
    is_paused = dag["is_paused"] if dag_exists else None
    actual_cron = dag["timetable_summary"] if dag_exists else None
    params = (dag.get("params") or {}) if dag_exists else {}
    metadata = (params.get("schedule_audit") or {}).get("value")
    schedule = metadata if isinstance(metadata, dict) else {}
    actual_timezone = schedule.get("timezone", dag.get("timezone")) if dag_exists else None
    # A non-CRON timetable may have a descriptive summary. Import errors carry
    # invalid actual CRONs that Airflow rejected before creating a timetable.
    actual_cron_valid = croniter.is_valid(actual_cron) if actual_cron else None
    expected_enabled = job.enabled_at(now)
    next_run = next(job.slots(now + timedelta(microseconds=1)), None)
    problems = []
    settings_match = None
    if not observed:
        problems.append(("UNKNOWN", "No successful Airflow observation yet."))
    if import_error:
        problems.append(("IMPORT_ERROR", import_error))
    if not valid:
        problems.append(("INVALID_CRON", f"Invalid expected CRON {job.cron!r}."))
    if observed and not dag_exists:
        problems.append(("MISSING_DAG", "DAG was not found among active definitions."))

    settings = []
    if dag_exists and not import_error:
        actual_start = utc_datetime(dag["next_dagrun_data_interval_start"])
        actual_end = utc_datetime(dag["next_dagrun_data_interval_end"])
        if (
            " ".join((actual_cron or "").split()).lower() != " ".join(job.cron.split()).lower()
            or dag["catchup"] != job.catchup
            or actual_start != actual_end
            or schedule.get("timetable", "CronTriggerTimetable") != "CronTriggerTimetable"
        ):
            settings.append(("SCHEDULE_MISMATCH", "Check the CRON, catchup and trigger interval."))
        if actual_timezone != job.timezone:
            settings.append(("TIMEZONE_MISMATCH", f"Expected timezone {job.timezone}."))
        if expected_enabled and is_paused:
            settings.append(("UNEXPECTED_PAUSE", "DAG is paused outside planned downtime."))
        if not expected_enabled and not is_paused:
            settings.append(("UNEXPECTED_ENABLE", "DAG is enabled during planned downtime."))
        settings_match = not settings

    upstream = {task_id: set() for task_id in tasks}
    for task_id, task in tasks.items():
        for downstream in task["downstream_task_ids"] or ():
            upstream.setdefault(downstream, set()).add(task_id)

    for task_id in sorted(job.tasks.keys() | tasks.keys()):
        discrepancies = list(problems)
        task_exists = task_id in tasks if observed and not import_error else None
        dependencies_match = None
        if task_exists and task_id not in job.tasks:
            discrepancies.append(("UNEXPECTED_TASK", "Task is absent from the job registry."))
        elif dag_exists and task_exists is False:
            discrepancies.append(("MISSING_TASK", "Expected task is absent from the DAG."))
        if task_exists and task_id in job.tasks:
            dependencies_match = upstream[task_id] == set(job.tasks[task_id])
        discrepancies.extend(settings)
        if dependencies_match is False:
            actual = ", ".join(sorted(upstream[task_id])) or "none"
            expected = ", ".join(sorted(job.tasks[task_id])) or "none"
            discrepancies.append((
                "DEPENDENCY_MISMATCH", f"Expected upstream tasks {expected}. Found {actual}.",
            ))
        yield {
            "dag_id": job.dag_id,
            "task_id": task_id,
            "expected_cron": job.cron,
            "expected_timezone": job.timezone,
            "expected_enabled": expected_enabled,
            "actual_cron": actual_cron,
            "actual_timezone": actual_timezone,
            "actual_is_paused": is_paused,
            "dag_exists": dag_exists if observed else None,
            "task_exists": task_exists,
            "dependencies_match": dependencies_match,
            "expected_cron_valid": valid,
            "actual_cron_valid": actual_cron_valid,
            "settings_match": settings_match,
            "import_error": import_error,
            "next_expected_run_at": next_run,
            "observed_at": now if observed else None,
            "status": discrepancies[0][0] if discrepancies else "OK",
            "detail": " ".join(message for _, message in discrepancies)[:2048] or None,
        }


AIRFLOW_STATES = {
    None: "WAITING",
    "scheduled": "WAITING",
    "queued": "WAITING",
    "deferred": "WAITING",
    "up_for_reschedule": "WAITING",
    "restarting": "WAITING",
    "running": "RUNNING",
    "success": "SUCCESS",
    "failed": "FAILED",
    "up_for_retry": "UP_FOR_RETRY",
    "skipped": "SKIPPED",
    "upstream_failed": "UPSTREAM_FAILED",
    "removed": "SKIPPED",
}

ERRORS = {
    "FAILED": "Airflow marked the attempt as failed. See the task log.",
    "UP_FOR_RETRY": "The last attempt failed. Airflow is waiting to retry.",
    "UPSTREAM_FAILED": "An upstream task failed.",
    "MISSING_RUN": "Airflow has no scheduled run for this tick after the start grace period.",
}


def actual_execution(job, run, task, now, public_url, *, latest):
    task_id = task["task_id"]
    index = task["map_index"]
    attempt = task["try_number"]
    run_id = run["dag_run_id"]
    run_type = run["run_type"].upper()
    airflow_state = task["state"]
    status = AIRFLOW_STATES.get(airflow_state, "UNKNOWN")
    if not latest and status == "UP_FOR_RETRY":
        status = "FAILED"
    started_at = utc_datetime(task["start_date"])
    finished_at = utc_datetime(task["end_date"])
    scheduled_at = utc_datetime(run["run_after"]) if run_type in ("SCHEDULED", "BACKFILL") else None
    duration = task["duration"]
    if started_at and finished_at:
        duration = (finished_at - started_at).total_seconds()
    elif status == "RUNNING" and started_at:
        duration = max(0, (now - started_at).total_seconds())
        if duration > job.max_duration_seconds:
            status = "LONG_RUNNING"
    error = ERRORS.get(status)
    if status == "LONG_RUNNING":
        error = f"Task exceeded the {job.max_duration_seconds}s execution threshold."
    log_url = None
    if attempt > 0:
        log_url = (
            f"{public_url}/dags/{segment(job.dag_id)}/runs/{segment(run_id)}/tasks/{segment(task_id)}"
        )
        if index >= 0:
            log_url += f"/mapped/{index}"
        log_url += f"?try_number={attempt}"
    return {
        "dag_id": job.dag_id,
        "task_id": task_id,
        "run_id": run_id,
        "expected_run_id": None,
        "run_type": run_type,
        "map_index": index,
        "try_number": attempt,
        "scheduled_at": scheduled_at,
        "queued_at": utc_datetime(task["queued_when"]),
        "started_at": started_at,
        "finished_at": finished_at,
        "duration_seconds": duration,
        "delay_seconds": max(0, (started_at - scheduled_at).total_seconds())
        if scheduled_at and started_at else None,
        "airflow_state": airflow_state,
        "status": status,
        "error_summary": error,
        "log_url": log_url,
        "observed_at": now,
    }


def execution_rows(job, api, runs, instances, since, first_success_at, now, public_url):
    for instance in instances:
        run = runs[instance["dag_run_id"]]
        attempt = instance["try_number"]
        if attempt > 1 or instance["state"] == "restarting":
            history = api.tries(job.dag_id, instance)
            for record in history:
                if record["try_number"] < attempt:
                    yield actual_execution(job, run, record, now, public_url, latest=False)
        yield actual_execution(job, run, instance, now, public_url, latest=True)

    # For catchup=False, the first complete poll establishes when monitoring starts.
    # Keep monitoring later ticks even while the scheduler is down or unexpectedly paused.
    window_start = since if job.catchup else max(since, first_success_at or now)
    matched = {
        utc_datetime(run["run_after"]) for run in runs.values() if run["run_type"] == "scheduled"
    }
    for slot in job.slots(window_start, now):
        if slot in matched:
            continue
        delay = (now - slot).total_seconds()
        status = "MISSING_RUN" if delay > job.start_grace_seconds else "WAITING"
        for task_id in job.tasks:
            yield {
                "dag_id": job.dag_id,
                "task_id": task_id,
                "run_id": None,
                "expected_run_id": slot.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "run_type": "SCHEDULED",
                "map_index": None,
                "try_number": None,
                "scheduled_at": slot,
                "queued_at": None,
                "started_at": None,
                "finished_at": None,
                "duration_seconds": None,
                "delay_seconds": delay,
                "airflow_state": None,
                "status": status,
                "error_summary": ERRORS.get(status),
                "log_url": None,
                "observed_at": now,
            }
