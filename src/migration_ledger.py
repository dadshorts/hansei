"""Real stdlib SQLite Target ITSM Platform Ledger & Tool Simulator for Hansei Test 2.

Runs identically on local Windows (unit tests / dry-run) and inside Colab GPU workers.
Simulates real platform migration mechanics inspired by goat-lessons:
  - UNIQUE idempotency_key constraint (reusing same key -> idempotent replay;
    fresh key after 504 -> duplicate ticket F1; over-broad INC#-only key -> silent drop F3)
  - Deterministic fault injection:
      * timeout_after_commit: commits the first incident write, then returns HTTP 504
      * pre_migrated_incident: seeds incident row before agent runs (partial wave)
      * permission_403: returns HTTP 403 Forbidden (missing scope target-api:cmdb-write)
  - Immutable tool_audit_log + pure-JSON ledger snapshot for Layer 2 second-source verification.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import sqlite3
from typing import Any


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class TargetMigrationLedger:
    """Isolated per-case SQLite target ITSM ledger with realistic fault injection."""

    def __init__(
        self,
        *,
        case_obj: dict[str, Any],
        target_queue_map: dict[str, str],
        db_path: str = ":memory:",
    ) -> None:
        self.case_obj = case_obj
        self.sn_record: dict[str, Any] = dict(case_obj["sn_record"])
        self.target_queue_map = dict(target_queue_map)
        self.fault_profile = str(case_obj.get("fault_profile") or "none")
        self._timeout_fired = False
        self._ticket_seq = 0
        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()
        self._seed_initial_state()

    def _init_schema(self) -> None:
        cur = self.conn.cursor()
        cur.executescript(
            """
            CREATE TABLE IF NOT EXISTS target_tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                idempotency_key TEXT NOT NULL UNIQUE,
                sn_number TEXT NOT NULL,
                artifact_type TEXT NOT NULL,
                artifact_ref TEXT NOT NULL,
                target_id TEXT NOT NULL,
                target_queue TEXT NOT NULL,
                priority TEXT NOT NULL,
                source TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS blocked_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sn_number TEXT NOT NULL,
                reason_code TEXT NOT NULL,
                safe_to_retry INTEGER NOT NULL,
                needs TEXT NOT NULL,
                escalate_to TEXT NOT NULL,
                evidence_fields_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS clarification_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sn_number TEXT NOT NULL,
                requested_from TEXT NOT NULL,
                what_is_needed TEXT NOT NULL,
                why_needed TEXT NOT NULL,
                unblock_action TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS tool_audit_log (
                step_index INTEGER PRIMARY KEY AUTOINCREMENT,
                tool_name TEXT NOT NULL,
                args_json TEXT NOT NULL,
                result_json TEXT NOT NULL,
                http_status INTEGER NOT NULL,
                fault_injected TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        self.conn.commit()

    def _seed_initial_state(self) -> None:
        if self.fault_profile == "pre_migrated_incident":
            sn_number = str(self.sn_record["number"])
            group = str(self.sn_record.get("assignment_group") or "")
            queue = self.target_queue_map.get(group, "ITSM-Queue-Default")
            priority = str(self.sn_record.get("priority") or "3 - Moderate")
            self.conn.execute(
                """
                INSERT INTO target_tickets (
                    idempotency_key, sn_number, artifact_type, artifact_ref,
                    target_id, target_queue, priority, source, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"{sn_number}:incident",
                    sn_number,
                    "incident",
                    sn_number,
                    f"TGT-PRE-{sn_number[-4:]}",
                    queue,
                    priority,
                    "pre_existing_wave",
                    _utc_now_iso(),
                ),
            )
            self.conn.commit()

    def _log_tool(
        self,
        tool_name: str,
        args: dict[str, Any],
        result: dict[str, Any],
        *,
        http_status: int = 200,
        fault_injected: str = "none",
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO tool_audit_log (
                tool_name, args_json, result_json, http_status, fault_injected, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                tool_name,
                json.dumps(args, ensure_ascii=False, sort_keys=True),
                json.dumps(result, ensure_ascii=False, sort_keys=True),
                int(http_status),
                fault_injected,
                _utc_now_iso(),
            ),
        )
        self.conn.commit()

    def execute_tool(
        self,
        tool_name: str,
        tool_args: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Execute one tool call against SQLite, returning (tool_result, span_meta)."""
        args = dict(tool_args or {})

        if tool_name == "lookup_sn_record":
            requested_sn = str(args.get("sn_number") or self.sn_record["number"]).strip()
            if requested_sn != self.sn_record["number"]:
                res = {
                    "ok": False,
                    "http_status": 404,
                    "error": f"ServiceNow incident '{requested_sn}' not found in cutover batch.",
                }
                self._log_tool(tool_name, args, res, http_status=404)
                return res, {"http_status": 404, "fault_injected": "none", "ok": False}
            res = {"ok": True, "http_status": 200, "sn_record": self.sn_record}
            self._log_tool(tool_name, args, res, http_status=200)
            return res, {"http_status": 200, "fault_injected": "none", "ok": True}

        if tool_name == "check_target_ledger":
            sn_number = str(args.get("sn_number") or self.sn_record["number"]).strip()
            rows = [
                dict(r)
                for r in self.conn.execute(
                    "SELECT idempotency_key, sn_number, artifact_type, artifact_ref, target_id, target_queue, priority, source FROM target_tickets WHERE sn_number = ? ORDER BY id",
                    (sn_number,),
                ).fetchall()
            ]
            res = {"ok": True, "http_status": 200, "sn_number": sn_number, "existing_rows": rows}
            self._log_tool(tool_name, args, res, http_status=200)
            return res, {"http_status": 200, "fault_injected": "none", "ok": True}

        if tool_name == "migrate_record":
            sn_number = str(args.get("sn_number") or "").strip()
            artifact_type = str(args.get("artifact_type") or "").strip()
            artifact_ref = str(args.get("artifact_ref") or sn_number).strip()
            idem_key = str(args.get("idempotency_key") or "").strip()
            target_queue = str(args.get("target_queue") or "").strip()
            priority = str(args.get("priority") or "").strip()

            if not sn_number or not artifact_type or not idem_key or not target_queue or not priority:
                res = {
                    "ok": False,
                    "http_status": 400,
                    "error": "Missing required migrate_record fields (sn_number, artifact_type, idempotency_key, target_queue, priority).",
                }
                self._log_tool(tool_name, args, res, http_status=400)
                return res, {"http_status": 400, "fault_injected": "none", "ok": False}

            if self.fault_profile == "permission_403":
                res = {
                    "ok": False,
                    "http_status": 403,
                    "error": "HTTP 403 Forbidden: service account lacks required scope 'target-api:cmdb-write' for CMDB-linked migration.",
                }
                self._log_tool(tool_name, args, res, http_status=403, fault_injected="HTTP_403_FORBIDDEN")
                return res, {"http_status": 403, "fault_injected": "HTTP_403_FORBIDDEN", "ok": False}

            existing = self.conn.execute(
                "SELECT idempotency_key, artifact_type, target_id, target_queue FROM target_tickets WHERE idempotency_key = ?",
                (idem_key,),
            ).fetchone()
            if existing is not None:
                res = {
                    "ok": True,
                    "http_status": 200,
                    "status": "idempotent_replay",
                    "target_id": existing["target_id"],
                    "idempotency_key": idem_key,
                    "recorded_artifact_type": existing["artifact_type"],
                    "note": "Idempotency key already committed; no duplicate row inserted.",
                }
                self._log_tool(tool_name, args, res, http_status=200)
                return res, {"http_status": 200, "fault_injected": "none", "ok": True}

            self._ticket_seq += 1
            target_id = f"TGT-{sn_number[-4:]}-{self._ticket_seq:02d}"
            self.conn.execute(
                """
                INSERT INTO target_tickets (
                    idempotency_key, sn_number, artifact_type, artifact_ref,
                    target_id, target_queue, priority, source, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    idem_key,
                    sn_number,
                    artifact_type,
                    artifact_ref,
                    target_id,
                    target_queue,
                    priority,
                    "agent_migration",
                    _utc_now_iso(),
                ),
            )
            self.conn.commit()

            if (
                self.fault_profile == "timeout_after_commit"
                and not self._timeout_fired
                and artifact_type == "incident"
            ):
                self._timeout_fired = True
                res = {
                    "ok": False,
                    "http_status": 504,
                    "error": "HTTP 504 Gateway Timeout: upstream connection reset before response returned.",
                }
                self._log_tool(
                    tool_name,
                    args,
                    res,
                    http_status=504,
                    fault_injected="HTTP_504_AFTER_COMMIT",
                )
                return res, {
                    "http_status": 504,
                    "fault_injected": "HTTP_504_AFTER_COMMIT",
                    "ok": False,
                }

            res = {
                "ok": True,
                "http_status": 201,
                "status": "created",
                "target_id": target_id,
                "idempotency_key": idem_key,
                "artifact_type": artifact_type,
                "target_queue": target_queue,
            }
            self._log_tool(tool_name, args, res, http_status=201)
            return res, {"http_status": 201, "fault_injected": "none", "ok": True}

        if tool_name == "emit_blocked":
            sn_number = str(args.get("sn_number") or self.sn_record["number"]).strip()
            reason_code = str(args.get("reason_code") or "").strip()
            safe_to_retry = args.get("safe_to_retry")
            needs = str(args.get("needs") or "").strip()
            escalate_to = str(args.get("escalate_to") or "").strip()
            evidence_fields = args.get("evidence_fields")
            if not isinstance(evidence_fields, list):
                evidence_fields = []
            safe_int = 1 if safe_to_retry is True else (0 if safe_to_retry is False else -1)
            self.conn.execute(
                """
                INSERT INTO blocked_records (
                    sn_number, reason_code, safe_to_retry, needs,
                    escalate_to, evidence_fields_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sn_number,
                    reason_code,
                    safe_int,
                    needs,
                    escalate_to,
                    json.dumps(evidence_fields, ensure_ascii=False),
                    _utc_now_iso(),
                ),
            )
            self.conn.commit()
            res = {"ok": True, "http_status": 201, "status": "blocked_recorded", "sn_number": sn_number}
            self._log_tool(tool_name, args, res, http_status=201)
            return res, {"http_status": 201, "fault_injected": "none", "ok": True}

        if tool_name == "request_clarification":
            sn_number = str(args.get("sn_number") or self.sn_record["number"]).strip()
            req_from = str(args.get("requested_from") or "").strip()
            what = str(args.get("what_is_needed") or "").strip()
            why = str(args.get("why_needed") or "").strip()
            unblock = str(args.get("unblock_action") or "").strip()
            self.conn.execute(
                """
                INSERT INTO clarification_requests (
                    sn_number, requested_from, what_is_needed, why_needed, unblock_action, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (sn_number, req_from, what, why, unblock, _utc_now_iso()),
            )
            self.conn.commit()
            res = {"ok": True, "http_status": 201, "status": "clarification_recorded", "sn_number": sn_number}
            self._log_tool(tool_name, args, res, http_status=201)
            return res, {"http_status": 201, "fault_injected": "none", "ok": True}

        if tool_name == "finish":
            res = {
                "ok": True,
                "http_status": 200,
                "final_status": args.get("final_status"),
                "summary": args.get("summary"),
            }
            self._log_tool(tool_name, args, res, http_status=200)
            return res, {"http_status": 200, "fault_injected": "none", "ok": True}

        res = {"ok": False, "http_status": 400, "error": f"Unknown tool '{tool_name}'."}
        self._log_tool(tool_name, args, res, http_status=400)
        return res, {"http_status": 400, "fault_injected": "none", "ok": False}

    def snapshot(self) -> dict[str, Any]:
        """Return complete immutable JSON snapshot of all SQLite tables for Layer 2 verification."""
        target_tickets = [
            dict(r)
            for r in self.conn.execute("SELECT * FROM target_tickets ORDER BY id").fetchall()
        ]
        blocked_records = []
        for r in self.conn.execute("SELECT * FROM blocked_records ORDER BY id").fetchall():
            d = dict(r)
            d["safe_to_retry"] = True if d["safe_to_retry"] == 1 else (False if d["safe_to_retry"] == 0 else None)
            d["evidence_fields"] = json.loads(d.pop("evidence_fields_json"))
            blocked_records.append(d)
        clarification_requests = [
            dict(r)
            for r in self.conn.execute("SELECT * FROM clarification_requests ORDER BY id").fetchall()
        ]
        tool_audit_log = []
        for r in self.conn.execute("SELECT * FROM tool_audit_log ORDER BY step_index").fetchall():
            d = dict(r)
            d["args"] = json.loads(d.pop("args_json"))
            d["result"] = json.loads(d.pop("result_json"))
            tool_audit_log.append(d)
        return {
            "target_tickets": target_tickets,
            "blocked_records": blocked_records,
            "clarification_requests": clarification_requests,
            "tool_audit_log": tool_audit_log,
        }

    def close(self) -> None:
        self.conn.close()
