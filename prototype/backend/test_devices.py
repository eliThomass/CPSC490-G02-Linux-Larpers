from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from db import get_session
from main import app
from models import Base, DetectedDevice, Observation, ScanSession, Scanner

# Tests for the /devices endpoint (#139).
# Each detected device is listed with its most recent observation.


@pytest.fixture
def session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


@pytest.fixture
def client(session):
    app.dependency_overrides[get_session] = lambda: session
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def ids(session):
    scanner = Scanner(name="node-1", hardware_model="ESP32", firmware_version="0.1.0")
    scan_session = ScanSession(name="test", started_at=datetime.now(UTC))
    session.add_all([scanner, scan_session])
    session.commit()
    return {"scanner_id": scanner.scanner_id, "session_id": scan_session.session_id}


def add_device(session, display_name=None):
    device = DetectedDevice(display_name=display_name)
    session.add(device)
    session.commit()
    return device


def add_observation(session, ids, device, captured_at, protocol="wifi", rssi_dbm=None, signal_percent=None):
    session.add(Observation(
        **ids,
        device_id=device.device_id,
        captured_at=captured_at,
        protocol=protocol,
        rssi_dbm=rssi_dbm,
        signal_percent=signal_percent,
    ))
    session.commit()


def test_no_devices_returns_empty_list(client):
    response = client.get("/devices")
    assert response.status_code == 200
    assert response.json() == []


def test_device_is_listed_with_its_most_recent_observation(client, session, ids):
    device = add_device(session, "Camera A")
    add_observation(session, ids, device, datetime(2026, 11, 30, 12, 0, tzinfo=UTC),
                    protocol="wifi", rssi_dbm=-70, signal_percent=40)
    add_observation(session, ids, device, datetime(2026, 11, 30, 12, 5, tzinfo=UTC),
                    protocol="bluetooth", rssi_dbm=-55, signal_percent=None)

    devices = client.get("/devices").json()

    assert len(devices) == 1
    assert devices[0]["device_id"] == str(device.device_id)
    assert devices[0]["display_name"] == "Camera A"
    last = devices[0]["last_observation"]
    assert last["captured_at"].startswith("2026-11-30T12:05:00")
    assert last["protocol"] == "bluetooth"
    assert last["rssi_dbm"] == -55
    assert last["signal_percent"] is None


def test_device_without_observations_has_null_last_observation(client, session):
    device = add_device(session)

    devices = client.get("/devices").json()

    assert devices == [{
        "device_id": str(device.device_id),
        "display_name": None,
        "last_observation": None,
    }]


def test_devices_are_sorted_newest_first_with_unseen_devices_last(client, session, ids):
    add_device(session, "Unseen")
    older = add_device(session, "Older")
    newer = add_device(session, "Newer")
    add_observation(session, ids, older, datetime(2026, 11, 30, 9, 0, tzinfo=UTC))
    add_observation(session, ids, newer, datetime(2026, 11, 30, 10, 0, tzinfo=UTC))

    names = [d["display_name"] for d in client.get("/devices").json()]

    assert names == ["Newer", "Older", "Unseen"]
