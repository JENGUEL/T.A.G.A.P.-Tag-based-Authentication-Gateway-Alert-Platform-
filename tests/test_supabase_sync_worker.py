import json
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from io import BytesIO
from urllib.error import HTTPError, URLError

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from config import settings
from models import Base, SyncOutbox
from services.supabase_sync_worker import SupabaseSyncWorker


@contextmanager
def _session_context(engine):
    with Session(engine) as db:
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise


def _create_outbox_row(engine, event_id="e4debf5e-2bcf-448e-98b7-7e3141eaa319"):
    with Session(engine) as db:
        db.add(
            SyncOutbox(
                event_id=event_id,
                entity_type="schools",
                source_record_id="1",
                operation="upsert",
                payload_json='{"id":1,"name":"Test"}',
                occurred_at=datetime.now(timezone.utc),
                next_attempt_at=datetime.now(timezone.utc) - timedelta(seconds=1),
            )
        )
        db.commit()
    return event_id


def _configure_sync(monkeypatch):
    monkeypatch.setattr(settings, "SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setattr(settings, "SUPABASE_ANON_KEY", "public-key")
    monkeypatch.setattr(settings, "TAGAP_DEVICE_UID", "TAGAP-ROOM-01")
    monkeypatch.setattr(settings, "TAGAP_DEVICE_TOKEN", "a" * 64)


def test_sync_worker_removes_only_acknowledged_outbox_rows(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    event_id = _create_outbox_row(engine)
    monkeypatch.setattr("services.supabase_sync_worker.get_db", lambda: _session_context(engine))
    _configure_sync(monkeypatch)
    captured = {}

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return json.dumps({
                "acknowledged_event_ids": [event_id],
                "management_viewing": False,
            }).encode()

    def sender(request, timeout):
        captured["url"] = request.full_url
        captured["headers"] = request.headers
        captured["body"] = json.loads(request.data.decode())
        captured["timeout"] = timeout
        return Response()

    worker = SupabaseSyncWorker(request_sender=sender)
    assert worker._sync_once() is False

    with Session(engine) as db:
        assert db.scalar(select_count()) == 0

    assert captured["url"] == "https://example.supabase.co/functions/v1/tagap-sync"
    assert captured["headers"]["Authorization"] == f"Bearer {'a' * 64}"
    assert captured["body"]["heartbeat"]["pending_sync_count"] == 1
    assert captured["body"]["heartbeat"]["local_database_connected"] is True
    assert captured["body"]["records"][0]["event_id"] == event_id
    assert worker._management_viewing is False
    engine.dispose()


def test_sync_worker_keeps_records_queued_after_network_failure(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    event_id = _create_outbox_row(engine)
    monkeypatch.setattr("services.supabase_sync_worker.get_db", lambda: _session_context(engine))
    _configure_sync(monkeypatch)

    def failing_sender(_request, timeout):
        raise URLError("offline")

    worker = SupabaseSyncWorker(request_sender=failing_sender)
    with pytest.raises(RuntimeError, match="Could not reach"):
        worker._sync_once()

    with Session(engine) as db:
        row = db.get(SyncOutbox, event_id)
        assert row is not None
        assert row.attempts == 1
        assert "Network request failed" in row.last_error
        assert row.next_attempt_at > datetime.now(timezone.utc).replace(tzinfo=None)
    engine.dispose()


def test_sync_worker_surfaces_server_error_without_dropping_records(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    event_id = _create_outbox_row(engine)
    monkeypatch.setattr("services.supabase_sync_worker.get_db", lambda: _session_context(engine))
    _configure_sync(monkeypatch)

    def failing_sender(request, timeout):
        raise HTTPError(
            request.full_url,
            503,
            "Service Unavailable",
            {},
            BytesIO(b'{"error":"Unable to update device status."}'),
        )

    worker = SupabaseSyncWorker(request_sender=failing_sender)
    with pytest.raises(RuntimeError, match="Unable to update device status"):
        worker._sync_once()

    with Session(engine) as db:
        row = db.get(SyncOutbox, event_id)
        assert row is not None
        assert row.attempts == 1
        assert "Unable to update device status" in row.last_error
    engine.dispose()


def test_enrollment_check_sends_device_metadata_and_returns_status(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    monkeypatch.setattr("services.supabase_sync_worker.get_db", lambda: _session_context(engine))
    _configure_sync(monkeypatch)
    captured = {}

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return b'{"status":"pending"}'

    def sender(request, timeout):
        captured["url"] = request.full_url
        captured["headers"] = request.headers
        captured["body"] = json.loads(request.data.decode())
        captured["timeout"] = timeout
        return Response()

    worker = SupabaseSyncWorker(request_sender=sender)
    assert worker._check_enrollment() == "pending"

    assert captured["url"] == "https://example.supabase.co/functions/v1/tagap-enroll"
    assert captured["headers"]["Authorization"] == f"Bearer {'a' * 64}"
    assert captured["headers"]["X-device-uid"] == "TAGAP-ROOM-01"
    assert captured["body"] == {
        "display_name": "TAGAP Kiosk -ROOM-01",
        "room_name": "",
        "app_version": settings.VERSION,
    }
    engine.dispose()


def test_sync_worker_does_not_queue_or_send_data_until_approved(monkeypatch):
    class StopAfterWait:
        stopped = False

        def is_set(self):
            return self.stopped

        def wait(self, _timeout):
            self.stopped = True
            return True

    worker = SupabaseSyncWorker()
    worker._stop_event = StopAfterWait()
    monkeypatch.setattr(worker, "_check_enrollment", lambda: "pending")
    monkeypatch.setattr(
        "services.supabase_sync_worker.enqueue_initial_snapshot",
        lambda: pytest.fail("Pending devices must not queue or upload the initial snapshot."),
    )
    monkeypatch.setattr(
        worker,
        "_sync_once",
        lambda: pytest.fail("Pending devices must not send outbox records."),
    )

    worker._run()


def test_sync_worker_acknowledges_commands_and_restarts_only_after_server_ack(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    monkeypatch.setattr("services.supabase_sync_worker.get_db", lambda: _session_context(engine))
    _configure_sync(monkeypatch)
    command_id = "25b3c426-f159-4b6a-9a20-21ad5a79ab58"
    responses = [
        {
            "acknowledged_event_ids": [],
            "acknowledged_commands": [],
            "management_viewing": True,
            "commands": [
                {
                    "id": command_id,
                    "command_type": "restart_app",
                    "payload": {},
                }
            ],
        },
        {
            "acknowledged_event_ids": [],
            "acknowledged_commands": [command_id],
            "management_viewing": False,
            "commands": [],
        },
    ]
    captured_requests = []

    class Response:
        status = 200

        def __init__(self, body):
            self.body = body

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return json.dumps(self.body).encode()

    def sender(request, timeout):
        captured_requests.append(json.loads(request.data.decode()))
        return Response(responses.pop(0))

    restarted = []
    worker = SupabaseSyncWorker(
        request_sender=sender,
        command_handler=lambda _command: {
            "status": "applied",
            "result_summary": "Restart scheduled.",
        },
        restart_callback=lambda: restarted.append(True),
    )

    assert worker._sync_once() is True
    assert restarted == []
    assert worker._sync_once() is False
    assert restarted == [True]
    assert captured_requests[1]["command_results"] == [
        {
            "id": command_id,
            "status": "applied",
            "result_summary": "Restart scheduled.",
        }
    ]
    engine.dispose()


def select_count():
    return select(func.count(SyncOutbox.event_id))
