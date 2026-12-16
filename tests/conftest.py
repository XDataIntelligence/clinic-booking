"""Shared fixtures for the clinic booking tests (architecture section 8).

Isolation: the in-memory store is a module attribute, so an autouse fixture
clears it around every test - without this, appointments would leak between
cases and "fresh app returns []" would be flaky.
"""
import sys
from pathlib import Path

# Make the repository root importable regardless of how pytest is invoked
# (CI runs `pytest -q` from the root; this guarantees `from app import main`
# resolves even if pytest's sys.path insertion rules differ).
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest
from fastapi.testclient import TestClient

from app import main


@pytest.fixture(autouse=True)
def fresh_store():
    """Every test starts (and ends) with an empty in-memory store."""
    main.APPOINTMENTS.clear()
    yield
    main.APPOINTMENTS.clear()


@pytest.fixture()
def client():
    """In-process HTTP client - no network, no database, no container."""
    return TestClient(main.app)
