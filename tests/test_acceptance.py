"""Acceptance tests for the clinic booking system (issue #1).

One test per acceptance criterion of issue #1, following the test matrix in
docs/architecture.md (section 8). The suite drives the system exactly the way
the patient web page does (web/app.js): the same endpoints, the same payloads,
the same expectations - entirely in-process via fastapi.testclient.TestClient,
so no network, no database and no container are required.

Scope note (deliberate): this file is the end-to-end *user journey*, not unit
coverage. Granular per-field validation, list ordering and tie-breaking,
idempotent re-cancel, the Location header, UUID version checks, name trimming
and mixed naive/aware sorting are already covered by the backend unit suite
in tests/test_api.py and are intentionally not repeated here.

Conventions (architecture section 5.7, review notes on PR #7 and PR #9):
- timestamps use full ISO 8601 with seconds, e.g. "2025-07-01T10:00:00";
- error assertions check the status code and the *presence* of "detail" only,
  never pydantic's exact message wording, which varies between versions;
- "GET / serves the page" is asserted via the booking-form marker, not just
  the status code (the gap flagged in the review of PR #9).

Criteria of issue #1 covered here, one test each:
- GET /health -> 200 {"status": "ok"}
- full journey: book (201) -> list shows it -> cancel (200) -> list shows it
  as cancelled with the record kept (soft cancel)
- GET / -> 200, serves the patient page from web/ (booking-form marker)
- GET /app.js -> 200
- POST /appointments with missing/invalid fields -> 422
- DELETE /appointments/{id} with an unknown id -> 404
- GET /appointments on a fresh app instance -> 200 []

Fixtures come from tests/conftest.py: `client` (TestClient) plus the autouse
`fresh_store` fixture that clears the in-memory store around every test.
"""
from datetime import datetime

# Full ISO 8601 datetime with seconds - the format used in the API contract
# examples (docs/architecture.md section 4).
APPOINTMENT_TIME = "2025-07-01T10:00:00"

# A well-formed UUID v4 that no test ever books: a realistic "unknown id"
# (e.g. an appointment cancelled from another device long ago).
UNKNOWN_ID = "d4a3b2c1-1234-4abc-9def-aabbccddeeff"


# ---------------------------------------------------------------------------
# Criterion: GET /health -> 200 {"status": "ok"}
# ---------------------------------------------------------------------------


def test_health_probe_reports_service_ok(client):
    """The service answers its liveness probe exactly as the Docker
    HEALTHCHECK, the CI smoke test and the web page rely on it."""
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}


# ---------------------------------------------------------------------------
# Criterion: the full patient journey (book -> list -> cancel -> list)
# ---------------------------------------------------------------------------


def test_full_patient_journey_book_list_cancel(client):
    """The patient's path through the page, end to end:

    open the (empty) schedule -> book -> see the appointment listed ->
    cancel -> see it kept in the list as cancelled (soft cancel).
    """
    # The page loads the current schedule on start-up: empty right now.
    res = client.get("/appointments")
    assert res.status_code == 200
    assert res.json() == []

    # The patient books an appointment (what the form submits).
    res = client.post(
        "/appointments",
        json={"patient_name": "Jane Doe", "appointment_time": APPOINTMENT_TIME},
    )
    assert res.status_code == 201
    created = res.json()
    assert created["id"]  # server-assigned identifier for the cancel step
    assert created["patient_name"] == "Jane Doe"
    assert created["appointment_time"] == APPOINTMENT_TIME  # echoed as sent
    assert created["status"] == "booked"
    assert "created_at" in created  # server-set audit timestamp
    datetime.fromisoformat(created["created_at"])  # valid ISO 8601
    appointment_id = created["id"]

    # The refreshed schedule shows the new appointment.
    res = client.get("/appointments")
    assert res.status_code == 200
    listed = res.json()
    assert len(listed) == 1
    assert listed[0]["id"] == appointment_id
    assert listed[0]["patient_name"] == "Jane Doe"
    assert listed[0]["appointment_time"] == APPOINTMENT_TIME
    assert listed[0]["status"] == "booked"

    # The patient cancels it.
    res = client.delete(f"/appointments/{appointment_id}")
    assert res.status_code == 200
    cancelled = res.json()
    assert cancelled["id"] == appointment_id
    assert cancelled["status"] == "cancelled"

    # Soft cancel: the record is kept and the list shows it as cancelled -
    # the clinic's history is not deleted (architecture section 5.5).
    res = client.get("/appointments")
    assert res.status_code == 200
    listed = res.json()
    assert len(listed) == 1  # still exactly one record: kept, not removed
    assert listed[0]["id"] == appointment_id
    assert listed[0]["patient_name"] == "Jane Doe"
    assert listed[0]["status"] == "cancelled"


# ---------------------------------------------------------------------------
# Criterion: GET / -> 200, serves the patient web page from web/
# ---------------------------------------------------------------------------


def test_root_serves_the_patient_web_page(client):
    """GET / returns 200 with the real booking page from web/, asserted via
    the page's structural markers (architecture sections 6 and 8) - not just
    the status code. This closes the gap flagged in the review of PR #9,
    where only the static mount itself was trusted."""
    res = client.get("/")
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]
    page = res.text
    # the booking form the whole journey starts from
    assert 'id="booking-form"' in page
    # the schedule list the page renders into, and the logic driving it
    assert 'id="appointments"' in page
    assert "app.js" in page


# ---------------------------------------------------------------------------
# Criterion: GET /app.js -> 200
# ---------------------------------------------------------------------------


def test_app_js_is_served(client):
    """The page's logic is reachable at /app.js (architecture section 5.2)."""
    res = client.get("/app.js")
    assert res.status_code == 200
    assert "javascript" in res.headers["content-type"]
    body = res.text
    assert body.strip()  # not an empty file
    assert "appointments" in body  # it is the booking page's logic


# ---------------------------------------------------------------------------
# Criterion: POST /appointments with missing/invalid fields -> 422
# ---------------------------------------------------------------------------


def test_invalid_booking_is_rejected_with_422(client):
    """Invalid submissions are rejected with 422 and never reach the schedule.

    Only the status code and the presence of "detail" are asserted - never
    pydantic's exact wording (architecture section 5.7).
    """
    # blank patient name: whitespace only, the case a form can submit
    res = client.post(
        "/appointments",
        json={"patient_name": "   ", "appointment_time": APPOINTMENT_TIME},
    )
    assert res.status_code == 422
    assert "detail" in res.json()

    # missing required field: no appointment_time at all
    res = client.post("/appointments", json={"patient_name": "Jane Doe"})
    assert res.status_code == 422
    assert "detail" in res.json()

    # rejected bookings must have no side effects on the schedule
    res = client.get("/appointments")
    assert res.status_code == 200
    assert res.json() == []


# ---------------------------------------------------------------------------
# Criterion: DELETE /appointments/{id} with an unknown id -> 404
# ---------------------------------------------------------------------------


def test_cancelling_an_unknown_appointment_returns_404(client):
    """Cancelling an id that was never booked fails cleanly with 404."""
    res = client.delete(f"/appointments/{UNKNOWN_ID}")
    assert res.status_code == 404
    body = res.json()
    assert "detail" in body
    assert body["detail"]  # non-empty, human-readable


# ---------------------------------------------------------------------------
# Criterion: GET /appointments on a fresh app instance -> 200 []
# ---------------------------------------------------------------------------


def test_fresh_schedule_is_empty(client):
    """A fresh instance lists no appointments: 200 with an empty array."""
    res = client.get("/appointments")
    assert res.status_code == 200
    assert res.json() == []
