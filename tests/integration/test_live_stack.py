import hmac
import json
import os
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from queue import Queue
from threading import Thread
from time import monotonic, sleep
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import pytest
from openpyxl import load_workbook


@pytest.fixture
def live_client():
    base_url = os.getenv("REVIEW_API_URL")
    if not base_url:
        pytest.skip("Set REVIEW_API_URL to the base URL of a disposable Compose API")
    with httpx.Client(base_url=base_url, timeout=10, trust_env=False) as client:
        yield client


@pytest.fixture
def webhook_receiver():
    url = os.environ["REVIEW_WEBHOOK_URL"]
    destination = urlsplit(url)
    port = destination.port
    if port is None:
        pytest.fail("REVIEW_WEBHOOK_URL must include an explicit port")
    received = Queue()

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path != destination.path:
                self.send_error(404)
                return
            body = self.rfile.read(int(self.headers["Content-Length"]))
            received.put((self.headers["X-Signature"], body))
            self.send_response(204)
            self.end_headers()

    with ThreadingHTTPServer(("0.0.0.0", port), Receiver) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield url, received
        finally:
            server.shutdown()
            thread.join()


def wait_for_task(client, submission):
    assert submission.status_code == 202, submission.text
    task_id = submission.json()["task_id"]
    deadline = monotonic() + 60
    while monotonic() < deadline:
        task = client.get(f"tasks/{task_id}").raise_for_status().json()
        assert task["status"] != "FAILURE", task
        if task["status"] == "SUCCESS":
            return task_id, task["result"]
        sleep(0.5)
    pytest.fail(f"Task {task_id} did not finish within 60 seconds")


def test_batch_aggregation_report_and_webhook(live_client, webhook_receiver):
    client = live_client
    url, received = webhook_receiver
    run_id = uuid4()
    secret = run_id.hex
    subscription = (
        client.post(
            "webhooks",
            json={
                "url": url,
                "events": ["report_generated"],
                "secret_key": secret,
                "retry_count": 0,
            },
        )
        .raise_for_status()
        .json()
    )

    try:
        now = datetime.now(UTC)
        batch = (
            client.post(
                "batches",
                json=[
                    {
                        "ПредставлениеЗаданияНаСмену": "Review smoke test",
                        "РабочийЦентр": "Review smoke test",
                        "ИдентификаторРЦ": f"review-{secret}",
                        "Смена": "Первая",
                        "Бригада": "Review smoke test",
                        "НомерПартии": run_id.int % 2_147_483_647,
                        "ДатаПартии": now.date().isoformat(),
                        "Номенклатура": "Review smoke test",
                        "КодЕКН": "REVIEW",
                        "ДатаВремяНачалаСмены": (now - timedelta(hours=2)).isoformat(),
                        "ДатаВремяОкончанияСмены": (
                            now + timedelta(hours=6)
                        ).isoformat(),
                    }
                ],
            )
            .raise_for_status()
            .json()["created"][0]
        )
        batch_path = f"batches/{batch['id']}"

        codes = [f"{secret}-{index}" for index in range(101)]
        products = (
            client.post(
                "products", json={"batch_id": batch["id"], "unique_codes": codes}
            )
            .raise_for_status()
            .json()
        )
        assert products == {"created": 101, "skipped": []}

        _, aggregation = wait_for_task(
            client,
            client.post(f"{batch_path}/aggregate-async", json={"unique_codes": codes}),
        )
        assert aggregation["aggregated"] == 101
        assert aggregation["errors"] == []
        stats = client.get(f"{batch_path}/statistics").raise_for_status().json()
        assert stats["production_stats"]["aggregated"] == 101
        dashboard = client.get("analytics/dashboard").raise_for_status().json()
        assert dashboard["summary"]["aggregated"] >= 101

        task_id, report = wait_for_task(
            client, client.post(f"{batch_path}/reports", json={"format": "excel"})
        )
        content = client.get(report["url"]).raise_for_status().content
        assert len(content) == report["size"]
        workbook = load_workbook(BytesIO(content), read_only=True)
        try:
            assert ("Агрегировано", 101) in list(workbook["Статистика"].values)
        finally:
            workbook.close()

        signature, body = received.get(timeout=30)
        event = json.loads(body)
        assert event["event"] == "report_generated"
        assert event["data"]["batch_id"] == batch["id"]
        assert event["data"]["task_id"] == task_id
        assert event["data"]["url"] == report["url"]
        assert (
            signature == "sha256=" + hmac.digest(secret.encode(), body, "sha256").hex()
        )
    finally:
        client.delete(f"webhooks/{subscription['id']}").raise_for_status()
