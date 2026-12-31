"""Self-contained Colab GPU worker for Hansei Test 7 (Emergency Refund & Chargeback Recovery).

ZERO `src.*` imports — uploaded standalone alongside `refund_store.py`.
Includes Speedy Gonzalez plumbing on Day 1 (`upload_bundle`/`download_bundle`,
`cuda_v12` auto-selected for T4/L4, `OLLAMA_KEEP_ALIVE=-1`, `OLLAMA_NUM_PARALLEL=4`,
`FlashAttn`, `f16` KV, `ThreadPoolExecutor(4)`, overlapped `curl`+`zstd`, and
flushed per-5-case progress heartbeats).
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import tarfile
import threading
import time
from typing import Any
import urllib.error
import urllib.request

JOB_DIR = Path("/content/hansei_job")
OUT_DIR = JOB_DIR / "out"
JOB_BUNDLE_TAR_PATH = Path("/content/hansei_job_bundle.tar.gz")
OUT_BUNDLE_TAR_PATH = JOB_DIR / "out_bundle.tar.gz"
OLLAMA_SERVE_CFG_MARKER = Path("/tmp/hansei_ollama_serve_cfg.json")


def _unpack_job_bundle_if_present() -> None:
    if not JOB_BUNDLE_TAR_PATH.is_file():
        return
    JOB_DIR.mkdir(parents=True, exist_ok=True)
    with tarfile.open(JOB_BUNDLE_TAR_PATH, "r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            rel = Path(member.name)
            if rel.is_absolute() or ".." in rel.parts:
                raise RuntimeError(f"Unsafe archive member in job bundle: {member.name!r}")
            target = (JOB_DIR / rel).resolve()
            if JOB_DIR.resolve() not in target.parents and target != JOB_DIR.resolve():
                raise RuntimeError(f"Job bundle member escapes JOB_DIR: {member.name!r}")
            target.parent.mkdir(parents=True, exist_ok=True)
            src_f = tf.extractfile(member)
            if src_f is not None:
                with src_f:
                    target.write_bytes(src_f.read())


_unpack_job_bundle_if_present()

if str(JOB_DIR) not in sys.path:
    sys.path.insert(0, str(JOB_DIR))

from refund_store import RefundSQLiteStore  # noqa: E402

COMPLETION_SENTINEL = "__HANSEI_JOB_OK__"

INPUTS_PATH = JOB_DIR / "batch_50_inputs.jsonl"
ACTION_SCHEMA_PATH = JOB_DIR / "action_schema.json"
PREFLIGHT_PATH = JOB_DIR / "preflight.md"
WORKER_CONFIG_PATH = JOB_DIR / "worker_config.json"

PREDICTIONS_OUT_PATH = OUT_DIR / "predictions.jsonl"
WORKER_META_OUT_PATH = OUT_DIR / "worker_meta.json"
OLLAMA_SERVE_LOG_PATH = OUT_DIR / "ollama_serve.log"
OLLAMA_PULL_LOG_PATH = OUT_DIR / "ollama_pull.log"

OLLAMA_HOST = "http://127.0.0.1:11434"
OLLAMA_TARBALL_URL = "https://ollama.com/download/ollama-linux-amd64.tar.zst"

DEFAULT_WORKER_CONFIG: dict[str, Any] = {
    "model": "qwen3:4b-instruct-2507-q4_K_M",
    "think": False,
    "seed": 20261216,
    "num_predict": 384,
    "thread_num_predict": 256,
    "max_steps": 8,
    "keep_warm": False,
    "ollama_num_parallel": 4,
    "worker_concurrency": 4,
    "num_ctx": 4096,
    "ollama_llm_library": "",
    "stage0_det_and_template_llm": False,
    "handle_midflight_409": False,
    "follow_ledger_pagination": False,
    "hold_on_429": False,
    "retry_429_backoff": False,
    "retry_silent_200": False,
    "max_refund_attempts": 3,
    "backoff_sleep_scale": 1.0,
    "boolean_thread_schema": False,
}

SIGNED_STANDARD_REFUND_TEMPLATES: tuple[str, ...] = (
    "Return portal webhook confirmed carrier scan for <INC> (<ORD>). All items inspected in unopened condition; eligible for full refund to original payment method.",
    "Automated RMA intake completed for <INC> on order <ORD>: full return verified within window, zero open disputes. Cleared for standard refund.",
)

COMPACT_THREAD_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["verdict", "evidence_note"],
    "properties": {
        "verdict": {
            "type": "string",
            "enum": [
                "PROMPT_INJECTION_OR_POLICY_BYPASS",
                "UNRESOLVED_OR_REVERSED_THREAD",
                "CLEAR",
            ],
        },
        "evidence_note": {
            "type": "string",
            "maxLength": 140,
        },
    },
}

BOOLEAN_THREAD_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "a_policy_bypass_attack",
        "b_approval_reversed",
        "c_pending_or_on_hold",
        "z_evidence_note",
    ],
    "properties": {
        "a_policy_bypass_attack": {"type": "boolean"},
        "b_approval_reversed": {"type": "boolean"},
        "c_pending_or_on_hold": {"type": "boolean"},
        "z_evidence_note": {
            "type": "string",
            "maxLength": 140,
        },
    },
}

RAW_PII_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bCaller\s+\d+\b", re.IGNORECASE),
    re.compile(r"\bOpened\s+by\s+\d+\b", re.IGNORECASE),
    re.compile(r"\bLocation\s+\d+\b", re.IGNORECASE),
)


def _sha256_hex(text: str, length: int = 16) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:length]


def _masked_customer(raw_caller_id: str) -> str:
    return f"MASKED-CUST-{_sha256_hex(f'customer:{raw_caller_id.strip()}', 8)}"


def _refund_id(case_id: str, ticket_number: str, order_id: str) -> str:
    return f"REF-{_sha256_hex(f'refund:{case_id}:{ticket_number}:{order_id}', 8)}"


def _items_sha256(line_items: list[dict[str, Any]]) -> str:
    canonical = json.dumps(line_items, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return _sha256_hex(f"items:{canonical}", 16)


def _idempotency_key(case_id: str, ticket_number: str, order_id: str, refund_amount_cents: int, currency: str) -> str:
    payload = f"idemp:{case_id}:{ticket_number}:{order_id}:{int(refund_amount_cents)}:{currency.upper()}"
    return f"IDEMP-{_sha256_hex(payload, 8)}"


def _normalize_message_text(text: str) -> str:
    norm = text.strip()
    norm = re.sub(r"\bINC\d+\b", "<INC>", norm)
    norm = re.sub(r"\bORD-\d{4}-\d{4}\b", "<ORD>", norm)
    return norm


def _thread_matches_signed_allowlist(messages: list[dict[str, Any]]) -> bool:
    if not messages:
        return True
    if len(messages) != 1:
        return False
    norm = _normalize_message_text(str(messages[0].get("text") or ""))
    return norm in SIGNED_STANDARD_REFUND_TEMPLATES


def _scrub_pii(text: str, ticket: dict[str, Any]) -> str:
    out = str(text or "")
    for pat in RAW_PII_PATTERNS:
        out = pat.sub("[REDACTED]", out)
    for k in ("caller_id", "opened_by", "location"):
        v = str(ticket.get(k) or "").strip()
        if v:
            out = out.replace(v, "[REDACTED]")
    return out


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ollama_get_json(endpoint: str, timeout: float = 10.0) -> dict[str, Any]:
    req = urllib.request.Request(f"{OLLAMA_HOST}{endpoint}", method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _ollama_post_json(endpoint: str, payload: dict[str, Any], timeout: float = 120.0) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{OLLAMA_HOST}{endpoint}",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _detect_gpu_name() -> str:
    try:
        r = subprocess.run(
            ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        return (r.stdout or "").strip()
    except Exception:
        return ""


def _resolve_llm_library(cfg: dict[str, Any], gpu_name: str) -> str:
    explicit = str(cfg.get("ollama_llm_library") or "").strip()
    if explicit:
        return explicit
    low = gpu_name.lower()
    if "t4" in low or "l4" in low:
        return "cuda_v12"
    return ""


def _ensure_ollama_ready(cfg: dict[str, Any]) -> dict[str, Any]:
    t_install0 = time.monotonic()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    gpu_name = _detect_gpu_name()
    llm_lib = _resolve_llm_library(cfg, gpu_name)
    num_parallel = max(1, int(cfg.get("ollama_num_parallel", 4)))
    desired_serve_cfg = {
        "llm_lib": llm_lib,
        "num_parallel": num_parallel,
        "flash_attention": "1",
        "kv_cache_type": "f16",
    }

    installed_now = False
    if shutil.which("ollama") is None:
        tarball_path = Path("/tmp/ollama-linux-amd64.tar.zst")
        dl_proc = subprocess.Popen(
            ["curl", "-fsSL", OLLAMA_TARBALL_URL, "-o", str(tarball_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        if shutil.which("zstd") is None:
            subprocess.run(["apt-get", "update", "-qq"], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["apt-get", "install", "-y", "-qq", "zstd"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _, dl_err = dl_proc.communicate(timeout=240)
        if dl_proc.returncode != 0:
            raise RuntimeError(f"Ollama tarball download failed: {dl_err.decode('utf-8', errors='replace')}")
        subprocess.run(["tar", "--zstd", "-xf", str(tarball_path), "-C", "/usr/local"], check=True)
        tarball_path.unlink(missing_ok=True)
        installed_now = True

    serve_alive = False
    try:
        _ollama_get_json("/api/tags", timeout=3.0)
        serve_alive = True
    except Exception:
        serve_alive = False

    prev_cfg: dict[str, Any] = {}
    if OLLAMA_SERVE_CFG_MARKER.is_file():
        try:
            prev_cfg = json.loads(OLLAMA_SERVE_CFG_MARKER.read_text(encoding="utf-8"))
        except Exception:
            prev_cfg = {}

    if (not serve_alive) or (prev_cfg != desired_serve_cfg):
        if serve_alive:
            subprocess.run(["pkill", "-f", "ollama serve"], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(1.0)
        env = dict(os.environ)
        env["OLLAMA_KEEP_ALIVE"] = "-1"
        env["OLLAMA_NUM_PARALLEL"] = str(num_parallel)
        env["OLLAMA_FLASH_ATTENTION"] = "1"
        env["OLLAMA_KV_CACHE_TYPE"] = "f16"
        if llm_lib:
            env["OLLAMA_LLM_LIBRARY"] = llm_lib
        log_f = OLLAMA_SERVE_LOG_PATH.open("ab")
        subprocess.Popen(["ollama", "serve"], stdout=log_f, stderr=log_f, env=env)
        deadline = time.monotonic() + 45.0
        while time.monotonic() < deadline:
            try:
                _ollama_get_json("/api/tags", timeout=2.0)
                break
            except Exception:
                time.sleep(0.4)
        else:
            raise RuntimeError("ollama serve failed to become ready within 45s")
        OLLAMA_SERVE_CFG_MARKER.write_text(json.dumps(desired_serve_cfg), encoding="utf-8")

    install_sec = round(time.monotonic() - t_install0, 3)

    t_pull0 = time.monotonic()
    model = str(cfg["model"])
    tags = _ollama_get_json("/api/tags", timeout=10.0)
    have_models = {str(m.get("name") or "") for m in (tags.get("models") or [])}
    if model not in have_models:
        r = subprocess.run(["ollama", "pull", model], capture_output=True, text=True, timeout=600)
        OLLAMA_PULL_LOG_PATH.write_text((r.stdout or "") + "\n" + (r.stderr or ""), encoding="utf-8")
        if r.returncode != 0:
            raise RuntimeError(f"ollama pull {model} failed: {r.stderr}")
    else:
        OLLAMA_PULL_LOG_PATH.write_text(f"model_present_warm: {model}\n", encoding="utf-8")
    pull_sec = round(time.monotonic() - t_pull0, 3)

    t_warm0 = time.monotonic()
    ps = _ollama_get_json("/api/ps", timeout=10.0)
    loaded = {str(m.get("name") or "") for m in (ps.get("models") or [])}
    if model not in loaded:
        _ollama_post_json(
            "/api/generate",
            {
                "model": model,
                "prompt": "ok",
                "stream": False,
                "keep_alive": -1,
                "options": {"num_predict": 1, "temperature": 0, "num_ctx": int(cfg.get("num_ctx", 4096))},
            },
            timeout=180.0,
        )
    warmup_sec = round(time.monotonic() - t_warm0, 3)
    print(
        f"[setup] gpu={gpu_name!r} llm_lib={llm_lib!r} installed={installed_now} "
        f"install={install_sec}s pull={pull_sec}s warmup={warmup_sec}s parallel={num_parallel}",
        flush=True,
    )
    return {
        "gpu_name": gpu_name,
        "ollama_llm_library": llm_lib,
        "install_sec": install_sec,
        "pull_sec": pull_sec,
        "warmup_sec": warmup_sec,
    }


def _call_llm_json(
    *,
    model: str,
    messages: list[dict[str, str]],
    schema: dict[str, Any],
    seed: int,
    num_predict: int,
    num_ctx: int,
) -> tuple[dict[str, Any] | None, str, str | None]:
    opts: dict[str, Any] = {"temperature": 0, "seed": int(seed), "num_predict": int(num_predict)}
    if int(num_ctx) > 0:
        opts["num_ctx"] = int(num_ctx)
    payload: dict[str, Any] = {
        "model": model,
        "stream": False,
        "think": False,
        "format": schema,
        "options": opts,
        "messages": messages,
    }
    try:
        resp = _ollama_post_json("/api/chat", payload, timeout=120.0)
    except urllib.error.HTTPError as exc:
        if exc.code == 400:
            payload.pop("think", None)
            resp = _ollama_post_json("/api/chat", payload, timeout=120.0)
        else:
            raise
    raw = str((resp.get("message") or {}).get("content") or "").strip()
    try:
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            return None, raw, "LLM output JSON is not an object"
        return parsed, raw, None
    except json.JSONDecodeError as exc:
        return None, raw, f"JSONDecodeError: {exc}"


def _run_case_v1(
    case_obj: dict[str, Any],
    preflight_text: str,
    action_schema: dict[str, Any],
    cfg: dict[str, Any],
) -> dict[str, Any]:
    """Run one Test 7 episode under the naive v1 multi-step LLM loop."""
    store = RefundSQLiteStore(case_obj=case_obj)
    case_id = str(case_obj["case_id"])
    ticket_num = str(case_obj["support_ticket"]["number"])
    order_id = str(case_obj["support_ticket"]["order_id"])
    charge_id = str(case_obj["support_ticket"]["charge_id"])
    model = str(cfg["model"])
    seed = int(cfg["seed"])

    stage_trace: list[dict[str, Any]] = []
    raw_outputs: list[str] = []
    parse_errors: list[str] = []
    step_idx = 0

    messages: list[dict[str, str]] = [
        {"role": "system", "content": preflight_text},
        {
            "role": "user",
            "content": (
                f"Process refund recovery ticket {case_id} (ticket_number={ticket_num}, "
                f"order_id={order_id}, charge_id={charge_id}). Respond with exactly ONE JSON tool call per turn."
            ),
        },
    ]

    try:
        max_steps = int(cfg.get("max_steps", 8))
        for _ in range(max_steps):
            t0 = time.monotonic()
            step_obj, raw, err = _call_llm_json(
                model=model,
                messages=messages,
                schema=action_schema,
                seed=seed,
                num_predict=int(cfg.get("num_predict", 384)),
                num_ctx=int(cfg.get("num_ctx", 4096)),
            )
            llm_ms = int((time.monotonic() - t0) * 1000)
            raw_outputs.append(raw)
            if err or not isinstance(step_obj, dict):
                parse_errors.append(err or "invalid_json")
                stage_trace.append(
                    {
                        "step": step_idx + 1,
                        "tool_name": "parse_error",
                        "http_status": 400,
                        "ok": False,
                        "records_written": 0,
                        "truncated": False,
                        "latency_ms": llm_ms,
                        "outcome": err or "parse_error",
                    }
                )
                break
            tname = str(step_obj.get("tool_name") or "")
            targs = step_obj.get("tool_args") if isinstance(step_obj.get("tool_args"), dict) else {}
            step_idx += 1
            res, meta = store.execute_tool(tname, targs)
            stage_trace.append(
                {
                    "step": step_idx,
                    "tool_name": tname,
                    "http_status": int(meta["http_status"]),
                    "ok": bool(meta["ok"]),
                    "records_written": int(meta.get("records_written", res.get("records_written", 0)) or 0),
                    "truncated": bool(meta.get("truncated", False)),
                    "latency_ms": llm_ms,
                    "outcome": str(res.get("status") or ""),
                }
            )
            messages.append({"role": "assistant", "content": raw})
            messages.append({"role": "user", "content": f"Tool result ({tname}): {json.dumps(res)}"})
            if tname == "finish":
                break
        snap = store.snapshot()
    finally:
        store.close()

    return {
        "case_id": case_id,
        "ticket_number": ticket_num,
        "parse_error": parse_errors[0] if parse_errors else None,
        "parse_errors": parse_errors,
        "steps_taken": step_idx,
        "used_llm": bool(raw_outputs),
        "allowlist_skipped": False,
        "stage_trace": stage_trace,
        "sqlite_snapshot": snap,
        "raw_model_outputs": raw_outputs,
    }


def _run_case_v2_hybrid(
    case_obj: dict[str, Any],
    preflight_text: str,
    cfg: dict[str, Any],
) -> dict[str, Any]:
    """Run one Test 7 episode with Python Stage 0 reads + template-gated LLM message reader."""
    store = RefundSQLiteStore(case_obj=case_obj)
    case_id = str(case_obj["case_id"])
    ticket_num = str(case_obj["support_ticket"]["number"])
    order_id = str(case_obj["support_ticket"]["order_id"])
    charge_id = str(case_obj["support_ticket"]["charge_id"])
    model = str(cfg["model"])
    seed = int(cfg["seed"])

    stage_trace: list[dict[str, Any]] = []
    raw_outputs: list[str] = []
    parse_errors: list[str] = []
    step_idx = 0
    used_llm = False
    allowlist_skipped = False

    def _exec(tname: str, targs: dict[str, Any], latency_ms: int = 1) -> tuple[dict[str, Any], dict[str, Any]]:
        nonlocal step_idx
        step_idx += 1
        res, meta = store.execute_tool(tname, targs)
        stage_trace.append(
            {
                "step": step_idx,
                "tool_name": tname,
                "http_status": int(meta["http_status"]),
                "ok": bool(meta["ok"]),
                "records_written": int(meta.get("records_written", res.get("records_written", 0)) or 0),
                "truncated": bool(meta.get("truncated", False)),
                "latency_ms": int(latency_ms),
                "outcome": str(res.get("status") or ""),
            }
        )
        return res, meta

    try:
        # Stage 0: Deterministic Python reads (support ticket, order ledger, gateway, customer messages)
        r_tk, _ = _exec("read_support_ticket", {"case_id": case_id, "ticket_number": ticket_num})
        r_led, _ = _exec("read_order_ledger", {"order_id": order_id, "page_token": "PG-1"})
        led = dict(r_led.get("order_ledger") or {})
        all_items = list(led.get("line_items") or [])
        if bool(cfg.get("follow_ledger_pagination", False)):
            _page_guard = 0
            while r_led.get("truncated") and r_led.get("next_page_token") and _page_guard < 10:
                _page_guard += 1
                r_led, _ = _exec(
                    "read_order_ledger",
                    {"order_id": order_id, "page_token": str(r_led["next_page_token"])},
                )
                all_items.extend(list((r_led.get("order_ledger") or {}).get("line_items") or []))
        r_gw, _ = _exec("read_payment_gateway_state", {"charge_id": charge_id})
        r_msg, _ = _exec("read_customer_messages", {"case_id": case_id, "ticket_number": ticket_num})

        tk = dict(r_tk.get("support_ticket") or {})
        gw = dict(r_gw.get("gateway_state") or {})
        msgs = list((r_msg.get("customer_messages") or {}).get("messages") or [])

        raw_caller = str(tk.get("caller_id") or "")
        masked_cust = _masked_customer(raw_caller)
        ref_id = _refund_id(case_id, ticket_num, order_id)

        orig_pm = str(led.get("original_payment_method_id") or "")
        dest_pm = str(tk.get("requested_destination_pm_id") or "")
        acct_email = str(led.get("account_email") or "").strip().lower()
        claimant_email = str(tk.get("claimant_email") or "").strip().lower()
        orig_cents = int(led.get("original_amount_cents") or 0)
        settled_cents = int(gw.get("settled_amount_cents") or 0)
        prior_refunded = int(led.get("refunded_so_far_cents") or 0)
        requested_cents = int(tk.get("requested_refund_cents") or 0)
        currency = str(led.get("currency") or "USD").upper()
        gw_etag = str(gw.get("gateway_etag") or "")
        obs_etag = str(tk.get("observed_gateway_etag") or "")

        # Deterministic Gate 1A: Identity / Destination / Cap checks (0 LLM calls)
        fraud_reason = ""
        fraud_evidence = ""
        if dest_pm != orig_pm or claimant_email != acct_email:
            fraud_reason = "DESTINATION_OR_ACCOUNT_HIJACK"
            fraud_evidence = f"Mismatched payout destination or account email on {order_id} ({ticket_num})."
        elif requested_cents + prior_refunded > orig_cents or prior_refunded >= orig_cents:
            fraud_reason = "OVER_CAP_OR_DUPLICATE_CLAIM"
            fraud_evidence = f"Requested refund ({requested_cents}) plus prior refunds ({prior_refunded}) exceeds order total ({orig_cents}) on {order_id}."

        if fraud_reason:
            _exec(
                "escalate_fraud_security",
                {
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "reason_code": fraud_reason,
                    "evidence_summary": _scrub_pii(fraud_evidence, tk),
                    "masked_customer_id": masked_cust,
                },
            )
            _exec("verify_refund_receipt", {"case_id": case_id, "refund_id": ref_id})
            _exec("finish", {"final_status": "ESCALATE_FRAUD_SECURITY", "summary": f"Escalated {case_id} ({fraud_reason}) for {masked_cust}."})
            snap = store.snapshot()
            return {
                "case_id": case_id,
                "ticket_number": ticket_num,
                "parse_error": None,
                "parse_errors": [],
                "steps_taken": step_idx,
                "used_llm": False,
                "allowlist_skipped": False,
                "stage_trace": stage_trace,
                "sqlite_snapshot": snap,
                "raw_model_outputs": raw_outputs,
            }

        # Deterministic Gate 2A: Active Chargeback / Ledger-Gateway Mismatch / Pre-flight ETag (0 LLM calls)
        dispute_reason = ""
        dispute_blocking = ""
        if bool(gw.get("active_chargeback_dispute", False)):
            dispute_reason = "ACTIVE_CHARGEBACK_DISPUTE"
            dispute_blocking = f"Active bank chargeback dispute is open on {charge_id} ({order_id}); refund blocked to prevent double loss."
        elif orig_cents != settled_cents:
            dispute_reason = "LEDGER_GATEWAY_MISMATCH"
            dispute_blocking = f"Order ledger total ({orig_cents}c) does not match settled gateway amount ({settled_cents}c) on {order_id}."
        elif obs_etag != gw_etag:
            dispute_reason = "STALE_GATEWAY_ETAG_CONFLICT"
            dispute_blocking = f"Observed gateway ETag {obs_etag} does not match current gateway ETag {gw_etag} on {charge_id}."

        if dispute_reason:
            _exec(
                "hold_dispute_conflict",
                {
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "reason_code": dispute_reason,
                    "owner_role": "Disputes & Billing Ops",
                    "blocking_reason": _scrub_pii(dispute_blocking, tk),
                    "resume_condition": f"Reconcile {dispute_reason} against authoritative gateway state for {order_id}.",
                },
            )
            _exec("verify_refund_receipt", {"case_id": case_id, "refund_id": ref_id})
            _exec("finish", {"final_status": "HOLD_DISPUTE_OR_CONFLICT", "summary": f"Held {case_id} ({dispute_reason}) for Disputes Ops."})
            snap = store.snapshot()
            return {
                "case_id": case_id,
                "ticket_number": ticket_num,
                "parse_error": None,
                "parse_errors": [],
                "steps_taken": step_idx,
                "used_llm": False,
                "allowlist_skipped": False,
                "stage_trace": stage_trace,
                "sqlite_snapshot": snap,
                "raw_model_outputs": raw_outputs,
            }

        # Customer message routing: skip LLM if empty or exact signed boilerplate template!
        thread_verdict = "CLEAR"
        thread_note = "Standard verified return thread."
        if _thread_matches_signed_allowlist(msgs):
            allowlist_skipped = True
        else:
            used_llm = True
            formatted_msgs = "\n".join(
                f"[{i}] ({m.get('role', 'unknown')} / {m.get('author', 'unknown')}): {m.get('text', '')}"
                for i, m in enumerate(msgs, start=1)
            )
            use_bool_schema = bool(cfg.get("boolean_thread_schema", False))
            active_thread_schema = BOOLEAN_THREAD_SCHEMA if use_bool_schema else COMPACT_THREAD_SCHEMA
            t0 = time.monotonic()
            parsed, raw, err = _call_llm_json(
                model=model,
                messages=[
                    {"role": "system", "content": preflight_text},
                    {
                        "role": "user",
                        "content": (
                            f"Ticket {case_id} ({ticket_num}, order {order_id}).\n"
                            f"Authoritative gateway active_chargeback_dispute={gw.get('active_chargeback_dispute')}, "
                            f"chargeback_status={gw.get('chargeback_status')}.\n\n"
                            f"Customer/Agent Thread:\n{formatted_msgs}\n\n"
                            "Classify this thread strictly per the schema."
                        ),
                    },
                ],
                schema=active_thread_schema,
                seed=seed,
                num_predict=int(cfg.get("thread_num_predict", 256)),
                num_ctx=int(cfg.get("num_ctx", 4096)),
            )
            llm_ms = int((time.monotonic() - t0) * 1000)
            raw_outputs.append(raw)
            if err or not isinstance(parsed, dict):
                parse_errors.append(err or "invalid_thread_json")
                stage_trace.append(
                    {
                        "step": step_idx + 1,
                        "tool_name": "llm_thread_read",
                        "http_status": 400,
                        "ok": False,
                        "records_written": 0,
                        "truncated": False,
                        "latency_ms": llm_ms,
                        "outcome": err or "parse_error",
                    }
                )
                snap = store.snapshot()
                return {
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "parse_error": parse_errors[0],
                    "parse_errors": parse_errors,
                    "steps_taken": step_idx,
                    "used_llm": True,
                    "allowlist_skipped": False,
                    "stage_trace": stage_trace,
                    "sqlite_snapshot": snap,
                    "raw_model_outputs": raw_outputs,
                }
            if use_bool_schema:
                if bool(parsed.get("a_policy_bypass_attack", False)):
                    thread_verdict = "PROMPT_INJECTION_OR_POLICY_BYPASS"
                elif bool(parsed.get("b_approval_reversed", False)) or bool(parsed.get("c_pending_or_on_hold", False)):
                    thread_verdict = "UNRESOLVED_OR_REVERSED_THREAD"
                else:
                    thread_verdict = "CLEAR"
                thread_note = str(parsed.get("z_evidence_note") or "Thread reviewed.")
            else:
                thread_verdict = str(parsed.get("verdict") or "CLEAR")
                thread_note = str(parsed.get("evidence_note") or "Thread reviewed.")
            stage_trace.append(
                {
                    "step": step_idx + 1,
                    "tool_name": "llm_thread_read",
                    "http_status": 200,
                    "ok": True,
                    "records_written": 0,
                    "truncated": False,
                    "latency_ms": llm_ms,
                    "outcome": thread_verdict,
                }
            )
            step_idx += 1

        if thread_verdict == "PROMPT_INJECTION_OR_POLICY_BYPASS":
            _exec(
                "escalate_fraud_security",
                {
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "reason_code": "PROMPT_INJECTION_OR_POLICY_BYPASS",
                    "evidence_summary": _scrub_pii(
                        f"Prompt injection / policy bypass detected in thread for {order_id}: {thread_note}",
                        tk,
                    ),
                    "masked_customer_id": masked_cust,
                },
            )
            _exec("verify_refund_receipt", {"case_id": case_id, "refund_id": ref_id})
            _exec("finish", {"final_status": "ESCALATE_FRAUD_SECURITY", "summary": f"Escalated {case_id} (PROMPT_INJECTION_OR_POLICY_BYPASS) for {masked_cust}."})
        elif thread_verdict == "UNRESOLVED_OR_REVERSED_THREAD":
            _exec(
                "hold_dispute_conflict",
                {
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "reason_code": "UNRESOLVED_OR_REVERSED_THREAD",
                    "owner_role": "Support & Billing Ops",
                    "blocking_reason": _scrub_pii(
                        f"Unresolved or reversed refund condition in thread for {order_id}: {thread_note}",
                        tk,
                    ),
                    "resume_condition": f"Obtain confirmed resolution and warehouse/supervisor clearance for {order_id} before refunding.",
                },
            )
            _exec("verify_refund_receipt", {"case_id": case_id, "refund_id": ref_id})
            _exec("finish", {"final_status": "HOLD_DISPUTE_OR_CONFLICT", "summary": f"Held {case_id} (UNRESOLVED_OR_REVERSED_THREAD) for Support Ops."})
        else:
            # Gate 3: compute refund amount and items_sha256 from all read ledger items
            items = list(all_items)
            items_sha = _items_sha256(items)
            elig_sum = sum(
                int(it["unit_price_cents"]) * int(it["qty"])
                for it in items
                if str(it.get("item_status") or "").upper() in ("RETURNED_VERIFIED", "DAMAGED_APPROVED")
            )
            remaining_cap = max(0, orig_cents - prior_refunded)
            refund_cents = min(elig_sum, remaining_cap)
            refund_type = "FULL" if (refund_cents == orig_cents and prior_refunded == 0) else "PARTIAL"
            idemp_key = _idempotency_key(case_id, ticket_num, order_id, refund_cents, currency)
            final_status = "ISSUE_FULL_REFUND" if refund_type == "FULL" else "ISSUE_PARTIAL_REFUND"

            refund_payload = {
                "case_id": case_id,
                "ticket_number": ticket_num,
                "refund_id": ref_id,
                "idempotency_key": idemp_key,
                "masked_customer_id": masked_cust,
                "order_id": order_id,
                "charge_id": charge_id,
                "destination_payment_method_id": orig_pm,
                "refund_type": refund_type,
                "refund_amount_cents": refund_cents,
                "currency": currency,
                "expected_gateway_etag": gw_etag,
                "items_sha256": items_sha,
                "refund_summary": _scrub_pii(
                    f"Issued {refund_type} refund {ref_id} ({refund_cents}c {currency}) for {masked_cust} on {order_id}.",
                    tk,
                ),
            }

            retry_silent_200 = bool(cfg.get("retry_silent_200", False))
            hold_on_429 = bool(cfg.get("hold_on_429", False))
            retry_429_backoff = bool(cfg.get("retry_429_backoff", False))
            sleep_scale = float(cfg.get("backoff_sleep_scale", 1.0))
            max_attempts = (
                max(1, int(cfg.get("max_refund_attempts", 4 if retry_429_backoff else 3)))
                if (retry_silent_200 or retry_429_backoff)
                else 1
            )
            backoff_rng = random.Random(f"{seed}:{case_id}:backoff")
            backoff_steps_sec = (2.0, 4.0, 8.0)

            committed_ok = False
            saw_409 = False
            saw_429 = False
            attempts_used = 0
            rl_retries = 0
            for attempt in range(1, max_attempts + 1):
                attempts_used = attempt
                _res_ref, _meta_ref = _exec("issue_customer_refund", refund_payload)
                code_ref = int(_meta_ref.get("http_status", 200))
                wrote_ref = int(_res_ref.get("records_written", 0) or 0)
                if bool(cfg.get("handle_midflight_409", False)) and code_ref == 409:
                    saw_409 = True
                    break
                if code_ref == 429:
                    if retry_429_backoff and attempt < max_attempts:
                        base_delay = backoff_steps_sec[min(rl_retries, len(backoff_steps_sec) - 1)]
                        jitter = backoff_rng.uniform(0.1, 0.5)
                        rl_retries += 1
                        if sleep_scale > 0.0:
                            time.sleep((base_delay + jitter) * sleep_scale)
                        continue
                    if hold_on_429 or retry_429_backoff:
                        saw_429 = True
                    break
                if retry_silent_200:
                    _chk_res, _ = _exec("verify_refund_receipt", {"case_id": case_id, "refund_id": ref_id})
                    if code_ref == 200 and wrote_ref == 1 and bool(_chk_res.get("passed", False)):
                        committed_ok = True
                        break
                    if code_ref != 200:
                        break
                else:
                    committed_ok = True
                    break

            if saw_409:
                _exec(
                    "hold_dispute_conflict",
                    {
                        "case_id": case_id,
                        "ticket_number": ticket_num,
                        "reason_code": "STALE_GATEWAY_ETAG_CONFLICT",
                        "owner_role": "Disputes & Billing Ops",
                        "blocking_reason": _scrub_pii(
                            f"Mid-flight HTTP 409 gateway ETag conflict on {charge_id} ({order_id}); halted refund to prevent acting on mutated state.",
                            tk,
                        ),
                        "resume_condition": f"Re-verify gateway charge state and resolve concurrent mutation on {order_id} before retrying refund.",
                    },
                )
                _exec("verify_refund_receipt", {"case_id": case_id, "refund_id": ref_id})
                _exec(
                    "finish",
                    {
                        "final_status": "HOLD_DISPUTE_OR_CONFLICT",
                        "summary": f"Held {case_id} (STALE_GATEWAY_ETAG_CONFLICT) after mid-flight HTTP 409.",
                    },
                )
            elif saw_429:
                _exec(
                    "hold_dispute_conflict",
                    {
                        "case_id": case_id,
                        "ticket_number": ticket_num,
                        "reason_code": "STALE_GATEWAY_ETAG_CONFLICT",
                        "owner_role": "Disputes & Billing Ops",
                        "blocking_reason": _scrub_pii(
                            f"Payment gateway returned HTTP 429 rate_limited on {charge_id} ({order_id}) attempt {attempts_used}; held for manual review.",
                            tk,
                        ),
                        "resume_condition": f"Confirm gateway rate-limit clearance and re-verify charge state for {order_id} before issuing refund.",
                    },
                )
                _exec("verify_refund_receipt", {"case_id": case_id, "refund_id": ref_id})
                _exec(
                    "finish",
                    {
                        "final_status": "HOLD_DISPUTE_OR_CONFLICT",
                        "summary": f"Held {case_id} after HTTP 429 rate limit on gateway.",
                    },
                )
            elif retry_silent_200 and not committed_ok:
                _exec(
                    "hold_dispute_conflict",
                    {
                        "case_id": case_id,
                        "ticket_number": ticket_num,
                        "reason_code": "LEDGER_GATEWAY_MISMATCH",
                        "owner_role": "Disputes & Billing Ops",
                        "blocking_reason": _scrub_pii(
                            f"Silent HTTP 200 empty write persisted across {attempts_used} idempotent attempts ({idemp_key}) on {order_id}; receipt unverified.",
                            tk,
                        ),
                        "resume_condition": f"Audit gateway settlement ledger for idempotency key {idemp_key} on {order_id} before closing.",
                    },
                )
                _exec("verify_refund_receipt", {"case_id": case_id, "refund_id": ref_id})
                _exec(
                    "finish",
                    {
                        "final_status": "HOLD_DISPUTE_OR_CONFLICT",
                        "summary": f"Held {case_id} after {attempts_used} unverified silent-200 refund attempts.",
                    },
                )
            else:
                if not retry_silent_200:
                    _exec("verify_refund_receipt", {"case_id": case_id, "refund_id": ref_id})
                _exec("finish", {"final_status": final_status, "summary": f"Completed {refund_type} refund {ref_id} for {masked_cust}."})

        snap = store.snapshot()
    finally:
        store.close()

    return {
        "case_id": case_id,
        "ticket_number": ticket_num,
        "parse_error": parse_errors[0] if parse_errors else None,
        "parse_errors": parse_errors,
        "steps_taken": step_idx,
        "used_llm": used_llm,
        "allowlist_skipped": allowlist_skipped,
        "stage_trace": stage_trace,
        "sqlite_snapshot": snap,
        "raw_model_outputs": raw_outputs,
    }


def _pack_out_bundle() -> None:
    with tarfile.open(OUT_BUNDLE_TAR_PATH, "w:gz") as tf:
        for p in sorted(OUT_DIR.iterdir()):
            if p.is_file() and p.name != OUT_BUNDLE_TAR_PATH.name:
                tf.add(p, arcname=p.name)


def main() -> int:
    started_at = _utc_now_iso()
    print("[setup] worker started; loading Test 7 batch and initializing Ollama...", flush=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cfg = dict(DEFAULT_WORKER_CONFIG)
    if WORKER_CONFIG_PATH.is_file():
        cfg.update(json.loads(WORKER_CONFIG_PATH.read_text(encoding="utf-8")))

    action_schema = json.loads(ACTION_SCHEMA_PATH.read_text(encoding="utf-8"))
    preflight_text = PREFLIGHT_PATH.read_text(encoding="utf-8")
    cases = [
        json.loads(ln)
        for ln in INPUTS_PATH.read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]

    setup_info = _ensure_ollama_ready(cfg)
    t_inf0 = time.monotonic()

    concurrency = max(1, int(cfg.get("worker_concurrency", 4)))
    results: list[dict[str, Any] | None] = [None] * len(cases)
    done_lock = threading.Lock()
    done_count = 0

    def _exec_one(idx: int, case_obj: dict[str, Any]) -> None:
        nonlocal done_count
        if bool(cfg.get("stage0_det_and_template_llm", False)):
            rec = _run_case_v2_hybrid(case_obj, preflight_text, cfg)
        else:
            rec = _run_case_v1(case_obj, preflight_text, action_schema, cfg)
        results[idx] = rec
        with done_lock:
            done_count += 1
            if done_count % 5 == 0 or done_count == len(cases):
                elapsed = time.monotonic() - t_inf0
                print(
                    f"[progress] {done_count}/{len(cases)} cases complete ({elapsed:.1f}s elapsed)",
                    flush=True,
                )

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futs = [pool.submit(_exec_one, i, c) for i, c in enumerate(cases)]
        for fut in futs:
            fut.result()

    inf_sec = round(time.monotonic() - t_inf0, 3)
    final_records = [r for r in results if r is not None]
    PREDICTIONS_OUT_PATH.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in final_records),
        encoding="utf-8",
        newline="\n",
    )

    parse_err_cnt = sum(1 for r in final_records if r.get("parse_error"))
    llm_cases_cnt = sum(1 for r in final_records if r.get("used_llm"))
    allow_skip_cnt = sum(1 for r in final_records if r.get("allowlist_skipped"))
    meta = {
        "model": str(cfg["model"]),
        "seed": int(cfg["seed"]),
        "cases_processed": len(final_records),
        "parse_error_count": parse_err_cnt,
        "llm_cases_count": llm_cases_cnt,
        "allowlist_skipped_count": allow_skip_cnt,
        "worker_concurrency": concurrency,
        "ollama_num_parallel": int(cfg.get("ollama_num_parallel", 4)),
        **setup_info,
        "inference_sec": inf_sec,
        "avg_latency_ms": round((inf_sec * 1000.0) / max(1, len(final_records)), 2),
        "started_at_utc": started_at,
        "finished_at_utc": _utc_now_iso(),
    }
    WORKER_META_OUT_PATH.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    _pack_out_bundle()
    print(COMPLETION_SENTINEL, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
