"""Capture local TAGAP model changes in the same SQLite transaction."""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timezone
from enum import Enum
from uuid import uuid4

from sqlalchemy import event, inspect, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import get_history

from data.database import get_db
from models import (
    Alert,
    Analytics,
    AppSetting,
    AuditLog,
    Card,
    CardCategory,
    Parent,
    PoliceStation,
    Room,
    School,
    SmsQueue,
    SmsTemplate,
    Student,
    SyncOutbox,
    SyncState,
    student_parents,
)

logger = logging.getLogger(__name__)

SYNCABLE_MODELS = (
    School,
    Room,
    Student,
    Parent,
    Card,
    CardCategory,
    Alert,
    AuditLog,
    SmsQueue,
    SmsTemplate,
    PoliceStation,
    Analytics,
    AppSetting,
)
_SYNCABLE_TYPES = set(SYNCABLE_MODELS)
_SNAPSHOT_KEY = "initial_snapshot_enqueued"


def register_sync_outbox_events() -> None:
    """Install idempotent SQLAlchemy hooks for sync-enabled kiosk processes."""
    if not event.contains(Session, "before_flush", _capture_model_changes):
        event.listen(Session, "before_flush", _capture_model_changes)
    if not event.contains(Session, "after_flush_postexec", _persist_model_changes):
        event.listen(Session, "after_flush_postexec", _persist_model_changes)


def _capture_model_changes(
    session: Session,
    _flush_context: object,
    _instances: object,
) -> None:
    pending: list[tuple[object, str]] = []
    seen: set[int] = set()

    for operation, objects in (
        ("upsert", session.new),
        ("upsert", session.dirty),
        ("delete", session.deleted),
    ):
        for instance in objects:
            if type(instance) not in _SYNCABLE_TYPES or id(instance) in seen:
                continue
            if operation == "upsert" and instance in session.dirty:
                if not session.is_modified(instance, include_collections=True):
                    continue
            pending.append((instance, operation))
            seen.add(id(instance))

    if pending:
        session.info.setdefault("tagap_sync_pending", []).extend(pending)

    link_changes = session.info.setdefault("tagap_sync_links", [])
    for instance, operation in pending:
        if isinstance(instance, Student):
            if operation == "delete":
                link_changes.extend(
                    (instance, parent, "delete") for parent in instance.parents
                )
            else:
                history = get_history(instance, "parents")
                link_changes.extend(
                    (instance, parent, "upsert") for parent in history.added
                )
                link_changes.extend(
                    (instance, parent, "delete") for parent in history.deleted
                )
        elif isinstance(instance, Parent) and operation == "delete":
            link_changes.extend(
                (student, instance, "delete") for student in instance.students
            )


def _persist_model_changes(
    session: Session,
    _flush_context: object,
) -> None:
    pending = session.info.pop("tagap_sync_pending", [])
    link_changes = session.info.pop("tagap_sync_links", [])
    for instance, operation in pending:
        try:
            event_row = _outbox_row(instance, operation)
            if event_row is not None:
                session.add(event_row)
        except Exception:
            logger.exception(
                "Could not capture local change for Supabase sync: model=%s",
                type(instance).__name__,
            )

    seen_links: set[tuple[int, int, str]] = set()
    for student, parent, operation in link_changes:
        if student.id is None or parent.id is None:
            logger.error("Skipped a student-parent sync link with an unassigned local ID")
            continue
        link_key = (student.id, parent.id, operation)
        if link_key in seen_links:
            continue
        seen_links.add(link_key)
        session.add(
            SyncOutbox(
                event_id=str(uuid4()),
                entity_type="student_parents",
                source_record_id=f"{student.id}:{parent.id}",
                operation=operation,
                payload_json=json.dumps(
                    {"student_id": student.id, "parent_id": parent.id},
                    separators=(",", ":"),
                ),
                occurred_at=datetime.now(timezone.utc),
                next_attempt_at=datetime.now(timezone.utc),
            )
        )


def _outbox_row(instance: object, operation: str) -> SyncOutbox | None:
    if _is_sensitive_setting(instance):
        return None

    mapper = inspect(type(instance))
    primary_key = [
        getattr(instance, column.key)
        for column in mapper.primary_key
    ]
    if not primary_key or any(value is None for value in primary_key):
        raise ValueError(f"{type(instance).__name__} has no assigned primary key")

    source_record_id = ":".join(str(value) for value in primary_key)
    payload = _serialize_model(instance, mapper)
    occurred_at = _occurred_at(instance)
    return SyncOutbox(
        event_id=str(uuid4()),
        entity_type=mapper.local_table.name,
        source_record_id=source_record_id,
        operation=operation,
        payload_json=json.dumps(payload, separators=(",", ":"), ensure_ascii=True),
        occurred_at=occurred_at,
        next_attempt_at=datetime.now(timezone.utc),
    )


def _serialize_model(instance: object, mapper: object) -> dict[str, object]:
    payload = {
        attribute.key: _to_json_value(getattr(instance, attribute.key))
        for attribute in mapper.column_attrs
    }

    if isinstance(instance, Student):
        payload["parent_ids"] = sorted(parent.id for parent in instance.parents)
    elif isinstance(instance, Parent):
        payload["student_ids"] = sorted(student.id for student in instance.students)
    elif isinstance(instance, AuditLog):
        try:
            audit_payload = json.loads(instance.payload_json)
        except json.JSONDecodeError:
            audit_payload = {"unparsed_payload": True}
        payload["payload_json"] = json.dumps(
            _redact_audit_payload(audit_payload),
            separators=(",", ":"),
            ensure_ascii=True,
        )

    return payload


def _redact_audit_payload(value: object) -> object:
    sensitive_keys = {"phone", "phone_number", "raw", "recipient"}
    if isinstance(value, dict):
        return {
            key: _redact_audit_payload(item)
            for key, item in value.items()
            if key.lower() not in sensitive_keys
        }
    if isinstance(value, list):
        return [_redact_audit_payload(item) for item in value]
    return value


def _to_json_value(value: object) -> object:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Enum):
        return _to_json_value(value.value)
    if isinstance(value, dict):
        return {str(key): _to_json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_json_value(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise TypeError(f"Unsupported sync value type: {type(value).__name__}")


def _is_sensitive_setting(instance: object) -> bool:
    if not isinstance(instance, AppSetting):
        return False
    key = instance.key.lower()
    return any(sensitive in key for sensitive in ("pin", "password", "token", "secret", "credential", "key"))


def _occurred_at(instance: object) -> datetime:
    if isinstance(instance, Alert):
        source_time = instance.triggered_at
    elif isinstance(instance, AuditLog):
        source_time = instance.created_at
    else:
        source_time = getattr(instance, "updated_at", None) or getattr(instance, "created_at", None)
    if source_time is None:
        return datetime.now(timezone.utc)
    if source_time.tzinfo is None:
        return source_time.replace(tzinfo=timezone.utc)
    return source_time.astimezone(timezone.utc)


def enqueue_initial_snapshot() -> int:
    """Queue each current local row once when this kiosk is first provisioned."""
    added = 0
    with get_db() as db:
        if db.get(SyncState, _SNAPSHOT_KEY) is not None:
            return 0

        for model in SYNCABLE_MODELS:
            for instance in db.scalars(select(model)).all():
                event_row = _outbox_row(instance, "upsert")
                if event_row is not None:
                    db.add(event_row)
                    added += 1

        for student_id, parent_id in db.execute(
            select(student_parents.c.student_id, student_parents.c.parent_id)
        ):
            event_row = SyncOutbox(
                event_id=str(uuid4()),
                entity_type="student_parents",
                source_record_id=f"{student_id}:{parent_id}",
                operation="upsert",
                payload_json=json.dumps(
                    {"student_id": student_id, "parent_id": parent_id},
                    separators=(",", ":"),
                ),
                occurred_at=datetime.now(timezone.utc),
                next_attempt_at=datetime.now(timezone.utc),
            )
            db.add(event_row)
            added += 1

        db.add(SyncState(key=_SNAPSHOT_KEY, value="complete"))

    logger.info("Queued %d existing local records for initial Supabase sync", added)
    return added
