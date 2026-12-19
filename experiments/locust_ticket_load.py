from itertools import count, cycle
from random import Random

from locust import HttpUser, constant, task
from locust.exception import StopUser

from locust_measurement import configure_measurement

configure_measurement()

AGENT_NUMBERS = count(1)
ORIGIN = "http://127.0.0.1:8013"
FILTERS = (
    {"status": "open", "priority": "high", "category": "bug"},
    {"status": "in_progress", "priority": "normal", "category": "feature"},
    {"status": "resolved", "priority": "low", "category": "documentation"},
)


class TicketLoadUser(HttpUser):
    wait_time = constant(1)

    def on_start(self):
        number = next(AGENT_NUMBERS)
        if number > 25:
            raise StopUser()

        self.random = Random(number)
        self.client.headers.update({"Origin": ORIGIN})
        with self.client.post(
            "/api/v1/auth/login",
            json={
                "email": f"load-agent-{number:02d}@example.invalid",
                "password": "local-load-agent-only",
            },
            name="Setup: login",
            catch_response=True,
        ) as response:
            if response.status_code != 200:
                response.failure(f"Expected HTTP 200, got {response.status_code}")
                raise StopUser()
            account = response.json()
            if account["role"] != "agent":
                response.failure("Expected an agent account")
                raise StopUser()
            self.organisation_id = account["organisation_id"]

        self.ticket_ids = []
        self.read_list("Setup: ticket pool")
        if not self.ticket_ids:
            raise StopUser()

        operations = [
            self.read_list,
            self.read_detail,
            self.read_list,
            self.read_list,
            self.read_list,
            self.write_comment,
            self.read_list,
            self.read_detail,
            self.read_list,
            self.read_list,
        ]
        start = (number - 1) % len(operations)
        self.operations = cycle(operations[start:] + operations[:start])

    @task
    def workload(self):
        next(self.operations)()

    def read_list(self, name="Read: filtered ticket list"):
        filters = self.random.choice(FILTERS)
        params = {
            **filters,
            "q": "R25 ticket",
            "limit": 20,
            "offset": self.random.choice((0, 20, 40, 60)),
        }
        with self.client.get(
            "/api/v1/tickets", params=params, name=name, catch_response=True
        ) as response:
            if response.status_code != 200:
                response.failure(f"Expected HTTP 200, got {response.status_code}")
                return
            rows = response.json()
            if len(rows) != 20 or not all(
                row["organisation_id"] == self.organisation_id
                and "R25 ticket" in row["title"]
                and all(row[field] == value for field, value in filters.items())
                for row in rows
            ):
                response.failure(
                    "List response did not match its filters and organisation"
                )
                return
            self.ticket_ids = [row["id"] for row in rows]

    def read_detail(self):
        ticket_id = self.random.choice(self.ticket_ids)
        with self.client.get(
            f"/api/v1/tickets/{ticket_id}",
            name="Read: ticket detail",
            catch_response=True,
        ) as response:
            if response.status_code != 200:
                response.failure(f"Expected HTTP 200, got {response.status_code}")
                return
            ticket = response.json()
            if (
                ticket["id"] != ticket_id
                or ticket["organisation_id"] != self.organisation_id
            ):
                response.failure("Unexpected ticket detail")

    def write_comment(self):
        ticket_id = self.random.choice(self.ticket_ids)
        body = "R25 synthetic public comment."
        with self.client.post(
            f"/api/v1/tickets/{ticket_id}/comments",
            json={"body": body, "is_internal": False},
            name="Write: public comment",
            catch_response=True,
        ) as response:
            if response.status_code != 201:
                response.failure(f"Expected HTTP 201, got {response.status_code}")
                return
            comment = response.json()
            if (
                comment["ticket_id"] != ticket_id
                or comment["is_internal"] is not False
                or comment["body"] != body
            ):
                response.failure("Unexpected public comment response")
