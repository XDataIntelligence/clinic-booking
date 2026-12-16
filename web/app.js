/*
 * Clinic booking — patient page logic (issue #3).
 *
 * Plain JavaScript: no frameworks, no build step. The page is served by the
 * same FastAPI app as the API (docs/architecture.md §6), so every request
 * below uses a same-origin relative URL — no CORS, no hardcoded host, and
 * it works on port 8000 wherever the container is deployed.
 *
 * Endpoints used (docs/architecture.md §5):
 *   GET    /appointments      list the schedule     -> 200
 *   POST   /appointments      book an appointment   -> 201 | 422
 *   DELETE /appointments/{id}  cancel (soft cancel)  -> 200 | 404
 */
'use strict';

/* ------------------------------------------------------------------ */
/* Helpers                                                            */
/* ------------------------------------------------------------------ */

function showError(message) {
  const error = document.getElementById('error');
  // textContent only: data coming from the API is never rendered as HTML.
  error.textContent = message;
  error.hidden = false;
}

function hideError() {
  const error = document.getElementById('error');
  error.textContent = '';
  error.hidden = true;
}

/**
 * Format an ISO 8601 appointment_time for humans,
 * e.g. "2025-07-01T10:00:00" -> "Jul 1, 2025, 10:00".
 *
 * The stored value is displayed as-is (clinic local time, §4): no timezone
 * conversion, so the patient sees exactly the time that was booked. Falls
 * back to the raw string if it does not look like an ISO 8601 datetime.
 */
function formatAppointmentTime(value) {
  const match = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/.exec(value);
  if (!match) {
    return value;
  }
  const months = [
    'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
    'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec',
  ];
  const day = Number(match[3]);
  const month = months[Number(match[2]) - 1];
  const year = Number(match[1]);
  return `${month} ${day}, ${year}, ${match[4]}:${match[5]}`;
}

/* ------------------------------------------------------------------ */
/* Rendering                                                          */
/* ------------------------------------------------------------------ */

function renderAppointments(appointments) {
  const list = document.getElementById('appointments');
  list.textContent = ''; // clear the current items

  if (!Array.isArray(appointments) || appointments.length === 0) {
    const empty = document.createElement('li');
    empty.className = 'empty';
    empty.textContent = 'No appointments yet — book your first one above.';
    list.appendChild(empty);
    return;
  }

  for (const appointment of appointments) {
    list.appendChild(renderAppointment(appointment));
  }
}

function renderAppointment(appointment) {
  const item = document.createElement('li');
  item.className = 'appointment';

  const details = document.createElement('div');
  details.className = 'appointment-details';

  const name = document.createElement('strong');
  name.textContent = appointment.patient_name;
  details.appendChild(name);

  const time = document.createElement('span');
  time.className = 'appointment-time';
  time.textContent = formatAppointmentTime(appointment.appointment_time);
  details.appendChild(time);

  item.appendChild(details);

  const status = document.createElement('span');
  status.className = `status ${appointment.status}`;
  status.textContent = appointment.status;
  item.appendChild(status);

  // The Cancel button is rendered only for active appointments (§6).
  // Cancelled appointments stay visible as history (soft cancel, §5.5).
  if (appointment.status === 'booked') {
    const cancelButton = document.createElement('button');
    cancelButton.type = 'button';
    cancelButton.className = 'cancel-button';
    cancelButton.textContent = 'Cancel';
    cancelButton.addEventListener('click', () => {
      cancelAppointment(appointment.id, cancelButton);
    });
    item.appendChild(cancelButton);
  }

  return item;
}

/* ------------------------------------------------------------------ */
/* API calls — relative URLs, same origin (§6)                        */
/* ------------------------------------------------------------------ */

async function loadAppointments() {
  try {
    const response = await fetch('/appointments');
    if (!response.ok) {
      showError('Could not load the schedule — please try again in a moment.');
      return;
    }
    renderAppointments(await response.json());
  } catch (error) {
    // fetch() rejects when the server cannot be reached at all.
    showError('Could not reach the server — is the app running on port 8000?');
  }
}

async function bookAppointment(event) {
  event.preventDefault();
  const form = document.getElementById('booking-form');
  const bookButton = document.getElementById('book-button');

  const payload = {
    patient_name: document.getElementById('patient-name').value,
    // datetime-local values like "2025-07-01T10:00" are valid ISO 8601
    // as-is (§6) — no client-side transformation is needed.
    appointment_time: document.getElementById('appointment-time').value,
  };

  bookButton.disabled = true; // guard against double submits
  try {
    const response = await fetch('/appointments', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });

    if (response.status === 201) {
      hideError();
      form.reset();
      await loadAppointments(); // refresh so the new booking is visible
    } else if (response.status === 422) {
      // Validation failed (e.g. blank patient name, invalid date/time).
      // Show a readable message instead of echoing pydantic's detail (§5.7).
      showError('Booking failed: please check the patient name and date/time.');
    } else {
      showError('Booking failed: unexpected server error.');
    }
  } catch (error) {
    showError('Booking failed: could not reach the server.');
  } finally {
    bookButton.disabled = false;
  }
}

async function cancelAppointment(id, button) {
  if (button) {
    button.disabled = true; // guard against double clicks
  }
  try {
    const response = await fetch(`/appointments/${encodeURIComponent(id)}`, {
      method: 'DELETE',
    });

    if (response.status === 200) {
      hideError();
      await loadAppointments(); // the list now shows the appointment as cancelled
    } else if (response.status === 404) {
      showError('This appointment no longer exists.');
      await loadAppointments();
    } else {
      showError('Cancel failed: unexpected server error.');
    }
  } catch (error) {
    showError('Cancel failed: could not reach the server.');
  } finally {
    if (button) {
      button.disabled = false;
    }
  }
}

/* ------------------------------------------------------------------ */
/* Wire-up                                                            */
/* ------------------------------------------------------------------ */

function init() {
  document
    .getElementById('booking-form')
    .addEventListener('submit', bookAppointment);
  loadAppointments(); // show the current schedule as soon as the page opens
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', init);
} else {
  init(); // the script sits at the end of <body>: the DOM is already parsed
}
