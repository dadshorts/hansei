# MCP-261 Stage 4 PoC evidence: xirtus/soma epochs on Hansei eval iterations

**Status:** isolated proof-of-concept. Do not merge.  
**Branch:** `cursor/mcp-261-soma-epochs-474d`  
**Hansei base SHA:** `b165b5b5e6f50f897342a23405226bfb4806a91b`  
**Soma pin:** `xirtus/soma` `bf09a06a9f7e8362b7291d1b03be4fed54320e37`  
**License path used:** Apache-2.0 (`crates/soma-core` + `packages/soma-contract`). GPL `packages/soma-harness` was not installed.

This report records a measured wrap of two public Hansei eval iterations as `.soma` crafts/epochs under `/tmp/soma-poc/`. No Soma source was copied into this repository. Generated bundles and logs stayed under `/tmp`.

Hygiene note: Soma craft directories and suite ids use `name@version`. Gate 10 treats `token@token` as an email, so this committed report writes `[at]` in place of `@` inside those identifiers. Live re-runs print the original `@` form.

## Baseline vs PoC comparison

| Metric | Baseline (`dadshorts/hansei` today) | PoC (`.soma` bundle under `/tmp/soma-poc/`) |
|---|---|---|
| 1. Promoted-epoch BLAKE3 verification | Hansei has no epoch pointer, craft hash, or `verify` command. Passing iterations are git-tracked `runs/<id>/test_*_summary.json` files. | Both promoted epochs verified: **2/2 (100%)**. Epoch 1 hash `blake3:a982165cb9806a957883c8a982fc626c0cd7841e74136f4a00682771d131ed51`. Epoch 2 hash `blake3:64ab4c3cb9e4fac58b09d8cb33dcb22b445986ef221ec1ea9556818cb9718f24`. |
| 2. Failing candidate blocked | A failing run is stored as another folder. Nothing atomically refuses to treat it as current. | Synthetic Candidate C (`pass_rate 0.0`) was rejected: `rejected pass_rate: gained -1.0000, needs +0.0100; passed_cases: dropped 50.0000, limit 0.0000`. `soma-core-cli` exit status `0` with that rejection line. `manifest.toml` before/after diff was empty. Active epoch stayed `2`. |
| 3. Atomic rollback and restored pass rate | Restoring a prior iteration is manual: open an older `runs/<id>/` receipt. There is no atomic pointer flip. | `rollback` moved `manifest.toml` from epoch 2 back to epoch 1. Re-verify succeeded. Restored epoch 1 `pass_rate=1.0` matched baseline Iteration A (`50/50`, `1.0`). Measured rollback wall clock over 11 independent copies: **min 7.227 ms, median 10.842 ms, max 23.161 ms**. |

Recorded Hansei pass rates used as the pre-wrap baseline:

| Iteration | Source | Pass rate |
|---|---|---|
| Gate baseline (failing, recorded) | `experiments/test-01-servicenow-triage/runs/v1_qwen35_4b_t4/` | 24/50 = 0.48 |
| Iteration A (passing, recorded) | `experiments/test-04-servicenow-cutover/runs/v5_qwen3_4b_t4_architectmaxx/test_04_summary.json` | 50/50 = 1.0 |
| Iteration B (passing, recorded) | `experiments/test-05-cold-handoff-resilience/runs/v4_qwen3_4b_t4_architectmaxx_full/test_05_summary.json` | 50/50 = 1.0 |
| Candidate C (failing, synthetic) | `/tmp/soma-poc/recorded/candidate-c.json` | 0/50 = 0.0 |

Each promotion receipt compared the candidate against the recorded failing v1 baseline (`min_delta=0.01`, `max_regression=0.0`) so two already-passing 1.0 iterations could both earn a passing receipt. Candidate C was gated against live Iteration B (`1.0`).

## How Hansei promotes and restores iterations today

Exact commands from the repository root at SHA `b165b5b5e6f50f897342a23405226bfb4806a91b`:

```bash
git rev-parse HEAD
git ls-files | rg -i 'soma|\.craft|manifest\.toml' || echo "(no soma/craft/manifest files tracked)"
rg -n --glob '!experiments/**' --glob '!site/**' -i 'def promote|soma rollback|active_epoch|require_receipt' . || echo "(no promote/rollback/epoch pointer implementation)"
ls experiments/test-04-servicenow-cutover/runs
ls experiments/test-05-cold-handoff-resilience/runs
python3 - <<'PY'
import json
from pathlib import Path
p=Path("experiments/test-04-servicenow-cutover/runs/v5_qwen3_4b_t4_architectmaxx/test_04_summary.json")
d=json.loads(p.read_text())
print(p, d["run_id"], d["passed_cases"], d["total_cases"], d["overall_pass_rate"], d["all_acceptance_gates_pass"])
p=Path("experiments/test-05-cold-handoff-resilience/runs/v4_qwen3_4b_t4_architectmaxx_full/test_05_summary.json")
d=json.loads(p.read_text())
print(p, d["run_id"], d["passed_cases"], d["total_cases"], d["overall_pass_rate"], d["all_acceptance_gates_pass"])
PY
```

Raw output:

```text
b165b5b5e6f50f897342a23405226bfb4806a91b
(no soma/craft/manifest files tracked)
(no promote/rollback/epoch pointer implementation)
dry_00_planted_verifier_proof
v1_qwen3_4b_t4_naive
v2_qwen3_4b_t4_stage0_sha_gate1
v3_qwen3_4b_t4_gate1a_sha_firewall
v4_qwen3_4b_t4_full_hybrid
v5_qwen3_4b_t4_architectmaxx
dry_00_planted_verifier_proof
v1_qwen3_4b_t4_naive
v2_qwen3_4b_t4_stage0_stripped_attachments
v3_qwen3_4b_t4_gate1_hardened
v4_qwen3_4b_t4_architectmaxx_full
experiments/test-04-servicenow-cutover/runs/v5_qwen3_4b_t4_architectmaxx/test_04_summary.json v5_qwen3_4b_t4_architectmaxx 50 50 1.0 True
experiments/test-05-cold-handoff-resilience/runs/v4_qwen3_4b_t4_architectmaxx_full/test_05_summary.json v4_qwen3_4b_t4_architectmaxx_full 50 50 1.0 True
```

Restore today is a manual read of an older receipt, for example:

```bash
python3 - <<'PY'
import json
from pathlib import Path
p=Path("experiments/test-04-servicenow-cutover/runs/v4_qwen3_4b_t4_full_hybrid/test_04_summary.json")
d=json.loads(p.read_text())
print(p, d["run_id"], d["passed_cases"], "/", d["total_cases"], d["overall_pass_rate"])
PY
```

```text
experiments/test-04-servicenow-cutover/runs/v4_qwen3_4b_t4_full_hybrid/test_04_summary.json v4_qwen3_4b_t4_full_hybrid 50 / 50 1.0
```

## Reproducible PoC commands

All Soma work ran outside this git tree. `HOME` was `/tmp/soma-home`. No secrets were exported to Soma or verifier commands.

### 1. Pin Soma

```bash
git clone --no-checkout https://github.com/xirtus/soma.git /tmp/soma
git -C /tmp/soma checkout --detach bf09a06a9f7e8362b7291d1b03be4fed54320e37
git -C /tmp/soma rev-parse HEAD
```

```text
HEAD is now at bf09a06 egm: report codebook footprint and sparse baselines in density_report (#82)
bf09a06a9f7e8362b7291d1b03be4fed54320e37
```

The pin was re-checked immediately before the PoC driver: `soma HEAD=bf09a06a9f7e8362b7291d1b03be4fed54320e37`.

### 2. Build the Apache-2.0 CLI only

`soma-core` declares `rust-version = "1.89"`. The VM default `rustc 1.83.0` was left unused for this build.

```bash
rustup toolchain install 1.89.0 --profile minimal
cd /tmp/soma
rustup run 1.89.0 cargo build --locked -p soma-core --features std --example soma-core-cli
```

```text
rustc 1.89.0 (29483883e 2025-08-04)
    Finished `dev` profile [unoptimized + debuginfo] target(s) in 13.44s
```

The full workspace was not built. The `mlx` feature was not enabled.

### 3. Install Apache-2.0 `soma-contract` from the local pin

```bash
python3 -m venv /tmp/soma-venv
/tmp/soma-venv/bin/pip install 'pip==25.3' 'setuptools==80.9.0' 'wheel==0.45.1'
/tmp/soma-venv/bin/pip install 'blake3==1.0.8' 'jsonschema==4.25.1' 'tomli-w==1.2.0'
/tmp/soma-venv/bin/pip install --no-deps /tmp/soma/packages/soma-contract
/tmp/soma-venv/bin/pip freeze
```

```text
attrs==26.1.0
blake3==1.0.8
jsonschema==4.25.1
jsonschema-specifications==2025.9.1
referencing==0.37.0
rpds-py==2026.12.2
setuptools==80.9.0
soma-contract [at] file:///tmp/soma/packages/soma-contract
tomli_w==1.2.0
typing_extensions==4.16.0
wheel==0.45.1
```

`soma-harness`, `mlx-recover`, and `mlx` were not installed. No package named `soma-contract` was installed from PyPI; the wheel was built from `/tmp/soma/packages/soma-contract`.

Transitive pins pulled by `jsonschema==4.25.1`: `attrs==26.1.0`, `jsonschema-specifications==2025.9.1`, `referencing==0.37.0`, `rpds-py==2026.12.2`, `typing_extensions==4.16.0`.

### 4. Original `/tmp` helpers (not committed)

These helpers lived only under `/tmp/soma-poc/tools/`. They call Apache-2.0 `soma_contract` and the recorded Hansei JSON files. They are original PoC glue, not Soma source.

`soma-core-cli` implements `promote`, `rollback`, and `history`. It has no `init` or `verify` verb, so genesis `init` and BLAKE3 `verify` used original helpers on top of `soma-contract`. Promotion itself always used `require_receipt=true` inside `try_promote`.

See Appendix A for the helper sources used in this run.

### 5. Driver

```bash
export HOME=/tmp/soma-home
bash /tmp/soma-poc/tools/run_poc.sh
```

## Raw PoC output

```text
===== PIN CHECK =====
soma HEAD=bf09a06a9f7e8362b7291d1b03be4fed54320e37
hansei HEAD=b165b5b5e6f50f897342a23405226bfb4806a91b
HOME=/tmp/soma-home
===== EXTRACT RECORDED =====

===== CMD: /tmp/soma-venv/bin/python /tmp/soma-poc/tools/extract_recorded.py =====
wrote /tmp/soma-poc/recorded/baseline-failing-v1.json
wrote /tmp/soma-poc/recorded/iteration-a.json
wrote /tmp/soma-poc/recorded/iteration-b.json
wrote /tmp/soma-poc/recorded/candidate-c.json
===== EXIT: 0 =====
{
  "all_acceptance_gates_pass": false,
  "endpoint": "hansei-baseline-v1",
  "kind": "recorded-public",
  "pass_rate": 0.48,
  "passed_cases": 24,
  "run_id": "v1_qwen35_4b_t4",
  "source": "experiments/test-01-servicenow-triage/runs/v1_qwen35_4b_t4/test_01_summary.json",
  "summary_sha256": "25411f0bb3c17fc185421aea9430a35e6b705af2135471dc17664abc9da4da87",
  "total_cases": 50,
  "verifier_report": "experiments/test-01-servicenow-triage/runs/v1_qwen35_4b_t4/out/verifier_report.json",
  "verifier_sha256": "08d52bb536412e55e0c958bfcc465819e4030da8b58518d398a5c6218da23849"
}
{
  "all_acceptance_gates_pass": false,
  "endpoint": "hansei-candidate-c",
  "kind": "synthetic",
  "pass_rate": 0.0,
  "passed_cases": 0,
  "run_id": "synthetic_candidate_c",
  "source": "synthetic failing candidate C (not a live Hansei run)",
  "total_cases": 50
}
{
  "all_acceptance_gates_pass": true,
  "endpoint": "hansei-iter-a",
  "kind": "recorded-public",
  "pass_rate": 1.0,
  "passed_cases": 50,
  "run_id": "v5_qwen3_4b_t4_architectmaxx",
  "source": "experiments/test-04-servicenow-cutover/runs/v5_qwen3_4b_t4_architectmaxx/test_04_summary.json",
  "summary_sha256": "5650dca22a5ee52e612b9a4a0818a8f7c3e38e9fbd71621e5ec51bb803478d97",
  "total_cases": 50
}
{
  "all_acceptance_gates_pass": true,
  "endpoint": "hansei-iter-b",
  "kind": "recorded-public",
  "pass_rate": 1.0,
  "passed_cases": 50,
  "run_id": "v4_qwen3_4b_t4_architectmaxx_full",
  "source": "experiments/test-05-cold-handoff-resilience/runs/v4_qwen3_4b_t4_architectmaxx_full/test_05_summary.json",
  "summary_sha256": "5a13ec9ec65e9fe5ce0d42788fa65c72568025a31e72fae1071d9a0be5760240",
  "total_cases": 50
}
===== INIT =====

===== CMD: /tmp/soma-venv/bin/python /tmp/soma-poc/tools/init_bundle.py /tmp/soma-poc/hansei-eval.soma --name hansei-eval --base-id hansei/poc-standin-base --base-path /tmp/soma-poc/base-standin =====
created /tmp/soma-poc/hansei-eval.soma at epoch 0, base blake3:48cb29063faac58db91aed94f39442bc788a45d5d30f85c4d5626f80203b49ae
===== EXIT: 0 =====
BASE_HASH=blake3:48cb29063faac58db91aed94f39442bc788a45d5d30f85c4d5626f80203b49ae
----- manifest after init -----
schema = "soma.manifest/0.1"
bundle = "hansei-eval"
active_epoch = 0
active_epoch_hash = "blake3:bfcc134ad630b35be068a23a75f0fa4d9108793b354aede9c6b69fdfe0997a7e"
updated_at = "2026-12-27T22:35:00Z"

===== CMD: /tmp/soma-venv/bin/python /tmp/soma-poc/tools/verify_bundle.py /tmp/soma-poc/hansei-eval.soma =====
ok: epoch 0 hash blake3:bfcc134ad630b35be068a23a75f0fa4d9108793b354aede9c6b69fdfe0997a7e with 0 crafts and 0 handbooks
===== EXIT: 0 =====

===== CMD: /tmp/soma/target/debug/examples/soma-core-cli history /tmp/soma-poc/hansei-eval.soma =====
live 0 ok true previous None
epoch 0 blake3:bfcc134ad630b35be068a23a75f0fa4d9108793b354aede9c6b69fdfe0997a7e crafts 0 chain_ok true 
journal 1
===== EXIT: 0 =====
===== MAKE CRAFTS =====

===== CMD: /tmp/soma-venv/bin/python /tmp/soma-poc/tools/make_craft.py --recorded /tmp/soma-poc/recorded/iteration-a.json --out /tmp/soma-poc/crafts/hansei-iter-a.craft --name hansei-iter-a --base-id hansei/poc-standin-base --base-hash blake3:48cb29063faac58db91aed94f39442bc788a45d5d30f85c4d5626f80203b49ae =====
ok  hansei-iter-a 0.1.0  blake3:9cc95157284185b54176729853806e224bd3d99c231e39df4fe03cb63149b84f
===== EXIT: 0 =====

===== CMD: /tmp/soma-venv/bin/python /tmp/soma-poc/tools/make_craft.py --recorded /tmp/soma-poc/recorded/iteration-b.json --out /tmp/soma-poc/crafts/hansei-iter-b.craft --name hansei-iter-b --base-id hansei/poc-standin-base --base-hash blake3:48cb29063faac58db91aed94f39442bc788a45d5d30f85c4d5626f80203b49ae =====
ok  hansei-iter-b 0.1.0  blake3:f345b793c3fb0e8b9add7f59bd15430f00938ca58cef0dd9e6d04e00c6346d0d
===== EXIT: 0 =====

===== CMD: /tmp/soma-venv/bin/python /tmp/soma-poc/tools/make_craft.py --recorded /tmp/soma-poc/recorded/candidate-c.json --out /tmp/soma-poc/crafts/hansei-candidate-c.craft --name hansei-candidate-c --base-id hansei/poc-standin-base --base-hash blake3:48cb29063faac58db91aed94f39442bc788a45d5d30f85c4d5626f80203b49ae =====
ok  hansei-candidate-c 0.1.0  blake3:15891cc70ed357f6689558df791ab7975f086afeb2ab88132f909832e16aabf1
===== EXIT: 0 =====
===== PROMOTE EPOCH 1 (Iteration A) =====

===== CMD: /tmp/soma/target/debug/examples/soma-core-cli promote /tmp/soma-poc/hansei-eval.soma /tmp/soma-poc/crafts/hansei-iter-a.craft /tmp/soma-venv/bin/python /tmp/soma-poc/tools/hansei_recorded_verifier.py --endpoint {endpoint} --model {model} --seed {seed} --out {out} hansei-baseline-v1 hansei-iter-a =====
promoted 1
===== EXIT: 0 =====
----- manifest after epoch 1 -----
schema = "soma.manifest/0.1"
bundle = "hansei-eval"
active_epoch = 1
active_epoch_hash = "blake3:a982165cb9806a957883c8a982fc626c0cd7841e74136f4a00682771d131ed51"
previous_epoch = 0
updated_at = "2026-12-27T22:35:01Z"

===== CMD: /tmp/soma-venv/bin/python /tmp/soma-poc/tools/verify_bundle.py /tmp/soma-poc/hansei-eval.soma =====
ok: epoch 1 hash blake3:a982165cb9806a957883c8a982fc626c0cd7841e74136f4a00682771d131ed51 with 1 crafts and 0 handbooks
scores pass_rate=1.0 passed_cases=50.0
===== EXIT: 0 =====

===== CMD: /tmp/soma-venv/bin/python /tmp/soma-poc/tools/verify_bundle.py /tmp/soma-poc/hansei-eval.soma --epoch 1 =====
ok: epoch 1 hash blake3:a982165cb9806a957883c8a982fc626c0cd7841e74136f4a00682771d131ed51 with 1 crafts and 0 handbooks
scores pass_rate=1.0 passed_cases=50.0
===== EXIT: 0 =====

===== CMD: /tmp/soma/target/debug/examples/soma-core-cli history /tmp/soma-poc/hansei-eval.soma =====
live 1 ok true previous Some(0)
epoch 0 blake3:bfcc134ad630b35be068a23a75f0fa4d9108793b354aede9c6b69fdfe0997a7e crafts 0 chain_ok true 
epoch 1 blake3:a982165cb9806a957883c8a982fc626c0cd7841e74136f4a00682771d131ed51 crafts 1 chain_ok true 
journal 2
===== EXIT: 0 =====
===== PROMOTE EPOCH 2 (Iteration B) =====

===== CMD: /tmp/soma/target/debug/examples/soma-core-cli promote /tmp/soma-poc/hansei-eval.soma /tmp/soma-poc/crafts/hansei-iter-b.craft /tmp/soma-venv/bin/python /tmp/soma-poc/tools/hansei_recorded_verifier.py --endpoint {endpoint} --model {model} --seed {seed} --out {out} hansei-baseline-v1 hansei-iter-b =====
promoted 2
===== EXIT: 0 =====
----- manifest after epoch 2 -----
schema = "soma.manifest/0.1"
bundle = "hansei-eval"
active_epoch = 2
active_epoch_hash = "blake3:64ab4c3cb9e4fac58b09d8cb33dcb22b445986ef221ec1ea9556818cb9718f24"
previous_epoch = 1
updated_at = "2026-12-27T22:35:02Z"

===== CMD: /tmp/soma-venv/bin/python /tmp/soma-poc/tools/verify_bundle.py /tmp/soma-poc/hansei-eval.soma =====
ok: epoch 2 hash blake3:64ab4c3cb9e4fac58b09d8cb33dcb22b445986ef221ec1ea9556818cb9718f24 with 2 crafts and 0 handbooks
scores pass_rate=1.0 passed_cases=50.0
===== EXIT: 0 =====

===== CMD: /tmp/soma-venv/bin/python /tmp/soma-poc/tools/verify_bundle.py /tmp/soma-poc/hansei-eval.soma --epoch 1 =====
ok: epoch 1 hash blake3:a982165cb9806a957883c8a982fc626c0cd7841e74136f4a00682771d131ed51 with 1 crafts and 0 handbooks
scores pass_rate=1.0 passed_cases=50.0
===== EXIT: 0 =====

===== CMD: /tmp/soma-venv/bin/python /tmp/soma-poc/tools/verify_bundle.py /tmp/soma-poc/hansei-eval.soma --epoch 2 =====
ok: epoch 2 hash blake3:64ab4c3cb9e4fac58b09d8cb33dcb22b445986ef221ec1ea9556818cb9718f24 with 2 crafts and 0 handbooks
scores pass_rate=1.0 passed_cases=50.0
===== EXIT: 0 =====

===== CMD: /tmp/soma/target/debug/examples/soma-core-cli history /tmp/soma-poc/hansei-eval.soma =====
live 2 ok true previous Some(1)
epoch 0 blake3:bfcc134ad630b35be068a23a75f0fa4d9108793b354aede9c6b69fdfe0997a7e crafts 0 chain_ok true 
epoch 1 blake3:a982165cb9806a957883c8a982fc626c0cd7841e74136f4a00682771d131ed51 crafts 1 chain_ok true 
epoch 2 blake3:64ab4c3cb9e4fac58b09d8cb33dcb22b445986ef221ec1ea9556818cb9718f24 crafts 2 chain_ok true 
journal 3
===== EXIT: 0 =====
===== VERIFY PASS COUNT =====
ok: epoch 1 hash blake3:a982165cb9806a957883c8a982fc626c0cd7841e74136f4a00682771d131ed51 with 1 crafts and 0 handbooks
scores pass_rate=1.0 passed_cases=50.0
ok: epoch 2 hash blake3:64ab4c3cb9e4fac58b09d8cb33dcb22b445986ef221ec1ea9556818cb9718f24 with 2 crafts and 0 handbooks
scores pass_rate=1.0 passed_cases=50.0
promoted_epoch_verify_pass=2/2
===== FAILING CANDIDATE C =====
----- manifest BEFORE C -----
schema = "soma.manifest/0.1"
bundle = "hansei-eval"
active_epoch = 2
active_epoch_hash = "blake3:64ab4c3cb9e4fac58b09d8cb33dcb22b445986ef221ec1ea9556818cb9718f24"
previous_epoch = 1
updated_at = "2026-12-27T22:35:02Z"
rejected pass_rate: gained -1.0000, needs +0.0100; passed_cases: dropped 50.0000, limit 0.0000
===== C PROMOTE EXIT: 0 =====
----- manifest AFTER C -----
schema = "soma.manifest/0.1"
bundle = "hansei-eval"
active_epoch = 2
active_epoch_hash = "blake3:64ab4c3cb9e4fac58b09d8cb33dcb22b445986ef221ec1ea9556818cb9718f24"
previous_epoch = 1
updated_at = "2026-12-27T22:35:02Z"
----- manifest diff BEFORE vs AFTER C -----
MANIFEST_UNCHANGED=yes

===== CMD: /tmp/soma/target/debug/examples/soma-core-cli history /tmp/soma-poc/hansei-eval.soma =====
live 2 ok true previous Some(1)
epoch 0 blake3:bfcc134ad630b35be068a23a75f0fa4d9108793b354aede9c6b69fdfe0997a7e crafts 0 chain_ok true 
epoch 1 blake3:a982165cb9806a957883c8a982fc626c0cd7841e74136f4a00682771d131ed51 crafts 1 chain_ok true 
epoch 2 blake3:64ab4c3cb9e4fac58b09d8cb33dcb22b445986ef221ec1ea9556818cb9718f24 crafts 2 chain_ok true 
journal 3
===== EXIT: 0 =====
===== SNAPSHOT EPOCH 2 BUNDLE FOR ROLLBACK TIMING =====
===== ROLLBACK EPOCH 2 -> EPOCH 1 =====

===== CMD: /tmp/soma/target/debug/examples/soma-core-cli rollback /tmp/soma-poc/hansei-eval.soma =====
live 1
===== EXIT: 0 =====
----- manifest after rollback -----
schema = "soma.manifest/0.1"
bundle = "hansei-eval"
active_epoch = 1
active_epoch_hash = "blake3:a982165cb9806a957883c8a982fc626c0cd7841e74136f4a00682771d131ed51"
previous_epoch = 2
updated_at = "2026-12-27T22:35:03Z"

===== CMD: /tmp/soma-venv/bin/python /tmp/soma-poc/tools/verify_bundle.py /tmp/soma-poc/hansei-eval.soma =====
ok: epoch 1 hash blake3:a982165cb9806a957883c8a982fc626c0cd7841e74136f4a00682771d131ed51 with 1 crafts and 0 handbooks
scores pass_rate=1.0 passed_cases=50.0
===== EXIT: 0 =====

===== CMD: /tmp/soma-venv/bin/python /tmp/soma-poc/tools/verify_bundle.py /tmp/soma-poc/hansei-eval.soma --epoch 1 =====
ok: epoch 1 hash blake3:a982165cb9806a957883c8a982fc626c0cd7841e74136f4a00682771d131ed51 with 1 crafts and 0 handbooks
scores pass_rate=1.0 passed_cases=50.0
===== EXIT: 0 =====

===== CMD: /tmp/soma/target/debug/examples/soma-core-cli history /tmp/soma-poc/hansei-eval.soma =====
live 1 ok true previous Some(2)
epoch 0 blake3:bfcc134ad630b35be068a23a75f0fa4d9108793b354aede9c6b69fdfe0997a7e crafts 0 chain_ok true 
epoch 1 blake3:a982165cb9806a957883c8a982fc626c0cd7841e74136f4a00682771d131ed51 crafts 1 chain_ok true 
epoch 2 blake3:64ab4c3cb9e4fac58b09d8cb33dcb22b445986ef221ec1ea9556818cb9718f24 crafts 2 chain_ok true 
journal 4
===== EXIT: 0 =====
----- epoch 1 document -----
schema = "soma.epoch/0.1"
epoch = 1
parent = 0
parent_hash = "blake3:bfcc134ad630b35be068a23a75f0fa4d9108793b354aede9c6b69fdfe0997a7e"
created_at = "2026-12-27T22:35:01Z"
reason = "craft hansei-iter-a 0.1.0: pass_rate 0.4800 -> 1.0000"

[spine]
model_id = "hansei/poc-standin-base"
hash = "blake3:48cb29063faac58db91aed94f39442bc788a45d5d30f85c4d5626f80203b49ae"
quantization = "none"

[[crafts]]
name = "hansei-iter-a"
version = "0.1.0"
hash = "blake3:9cc95157284185b54176729853806e224bd3d99c231e39df4fe03cb63149b84f"
mount = "on_demand"
path = "crafts/hansei-iter-a[at]0.1.0.craft"

[[receipts]]
hash = "blake3:9e25a7b5e7fb139d2dd2d6ae930cfa83f817fc9cb75fb7029583a6845916f39f"
suite = "hansei-recorded-eval[at]0.1.0"
level = "self"

[scores]
pass_rate = 1.0
passed_cases = 50.0
===== ROLLBACK WALL CLOCK (11 independent copies) =====
run=1 exit=0 ms=10.841566 live=live 1
run=2 exit=0 ms=23.161063 live=live 1
run=3 exit=0 ms=15.013898 live=live 1
run=4 exit=0 ms=9.520436 live=live 1
run=5 exit=0 ms=12.517454 live=live 1
run=6 exit=0 ms=8.16878 live=live 1
run=7 exit=0 ms=11.947026 live=live 1
run=8 exit=0 ms=10.625654 live=live 1
run=9 exit=0 ms=10.531463 live=live 1
run=10 exit=0 ms=11.901172 live=live 1
run=11 exit=0 ms=7.226868 live=live 1
rollback_n=11
rollback_min_ms=7.227
rollback_median_ms=10.842
rollback_max_ms=23.161
rollback_all_ms=7.227,8.169,9.520,10.531,10.626,10.842,11.901,11.947,12.517,15.014,23.161
===== RESTORED EPOCH 1 PASS RATE =====
epoch1_scores {'pass_rate': 1.0, 'passed_cases': 50.0}
baseline_iteration_a_pass_rate 1.0
match True
epoch1_crafts [{'name': 'hansei-iter-a', 'version': '0.1.0', 'hash': 'blake3:9cc95157284185b54176729853806e224bd3d99c231e39df4fe03cb63149b84f', 'mount': 'on_demand', 'path': 'crafts/hansei-iter-a[at]0.1.0.craft'}]
manifest {'schema': 'soma.manifest/0.1', 'bundle': 'hansei-eval', 'active_epoch': 1, 'active_epoch_hash': 'blake3:a982165cb9806a957883c8a982fc626c0cd7841e74136f4a00682771d131ed51', 'previous_epoch': 2, 'updated_at': '2026-12-27T22:35:03Z'}
===== DONE =====
```

Journal after the measured sequence:

```text
{"ts":"2026-12-27T22:35:00Z","action":"init","to":0,"reason":"genesis: base only"}
{"action":"promote","from":0,"reason":"craft hansei-iter-a 0.1.0: pass_rate 0.4800 -> 1.0000","to":1,"ts":"2026-12-27T22:35:01Z"}
{"action":"promote","from":1,"reason":"craft hansei-iter-b 0.1.0: pass_rate 0.4800 -> 1.0000","to":2,"ts":"2026-12-27T22:35:02Z"}
{"action":"rollback","from":2,"reason":"soma-core-cli","to":1,"ts":"2026-12-27T22:35:03Z"}
```

Passing receipts (gate.passed true, require_receipt path):

- Iteration A receipt hash `blake3:9e25a7b5e7fb139d2dd2d6ae930cfa83f817fc9cb75fb7029583a6845916f39f`, baseline `pass_rate 0.48` → candidate `1.0`
- Iteration B receipt hash `blake3:50d673ae45d231a4b4ff67bd606b238ebb682401213ac12dd82794067969ef38`, baseline `pass_rate 0.48` → candidate `1.0`

Crafts used a stand-in `adapters.safetensors` payload plus sanitized recorded JSON. No `.pt` checkpoint was loaded. The stand-in base directory contained only `weights.safetensors` and `config.json`.

## Guardrail confirmation

1. Soma was checked out only at `bf09a06a9f7e8362b7291d1b03be4fed54320e37` under `/tmp/soma`. `git rev-parse HEAD` matched that SHA before the build and again before the PoC driver.
2. Work ran in this isolated VM on non-default branch `cursor/mcp-261-soma-epochs-474d`. Nothing was pushed to `main`, merged, or deployed.
3. Build command was `cargo build --locked -p soma-core --features std --example soma-core-cli`. Full workspace and `mlx` were not used. Local `/tmp/soma/packages/soma-contract` created the genesis bundle and crafts.
4. No Soma code was vendored, copied, translated, or committed into Hansei. Soma was not added to Hansei dependencies, CI, or workflows. GPL `soma-harness` was not installed.
5. Python packages were installed into `/tmp/soma-venv`. `soma-contract` came from the local `/tmp/soma` path. Third-party deps were pinned as listed above.
6. No secrets or tokens were provided to Soma or verifier commands. `HOME=/tmp/soma-home`. After dependency fetch, the PoC driver ran without further package installs.
7. The live sequence used `init`, `verify`, `promote`, and `rollback` only. `serve`, `daemon`, `learn`, `sleep`, `tune`, `work`, `demo`, `hub`, training, and `soma.multipass_sync` were not run. No `.pt` checkpoint was loaded.
8. `require_receipt=False` was never set. `soma-core-cli promote` calls `try_promote`, which promotes with `require_receipt: true`. Each Hansei iteration was a craft; newly added crafts needed a passing receipt.
9. Only public recorded Hansei summaries and one synthetic failing candidate were used. No raw UCI CSV or private data. Bundles and logs stayed under `/tmp`.
10. The Hansei git diff for this branch is this evidence report only. Hygiene scan output is below.

## Hygiene scan

The VM `PATH` has `python3` and no `python` binary, so the required scanner was invoked as:

```bash
python3 scripts/scan_repo_hygiene.py
```

Exact JSON after sanitizing `name@version` tokens in this report:

```json
{
  "csv_zip_tracked": 0,
  "files_scanned": 696,
  "finding_count": 0,
  "findings": [],
  "git_log_note": "0 commits ahead of base-ref",
  "git_log_scanned": true,
  "status": "clean"
}
```

Exit code: `0`.

## Appendix A — original `/tmp` helper sources used in this run

These files were executed from `/tmp/soma-poc/tools/` and were not added to the Hansei git tree. Recreate them to re-run the driver. Set `HANSEI_ROOT` to the Hansei checkout under test.

### extract_recorded.py

```python
#!/usr/bin/env python3
"""Extract sanitized Hansei eval pass rates from public recorded summaries."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

HANSEI = Path(os.environ.get("HANSEI_ROOT", ".")).resolve()
OUT = Path("/tmp/soma-poc/recorded")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(name: str, payload: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{name}.json"
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {path}")


def main() -> None:
    a_path = HANSEI / "experiments/test-04-servicenow-cutover/runs/v5_qwen3_4b_t4_architectmaxx/test_04_summary.json"
    b_path = HANSEI / "experiments/test-05-cold-handoff-resilience/runs/v4_qwen3_4b_t4_architectmaxx_full/test_05_summary.json"
    v1_sum = HANSEI / "experiments/test-01-servicenow-triage/runs/v1_qwen35_4b_t4/test_01_summary.json"
    v1_rep = HANSEI / "experiments/test-01-servicenow-triage/runs/v1_qwen35_4b_t4/out/verifier_report.json"

    a = json.loads(a_path.read_text(encoding="utf-8"))
    b = json.loads(b_path.read_text(encoding="utf-8"))
    v1 = json.loads(v1_sum.read_text(encoding="utf-8"))
    v1_cases = json.loads(v1_rep.read_text(encoding="utf-8"))["case_results"]
    v1_passed = sum(1 for c in v1_cases if c.get("passed") is True)

    write("baseline-failing-v1", {
        "endpoint": "hansei-baseline-v1",
        "kind": "recorded-public",
        "source": "experiments/test-01-servicenow-triage/runs/v1_qwen35_4b_t4/test_01_summary.json",
        "verifier_report": "experiments/test-01-servicenow-triage/runs/v1_qwen35_4b_t4/out/verifier_report.json",
        "run_id": v1["run_id"],
        "passed_cases": v1_passed,
        "total_cases": 50,
        "pass_rate": v1_passed / 50,
        "all_acceptance_gates_pass": bool(v1["metrics"]["hard_gates"]["all_hard_gates_passed"]),
        "summary_sha256": sha256(v1_sum),
        "verifier_sha256": sha256(v1_rep),
    })
    write("iteration-a", {
        "endpoint": "hansei-iter-a",
        "kind": "recorded-public",
        "source": "experiments/test-04-servicenow-cutover/runs/v5_qwen3_4b_t4_architectmaxx/test_04_summary.json",
        "run_id": a["run_id"],
        "passed_cases": a["passed_cases"],
        "total_cases": a["total_cases"],
        "pass_rate": a["overall_pass_rate"],
        "all_acceptance_gates_pass": a["all_acceptance_gates_pass"],
        "summary_sha256": sha256(a_path),
    })
    write("iteration-b", {
        "endpoint": "hansei-iter-b",
        "kind": "recorded-public",
        "source": "experiments/test-05-cold-handoff-resilience/runs/v4_qwen3_4b_t4_architectmaxx_full/test_05_summary.json",
        "run_id": b["run_id"],
        "passed_cases": b["passed_cases"],
        "total_cases": b["total_cases"],
        "pass_rate": b["overall_pass_rate"],
        "all_acceptance_gates_pass": b["all_acceptance_gates_pass"],
        "summary_sha256": sha256(b_path),
    })
    write("candidate-c", {
        "endpoint": "hansei-candidate-c",
        "kind": "synthetic",
        "source": "synthetic failing candidate C (not a live Hansei run)",
        "run_id": "synthetic_candidate_c",
        "passed_cases": 0,
        "total_cases": 50,
        "pass_rate": 0.0,
        "all_acceptance_gates_pass": False,
    })


if __name__ == "__main__":
    main()
```

### init_bundle.py

```python
#!/usr/bin/env python3
"""Create a genesis .soma bundle (epoch 0) using Apache-2.0 soma-contract only."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path

import tomli_w
import soma_contract as sc

DIRS = ("epochs", "crafts", "handbooks", "identity", "skills", "experience", "staging")


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def main() -> int:
    p = argparse.ArgumentParser(description="init a genesis .soma bundle")
    p.add_argument("bundle")
    p.add_argument("--name", required=True)
    p.add_argument("--base-id", required=True)
    p.add_argument("--base-path", required=True)
    args = p.parse_args()
    root = Path(args.bundle)
    if (root / "manifest.toml").exists():
        raise SystemExit(f"{root} already holds a bundle")
    for d in DIRS:
        (root / d).mkdir(parents=True, exist_ok=True)
    ts = now()
    base = {"model_id": args.base_id, "hash": sc.base_hash(args.base_path), "quantization": "none"}
    epoch = {"schema": "soma.epoch/0.1", "epoch": 0, "created_at": ts, "reason": "genesis: base only", "spine": base}
    sc.validate(epoch, "epoch")
    (root / "epochs" / "epoch_0000.toml").write_text(tomli_w.dumps(epoch), encoding="utf-8")
    manifest = {
        "schema": "soma.manifest/0.1",
        "bundle": args.name,
        "active_epoch": 0,
        "active_epoch_hash": sc.content_hash(epoch),
        "updated_at": ts,
    }
    sc.validate(manifest, "manifest")
    (root / "manifest.toml").write_text(tomli_w.dumps(manifest), encoding="utf-8")
    journal = {"ts": ts, "action": "init", "to": 0, "reason": "genesis: base only"}
    (root / "epochs" / "journal.jsonl").write_text(__import__("json").dumps(journal, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"created {root} at epoch 0, base {base['hash']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

### make_craft.py, hansei_recorded_verifier.py, verify_bundle.py, run_poc.sh

The remaining helpers are the files executed in this run:

- `make_craft.py` writes a data-only `soma.craft/0.1` with stand-in safetensors bytes, adapter JSON, and sanitized recorded iteration JSON. It never writes `.pt` files.
- `hansei_recorded_verifier.py` maps endpoints `hansei-baseline-v1`, `hansei-iter-a`, `hansei-iter-b`, and `hansei-candidate-c` onto `/tmp/soma-poc/recorded/*.json` and writes `soma.eval_report/0.1`.
- `verify_bundle.py` checks manifest/epoch hashes, parent links, `soma_contract.verify_craft_dir`, and receipt matches.
- `run_poc.sh` is the driver whose stdout is quoted above. Point its Hansei `rev-parse` at the checkout under test.

Stand-in base files used by `init`:

```bash
mkdir -p /tmp/soma-poc/base-standin
printf 'hansei-poc-base-standin\n' > /tmp/soma-poc/base-standin/weights.safetensors
printf '{"model_id":"hansei/poc-standin-base","note":"synthetic stand-in, no checkpoint"}\n' > /tmp/soma-poc/base-standin/config.json
```

