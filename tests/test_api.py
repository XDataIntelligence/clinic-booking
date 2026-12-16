"""Unit tests for the clinic booking API.

Covers the acceptance criteria of:
- issue #4  POST /appointments   (201 create + 422 validation)
- issue #5  GET /appointments    (empty list, populated list, ordering)
- issue #2  DELETE /appointments/{id}  (cancel, 404, idempotent re-cancel)

Runs entirely in-process via fastapi.testclient.TestClient - no network.
"""
import uuid
from datetime import datetime

VALID_PAYLOAD = {
    "patient_name": "Jane Doe",
    "appointment_time": "2025-07-01T10:00:00",
}


def book(client, payload):
    """POST /appointments helper."""
    return client.post("/appointments", json=payload)


# ---------------------------------------------------------------------------
# GET /health
# ---------------------------------------------------------------------------


def test_health(client):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}


# ---------------------------------------------------------------------------
# POST /appointments - issue #4
# ---------------------------------------------------------------------------


def test_create_returns_201_with_full_schema(client):
    res = book(client, VALID_PAYLOAD)
    assert res.status_code == 201
    body = res.json()
    assert set(body) == {
        "id",
        "patient_name",
        "appointment_time",
        "status",
        "created_at",
    }
    assert body["patient_name"] == "Jane Doe"
    assert body["appointment_time"] == "2025-07-01T10:00:00"  # echo guarantee
    assert body["status"] == "booked"
    # server-set created_at is a valid ISO 8601 datetime
    datetime.fromisoformat(body["created_at"])


def test_create_generates_unique_uuid_v4_ids(client):
    res1 = book(client, VALID_PAYLOAD)
    res2 = book(client, VALID_PAYLOAD)
    id1, id2 = res1.json()["id"], res2.json()["id"]
    assert id1 != id2
    for value in (id1, id2):
        parsed = uuid.UUID(value)
        assert parsed.version == 4
        assert str(parsed) == value  # hyphenated canonical form


def test_create_sets_location_header(client):
    res = book(client, VALID_PAYLOAD)
    assert res.headers["Location"] == f"/appointments/{res.json()['id']}"


def test_create_trims_patient_name(client):
    res = book(
        client,
        {"patient_name": "  Jane Doe  ", "appointment_time": "2025-07-01T10:00:00"},
    )
    assert res.status_code == 201
    assert res.json()["patient_name"] == "Jane Doe"


def test_create_missing_patient_name_is_422(client):
    res = book(client, {"appointment_time": "2025-07-01T10:00:00"})
    assert res.status_code == 422
    assert "detail" in res.json()


def test_create_missing_appointment_time_is_422(client):
    res = book(client, {"patient_name": "Jane Doe"})
    assert res.status_code == 422
    assert "detail" in res.json()


def test_create_invalid_datetime_is_422(client):
    res = book(client, {"patient_name": "Jane Doe", "appointment_time": "not-a-date"})
    assert res.status_code == 422
    assert "detail" in res.json()


def test_create_whitespace_only_name_is_422(client):
    res = book(
        client,
        {"patient_name": "   ", "appointment_time": "2025-07-01T10:00:00"},
    )
    assert res.status_code == 422


def test_create_too_long_name_is_422(client):
    res = book(
        client,
        {"patient_name": "x" * 201, "appointment_time": "2025-07-01T10:00:00"},
    )
    assert res.status_code == 422


def test_create_malformed_json_is_422(client):
    res = client.post(
        "/appointments",
        content="{not valid json",
        headers={"Content-Type": "application/json"},
    )
    assert res.status_code == 422


def test_created_appointment_is_retrievable_via_list(client):
    created = book(client, VALID_PAYLOAD).json()
    listed = client.get("/appointments").json()
    assert listed == [created]


# ---------------------------------------------------------------------------
# GET /appointments - issue #5
# ---------------------------------------------------------------------------


def test_list_empty_store_returns_empty_array(client):
    res = client.get("/appointments")
    assert res.status_code == 200
    assert res.json() == []


def test_list_returns_all_fields(client):
    book(client, VALID_PAYLOAD)
    items = client.get("/appointments").json()
    assert len(items) == 1
    assert {"id", "patient_name", "appointment_time", "status"} <= set(items[0])


def test_list_is_chronological(client):
    times = [
        "2025-07-01T10:00:00",
        "2025-06-01T09:00:00",
        "2025-07-01T09:00:00",
    ]
    for t in times:
        res = book(client, {"patient_name": "P", "appointment_time": t})
        assert res.status_code == 201
    listed = client.get("/appointments").json()
    assert [a["appointment_time"] for a in listed] == sorted(times)


def test_list_ties_keep_creation_order(client):
    book(client, {"patient_name": "First", "appointment_time": "2025-07-01T10:00:00"})
    book(client, {"patient_name": "Second", "appointment_time": "2025-07-01T10:00:00"})
    listed = client.get("/appointments").json()
    assert [a["patient_name"] for a in listed] == ["First", "Second"]


def test_list_mixed_naive_and_aware_times_sort_by_utc(client):
    # 12:00+02:00 == 10:00 UTC, so it sorts before the naive 11:00 clinic time.
    book(
        client,
        {"patient_name": "Aware", "appointment_time": "2025-07-01T12:00:00+02:00"},
    )
    book(client, {"patient_name": "Naive", "appointment_time": "2025-07-01T11:00:00"})
    listed = client.get("/appointments").json()
    assert [a["patient_name"] for a in listed] == ["Aware", "Naive"]


# ---------------------------------------------------------------------------
# DELETE /appointments/{id} - issue #2
# ---------------------------------------------------------------------------


def test_cancel_returns_200_with_cancelled_status(client):
    appt = book(client, VALID_PAYLOAD).json()
    res = client.delete(f"/appointments/{appt['id']}")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "cancelled"
    assert body["id"] == appt["id"]
    assert body["patient_name"] == appt["patient_name"]
    assert body["appointment_time"] == appt["appointment_time"]


def test_cancel_unknown_id_returns_404(client):
    res = client.delete("/appointments/00000000-0000-4000-8000-000000000000")
    assert res.status_code == 404
    assert res.json() == {"detail": "Appointment not found"}


def test_cancelled_appointment_still_in_list(client):
    """Soft cancel: the record is kept and still appears in the list."""
    appt = book(client, VALID_PAYLOAD).json()
    client.delete(f"/appointments/{appt['id']}")
    listed = client.get("/appointments").json()
    assert len(listed) == 1
    assert listed[0]["id"] == appt["id"]
    assert listed[0]["status"] == "cancelled"


def test_cancel_is_idempotent_on_already_cancelled(client):
    appt = book(client, VALID_PAYLOAD).json()
    first = client.delete(f"/appointments/{appt['id']}")
    assert first.status_code == 200
    second = client.delete(f"/appointments/{appt['id']}")
    assert second.status_code == 200
    body = second.json()
    assert body["status"] == "cancelled"
    assert body["id"] == appt["id"]
    # unchanged apart from the booked -> cancelled transition
    assert body["patient_name"] == appt["patient_name"]
    assert body["appointment_time"] == appt["appointment_time"]
    # still exactly one record in the store (no duplicate, no hard delete)
    assert len(client.get("/appointments").json()) == 1


# ---------------------------------------------------------------------------
# Full patient journey (mini version of issue #1)
# ---------------------------------------------------------------------------


def test_full_journey_book_list_cancel(client):
    assert client.get("/health").json() == {"status": "ok"}
    created = book(client, VALID_PAYLOAD).json()
    assert client.get("/appointments").json() == [created]
    res = client.delete(f"/appointments/{created['id']}")
    assert res.status_code == 200
    listed = client.get("/appointments").json()
    assert listed[0]["id"] == created["id"]
    assert listed[0]["status"] == "cancelled"
