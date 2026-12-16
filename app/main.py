"""Clinic booking API - v1 (in-memory store).

Implements the API contract of docs/architecture.md (sections 4-5):

- GET    /health                liveness probe      -> 200 {"status": "ok"}
- POST   /appointments          book an appointment  -> 201 | 422   (issue #4)
- GET    /appointments          list the schedule    -> 200         (issue #5)
- DELETE /appointments/{id}     soft-cancel          -> 200 | 404   (issue #2)

Storage (v1, section 4.1) is a module-level dict kept as a module attribute
on purpose so tests can clear it between cases (tests/conftest.py).
"""
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

# web/ lives at the repo root next to the app/ package. Resolve it relative to
# this file so the app works from any working directory (repo root for pytest,
# /app inside the container).
WEB_DIR = Path(__file__).resolve().parent.parent / "web"


class AppointmentCreate(BaseModel):
    """Request body for POST /appointments (section 5.3)."""

    patient_name: str = Field(min_length=1, max_length=200)
    appointment_time: datetime

    @field_validator("patient_name")
    @classmethod
    def name_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("patient_name must not be blank")
        return value


class Appointment(BaseModel):
    """Appointment resource (section 4) - the shape every endpoint returns."""

    id: str
    patient_name: str
    appointment_time: datetime
    status: Literal["booked", "cancelled"]
    created_at: datetime


# In-memory store (v1, section 4.1). Insertion order == creation order.
# Module-level on purpose so tests can clear it between cases.
APPOINTMENTS: dict[str, Appointment] = {}

app = FastAPI(title="Clinic Booking API", version="1.0.0")


@app.get("/health")
def health() -> dict:
    """Liveness probe (section 5.1): never reads or writes the store."""
    return {"status": "ok"}


@app.post("/appointments", status_code=201)
def create_appointment(payload: AppointmentCreate, response: Response) -> Appointment:
    """Book an appointment (issue #4, section 5.3)."""
    appointment = Appointment(
        id=str(uuid.uuid4()),
        patient_name=payload.patient_name,
        appointment_time=payload.appointment_time,
        status="booked",
        created_at=datetime.now(timezone.utc),
    )
    APPOINTMENTS[appointment.id] = appointment
    response.headers["Location"] = f"/appointments/{appointment.id}"
    return appointment


@app.get("/appointments")
def list_appointments() -> list[Appointment]:
    """List all appointments (issue #5, section 5.4), chronological ascending."""

    def sort_key(a: Appointment):
        # Normalise aware datetimes to naive UTC so naive (clinic local) and
        # aware values can be compared safely (Appendix A implementation note).
        t = a.appointment_time
        if t.tzinfo is not None:
            t = t.astimezone(timezone.utc).replace(tzinfo=None)
        return (t, a.created_at)

    # sorted() is stable: equal times keep creation order (section 5.4).
    return sorted(APPOINTMENTS.values(), key=sort_key)


@app.delete("/appointments/{appointment_id}")
def cancel_appointment(appointment_id: str) -> Appointment:
    """Soft-cancel an appointment (issue #2, section 5.5)."""
    appointment = APPOINTMENTS.get(appointment_id)
    if appointment is None:
        raise HTTPException(status_code=404, detail="Appointment not found")
    if appointment.status != "cancelled":  # soft cancel; idempotent re-cancel
        APPOINTMENTS[appointment_id] = appointment.model_copy(
            update={"status": "cancelled"}
        )
    return APPOINTMENTS[appointment_id]


# Static patient page (issue #3). Mounted LAST so the API routes above match
# first. Only mounted when web/ exists: the frontend engineer owns that folder,
# and the app must import cleanly before it lands.
if os.path.isdir(str(WEB_DIR)):
    app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")
