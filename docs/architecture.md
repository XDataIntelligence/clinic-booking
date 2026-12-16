# Clinic Booking - Architecture & API Contract (v1)

| | |
|---|---|
| Status | Proposed (PR under review) |
| Owner | Architect |
| Audience | Backend, Frontend, QA, DevOps |
| Design input for | #4 create, #5 list, #2 cancel, #3 web page, #6 Docker, #1 acceptance tests |

This document is the **single source of truth** for the system design and the API
contract. The implementation PRs for issues #2, #3, #4, #5 and #6, and the
acceptance tests of #1, must conform to it. If code and this document disagree,
this document wins until it is amended through a pull request.

---

## 1. Purpose & scope

A small clinic needs appointment booking: an API to **create**, **list** and
**cancel** appointments, a **patient web page** to do the same without calling
the clinic, and the whole thing delivered as a **working Docker image**.

In scope for v1:

- REST booking API (create, list, soft-cancel)
- Liveness endpoint `GET /health`
- Patient web page (`web/index.html` + `web/app.js`) served by the API app at `/`
- Test suite in `tests/` (pytest, FastAPI `TestClient`, no network)
- Docker image (Python 3.12, port 8000, `HEALTHCHECK`), built and verified by CI

Out of scope for v1: see section 11 (Non-goals).

### 1.1 App contract compliance checklist

Every item below is a hard constraint inherited from the repo contract; the
design in this document satisfies all of them:

- [x] Python 3.12; FastAPI app object `app` lives in `app/main.py`
- [x] Dependencies declared in `requirements.txt`
- [x] App serves on port 8000; `GET /health` answers `200 {"status": "ok"}`
- [x] Web page lives in `web/` (`index.html`, `app.js`) and is served at `/`
- [x] Tests live in `tests/`, run with `pytest` (FastAPI `TestClient`, no network)
- [x] CI (`ci` check) runs the tests, builds the Dockerfile and checks `/health`
      in the container

---

## 2. System overview & components

One process, one container. The FastAPI app serves both the JSON API and the
static patient page, so the browser talks to a single origin on port 8000 and
no CORS configuration is needed.

```
              Patient (browser)
              +-------------------------------+
              |  web/index.html + web/app.js  |   served by the app at "/"
              +---------------+--------------+
                              |
                              | fetch() - same origin, no CORS
                              | JSON over HTTP: POST / GET / DELETE
                              v
+-------------------------- Docker container (python:3.12-slim) ----------+
|                                                                          |
|    uvicorn (single worker)  ->  app.main:app  [FastAPI, app/main.py]     |
|                                                                          |
|    +---------------------------- FastAPI app -------------------------+  |
|    |                                                              |  |
|    |  Booking API (JSON):                                         |  |
|    |    POST   /appointments        create  -> 201                |  |
|    |    GET    /appointments        list    -> 200                |  |
|    |    DELETE /appointments/{id}   cancel  -> 200 | 404          |  |
|    |                                                              |  |
|    |  Liveness:  GET /health   ->  200 {"status": "ok"}           |  |
|    |  Static:    GET /         ->  web/index.html                 |  |
|    |             GET /app.js   ->  web/app.js                     |  |
|    |                                                              |  |
|    |  Storage (v1):  in-memory dict {id: Appointment}             |  |
|    +--------------------------------------------------------------+  |
|                                                                          |
+--------------------------------------------------------------------------+

  tests/      pytest + FastAPI TestClient against app.main:app - no network
  CI ci.yml   pytest -> docker build -> docker run -p 8000:8000 -> GET /health == 200
  CD cd.yml   release tag -> push ghcr.io/xdataintelligence/clinic-booking:<tag> + :latest
```

Components:

1. **API** - a single FastAPI application in `app/main.py`. It owns the routes,
   the pydantic models and (in v1) the in-memory store. One file on purpose:
   the issues require the endpoints to live in `app/main.py`, and at this size a
   package split adds coordination cost without benefit.
2. **Web UI** - `web/index.html` + `web/app.js`, plain HTML and JavaScript with
   no build step (issue #3). Served by the API app, so page and API share one
   origin and one port.
3. **Storage** - a module-level Python dict `{id: Appointment}` inside the API
   process. Volatile by design in v1; see section 10 for the tradeoff and the
   migration path.
4. **Tests** - `tests/`, pytest with `fastapi.testclient.TestClient`. Everything
   runs in-process, no network, no database.
5. **Container** - `Dockerfile` at the repo root: `python:3.12-slim`, uvicorn on
   port 8000, `HEALTHCHECK` probing `/health`. CI builds it and smoke-tests it.

---

## 3. Technology choices

| Concern | Choice | Why |
|---|---|---|
| Language / runtime | Python 3.12 | Repo contract; CI uses `setup-python` 3.12; matches the base image |
| Web framework | FastAPI | Pydantic validation gives the required `422` behaviour for free; first-class `TestClient`; automatic JSON (de)serialisation; built-in OpenAPI docs |
| ASGI server | uvicorn | Standard FastAPI server; single process in v1 (see below) |
| Test HTTP client | httpx | `fastapi.testclient.TestClient` is built on httpx. CI installs only `pytest` + `requirements.txt`, so **httpx must be listed in requirements.txt** or the tests cannot run |
| Storage (v1) | In-memory dict | Explicitly allowed by issues #4/#5/#2 ("in-memory store is fine"); zero dependencies and zero ops. Tradeoff analysed in section 10 |
| Frontend | Plain HTML + vanilla JS | Issue #3 requires no build step; two files keep it reviewable |
| CORS | None | Page and API are same-origin (both served by the app on port 8000) |

`requirements.txt` (recommended content; DevOps may pin exact versions):

```
fastapi>=0.115,<1.0
uvicorn>=0.30,<1.0
httpx>=0.27,<1.0
```

Notes:

- `pytest` is installed by CI separately (`pip install ... pytest`) and does not
  need to be in `requirements.txt`, though pinning it there later is fine.
- `httpx` is a runtime-listed dependency only because the CI test step needs it;
  it is harmless in the image (small, pure-Python installs alongside FastAPI).

---

## 4. Data model

There is one resource: **Appointment**.

| Field | Type | Constraints | Set by |
|---|---|---|---|
| `id` | string (UUID v4, hyphenated) | Unique, immutable, e.g. `"c1a8f3e2-7b4d-4e6a-9f2b-8d5c1e7a3b9f"` | server, on create |
| `patient_name` | string | 1-200 characters after trimming; whitespace-only rejected | client |
| `appointment_time` | string, ISO 8601 datetime | Must parse as a datetime, e.g. `"2025-07-01T10:00:00"` | client |
| `status` | enum: `"booked"` \| `"cancelled"` | Starts as `"booked"`; only transition in v1 is booked -> cancelled | server |
| `created_at` | string, ISO 8601 datetime (UTC) | Server timestamp of creation | server, on create |

Example appointment (this is also the exact shape returned by every endpoint
that returns appointments):

```json
{
  "id": "c1a8f3e2-7b4d-4e6a-9f2b-8d5c1e7a3b9f",
  "patient_name": "Jane Doe",
  "appointment_time": "2025-07-01T10:00:00",
  "status": "booked",
  "created_at": "2025-06-15T09:12:33.412016+00:00"
}
```

Rules:

- **Time semantics**: a naive ISO 8601 value (no offset) means clinic local
  time and is the expected common case. Values with an explicit UTC offset are
  accepted and echoed back as stored. The API does no timezone conversion in v1.
- **Echo guarantee**: `appointment_time` is returned as the ISO 8601
  representation of the stored value; for the common naive input the response is
  byte-identical to what the client sent.
- **Lifecycle**: `booked -> cancelled` is the only transition. Cancel is a
  **soft cancel**: the record is kept (issue #2) and still appears in the list.
- **Unknown fields** in request bodies are ignored (pydantic default).

### 4.1 Storage (v1)

- A module-level, insertion-ordered dict in `app/main.py`:
  `APPOINTMENTS: dict[str, Appointment] = {}`.
- Insertion order is creation order; the list endpoint sorts chronologically
  (see 5.5), which is stable, so equal times keep creation order.
- Tests reset it between cases (see section 8) - the dict is deliberately kept
  as a module attribute so the fixture can clear it.
- The dict is touched **only** by the three booking handlers, so replacing it
  later with a database is a local change (section 10).

---

## 5. API contract (normative)

### 5.0 Conventions

- Base URL in dev: `http://localhost:8000`. The web page uses relative URLs, so
  it works wherever the container is deployed.
- All API bodies are UTF-8 JSON with `Content-Type: application/json`, except
  the static endpoints (`/`, `/app.js`).
- No authentication in v1.
- Error envelope (FastAPI default): `{"detail": ...}` - see 5.8.
- Unexpected server-side failures surface as `500` with
  `{"detail": "Internal Server Error"}`; clients should treat any non-listed
  status as a generic failure.

### 5.1 `GET /health` - liveness probe

Purpose: the cheapest possible "is the process alive" check. Used by the Docker
`HEALTHCHECK`, the CI smoke test and the CD publish verification. It never reads
or writes the store.

- **Request**: no parameters, no body.
- **Response `200`**:

```json
{"status": "ok"}
```

- **Errors**: none defined. A non-200 here means the container is broken, which
  is exactly what the probe exists to detect.

### 5.2 `GET /` (and `GET /app.js`) - patient web page

- **`GET /`** -> `200`, `Content-Type: text/html`, body is the contents of
  `web/index.html`.
- **`GET /app.js`** -> `200`, `Content-Type: application/javascript`, body is the
  contents of `web/app.js`.
- **Implementation (recommended)**: one `StaticFiles` mount, declared **after**
  all API routes so the API paths match first:

  ```python
  app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")
  ```

  `html=True` makes `/` serve `index.html`. An explicit `FileResponse` route per
  file is an equally conformant alternative (issue #3 allows either); what QA
  will assert is: `GET /` -> 200 with the page content, `GET /app.js` -> 200.
- **Errors**: `404` for static paths that do not exist under `web/`.

### 5.3 `POST /appointments` - book an appointment (issue #4)

- **Request**: `Content-Type: application/json`:

| Field | Required | Type | Validation |
|---|---|---|---|
| `patient_name` | yes | string | 1-200 chars after trim; whitespace-only rejected |
| `appointment_time` | yes | string | must parse as ISO 8601 datetime |

Example request:

```json
{"patient_name": "Jane Doe", "appointment_time": "2025-07-01T10:00:00"}
```

- **Response `201 Created`**: the created appointment (full schema, section 4),
  with `id` (unique UUID v4), `status: "booked"` and server-set `created_at`.
  Response headers include `Location: /appointments/{id}`.

```json
{
  "id": "c1a8f3e2-7b4d-4e6a-9f2b-8d5c1e7a3b9f",
  "patient_name": "Jane Doe",
  "appointment_time": "2025-07-01T10:00:00",
  "status": "booked",
  "created_at": "2025-06-15T09:12:33.412016+00:00"
}
```

- **Response `422 Unprocessable Entity`**: missing required field, blank
  `patient_name`, unparseable `appointment_time`, or a malformed JSON body.
  FastAPI + pydantic produce this automatically; the body shape is in 5.8.
- The created appointment is immediately retrievable via `GET /appointments`.

### 5.4 `GET /appointments` - list the schedule (issue #5)

- **Request**: no parameters in v1 (filtering is a non-goal, section 11).
- **Response `200`**: a JSON array of **all** appointments - booked and
  cancelled - each with the full schema of section 4. Empty store -> `[]`.
- **Ordering**: chronological by `appointment_time` ascending; ties keep
  creation order. (Implementation note: normalise aware datetimes to UTC before
  comparing so naive and aware values never collide - see Appendix A.)

Example response:

```json
[
  {
    "id": "c1a8f3e2-7b4d-4e6a-9f2b-8d5c1e7a3b9f",
    "patient_name": "Jane Doe",
    "appointment_time": "2025-07-01T10:00:00",
    "status": "booked",
    "created_at": "2025-06-15T09:12:33.412016+00:00"
  },
  {
    "id": "3f6d9a1c-2e8b-4c7d-a5f0-1b9e8c7d6a2e",
    "patient_name": "John Smith",
    "appointment_time": "2025-07-01T11:30:00",
    "status": "cancelled",
    "created_at": "2025-06-15T09:15:02.770001+00:00"
  }
]
```

- **Errors**: none expected; a healthy app always answers `200` (with `[]` when
  the store is empty).

### 5.5 `DELETE /appointments/{appointment_id}` - cancel (issue #2)

- **Request**: path parameter `appointment_id` (string, the `id` returned by
  `POST /appointments`). No body.
- **Response `200`**: the updated appointment with `status: "cancelled"`.
  This is a **soft cancel**: the record stays in the store and in the list.
- **Idempotency (design decision)**: cancelling an already-cancelled appointment
  returns `200` with the unchanged record. Issue #2 allows `200` or `409`; `200`
  is chosen so the web page needs no special-case branch. This behaviour is
  covered by a test.
- **Response `404`**: unknown `appointment_id`:

```json
{"detail": "Appointment not found"}
```

### 5.6 Status code summary

| Method & path | Success | Client errors | Notes |
|---|---|---|---|
| `GET /health` | `200` | - | liveness probe; never touches the store |
| `GET /` | `200` | `404` if asset missing | HTML page from `web/` |
| `GET /app.js` | `200` | `404` | JS from `web/` (served by the static mount) |
| `POST /appointments` | `201` | `422` | sets `Location` header |
| `GET /appointments` | `200` | - | always an array, `[]` when empty |
| `DELETE /appointments/{id}` | `200` | `404` | soft cancel; idempotent on already-cancelled |

### 5.7 Error format

All errors use FastAPI's envelope `{"detail": ...}`.

**`422` validation errors** - `detail` is an array of pydantic error objects.
Missing field:

```json
{
  "detail": [
    {
      "type": "missing",
      "loc": ["body", "patient_name"],
      "msg": "Field required",
      "input": {"appointment_time": "2025-07-01T10:00:00"},
      "url": "https://errors.pydantic.dev/2.x/v/missing"
    }
  ]
}
```

Invalid datetime (exact `type`/`msg` strings vary by pydantic version):

```json
{
  "detail": [
    {
      "type": "datetime_parsing",
      "loc": ["body", "appointment_time"],
      "msg": "Input should be a valid datetime, ...",
      "input": "not-a-date",
      "url": "https://errors.pydantic.dev/2.x/v/datetime_parsing"
    }
  ]
}
```

**`404`** - `detail` is a human-readable string:

```json
{"detail": "Appointment not found"}
```

**Client guidance (frontend and QA)**: assert on the status code and the
presence of `detail`; do not depend on exact pydantic message text. The web page
shows its own readable message on `422` / `404` rather than echoing `detail`.

---

## 6. Web page <-> API interaction

The page is served by the API app, so every call is same-origin with relative
URLs - no CORS, no hardcoded host, works on port 8000 wherever it is deployed.

`web/index.html` (sketch - the required structure, not pixel-exact markup):

```html
<form id="booking-form">
  <input id="patient-name" type="text" placeholder="Patient name" required />
  <input id="appointment-time" type="datetime-local" required />
  <button type="submit">Book</button>
</form>
<p id="error" hidden></p>
<ul id="appointments"></ul>
<script src="/app.js"></script>
```

`web/app.js` (sketch of the three fetch flows):

```js
// Plain JS, no build step. Same origin as the API (port 8000).

async function loadAppointments() {
  const res = await fetch('/appointments');          // GET /appointments
  const appointments = await res.json();             // 200 -> array (maybe [])
  renderAppointments(appointments);
}

async function bookAppointment(event) {
  event.preventDefault();
  const res = await fetch('/appointments', {         // POST /appointments
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      patient_name: document.getElementById('patient-name').value,
      appointment_time: document.getElementById('appointment-time').value,
    }),
  });
  if (res.status === 201) {
    hideError();
    document.getElementById('booking-form').reset();
    await loadAppointments();                         // show the new booking
  } else if (res.status === 422) {
    showError('Booking failed: please check the patient name and date/time.');
  } else {
    showError('Booking failed: unexpected server error.');
  }
}

async function cancelAppointment(id) {
  const res = await fetch(`/appointments/${id}`, { method: 'DELETE' });
  if (res.status === 200) {
    await loadAppointments();                       // list now shows "cancelled"
  } else if (res.status === 404) {
    showError('This appointment no longer exists.');
    await loadAppointments();
  }
}

document.addEventListener('DOMContentLoaded', loadAppointments);
document.getElementById('booking-form').addEventListener('submit', bookAppointment);
```

Rendering rules:

- Each list item shows `patient_name`, `appointment_time` (formatted for
  humans) and `status`.
- The **Cancel** button is rendered only when `status === "booked"`; clicking it
  calls `cancelAppointment(id)`.
- Cancelled appointments stay visible with their status - the list is the
  clinic's history, matching the soft-cancel semantics.

Two details worth knowing:

- `<input type="datetime-local">` yields values like `"2025-07-01T10:00"`.
  That is valid ISO 8601 and pydantic accepts it, so no client-side
  transformation is needed.
- Styles are inlined in `index.html` so the page stays exactly two files
  (`index.html`, `app.js`), as issue #3 specifies.

Full patient journey (what the acceptance test of #1 exercises end to end):

```
 web/app.js                     FastAPI (app/main.py)           in-memory store
    |                                  |                              |
    | POST /appointments                |                              |
    | {patient_name, appointment_time}  |  id = uuid4()                |
    |--------------------------------->|  status = "booked"            |
    |                                  |----------------------------->|
    | 201 Created {appointment}        |                              |
    |<---------------------------------|                              |
    |                                  |                              |
    | GET /appointments                |                              |
    |--------------------------------->|  read all, chronological     |
    | 200 OK [ {...} ]                 |----------------------------->|
    |<---------------------------------|                              |
    |                                  |                              |
    | DELETE /appointments/{id}        |  status -> "cancelled"       |
    |--------------------------------->|  (record kept: soft cancel)  |
    | 200 OK {appointment}             |----------------------------->|
    |<---------------------------------|                              |
```

---

## 7. Repository layout

```
clinic-booking/
|-- app/
|   |-- __init__.py          # empty; makes "app" an importable package
|   `-- main.py              # FastAPI `app`: models, routes, in-memory store
|-- web/
|   |-- index.html           # patient page: form + schedule list (inline CSS)
|   `-- app.js               # fetch() logic, no build step
|-- tests/
|   |-- conftest.py          # fixtures: fresh store + TestClient
|   |-- test_health.py       # GET /health
|   |-- test_create.py       # POST /appointments: 201 + 422 cases
|   |-- test_list.py         # GET /appointments: empty + populated
|   |-- test_cancel.py       # DELETE: cancel, 404, already-cancelled
|   |-- test_web.py          # GET / serves the page
|   `-- test_journey.py      # full patient journey (issue #1)
|-- docs/
|   `-- architecture.md      # this document
|-- .github/workflows/
|   |-- ci.yml               # tests + docker build + container health check
|   `-- cd.yml               # release: push image to ghcr.io
|-- Dockerfile              # repo root (issue #6)
|-- requirements.txt
`-- README.md
```

Ownership by issue:

| Issue | Owns | Files |
|---|---|---|
| #4 | create endpoint | `app/main.py` (POST), `tests/test_create.py` |
| #5 | list endpoint | `app/main.py` (GET), `tests/test_list.py` |
| #2 | cancel endpoint | `app/main.py` (DELETE), `tests/test_cancel.py` |
| #3 | patient page | `web/index.html`, `web/app.js`, static serving in `app/main.py`, `tests/test_web.py` |
| #6 | container | `Dockerfile`, `requirements.txt` |
| #1 | acceptance tests | `tests/` suite, especially `tests/test_journey.py` |

---

## 8. Testing strategy

- **Runner**: `pytest`, executed from the repository root (so `app` and `web`
  resolve). CI already does this.
- **Client**: `fastapi.testclient.TestClient` - in-process, no network, no
  database, no container needed.
- **Isolation**: the store is a module attribute, so an autouse fixture clears
  it around every test. Without this, tests would leak appointments into each
  other and "fresh app returns `[]`" (issue #1) would be flaky.

`tests/conftest.py` (reference sketch):

```python
import pytest
from fastapi.testclient import TestClient

from app import main


@pytest.fixture(autouse=True)
def fresh_store():
    """Every test starts with an empty in-memory store."""
    main.APPOINTMENTS.clear()
    yield
    main.APPOINTMENTS.clear()


@pytest.fixture()
def client():
    return TestClient(main.app)
```

Test matrix (maps every acceptance criterion of the issues to a test):

| File | Issue(s) | Required cases |
|---|---|---|
| `test_health.py` | #4, #1 | `GET /health` -> `200` with `{"status": "ok"}` |
| `test_create.py` | #4 | valid POST -> `201`; response has unique `id`, `status == "booked"`, echoes `patient_name` / `appointment_time`; missing `patient_name` -> `422`; missing `appointment_time` -> `422`; invalid datetime string -> `422`; whitespace-only name -> `422`; two POSTs -> different `id`s |
| `test_list.py` | #5 | fresh store -> `200` `[]`; after a POST the appointment appears with `id`, `patient_name`, `appointment_time`, `status`; ordering is chronological |
| `test_cancel.py` | #2 | cancel a booked appointment -> `200` with `status == "cancelled"`; unknown id -> `404`; cancel an already-cancelled appointment -> `200` unchanged; cancelled appointment still present in the list |
| `test_web.py` | #3 | `GET /` -> `200` and body contains the form marker (e.g. `id="booking-form"`); `GET /app.js` -> `200` |
| `test_journey.py` | #1 | health check -> book (`201`) -> list contains the appointment -> cancel (`200`) -> list shows it with `status: "cancelled"`; plus the `422` and `404` negative paths |

---

## 9. Deployment & operations

### 9.1 Container layout

```
/ (image workdir: /app)
|-- app/            # FastAPI package (main.py)
`-- web/            # static patient page (index.html, app.js)
```

- **Base image**: `python:3.12-slim` (matches the Python 3.12 contract).
- **Port**: `EXPOSE 8000`; uvicorn binds `0.0.0.0:8000`.
- **Process model**: exactly **one** uvicorn worker. The v1 store is process
  memory, so multiple workers would each see a different clinic schedule.
- **User**: non-root system user.
- **Layers**: `requirements.txt` is copied and installed before `app/` and `web/`
  so dependency installs stay cached across code-only changes.

### 9.2 Dockerfile (recommended content for issue #6)

```dockerfile
FROM python:3.12-slim

WORKDIR /app

# Dependencies first (cached layer)
COPY requirements.txt ./
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

# Application code
COPY app/ ./app/
COPY web/ ./web/

# Run as an unprivileged user
RUN useradd --system --no-create-home clinic
USER clinic

EXPOSE 8000

# python:3.12-slim ships no curl/wget -> probe with the stdlib instead.
# urlopen raises on any non-2xx, which fails the check with a non-zero exit.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')" || exit 1

# Single worker on purpose: the v1 store is in-process memory (section 10)
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

### 9.3 Running and verifying

```bash
docker build -t clinic-booking .
docker run --rm -p 8000:8000 clinic-booking
curl -i http://localhost:8000/health    # -> 200 {"status": "ok"}
# patient page: http://localhost:8000/
```

### 9.4 CI / CD (workflows already in the repo)

- **`ci` check** (`.github/workflows/ci.yml`, runs on every PR and push):
  1. `setup-python` 3.12, install `pytest` + `requirements.txt`
  2. `pytest -q` (skipped with a notice until `tests/` lands)
  3. `docker build -t app:ci .` (skipped until the `Dockerfile` lands)
  4. `docker run -p 8000:8000`, poll `GET /health` until it answers `200`
- **Release** (`.github/workflows/cd.yml`, on a published release):
  build and push `ghcr.io/xdataintelligence/clinic-booking:<tag>` and `:latest`,
  then run the published image and verify `/health` again.
- **Release artifact**: a git tag (`vX.Y.Z`) plus the GHCR images produced by CD.
  The first tag should be cut only after issues #2-#6 and #1 are merged and green.

---

## 10. Storage tradeoff & the path to a database

**Why in-memory for v1**: the issues explicitly allow it ("in-memory store is
fine", #4), it needs zero extra dependencies and zero operational surface, and
it is the fastest path to a working image. For a single small clinic with one
instance the write volume is trivial.

**Accepted costs (v1)**:

- Data is **lost on restart** - a container recreate or redeploy wipes the
  schedule. This is accepted v1 scope per the issues; the clinic schedule remains
  visible on the page while the instance lives.
- **One process only**: `--workers 1` and no horizontal scaling, because replicas
  would not share memory.
- No querying beyond "list everything".

**Mitigations already in the design**: the store is touched only by the three
booking handlers; the CMD pins a single worker; tests reset the store per case.

**Trigger points to move to a database**: bookings must survive redeploys;
more than one replica or worker is needed; audit/history requirements appear;
concurrent write conflicts start to matter.

**Migration path (each step keeps the API contract unchanged)**:

1. **Now (v1)**: `APPOINTMENTS: dict[str, Appointment]` in `app/main.py`, touched
   only by the create/list/cancel handlers.
2. **Extract**: move the dict behind `app/store.py` with three functions -
   `create_appointment()`, `list_appointments()`, `cancel_appointment()` - and
   have the handlers call only those. No endpoint changes.
3. **SQLite** (stdlib `sqlite3` or SQLAlchemy): a database file on a mounted
   volume survives restarts with zero external services. Pydantic models stay
   the API schema; tests point the store at `tmp_path`.
4. **PostgreSQL** + SQLAlchemy + Alembic migrations when multiple instances are
   needed: inject the store via FastAPI `Depends`. The web page and all endpoint
   contracts stay untouched - the frontend never learns a database exists.

---

## 11. Non-goals for v1 (explicit)

Deliberately out of scope so the pilot stays small (revisit after v1 ships):

- Authentication / multi-tenancy (any patient can cancel any appointment)
- Double-booking prevention / slot conflict detection
- Timezone business rules (naive input is clinic local time; no conversion)
- Filtering, pagination or query parameters on `GET /appointments`
- `GET /appointments/{id}` (single-resource fetch)
- Persistence (see section 10)
- Notifications / reminders
- Multi-worker or multi-replica deployment
- OpenAPI customisation (the generated docs are fine as-is)

---

## 12. Decision log

| # | Decision | Rationale | Alternative rejected |
|---|---|---|---|
| D1 | UUID v4 string ids | No coordination needed, safe when a real database arrives, not enumerable | Integer counter (leaks volume, needs shared state across workers) |
| D2 | Soft cancel | Required by #2; keeps schedule history visible on the page | Hard delete loses the record |
| D3 | `DELETE` on already-cancelled -> `200` unchanged | Idempotent; the web page needs no extra branch; #2 allows it | `409` adds a client case for no benefit |
| D4 | In-memory dict for v1 | Allowed by the issues, zero ops; migration path defined (section 10) | SQLite now (deferred - adds surface before the pilot needs it) |
| D5 | List ordered chronologically | #5 wants "the clinic's schedule at a glance" | Insertion order is less useful to staff |
| D6 | `StaticFiles(html=True)` mounted at `/` | One line serves `index.html`, `app.js` and any future asset | Explicit `FileResponse` routes (allowed alternative) |
| D7 | Single uvicorn worker | Process memory is not shared across workers | Multi-worker requires shared storage first (section 10) |
| D8 | `httpx` in `requirements.txt` | `TestClient` needs it and CI installs only `pytest` + `requirements.txt` | A separate test-requirements file CI does not install |
| D9 | Everything in `app/main.py` | Issues require endpoints there; at this size a split adds coordination cost | Package split (revisit with the database, section 10) |
| D10 | `created_at` server timestamp | Cheap audit field, gives deterministic tie-breaking for list order | Omit (loses ordering tiebreak and audit) |

---

## Appendix A - reference sketch of `app/main.py`

Non-normative: the contract in sections 4-5 is what counts. This sketch is a
complete, working implementation of that contract, provided so the backend
engineer and QA share the same picture of the intended code.

```python
"""Clinic booking API - v1 (in-memory store)."""
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

# Resolve web/ relative to this file so the app works from any working directory
# (repo root for pytest, /app inside the container).
WEB_DIR = Path(__file__).resolve().parent.parent / "web"


class AppointmentCreate(BaseModel):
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
    id: str
    patient_name: str
    appointment_time: datetime
    status: Literal["booked", "cancelled"]
    created_at: datetime


# In-memory store (v1). Insertion order == creation order. Module-level on
# purpose so tests can clear it between cases (see tests/conftest.py).
APPOINTMENTS: dict[str, Appointment] = {}

app = FastAPI(title="Clinic Booking API", version="1.0.0")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/appointments", status_code=201)
def create_appointment(payload: AppointmentCreate, response: Response) -> Appointment:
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
    def sort_key(a: Appointment):
        t = a.appointment_time
        if t.tzinfo is not None:  # normalise aware -> naive UTC so mixed
            t = t.astimezone(timezone.utc).replace(tzinfo=None)  # inputs compare
        return (t, a.created_at)

    # sorted() is stable: equal times keep creation order
    return sorted(APPOINTMENTS.values(), key=sort_key)


@app.delete("/appointments/{appointment_id}")
def cancel_appointment(appointment_id: str) -> Appointment:
    appointment = APPOINTMENTS.get(appointment_id)
    if appointment is None:
        raise HTTPException(status_code=404, detail="Appointment not found")
    if appointment.status != "cancelled":  # soft cancel; idempotent
        APPOINTMENTS[appointment_id] = appointment.model_copy(
            update={"status": "cancelled"}
        )
    return APPOINTMENTS[appointment_id]


# Static patient page. Mounted LAST so the API routes above match first.
app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")
```

---

*Document version 1.0 - initial design by the Architect. Amend via pull request.*
