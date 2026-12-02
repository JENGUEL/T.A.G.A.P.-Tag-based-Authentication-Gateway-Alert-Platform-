"""Offline-first background uploader for the local SQLite outbox."""

from __future__ import annotations

import json
import logging
import re
import threading
from datetime import datetime, timedelta, timezone
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from sqlalchemy import func, select

from config import settings
from data.database import get_db
from data.sync_outbox import enqueue_initial_snapshot
from models import Room, SyncOutbox

logger = logging.getLogger(__name__)


class SupabaseSyncWorker:
    """Uploads durable local changes without blocking TAGAP's kiosk workflow."""

    BATCH_SIZE = 100
    REQUEST_TIMEOUT_SECONDS = 12

    def __init__(
        self,
        *,
        status_provider: Callable[[], dict[str, object]] | None = None,
        request_sender: Callable[..., object] = urlopen,
        command_handler: Callable[[dict[str, object]], dict[str, object]] | None = None,
        restart_callback: Callable[[], None] | None = None,
        status_callback: Callable[[str, bool | None], None] | None = None,
    ) -> None:
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._status_provider = status_provider or (lambda: {})
        self._request_sender = request_sender
        self._command_handler = command_handler
        self._restart_callback = restart_callback
        self._status_callback = status_callback
        self._pending_command_results: list[dict[str, str]] = []
        self._pending_restart_ids: set[str] = set()
        self._force_sync = False
        self._last_enrollment_status: str | None = None
        self._management_viewing: bool | None = None

    @property
    def is_running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def start(self) -> None:
        if not settings.device_sync_enabled:
            self._notify_status("disabled", None)
            logger.info(
                "Supabase device sync is disabled; configure the project URL, public key, "
                "device UID, and per-device token to enable it"
            )
            return
        if not settings.SUPABASE_URL.startswith("https://"):
            self._notify_status("offline", None)
            logger.error("Supabase device sync requires an HTTPS project URL")
            return
        if not settings.TAGAP_DEVICE_UID.strip() or len(settings.TAGAP_DEVICE_UID) > 128:
            self._notify_status("offline", None)
            logger.error("Supabase device sync requires a valid device UID")
            return
        if re.fullmatch(r"[0-9a-f]{64}", settings.TAGAP_DEVICE_TOKEN) is None:
            self._notify_status("offline", None)
            logger.error("Supabase device sync requires a valid 64-character device token")
            return
        if self.is_running:
            logger.warning("SupabaseSyncWorker is already running")
            return

        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run,
            name="SupabaseSyncWorker",
            daemon=True,
        )
        self._notify_status("checking", None)
        self._thread.start()
        logger.info("SupabaseSyncWorker started")

    def stop(self, timeout: float = 5.0) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)

    def _run(self) -> None:
        snapshot_ready = False
        while not self._stop_event.is_set():
            try:
                enrollment_status = self._check_enrollment()
            except Exception as exc:
                status = (
                    "sync_error"
                    if self._is_endpoint_response_error(exc)
                    else "offline"
                )
                self._notify_status(status, None)
                logger.exception("Could not check device enrollment; local data remains queued")
                self._stop_event.wait(max(5, settings.SYNC_INTERVAL_SECONDS))
                continue

            if enrollment_status != "approved":
                self._notify_status("awaiting_approval", None)
                self._stop_event.wait(max(5, settings.SYNC_INTERVAL_SECONDS))
                continue

            if not snapshot_ready:
                try:
                    enqueue_initial_snapshot()
                    snapshot_ready = True
                except Exception:
                    logger.exception("Could not queue the initial local-data snapshot")
                    self._stop_event.wait(max(5, settings.SYNC_INTERVAL_SECONDS))
                    continue

            try:
                more_pending = self._sync_once()
            except Exception as exc:
                status = (
                    "sync_error"
                    if self._is_endpoint_response_error(exc)
                    else "offline"
                )
                self._notify_status(status, None)
                logger.exception("Supabase sync attempt failed; local data remains queued")
                more_pending = False
            else:
                self._notify_status("connected", self._management_viewing)

            if not more_pending:
                self._stop_event.wait(max(5, settings.SYNC_INTERVAL_SECONDS))

    def _check_enrollment(self) -> str:
        with get_db() as db:
            room = db.scalar(select(Room).order_by(Room.id).limit(1))
            room_name = room.name if room is not None else ""

        device_uid = settings.TAGAP_DEVICE_UID
        request = Request(
            f"{settings.SUPABASE_URL.rstrip('/')}/functions/v1/tagap-enroll",
            data=json.dumps(
                {
                    "display_name": f"TAGAP Kiosk {device_uid[-8:]}",
                    "room_name": room_name,
                    "app_version": settings.VERSION,
                },
                separators=(",", ":"),
            ).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "apikey": settings.SUPABASE_ANON_KEY,
                "Authorization": f"Bearer {settings.TAGAP_DEVICE_TOKEN}",
                "x-device-uid": device_uid,
            },
            method="POST",
        )

        try:
            with self._request_sender(request, timeout=self.REQUEST_TIMEOUT_SECONDS) as response:
                response_text = response.read().decode("utf-8")
                status_code = response.status
        except HTTPError as exc:
            raise RuntimeError(f"Device enrollment endpoint returned HTTP {exc.code}") from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise RuntimeError("Could not reach the device enrollment endpoint") from exc

        if status_code < 200 or status_code >= 300:
            raise RuntimeError(f"Device enrollment endpoint returned HTTP {status_code}")
        try:
            response_body = json.loads(response_text)
        except json.JSONDecodeError as exc:
            raise RuntimeError("Device enrollment endpoint returned invalid JSON") from exc
        if not isinstance(response_body, dict):
            raise RuntimeError("Device enrollment endpoint returned an invalid response")

        enrollment_status = response_body.get("status")
        if not isinstance(enrollment_status, str) or enrollment_status not in {
            "pending",
            "approved",
            "rejected",
        }:
            raise RuntimeError("Device enrollment endpoint returned an unknown status")
        if enrollment_status != self._last_enrollment_status:
            if enrollment_status == "rejected":
                logger.error(
                    "TAGAP device enrollment was rejected; check for a UID or credential conflict"
                )
            else:
                logger.info("TAGAP device enrollment status: %s", enrollment_status)
            self._last_enrollment_status = enrollment_status
        return enrollment_status

    def _sync_once(self) -> bool:
        now = datetime.now(timezone.utc)
        with get_db() as db:
            rows = (
                db.query(SyncOutbox)
                .filter(SyncOutbox.next_attempt_at <= now.replace(tzinfo=None))
                .order_by(SyncOutbox.created_at.asc())
                .limit(self.BATCH_SIZE)
                .all()
            )
            pending_count = db.query(func.count(SyncOutbox.event_id)).scalar() or 0
            room = db.scalar(select(Room).order_by(Room.id).limit(1))
            room_name = room.name if room is not None else ""

            row_ids = [row.event_id for row in rows]
            records = [
                {
                    "event_id": row.event_id,
                    "entity_type": row.entity_type,
                    "source_record_id": row.source_record_id,
                    "operation": row.operation,
                    "payload": json.loads(row.payload_json),
                    "occurred_at": _as_utc_iso(row.occurred_at),
                }
                for row in rows
            ]

        statuses = self._status_provider()
        heartbeat = {
            "app_version": settings.VERSION,
            "room_name": room_name,
            "rfid_connected": bool(statuses.get("rfid_connected", False)),
            "gsm_connected": bool(statuses.get("gsm_connected", False)),
            "local_database_connected": True,
            "pending_sync_count": pending_count,
            "operating_mode": str(statuses.get("operating_mode", "unknown"))[:32],
            "developer_controls_enabled": bool(
                statuses.get("developer_controls_enabled", False)
            ),
            "mock_rfid_enabled": bool(statuses.get("mock_rfid_enabled", False)),
            "mock_gsm_enabled": bool(statuses.get("mock_gsm_enabled", False)),
            "current_screen": str(statuses.get("current_screen", "unknown"))[:80],
        }
        (
            acknowledged_ids,
            commands,
            acknowledged_command_ids,
            management_viewing,
        ) = self._send_batch(
            heartbeat,
            records,
            self._pending_command_results,
        )
        self._management_viewing = management_viewing

        expected_ids = set(row_ids)
        if not set(acknowledged_ids).issubset(expected_ids):
            raise ValueError("Supabase returned acknowledgements for unknown outbox events")

        if acknowledged_ids:
            with get_db() as db:
                db.query(SyncOutbox).filter(
                    SyncOutbox.event_id.in_(acknowledged_ids)
                ).delete(synchronize_session=False)

        unacknowledged_ids = expected_ids.difference(acknowledged_ids)
        if unacknowledged_ids:
            self._schedule_retry(unacknowledged_ids, "Sync endpoint did not acknowledge the event")

        sent_command_ids = {
            result["id"] for result in self._pending_command_results
        }
        if not set(acknowledged_command_ids).issubset(sent_command_ids):
            raise ValueError("Supabase acknowledged unknown device commands")
        self._pending_command_results = [
            result
            for result in self._pending_command_results
            if result["id"] not in acknowledged_command_ids
        ]

        restart_ids = self._pending_restart_ids.intersection(acknowledged_command_ids)
        self._pending_restart_ids.difference_update(restart_ids)

        for command in commands:
            command_result = self._handle_command(command)
            self._pending_command_results.append(command_result)
            if command_result["status"] == "applied":
                if command["command_type"] == "restart_app":
                    self._pending_restart_ids.add(command_result["id"])
                elif command["command_type"] == "sync_now":
                    self._force_sync = True

        if restart_ids and self._restart_callback is not None:
            self._restart_callback()
            return False

        force_sync = self._force_sync
        self._force_sync = False
        return (
            (len(rows) == self.BATCH_SIZE and not unacknowledged_ids)
            or force_sync
            or bool(commands)
        )

    def _handle_command(self, command: dict[str, object]) -> dict[str, str]:
        command_id = command["id"]
        command_type = command["command_type"]
        if not isinstance(command_id, str) or not isinstance(command_type, str):
            raise ValueError("Supabase returned an invalid device command")

        try:
            if self._command_handler is None:
                result: dict[str, object] = {
                    "status": "rejected",
                    "result_summary": "This kiosk does not support remote command handling.",
                }
            else:
                result = self._command_handler(command)
        except Exception as exc:
            logger.exception("Remote device command failed: %s", command_type)
            result = {"status": "failed", "result_summary": str(exc)}

        status = result.get("status")
        if not isinstance(status, str) or status not in {
            "applied",
            "failed",
            "rejected",
        }:
            status = "failed"
            summary = "Kiosk returned an invalid command result."
        else:
            summary = result.get("result_summary", "")
        if not isinstance(summary, str):
            summary = str(summary)

        return {
            "id": command_id,
            "status": status,
            "result_summary": summary[:500],
        }

    def _send_batch(
        self,
        heartbeat: dict[str, object],
        records: list[dict[str, object]],
        command_results: list[dict[str, str]],
    ) -> tuple[list[str], list[dict[str, object]], list[str], bool]:
        endpoint = f"{settings.SUPABASE_URL.rstrip('/')}/functions/v1/tagap-sync"
        request = Request(
            endpoint,
            data=json.dumps(
                {
                    "heartbeat": heartbeat,
                    "records": records,
                    "command_results": command_results,
                },
                separators=(",", ":"),
            ).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "apikey": settings.SUPABASE_ANON_KEY,
                "Authorization": f"Bearer {settings.TAGAP_DEVICE_TOKEN}",
                "x-device-uid": settings.TAGAP_DEVICE_UID,
            },
            method="POST",
        )

        try:
            with self._request_sender(request, timeout=self.REQUEST_TIMEOUT_SECONDS) as response:
                response_text = response.read().decode("utf-8")
                status_code = response.status
        except HTTPError as exc:
            reason = f"Sync endpoint returned HTTP {exc.code}"
            try:
                error_body = json.loads(exc.read().decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError, OSError):
                error_body = None
            if isinstance(error_body, dict) and isinstance(error_body.get("error"), str):
                reason += f": {error_body['error'][:240]}"
            self._schedule_retry(
                {record["event_id"] for record in records},
                reason,
            )
            raise RuntimeError(f"Supabase {reason}") from exc
        except (URLError, TimeoutError, OSError) as exc:
            self._schedule_retry(
                {record["event_id"] for record in records},
                f"Network request failed: {exc}",
            )
            raise RuntimeError("Could not reach the Supabase sync endpoint") from exc

        if status_code < 200 or status_code >= 300:
            self._schedule_retry(
                {record["event_id"] for record in records},
                f"Sync endpoint returned HTTP {status_code}",
            )
            raise RuntimeError(f"Supabase sync endpoint returned HTTP {status_code}")

        try:
            response_body = json.loads(response_text)
        except json.JSONDecodeError as exc:
            self._schedule_retry(
                {record["event_id"] for record in records},
                "Sync endpoint returned invalid JSON",
            )
            raise RuntimeError("Supabase sync endpoint returned invalid JSON") from exc

        if not isinstance(response_body, dict):
            raise RuntimeError("Supabase sync endpoint returned an invalid response")
        acknowledged_ids = response_body.get("acknowledged_event_ids")
        if not isinstance(acknowledged_ids, list) or not all(
            isinstance(event_id, str) for event_id in acknowledged_ids
        ):
            raise RuntimeError("Supabase sync endpoint returned invalid acknowledgements")
        commands = response_body.get("commands", [])
        if not isinstance(commands, list) or not all(
            isinstance(command, dict)
            and isinstance(command.get("id"), str)
            and isinstance(command.get("command_type"), str)
            and isinstance(command.get("payload"), dict)
            for command in commands
        ):
            raise RuntimeError("Supabase sync endpoint returned invalid device commands")
        acknowledged_command_ids = response_body.get("acknowledged_commands", [])
        if not isinstance(acknowledged_command_ids, list) or not all(
            isinstance(command_id, str) for command_id in acknowledged_command_ids
        ):
            raise RuntimeError("Supabase sync endpoint returned invalid command acknowledgements")
        management_viewing = response_body.get("management_viewing")
        if not isinstance(management_viewing, bool):
            raise RuntimeError("Supabase sync endpoint returned invalid management viewing status")
        return acknowledged_ids, commands, acknowledged_command_ids, management_viewing

    def _notify_status(self, state: str, management_viewing: bool | None) -> None:
        if self._status_callback is None:
            return
        try:
            self._status_callback(state, management_viewing)
        except Exception:
            logger.exception("Could not update kiosk Supabase status indicator")

    @staticmethod
    def _is_endpoint_response_error(error: Exception) -> bool:
        message = str(error).lower()
        return "endpoint returned http" in message or "endpoint returned invalid" in message

    def _schedule_retry(self, event_ids: set[str], reason: str) -> None:
        if not event_ids:
            return
        now = datetime.now(timezone.utc)
        with get_db() as db:
            rows = (
                db.query(SyncOutbox)
                .filter(SyncOutbox.event_id.in_(event_ids))
                .all()
            )
            for row in rows:
                row.attempts += 1
                retry_seconds = min(300, 2 ** min(row.attempts, 8))
                row.next_attempt_at = (now + timedelta(seconds=retry_seconds)).replace(tzinfo=None)
                row.last_error = reason[:1000]


def _as_utc_iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()
