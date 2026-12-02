import json
from contextlib import contextmanager

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from data.sync_outbox import (
    _capture_model_changes,
    _persist_model_changes,
    enqueue_initial_snapshot,
    register_sync_outbox_events,
)
from models import (
    AppSetting,
    AuditLog,
    Base,
    Parent,
    Room,
    School,
    Student,
    SyncOutbox,
    SyncState,
)


@pytest.fixture
def sync_database():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    register_sync_outbox_events()
    try:
        yield engine
    finally:
        if event.contains(Session, "before_flush", _capture_model_changes):
            event.remove(Session, "before_flush", _capture_model_changes)
        if event.contains(Session, "after_flush_postexec", _persist_model_changes):
            event.remove(Session, "after_flush_postexec", _persist_model_changes)
        engine.dispose()


def test_model_changes_are_written_to_outbox_in_the_same_transaction(sync_database):
    with Session(sync_database) as db:
        school = School(name="Test School", hotline="000")
        room = Room(school=school, name="Room 1")
        parent = Parent(name="Guardian", phone_number="09170000000")
        student = Student(room=room, name="Learner", parents=[parent])
        db.add_all([school, room, parent, student])
        db.commit()

        queued = db.scalars(select(SyncOutbox)).all()
        by_type = {row.entity_type: row for row in queued}

        assert {"schools", "rooms", "parents", "students"} <= by_type.keys()
        student_payload = json.loads(by_type["students"].payload_json)
        assert student_payload["parent_ids"] == [parent.id]
        parent_link = db.scalar(
            select(SyncOutbox).where(
                SyncOutbox.entity_type == "student_parents",
                SyncOutbox.source_record_id == f"{student.id}:{parent.id}",
            )
        )
        assert parent_link is not None
        assert parent_link.operation == "upsert"


def test_removed_student_parent_link_is_synced_as_a_tombstone(sync_database):
    with Session(sync_database) as db:
        school = School(name="Test School", hotline="000")
        room = Room(school=school, name="Room 1")
        parent = Parent(name="Guardian", phone_number="09170000000")
        student = Student(room=room, name="Learner", parents=[parent])
        db.add_all([school, room, parent, student])
        db.commit()
        link_id = f"{student.id}:{parent.id}"

        student.parents.remove(parent)
        db.commit()

        link_events = db.scalars(
            select(SyncOutbox)
            .where(
                SyncOutbox.entity_type == "student_parents",
                SyncOutbox.source_record_id == link_id,
            )
            .order_by(SyncOutbox.created_at)
        ).all()
        assert [row.operation for row in link_events] == ["upsert", "delete"]


def test_updates_add_outbox_entries_and_secret_settings_are_excluded(sync_database):
    with Session(sync_database) as db:
        school = School(name="Original", hotline="000")
        db.add_all(
            [
                school,
                AppSetting(key="confirmation_timeout", value="3"),
                AppSetting(key="admin_pin_hash", value="do-not-sync"),
            ]
        )
        db.commit()

        school.name = "Updated"
        db.commit()

        school_events = db.scalars(
            select(SyncOutbox).where(SyncOutbox.entity_type == "schools")
        ).all()
        settings_events = db.scalars(
            select(SyncOutbox).where(SyncOutbox.entity_type == "app_settings")
        ).all()

        assert len(school_events) == 2
        assert len(settings_events) == 1
        assert json.loads(settings_events[0].payload_json)["key"] == "confirmation_timeout"


def test_audit_sync_redacts_phone_numbers_and_raw_modem_response(sync_database):
    payload = {
        "event_type": "SMS_SENT",
        "phone": "09170000000",
        "raw": "modem response",
        "details": {"phone_number": "09171111111", "safe": "retained"},
    }
    with Session(sync_database) as db:
        db.add(AuditLog(event_type="SMS_SENT", payload_json=json.dumps(payload)))
        db.commit()

        event_row = db.scalar(
            select(SyncOutbox).where(SyncOutbox.entity_type == "audit_logs")
        )

        assert event_row is not None
        stored = json.loads(event_row.payload_json)
        audit_payload = json.loads(stored["payload_json"])
        assert audit_payload == {
            "event_type": "SMS_SENT",
            "details": {"safe": "retained"},
        }


def test_initial_snapshot_queues_existing_data_once(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        school = School(name="Test School", hotline="000")
        room = Room(school=school, name="Room 1")
        parent = Parent(name="Guardian", phone_number="09170000000")
        student = Student(room=room, name="Learner", parents=[parent])
        db.add_all([school, room, parent, student])
        db.commit()

    @contextmanager
    def database_session():
        with Session(engine) as db:
            try:
                yield db
                db.commit()
            except Exception:
                db.rollback()
                raise

    monkeypatch.setattr("data.sync_outbox.get_db", database_session)

    count = enqueue_initial_snapshot()
    assert count == 5
    assert enqueue_initial_snapshot() == 0

    with Session(engine) as db:
        assert db.scalar(select(SyncState).where(SyncState.key == "initial_snapshot_enqueued"))
        assert db.scalar(select(SyncOutbox).where(SyncOutbox.entity_type == "student_parents"))
    engine.dispose()
