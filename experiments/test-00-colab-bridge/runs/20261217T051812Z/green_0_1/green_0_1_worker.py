"""Green 0.1 remote smoke worker."""
import hashlib
import json
import os
from pathlib import Path
import subprocess

os.makedirs("/content/hansei_job/out", exist_ok=True)

smi = subprocess.run(
    ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
    capture_output=True,
    text=True,
    check=True,
)
lines = [ln.strip() for ln in smi.stdout.splitlines() if ln.strip()]
if not lines:
    raise RuntimeError("nvidia-smi returned no GPU lines")
gpu_name, mem_mb_raw = [part.strip() for part in lines[0].split(",", 1)]
gpu_vram_mb = int(float(mem_mb_raw))

payload_path = Path("/content/hansei_job/payload.json")
payload_bytes = payload_path.read_bytes()
payload_sha256 = hashlib.sha256(payload_bytes).hexdigest()
payload = json.loads(payload_bytes.decode("utf-8"))

out_doc = {
    "seed": payload["seed"],
    "test": payload["test"],
    "gpu_name": gpu_name,
    "gpu_vram_mb": gpu_vram_mb,
    "payload_sha256": payload_sha256,
    "status": "ok",
}
out_path = Path("/content/hansei_job/out/smoke_out.json")
out_path.write_text(json.dumps(out_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
print(json.dumps(out_doc))
print('__HANSEI_JOB_OK__')
