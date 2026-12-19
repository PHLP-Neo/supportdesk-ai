import csv
import json
import os
from pathlib import Path
from time import time

import gevent
from locust import events


def configure_measurement():
    prefix = os.environ.get("LOAD_MEASUREMENT_PREFIX")
    if prefix is None:
        return

    warmup_seconds = int(os.environ.get("LOAD_WARMUP_SECONDS", "60"))
    measurement_seconds = int(os.environ.get("LOAD_MEASUREMENT_SECONDS", "300"))
    if warmup_seconds < 0 or measurement_seconds <= 0:
        raise ValueError("Invalid warm-up or measurement duration")

    report = Path(f"{prefix}_requests.csv")
    window = Path(f"{prefix}_window.json")
    environment = None
    output = None
    writer = None
    measurement_start = None
    measurement_end = None

    @events.test_start.add_listener
    def open_report(test_environment=None, **kwargs):
        nonlocal environment, output, writer
        environment = test_environment or kwargs["environment"]
        output = report.open("x", encoding="utf-8", newline="")
        writer = csv.writer(output)
        writer.writerow(["started_at_epoch", "operation", "response_ms", "failed"])

    @events.spawning_complete.add_listener
    def schedule_measurement(user_count, **_):
        nonlocal measurement_start, measurement_end
        if measurement_start is not None:
            return

        measurement_start = time() + warmup_seconds
        measurement_end = measurement_start + measurement_seconds
        window.write_text(
            json.dumps({
                "users": user_count,
                "warmup_seconds": warmup_seconds,
                "measurement_seconds": measurement_seconds,
                "start_epoch": measurement_start,
                "end_epoch": measurement_end,
            }, indent=2) + "\n",
            encoding="utf-8",
        )
        gevent.spawn_later(warmup_seconds + measurement_seconds, environment.runner.quit)

    @events.request.add_listener
    def record_request(name, response_time, exception, start_time=None, **_):
        if writer is None or measurement_start is None or start_time is None:
            return
        if name.startswith("Setup:") or not measurement_start <= start_time < measurement_end:
            return
        writer.writerow([start_time, name, round(response_time, 3), int(exception is not None)])

    @events.test_stop.add_listener
    def close_report(**_):
        if output is not None:
            output.close()