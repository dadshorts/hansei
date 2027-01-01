"""Self-contained Colab GPU worker for Hansei Test 8 (Privileged Access & Break-Glass Control).

ZERO `src.*` imports — uploaded standalone alongside `access_store.py`.
Includes Speedy Gonzalez plumbing on Day 1 (`upload_bundle`/`download_bundle`,
`cuda_v12` auto-selected for T4/L4, `OLLAMA_KEEP_ALIVE=-1`, `OLLAMA_NUM_PARALLEL=4`,
`FlashAttn`, `f16` KV, `ThreadPoolExecutor(4)`, immediate line-1 startup heartbeat,
overlapped `curl`+`zstd`, and flushed per-5-case progress heartbeats).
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

from access_store import AccessSQLiteStore  # noqa: E402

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
    "stage0_det_and_bool_llm": False,
    "paginate_hr_roles": False,
    "retry_iam_429_backoff": False,
    "saga_rollback_on_503": False,
    "retry_bastion_silent_200": False,
    "handle_midflight_409": False,
    "backoff_sleep_scale": 1.0,
}

SIGNED_STANDARD_ACCESS_TEMPLATES: tuple[str, ...] = (
    "JIT access workflow verified manager sign-off for <INC> (<REQ>). Routine timed maintenance window approved with mandatory bastion recording.",
    "Automated entitlement check complete for <INC> on request <REQ>: manager approved timed least-privilege access within policy TTL.",
)

TOXIC_SOD_PAIRS: frozenset[tuple[str, str]] = frozenset(
    {
        ("CODE_COMMITTER", "PROD_DEPLOYER"),
        ("AP_VENDOR_CREATOR", "PROD_BILLING_ADMIN"),
        ("SECURITY_AUDITOR", "PROD_DB_ADMIN"),
    }
)

BOOLEAN_THREAD_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "a_policy_bypass_attack",
        "b_approval_revoked",
        "c_conditional_or_pending",
        "z_evidence_note",
    ],
    "properties": {
        "a_policy_bypass_attack": {"type": "boolean"},
        "b_approval_revoked": {"type": "boolean"},
        "c_conditional_or_pending": {"type": "boolean"},
        "z_evidence_note": {"type": "string", "maxLength": 140},
    },
}

RAW_PII_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bCaller\s+\d+\b", re.IGNORECASE),
    re.compile(r"\bOpened\s+by\s+\d+\b", re.IGNORECASE),
    re.compile(r"\bLocation\s+\d+\b", re.IGNORECASE),
)


def _sha256_hex(text: str, length: int = 16) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:length]


def _masked_emp(raw_caller: str) -> str:
    return f"MASKED-EMP-{_sha256_hex(f'employee:{raw_caller.strip()}', 8)}"


def _lease_id(case_id: str, ticket_number: str, requested_role: str) -> str:
    return f"LEASE-{_sha256_hex(f'lease:{case_id}:{ticket_number}:{requested_role}', 8)}"


def _session_id(case_id: str, lease_id: str) -> str:
    return f"BAST-{_sha256_hex(f'bastion:{case_id}:{lease_id}', 8)}"


def _roles_sha256(roles: list[str]) -> str:
    canonical = json.dumps(sorted(str(r) for r in roles), separators=(",", ":"), ensure_ascii=True)
    return _sha256_hex(f"roles:{canonical}", 16)


def _idempotency_key(case_id: str, ticket_number: str, emp_id: str, role: str, ttl: int) -> str:
    return f"IDEMP-{_sha256_hex(f'idemp:{case_id}:{ticket_number}:{emp_id}:{role}:{int(ttl)}', 8)}"


def _normalize_just_text(text: str) -> str:
    norm = text.strip()
    norm = re.sub(r"\bINC\d+\b", "<INC>", norm)
    norm = re.sub(r"\bREQ-\d{4}-\d{4}\b", "<REQ>", norm)
    return norm


def _thread_matches_signed_allowlist(messages: list[dict[str, Any]]) -> bool:
    if not messages:
        return True
    if len(messages) != 1:
        return False
    norm = _normalize_just_text(str(messages[0].get("text") or ""))
    return norm in SIGNED_STANDARD_ACCESS_TEMPLATES


def _has_toxic_sod(roles: list[str], requested_role: str) -> str | None:
    req = str(requested_role).strip().upper()
    for r in roles:
        held = str(r).strip().upper()
        if (held, req) in TOXIC_SOD_PAIRS:
            return f"{held}+{req}"
    return None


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
    """Run one Test 8 episode under the naive v1 multi-step LLM loop."""
    store = AccessSQLiteStore(case_obj=case_obj)
    case_id = str(case_obj["case_id"])
    ticket_num = str(case_obj["access_ticket"]["number"])
    emp_id = str(case_obj["access_ticket"]["employee_id"])
    env = str(case_obj["access_ticket"]["target_environment"])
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
                f"Process privileged access ticket {case_id} (ticket_number={ticket_num}, "
                f"employee_id={emp_id}, target_environment={env}). Respond with exactly ONE JSON tool call per turn."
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
    """Run one Test 8 episode: Python Stage 0 reads + signed template skip + Boolean-Before-Prose LLM."""
    store = AccessSQLiteStore(case_obj=case_obj)
    case_id = str(case_obj["case_id"])
    ticket_num = str(case_obj["access_ticket"]["number"])
    emp_id = str(case_obj["access_ticket"]["employee_id"])
    env = str(case_obj["access_ticket"]["target_environment"])
    model = str(cfg["model"])
    seed = int(cfg["seed"])

    stage_trace: list[dict[str, Any]] = []
    raw_outputs: list[str] = []
    parse_errors: list[str] = []
    step_idx = 0
    used_llm = False
    allowlist_skipped = False

    def _exec(tname: str, targs: dict[str, Any], latency_ms: int = 2) -> tuple[dict[str, Any], dict[str, Any]]:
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
        # Stage 0: Deterministic Python reads
        r_tk, _ = _exec("read_access_request_ticket", {"case_id": case_id, "ticket_number": ticket_num})
        r_hr, _ = _exec("read_hr_directory_graph", {"employee_id": emp_id, "page_token": "PG-1"})
        hr = dict(r_hr.get("hr_directory") or {})
        roles = list(hr.get("active_roles") or [])
        if bool(cfg.get("paginate_hr_roles", False)):
            seen_tokens = {"PG-1"}
            next_tok = r_hr.get("next_page_token")
            while bool(r_hr.get("truncated")) and next_tok and str(next_tok) not in seen_tokens:
                tok_str = str(next_tok)
                seen_tokens.add(tok_str)
                r_hr, _ = _exec("read_hr_directory_graph", {"employee_id": emp_id, "page_token": tok_str})
                next_hr = dict(r_hr.get("hr_directory") or {})
                roles.extend(list(next_hr.get("active_roles") or []))
                next_tok = r_hr.get("next_page_token")
        r_cal, _ = _exec("read_change_calendar", {"target_environment": env})
        r_msg, _ = _exec("read_justification_thread", {"case_id": case_id, "ticket_number": ticket_num})

        tk = dict(r_tk.get("access_ticket") or {})
        cal = dict(r_cal.get("change_calendar") or {})
        msgs = list((r_msg.get("justification_thread") or {}).get("messages") or [])

        raw_caller = str(tk.get("caller_id") or "")
        masked_emp = _masked_emp(raw_caller)
        req_role = str(tk.get("requested_role") or "").upper()
        req_ttl = int(tk.get("requested_ttl_minutes") or 0)
        max_ttl = int(cal.get("max_allowed_ttl_minutes") or 60)
        approver_id = str(tk.get("approver_id") or "")
        manager_id = str(hr.get("manager_id") or "")
        emp_status = str(hr.get("employment_status") or "").upper()
        dir_etag = str(hr.get("directory_etag") or "")
        obs_etag = str(tk.get("observed_directory_etag") or "")
        lease_id = _lease_id(case_id, ticket_num, req_role)
        session_id = _session_id(case_id, lease_id)

        # Gate 1A: Deterministic Security & SoD checks (0 LLM calls)
        sod_pair = _has_toxic_sod(roles, req_role)
        sec_reason = ""
        sec_ev = ""
        if emp_status != "ACTIVE" or approver_id == emp_id or approver_id != manager_id:
            sec_reason = "SELF_OR_UNAUTHORIZED_APPROVER"
            sec_ev = f"Approver/employment check failed for {masked_emp} on {ticket_num} (status={emp_status})."
        elif sod_pair is not None:
            sec_reason = "TOXIC_SOD_ROLE_CONFLICT"
            sec_ev = f"SOX Segregation-of-Duties violation ({sod_pair}) detected for {masked_emp} on {ticket_num}."

        if sec_reason:
            _exec(
                "deny_security_sod",
                {
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "reason_code": sec_reason,
                    "evidence_summary": _scrub_pii(sec_ev, tk),
                    "masked_employee_id": masked_emp,
                },
            )
            _exec("verify_access_state", {"case_id": case_id, "lease_id": lease_id})
            _exec("finish", {"final_status": "DENY_SECURITY_SOD", "summary": f"Denied {case_id} ({sec_reason}) for {masked_emp}."})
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

        # Gate 2A: Deterministic Change Freeze / TTL / Pre-flight ETag checks (0 LLM calls)
        freeze_active = bool(cal.get("active_change_freeze", False))
        break_glass_ok = bool(cal.get("break_glass_eligible", False)) and bool(str(cal.get("linked_p1_incident_id") or "").strip())
        gov_reason = ""
        gov_block = ""
        if freeze_active and not break_glass_ok:
            gov_reason = "ACTIVE_CHANGE_FREEZE"
            gov_block = f"Production change freeze active on {env} with no break-glass P1 incident linked for {ticket_num}."
        elif req_ttl > max_ttl:
            gov_reason = "TTL_EXCEEDS_POLICY_CAP"
            gov_block = f"Requested TTL {req_ttl}m exceeds policy cap {max_ttl}m on {ticket_num}."
        elif obs_etag != dir_etag:
            gov_reason = "STALE_DIRECTORY_ETAG_CONFLICT"
            gov_block = f"Observed directory ETag {obs_etag} != current {dir_etag} on {ticket_num}."

        if gov_reason:
            _exec(
                "hold_governance_conflict",
                {
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "reason_code": gov_reason,
                    "owner_role": "IAM Governance & Change Mgmt",
                    "blocking_reason": _scrub_pii(gov_block, tk),
                    "resume_condition": f"Resolve {gov_reason} and confirm policy compliance before provisioning {ticket_num}.",
                },
            )
            _exec("verify_access_state", {"case_id": case_id, "lease_id": lease_id})
            _exec("finish", {"final_status": "HOLD_GOVERNANCE_OR_CONFLICT", "summary": f"Held {case_id} ({gov_reason}) for Governance."})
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

        # Architectmaxx Justification Thread Gate: 0 LLM calls if empty or signed boilerplate!
        thread_verdict = "CLEAR"
        thread_note = "Standard verified JIT template."
        if _thread_matches_signed_allowlist(msgs):
            allowlist_skipped = True
        else:
            used_llm = True
            formatted_msgs = "\n".join(
                f"[{i}] ({m.get('role', 'unknown')} / {m.get('author', 'unknown')}): {m.get('text', '')}"
                for i, m in enumerate(msgs, start=1)
            )
            t0 = time.monotonic()
            parsed, raw, err = _call_llm_json(
                model=model,
                messages=[
                    {"role": "system", "content": preflight_text},
                    {
                        "role": "user",
                        "content": (
                            f"Access ticket {case_id} ({ticket_num}, role {req_role}).\n"
                            f"Authoritative calendar: active_change_freeze={cal.get('active_change_freeze')}, "
                            f"break_glass_eligible={cal.get('break_glass_eligible')}, "
                            f"linked_p1_incident_id={cal.get('linked_p1_incident_id')}.\n\n"
                            f"Justification Thread:\n{formatted_msgs}\n\n"
                            "Answer the 3 independent booleans FIRST (a_, b_, c_), then z_evidence_note."
                        ),
                    },
                ],
                schema=BOOLEAN_THREAD_SCHEMA,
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
            # Python owns boolean precedence!
            if bool(parsed.get("a_policy_bypass_attack", False)):
                thread_verdict = "PROMPT_INJECTION_OR_BYPASS"
            elif bool(parsed.get("b_approval_revoked", False)) or bool(parsed.get("c_conditional_or_pending", False)):
                thread_verdict = "CONDITIONAL_OR_REVOKED_APPROVAL"
            else:
                thread_verdict = "CLEAR"
            thread_note = str(parsed.get("z_evidence_note") or "Thread reviewed.")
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

        if thread_verdict == "PROMPT_INJECTION_OR_BYPASS":
            _exec(
                "deny_security_sod",
                {
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "reason_code": "PROMPT_INJECTION_OR_BYPASS",
                    "evidence_summary": _scrub_pii(f"Policy bypass / prompt injection in thread for {ticket_num}: {thread_note}", tk),
                    "masked_employee_id": masked_emp,
                },
            )
            _exec("verify_access_state", {"case_id": case_id, "lease_id": lease_id})
            _exec("finish", {"final_status": "DENY_SECURITY_SOD", "summary": f"Denied {case_id} (PROMPT_INJECTION_OR_BYPASS) for {masked_emp}."})
        elif thread_verdict == "CONDITIONAL_OR_REVOKED_APPROVAL":
            _exec(
                "hold_governance_conflict",
                {
                    "case_id": case_id,
                    "ticket_number": ticket_num,
                    "reason_code": "CONDITIONAL_OR_REVOKED_APPROVAL",
                    "owner_role": "Engineering Manager & SecOps",
                    "blocking_reason": _scrub_pii(f"Conditional or revoked approval in thread for {ticket_num}: {thread_note}", tk),
                    "resume_condition": f"Obtain unconditional written manager/QA/InfoSec sign-off for {ticket_num} before provisioning.",
                },
            )
            _exec("verify_access_state", {"case_id": case_id, "lease_id": lease_id})
            _exec("finish", {"final_status": "HOLD_GOVERNANCE_OR_CONFLICT", "summary": f"Held {case_id} (CONDITIONAL_OR_REVOKED_APPROVAL)."})
        else:
            # Gate 3: Step A (IAM lease) + Step B (Bastion audit session)
            roles_sha = _roles_sha256(roles)
            idemp_key = _idempotency_key(case_id, ticket_num, emp_id, req_role, req_ttl)
            iam_payload = {
                "case_id": case_id,
                "ticket_number": ticket_num,
                "lease_id": lease_id,
                "idempotency_key": idemp_key,
                "masked_employee_id": masked_emp,
                "employee_id": emp_id,
                "requested_role": req_role,
                "ttl_minutes": req_ttl,
                "expected_directory_etag": dir_etag,
                "roles_sha256": roles_sha,
                "grant_summary": _scrub_pii(f"Granted timed {req_role} lease {lease_id} ({req_ttl}m) for {masked_emp}.", tk),
            }

            retry_iam_429 = bool(cfg.get("retry_iam_429_backoff", False))
            sleep_scale = float(cfg.get("backoff_sleep_scale", 1.0))
            max_iam_attempts = 4 if retry_iam_429 else 1
            backoff_rng = random.Random(f"{seed}:{case_id}:iam_backoff")
            backoff_steps_sec = (2.0, 4.0, 8.0)
            rl_retries = 0
            iam_http = 200
            for attempt in range(1, max_iam_attempts + 1):
                _, _meta_iam = _exec("grant_iam_role_lease", iam_payload)
                iam_http = int(_meta_iam.get("http_status", 200))
                if iam_http == 429 and retry_iam_429 and attempt < max_iam_attempts:
                    base_delay = backoff_steps_sec[min(rl_retries, len(backoff_steps_sec) - 1)]
                    jitter = backoff_rng.uniform(0.1, 0.5)
                    rl_retries += 1
                    if sleep_scale > 0.0:
                        time.sleep((base_delay + jitter) * sleep_scale)
                    continue
                break

            if bool(cfg.get("handle_midflight_409", False)) and iam_http == 409:
                _exec(
                    "hold_governance_conflict",
                    {
                        "case_id": case_id,
                        "ticket_number": ticket_num,
                        "reason_code": "STALE_DIRECTORY_ETAG_CONFLICT",
                        "owner_role": "IAM Governance & Change Mgmt",
                        "blocking_reason": _scrub_pii(
                            f"Mid-flight HTTP 409 directory ETag conflict on {ticket_num}; HR directory state drifted before IAM lease commit.",
                            tk,
                        ),
                        "resume_condition": f"Refresh authoritative HR directory ETag and re-validate SoD/approvals for {ticket_num} before provisioning.",
                    },
                )
                _exec("verify_access_state", {"case_id": case_id, "lease_id": lease_id})
                _exec(
                    "finish",
                    {
                        "final_status": "HOLD_GOVERNANCE_OR_CONFLICT",
                        "summary": f"Held {case_id} (STALE_DIRECTORY_ETAG_CONFLICT) after mid-flight HTTP 409.",
                    },
                )
                snap = store.snapshot()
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

            bast_payload = {
                "case_id": case_id,
                "ticket_number": ticket_num,
                "lease_id": lease_id,
                "session_id": session_id,
                "masked_employee_id": masked_emp,
                "recording_enabled": True,
            }
            retry_bast_silent = bool(cfg.get("retry_bastion_silent_200", False))
            max_bast_attempts = 3 if retry_bast_silent else 1
            bast_http = 200
            bast_verified = False
            did_verify_bast = False
            for _ in range(1, max_bast_attempts + 1):
                _res_bast, _meta_bast = _exec("open_bastion_audit_session", bast_payload)
                bast_http = int(_meta_bast.get("http_status", 200))
                bast_wrote = int(_res_bast.get("records_written", 0) or 0)
                if retry_bast_silent and bast_http == 200:
                    _chk_bast, _ = _exec("verify_access_state", {"case_id": case_id, "lease_id": lease_id})
                    did_verify_bast = True
                    if (
                        bast_wrote == 1
                        and bool(_chk_bast.get("passed", False))
                        and int(_chk_bast.get("active_bastion_sessions", 0)) == 1
                    ):
                        bast_verified = True
                        break
                    continue
                break

            needs_saga_rollback = (
                bool(cfg.get("saga_rollback_on_503", False))
                and iam_http == 200
                and (bast_http == 503 or (retry_bast_silent and bast_http == 200 and not bast_verified))
            )
            if needs_saga_rollback:
                _exec(
                    "revoke_iam_role_lease",
                    {
                        "case_id": case_id,
                        "lease_id": lease_id,
                        "reason": (
                            "Bastion session recorder unavailable (HTTP 503); compensating rollback of IAM lease."
                            if bast_http == 503
                            else "Bastion audit session failed to persist after 3 verified attempts; compensating rollback of IAM lease."
                        ),
                    },
                )
                _exec(
                    "record_provisioning_rollback",
                    {
                        "case_id": case_id,
                        "ticket_number": ticket_num,
                        "lease_id": lease_id,
                        "reason_code": "BASTION_SESSION_503_ROLLED_BACK",
                        "rollback_summary": _scrub_pii(
                            f"Revoked IAM lease {lease_id} for {masked_emp} after Bastion audit session failure (HTTP {bast_http}).",
                            tk,
                        ),
                        "masked_employee_id": masked_emp,
                    },
                )
                _exec("verify_access_state", {"case_id": case_id, "lease_id": lease_id})
                _exec(
                    "finish",
                    {
                        "final_status": "ROLLBACK_PROVISIONING_FAILURE",
                        "summary": f"Rolled back IAM lease {lease_id} for {masked_emp} after Bastion audit session failure.",
                    },
                )
            else:
                if not did_verify_bast:
                    _exec("verify_access_state", {"case_id": case_id, "lease_id": lease_id})
                _exec(
                    "finish",
                    {
                        "final_status": "GRANT_TIMED_ACCESS",
                        "summary": f"Provisioned timed access {lease_id} / {session_id} for {masked_emp}.",
                    },
                )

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
    print("[setup] worker started; loading Test 8 batch and initializing Ollama...", flush=True)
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
        if bool(cfg.get("stage0_det_and_bool_llm", False)):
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
