"""Stage A: verify the Phase 2 environment and record tool/model versions.

Checks Python, git, Docker (x86_64 server), free disk, pinned package versions, the
model config, and the vLLM endpoint (reached through the SSH tunnel). Writes the
collected versions to phase2/results/env.json (no secrets).

Usage (in WSL): python -m phase2.check_env [--skip-endpoint]
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
from importlib import metadata
from pathlib import Path
from typing import Any

import requests

from phase1.config import ROOT, load_dotenv, phase2_config

RESULTS = ROOT / "phase2" / "results"


def parse_pins(text: str) -> dict[str, str]:
    """`name==version` lines -> {name: version}; comments and blanks ignored."""
    pins = {}
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if "==" in line:
            name, version = line.split("==", 1)
            pins[name.strip().lower()] = version.strip()
    return pins


def version_tuple(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.split(".") if x.isdigit())


def served_model_ids(models_json: dict[str, Any]) -> list[str]:
    return [m.get("id", "") for m in models_json.get("data", [])]


def report(ok: bool, msg: str) -> bool:
    print(f"[{'OK' if ok else 'FAIL'}] {msg}")
    return ok


def run(cmd: list[str]) -> str:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=60).stdout.strip()


def check_packages(meta: dict[str, Any]) -> bool:
    pins = parse_pins((ROOT / "requirements-phase2.txt").read_text(encoding="utf-8"))
    ok = True
    for name, want in pins.items():
        try:
            have = metadata.version(name)
        except metadata.PackageNotFoundError:
            ok = report(False, f"{name} not installed (want {want})") and ok
            continue
        meta.setdefault("packages", {})[name] = have
        ok = report(have == want, f"{name} {have} (pinned {want})") and ok
    return ok


def check_docker(want_arch: str, meta: dict[str, Any]) -> bool:
    if not shutil.which("docker"):
        return report(False, "docker CLI not found")
    out = run(["docker", "version", "--format", "{{.Server.Os}}/{{.Server.Arch}} {{.Server.Version}}"])
    if not out or "/" not in out:
        return report(False, "docker daemon not reachable (is Docker Desktop running "
                             "with WSL integration?)")
    os_arch, _, version = out.partition(" ")
    meta["docker"] = {"server": os_arch, "version": version}
    arch = os_arch.split("/", 1)[1]
    ok = arch in (want_arch, "amd64") if want_arch == "x86_64" else arch == want_arch
    return report(ok, f"docker server {os_arch} {version}")


def check_endpoint(mcfg: dict[str, Any], meta: dict[str, Any]) -> bool:
    key = os.environ.get(mcfg["api_key_env"], "")
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    base = mcfg["api_base"].rstrip("/")
    try:
        r = requests.get(f"{base}/models", headers=headers, timeout=15)
    except requests.RequestException as e:
        return report(False, f"endpoint {base} unreachable ({type(e).__name__}); "
                             "is the vLLM job running and the tunnel open?")
    if r.status_code != 200:
        return report(False, f"GET {base}/models -> HTTP {r.status_code}")
    ids = served_model_ids(r.json())
    meta["served_models"] = ids
    ok = report(mcfg["hf_id"] in ids, f"endpoint serves {ids} (want {mcfg['hf_id']})")
    try:  # vLLM's OpenAI server exposes GET /version at the server root
        v = requests.get(base.removesuffix("/v1") + "/version", headers=headers, timeout=15)
        if v.status_code == 200:
            meta["vllm_version"] = v.json().get("version")
            print(f"[OK] vLLM version {meta['vllm_version']}")
    except requests.RequestException:
        pass
    return ok


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--skip-endpoint", action="store_true",
                    help="do not contact the vLLM server (e.g. before the job starts)")
    args = ap.parse_args(argv)
    load_dotenv()
    cfg = phase2_config()
    meta: dict[str, Any] = {"platform": platform.platform(), "python": platform.python_version()}

    ok = report(version_tuple(platform.python_version()) >= version_tuple(cfg["env"]["min_python"]),
                f"python {platform.python_version()} (need >= {cfg['env']['min_python']})")
    meta["git"] = run(["git", "--version"])
    ok = report(bool(meta["git"]), meta["git"] or "git not found") and ok
    free_gb = shutil.disk_usage(ROOT).free / 1e9
    meta["free_disk_gb"] = round(free_gb, 1)
    ok = report(free_gb >= cfg["env"]["min_free_disk_gb"],
                f"free disk {free_gb:.0f} GB (need >= {cfg['env']['min_free_disk_gb']})") and ok
    ok = check_docker(cfg["env"]["docker_arch"], meta) and ok
    ok = check_packages(meta) and ok
    ok = report(not cfg["paid_api"], "paid_api is false") and ok

    mcfg = cfg["model"]
    missing = [k for k in ("hf_id", "revision", "model_name", "temperature") if mcfg.get(k) is None]
    ok = report(not missing, "model config complete" if not missing
                else f"config.yaml phase2.model missing: {', '.join(missing)}") and ok
    meta["model"] = {k: mcfg.get(k) for k in ("hf_id", "revision", "quantization",
                                              "model_name", "temperature")}
    if not args.skip_endpoint and not missing:
        ok = check_endpoint(mcfg, meta) and ok

    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "env.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"wrote {RESULTS / 'env.json'}")
    print("check_env:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
