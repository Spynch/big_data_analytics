"""Read-only Airflow 3.2 REST API client."""

from urllib.parse import quote

from .registry import utc_datetime


PAGE_SIZE = 100


def segment(value):
    return quote(value, safe="")


class AirflowAPI:
    def __init__(self, client, base_url, token=None, username=None, password=None):
        self.client = client
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.credentials = {"username": username, "password": password} if username else None

    def _login(self):
        response = self.client.post(f"{self.base_url}/auth/token", json=self.credentials, timeout=10)
        response.raise_for_status()
        self.token = response.json()["access_token"]

    def _get(self, path, params=None):
        if self.token is None and self.credentials is not None:
            self._login()
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        url = f"{self.base_url}/api/v2/{path}"
        response = self.client.get(url, params=params, headers=headers, timeout=10)
        # Airflow can return 403 for a previously issued token after signing-key rotation.
        if response.status_code in (401, 403) and self.credentials is not None:
            self._login()
            response = self.client.get(
                url, params=params, headers={"Authorization": f"Bearer {self.token}"}, timeout=10,
            )
        response.raise_for_status()
        return response.json()

    def _pages(self, path, collection, *, cursor=False, **filters):
        params = dict(filters, limit=PAGE_SIZE)
        params.update({"cursor": ""} if cursor else {"offset": 0})
        while True:
            page = self._get(path, params)
            items = page[collection]
            yield from items
            if cursor:
                next_cursor = page["next_cursor"]
                if next_cursor is None:
                    break
                if not items or next_cursor == params["cursor"]:
                    raise ValueError(f"Invalid pagination for {collection}")
                params["cursor"] = next_cursor
            else:
                params["offset"] += len(items)
                if params["offset"] >= page["total_entries"]:
                    break
                if not items:
                    raise ValueError(f"Incomplete pagination for {collection}")

    def dags(self):
        return {
            dag["dag_id"]: dag
            for dag in self._pages("dags", "dags", exclude_stale="false", order_by="dag_id")
        }

    def import_errors(self):
        return list(self._pages("importErrors", "import_errors", order_by="import_error_id"))

    def dag_details(self, dag_id):
        return self._get(f"dags/{segment(dag_id)}/details")

    def tasks(self, dag_id):
        result = self._get(f"dags/{segment(dag_id)}/tasks")
        if len(result["tasks"]) != result["total_entries"]:
            raise ValueError(f"Incomplete task list for {dag_id}")
        return {task["task_id"]: task for task in result["tasks"]}

    def runs_and_instances(self, dag_id, since):
        # Wildcard routes keep run history readable even if a DAG's latest definition
        # fails to import or is removed. Apply the exact DAG filter to the results.
        path = "dags/~/dagRuns"
        task_path = f"{path}/~/taskInstances"
        dag_filter = {"dag_id_pattern": dag_id}
        timestamp = since.isoformat()
        runs = {}
        for filters in (
            {"run_after_gte": timestamp}, {"end_date_gte": timestamp},
            {"state": ["queued", "running"]},
        ):
            for run in self._pages(path, "dag_runs", cursor=True, **dag_filter, **filters):
                if run["dag_id"] == dag_id:
                    runs[run["dag_run_id"]] = run

        instances = list(self._pages(
            task_path, "task_instances", cursor=True, run_after_gte=timestamp, **dag_filter,
        ))
        for run in runs.values():
            if utc_datetime(run["run_after"]) < since:
                run_id = run["dag_run_id"]
                instances.extend(
                    item for item in self._pages(
                        task_path, "task_instances", cursor=True, run_id_pattern=run_id, **dag_filter,
                    )
                    if item["dag_run_id"] == run_id
                )
        # A run created in between the two queries will be included in the next poll.
        return runs, [
            ti for ti in instances if ti["dag_id"] == dag_id and ti["dag_run_id"] in runs
        ]

    def tries(self, dag_id, instance):
        run = segment(instance["dag_run_id"])
        task = segment(instance["task_id"])
        path = f"dags/{segment(dag_id)}/dagRuns/{run}/taskInstances/{task}/tries"
        result = self._get(path, {"map_index": instance["map_index"]})
        if len(result["task_instances"]) != result["total_entries"]:
            raise ValueError(f"Incomplete attempt history for {dag_id}/{task}")
        return result["task_instances"]
