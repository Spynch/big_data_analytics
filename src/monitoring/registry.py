"""Expected DAG definitions and their calendar."""

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from croniter import CroniterBadDateError, croniter


def utc_datetime(value):
    if value is None:
        return None
    stamp = datetime.fromisoformat(value) if isinstance(value, str) else value
    if not isinstance(stamp, datetime) or stamp.utcoffset() is None:
        raise ValueError(f"Expected timestamp with UTC offset, received {value!r}")
    return stamp.astimezone(UTC)


def _adjacent_tick(expression, zone, instant, *, previous=False):
    wall_time = instant.astimezone(zone).replace(tzinfo=None)
    iterator = croniter(expression, wall_time)
    candidate = iterator.get_prev(datetime) if previous else iterator.get_next(datetime)
    if iterator.expanded[1] == ["*"]:
        # A schedule covering every hour uses elapsed time across a DST transition.
        return instant + (candidate - wall_time)
    # For a fixed local hour, match Airflow's later UTC choice at a gap or overlap.
    return max(candidate.replace(tzinfo=zone, fold=fold).astimezone(UTC) for fold in (0, 1))


def _align_to_tick(expression, zone, instant):
    following = _adjacent_tick(expression, zone, instant)
    preceding = _adjacent_tick(expression, zone, following, previous=True)
    return instant if preceding == instant else following


@dataclass(frozen=True)
class Job:
    dag_id: str
    dag_file: str
    cron: str
    timezone: str
    enabled: bool
    catchup: bool
    effective_from: datetime
    start_grace_seconds: int
    max_duration_seconds: int
    tasks: dict[str, list[str]]
    disabled_windows: tuple[tuple[datetime, datetime], ...]

    def enabled_at(self, instant):
        return self.enabled and not any(
            start <= instant < end for start, end in self.disabled_windows
        )

    def slots(self, start, end=None):
        """Yield trigger instants in the enabled part of [start, end]."""
        if not self.enabled or not croniter.is_valid(self.cron):
            return
        zone = ZoneInfo(self.timezone)
        try:
            scheduled_at = _align_to_tick(self.cron, zone, max(start, self.effective_from))
            while end is None or scheduled_at <= end:
                for disabled_from, disabled_until in self.disabled_windows:
                    if disabled_from <= scheduled_at < disabled_until:
                        scheduled_at = _align_to_tick(self.cron, zone, disabled_until)
                        break
                else:
                    yield scheduled_at
                    scheduled_at = _adjacent_tick(self.cron, zone, scheduled_at)
        except CroniterBadDateError:
            # A syntactically valid expression can have no matching date.
            return


def load_jobs(path: Path):
    with path.open(encoding="utf-8") as file:
        definitions = yaml.safe_load(file)["jobs"]
    jobs = {}
    for definition in definitions:
        values = dict(definition)
        values["effective_from"] = utc_datetime(values["effective_from"])
        values["disabled_windows"] = tuple(
            (utc_datetime(window["start"]), utc_datetime(window["end"]))
            for window in values.get("disabled_windows", [])
        )
        job = Job(**values)
        if job.dag_id in jobs or not job.tasks:
            raise ValueError(f"Duplicate DAG or empty task registry for {job.dag_id}")
        if not isinstance(job.enabled, bool) or not isinstance(job.catchup, bool):
            raise ValueError(f"enabled and catchup must be booleans for {job.dag_id}")
        if job.start_grace_seconds < 0 or job.max_duration_seconds <= 0:
            raise ValueError(f"Invalid execution thresholds for {job.dag_id}")
        if any(start >= end for start, end in job.disabled_windows):
            raise ValueError(f"Invalid disabled window for {job.dag_id}")
        ZoneInfo(job.timezone)
        for task_id, upstream in job.tasks.items():
            if task_id in upstream or not set(upstream) <= job.tasks.keys():
                raise ValueError(f"Unknown or self-referencing dependency for {job.dag_id}/{task_id}")
        jobs[job.dag_id] = job
    return jobs
