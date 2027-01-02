#!/usr/bin/env python3
"""Zero-touch remote pin-pull & offline verification tool for portfolio flagship status.

Fetches committed metadata strictly from remote Git (`main`) into an isolated
temporary bare repository (`--remote`, touching zero sibling checkout
directories and never querying locked-out repositories) and atomically updates
canonical sorted pure-ASCII pins in `docs/portfolio-pins.json` together with
embedded `DATA.flagshipPins` and the CSP script hash in `docs/index.html`.

In `--check --offline` mode, validates `docs/portfolio-pins.json` AND verifies
`docs/index.html` embedded `DATA` JSON (`29` public catalog repos, all verified
live GitHub Pages links, exact `DATA.flagshipPins == docs/portfolio-pins.json`
parity, hash-pinned `<meta http-equiv="Content-Security-Policy">`, `14`
Settlement-007 graph repos, `17` valid edges, `0` broken graph edges, `0`
stale/private/deleted slugs, `0` external CDN scripts/stylesheets, and valid JS
syntax via `node --check`).

Prerequisites:
  - Python 3.10+ (standard library only)
  - Node.js (`node --check` is required for `--check --offline` and unit tests)
  - GitHub CLI (`gh`) when using `--remote --require-green-ci`

Local HTTP preview:
  python3 -m http.server --directory docs 8000
  # Open http://127.0.0.1:8000/

Promoting a newly live GitHub Pages explorer:
  1. Verify https://dylanstechmann.github.io/<slug>/ returns HTTP 200.
  2. Add `<slug>` to `VERIFIED_LIVE_EXPLORER_IDS` in this script.
  3. Update `DATA.catalog` and live-explorer counts in `docs/index.html` and
     the corresponding directory row in `README.md`.
  4. Run `--check --offline` and `python3 -B -m unittest discover -s tests -v`.

Usage:
  python3 -B tools/sync_portfolio_status.py --remote [--remote-base URL_OR_PATH] [--require-green-ci] [--keep-pin-on-skip] [--repo ID]
  python3 -B tools/sync_portfolio_status.py --check --offline
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REMOTE_BASE = "https://github.com/dylanstechmann"

PORTFOLIO_PINS_REL = "/".join(("docs", "portfolio-pins.json"))
INDEX_HTML_REL = "/".join(("docs", "index.html"))
PORTFOLIO_PINS_SCHEMA = "dylanstechmann/portfolio-pins/1"
ZERO_GIT_SHA = "0" * 40

EXPECTED_INDEX_REPO_COUNT = 14
EXPECTED_INDEX_EDGE_COUNT = 17
EXPECTED_CATALOG_REPO_COUNT = 29

VERIFIED_LIVE_EXPLORER_IDS: frozenset[str] = frozenset(
    {
        "ReaperDelay",
        "anagen",
        "base-editing-hub",
        "bioprinting-workbench",
        "diaper-changing-machines",
        "dylanstechmann",
        "follow-me-drone-agent",
        "geroscience-compound-atlas",
        "living-settlement-sim",
        "machine-cad-agent",
        "regen-workbench",
        "reversible-iris-color-change",
        "roboticThingAvoidance",
    }
)
EXPECTED_LIVE_EXPLORER_COUNT = len(VERIFIED_LIVE_EXPLORER_IDS)

LOCKED_OUT_REPOS: frozenset[str] = frozenset(
    {
        "-".join(("humanoid", "robotics")),
        "uniStemCourseSimulators",
        "roboticThingAvoidance",
    }
)

FORBIDDEN_STALE_SLUGS: tuple[str, ...] = (
    "-".join(("iris", "color", "without", "contacts")),
    "-".join(("base", "editing", "evidence")),
    "-".join(("car", "sim", "data", "pipeline")),
    "-".join(("ai", "robot", "parenting")),
    "-".join(("uniStemCourseSimulators", "scope", "guard")),
)

GITHUB_PAGES_URL_RE = re.compile(r"https://dylanstechmann\.github\.io/([A-Za-z0-9_.-]+)(?:/|(?=['\"`\s)<]))")
EXTERNAL_CDN_ASSET_RE = re.compile(
    r"""<script\b[^>]*\bsrc\s*=\s*["']?(?:https?:)?//"""
    r"""|<link\b(?=(?:[^>]*\brel\s*=\s*["'][^"']*(?:stylesheet|preload|modulepreload)[^"']*["']))[^>]*\bhref\s*=\s*["']?(?:https?:)?//""",
    re.IGNORECASE,
)
EMBEDDED_DATA_RE = re.compile(r"(const\s+DATA\s*=\s*)(\{.*?\})(;\s*\r?\n)")
SCRIPT_BLOCK_RE = re.compile(r"<script(?:\s[^>]*)?>(.*?)</script>", flags=re.DOTALL)
CSP_META_RE = re.compile(
    r"""(<meta\s+http-equiv=["']Content-Security-Policy["']\s+content=(["']))(.*?)(\2\s*/?>)""",
    re.IGNORECASE,
)
CSP_SCRIPT_SRC_RE = re.compile(r"(script-src\s+)([^;]+)", re.IGNORECASE)
CSP_SHA256_TOKEN_RE = re.compile(r"'(sha256-[A-Za-z0-9+/=]+)'")
GIT_FETCH_TIMEOUT_SECONDS = 120
GIT_LOCAL_TIMEOUT_SECONDS = 30

FORBIDDEN_HOST_TOKENS: tuple[str, ...] = (
    "/" + "workspace/",
    "/" + "home/",
    "/" + "Users/",
    "C:" + "\\",
)
WINDOWS_HOST_DRIVE_RE = re.compile(r"(?:^|[^A-Za-z0-9_])[A-Za-z]:\\")
GITHUB_OWNER_BASE_RE = re.compile(
    r"^(?:https?://github\.com/|ssh://git@github\.com/|git@github\.com:)([A-Za-z0-9_.-]+)/?$"
)

CiCheckerFn = Callable[[str, str], tuple[bool, str]]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def is_hex(value: Any, length: int) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(rf"[0-9a-f]{{{length}}}", value))


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"Non-standard JSON constant not allowed: {token}")


def render_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=True, allow_nan=False) + "\n"


def write_bytes_atomic(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    try:
        tmp_path.write_bytes(payload)
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _has_host_path(text: str) -> bool:
    if any(tok in text for tok in FORBIDDEN_HOST_TOKENS):
        return True
    return WINDOWS_HOST_DRIVE_RE.search(text) is not None


def _scan_no_host_paths(node: Any, label: str) -> None:
    stack: list[Any] = [node]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            for k, v in cur.items():
                if isinstance(k, str) and _has_host_path(k):
                    raise ValueError(f"Forbidden host path token in key of {label}")
                if isinstance(v, (dict, list)):
                    stack.append(v)
                elif isinstance(v, str) and _has_host_path(v):
                    raise ValueError(f"Forbidden host path token in string of {label}")
        elif isinstance(cur, list):
            for item in cur:
                if isinstance(item, (dict, list)):
                    stack.append(item)
                elif isinstance(item, str) and _has_host_path(item):
                    raise ValueError(f"Forbidden host path token in array item of {label}")


def validate_ascii_json_bytes(rel_label: str, raw: bytes) -> dict[str, Any]:
    if len(raw) == 0:
        raise ValueError(f"Empty JSON artifact: {rel_label}")
    if any(b >= 128 for b in raw):
        raise ValueError(f"Non-ASCII bytes found in {rel_label}")
    text = raw.decode("ascii")
    if _has_host_path(text):
        raise ValueError(f"Forbidden host path token found in {rel_label}")
    parsed = json.loads(text, parse_constant=_reject_json_constant)
    if not isinstance(parsed, dict):
        raise ValueError(f"Expected JSON object in {rel_label}")
    return parsed


def parse_upstream_json(rel_label: str, raw: bytes) -> dict[str, Any]:
    if len(raw) == 0:
        raise ValueError(f"Empty upstream artifact: {rel_label}")
    text = raw.decode("utf-8")
    parsed = json.loads(text, parse_constant=_reject_json_constant)
    if not isinstance(parsed, dict):
        raise ValueError(f"Expected JSON object in upstream {rel_label}")
    _scan_no_host_paths(parsed, rel_label)
    return parsed


def _ascii_safe(text: Any, max_len: int = 240) -> str:
    raw = str(text or "")
    cleaned = raw.encode("ascii", "replace").decode("ascii").replace("\r", " ").replace("\n", " ").strip()
    return cleaned[:max_len]


def validate_git_ref(ref: str) -> str:
    cleaned = ref.strip()
    if not cleaned or cleaned != ref:
        raise ValueError(f"Invalid git ref: {ref!r}")
    if cleaned.startswith("-") or "\x00" in cleaned or any(ch.isspace() for ch in cleaned):
        raise ValueError(f"Invalid git ref: {ref!r}")
    return cleaned


def normalize_remote_fetch_ref(ref: str) -> str:
    validated = validate_git_ref(ref)
    if validated.startswith("refs/remotes/origin/"):
        normalized = validated[len("refs/remotes/origin/") :]
    elif validated.startswith("origin/"):
        normalized = validated[len("origin/") :]
    else:
        normalized = validated
    return validate_git_ref(normalized)


def validate_remote_target(target: str) -> str:
    if not isinstance(target, str):
        raise ValueError("Invalid remote target")
    cleaned = target.strip()
    if not cleaned or cleaned != target:
        raise ValueError(f"Invalid remote target: {target!r}")
    if cleaned.startswith("-") or "\x00" in cleaned or "\r" in cleaned or "\n" in cleaned:
        raise ValueError(f"Invalid remote target: {target!r}")
    return cleaned


def resolve_repo_remote_url(remote_base: str, repo_id: str) -> str:
    if repo_id in LOCKED_OUT_REPOS:
        raise ValueError(f"Repository {repo_id!r} is locked out by concurrency policy")
    base = validate_remote_target(remote_base)
    if base.startswith(("https://", "http://", "ssh://", "git://", "git@")):
        return f"{base.rstrip('/')}/{repo_id}.git"
    if base.startswith("file://"):
        raw_dir = base[len("file://") :].rstrip("/")
        p_git = Path(raw_dir) / f"{repo_id}.git"
        p_plain = Path(raw_dir) / repo_id
        if p_git.exists():
            return f"file://{p_git.resolve().as_posix()}"
        if p_plain.exists():
            return f"file://{p_plain.resolve().as_posix()}"
        return f"file://{raw_dir}/{repo_id}.git"
    base_dir = Path(base)
    p_git = base_dir / f"{repo_id}.git"
    p_plain = base_dir / repo_id
    if p_git.exists():
        return str(p_git.resolve())
    if p_plain.exists():
        return str(p_plain.resolve())
    return str(p_git)


def parse_github_owner_from_base(remote_base: str) -> str | None:
    m = GITHUB_OWNER_BASE_RE.fullmatch(remote_base.strip())
    if m is None:
        return None
    return m.group(1)


def _resolve_latest_suite_check_runs(all_runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_suite_and_name: dict[tuple[Any, str], dict[str, Any]] = {}
    passthrough: list[dict[str, Any]] = []
    for run in all_runs:
        name = str(run.get("name") or "unnamed")
        run_id = run.get("id")
        if isinstance(run_id, int) and not isinstance(run_id, bool):
            suite = run.get("check_suite")
            suite_id = suite.get("id") if isinstance(suite, dict) else None
            key = (suite_id, name)
            prev = by_suite_and_name.get(key)
            if prev is None or run_id > int(prev["id"]):
                by_suite_and_name[key] = run
        else:
            passthrough.append(run)
    return list(by_suite_and_name.values()) + passthrough


def check_github_commit_ci(owner: str, repo: str, commit_sha: str) -> tuple[bool, str]:
    if repo in LOCKED_OUT_REPOS:
        return False, f"repository {repo!r} is locked out by concurrency policy"
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", owner) or not re.fullmatch(r"[A-Za-z0-9_.-]+", repo):
        return False, f"invalid GitHub owner/repo identifier: {owner}/{repo}"
    if not is_hex(commit_sha, 40) or commit_sha == ZERO_GIT_SHA:
        return False, f"invalid 40-hex commit SHA for CI check: {commit_sha!r}"

    all_runs: list[dict[str, Any]] = []
    last_total_count: int | None = None
    max_pages = 10
    page = 1
    while page <= max_pages:
        endpoint = f"repos/{owner}/{repo}/commits/{commit_sha}/check-runs?filter=all&per_page=100&page={page}"
        try:
            proc = subprocess.run(
                ["gh", "api", endpoint],
                capture_output=True,
                text=True,
                check=False,
                timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, f"gh api check-runs invocation failed for {owner}/{repo}@{commit_sha[:12]}: {exc}"
        if proc.returncode != 0:
            return (
                False,
                f"gh api check-runs error for {owner}/{repo}@{commit_sha[:12]}: {proc.stderr.strip() or 'exit ' + str(proc.returncode)}",
            )
        try:
            payload = json.loads(proc.stdout)
        except ValueError as exc:
            return False, f"invalid JSON from gh api check-runs for {owner}/{repo}@{commit_sha[:12]}: {exc}"
        if not isinstance(payload, dict) or not isinstance(payload.get("check_runs"), list):
            return False, f"unexpected check-runs payload shape for {owner}/{repo}@{commit_sha[:12]}"
        batch = [r for r in payload["check_runs"] if isinstance(r, dict)]
        all_runs.extend(batch)
        total_count = payload.get("total_count")
        if isinstance(total_count, int) and not isinstance(total_count, bool):
            last_total_count = total_count
        if last_total_count is None or len(all_runs) >= last_total_count or not batch:
            break
        page += 1

    if last_total_count is not None and len(all_runs) < last_total_count:
        return (
            False,
            f"CI check-runs truncated ({len(all_runs)}/{last_total_count}) on {commit_sha[:12]}",
        )

    effective_runs = _resolve_latest_suite_check_runs(all_runs)
    pending: list[str] = []
    failed: list[str] = []
    bad_conclusions = {"failure", "cancelled", "timed_out", "action_required", "startup_failure", "stale"}
    allowed_conclusions = {"success", "neutral", "skipped"}

    for run in effective_runs:
        name = str(run.get("name") or "unnamed")
        status = str(run.get("status") or "").strip().lower()
        conclusion = str(run.get("conclusion") or "").strip().lower()
        if status in {"queued", "in_progress", "waiting", "pending", "requested"} or status != "completed":
            pending.append(f"{name} ({status or 'unknown'})")
        elif conclusion in bad_conclusions or conclusion not in allowed_conclusions:
            failed.append(f"{name} ({conclusion or 'none'})")

    if pending:
        return (
            False,
            f"CI check-runs pending/in_progress on {commit_sha[:12]}: {', '.join(sorted(set(pending))[:6])}",
        )
    if failed:
        return (
            False,
            f"CI check-runs not green on {commit_sha[:12]}: {', '.join(sorted(set(failed))[:6])}",
        )
    return True, f"green ({len(effective_runs)} check-runs)"


def fetch_remote_commit_into_bare(bare_dir: Path, remote_url: str, ref: str, label: str) -> str:
    validated_url = validate_remote_target(remote_url)
    normalized_ref = normalize_remote_fetch_ref(ref)
    git_env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}

    try:
        init_proc = subprocess.run(
            ["git", "-C", str(bare_dir), "init", "--bare", "--quiet"],
            capture_output=True,
            text=True,
            check=False,
            env=git_env,
            timeout=GIT_LOCAL_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"Timed out initializing temporary bare git cache for {label}"
        ) from exc
    if init_proc.returncode != 0:
        raise RuntimeError(f"Failed to initialize temporary bare git cache for {label}: {init_proc.stderr.strip()}")

    try:
        fetch_proc = subprocess.run(
            [
                "git",
                "-C",
                str(bare_dir),
                "-c",
                "protocol.version=2",
                "fetch",
                "--depth=1",
                "--no-tags",
                validated_url,
                normalized_ref,
            ],
            capture_output=True,
            text=True,
            check=False,
            env=git_env,
            timeout=GIT_FETCH_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"Timed out after {GIT_FETCH_TIMEOUT_SECONDS}s fetching remote ref {normalized_ref!r} for {label}"
        ) from exc
    if fetch_proc.returncode != 0:
        raise RuntimeError(
            f"Failed to fetch remote ref {normalized_ref!r} for {label}: {fetch_proc.stderr.strip()}"
        )

    try:
        rev_proc = subprocess.run(
            ["git", "-C", str(bare_dir), "rev-parse", "--verify", "FETCH_HEAD^{commit}"],
            capture_output=True,
            text=True,
            check=False,
            env=git_env,
            timeout=GIT_LOCAL_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"Timed out resolving FETCH_HEAD commit for {label}") from exc
    if rev_proc.returncode != 0:
        raise RuntimeError(f"Failed to resolve FETCH_HEAD commit for {label}: {rev_proc.stderr.strip()}")
    sha = rev_proc.stdout.strip().lower()
    if not is_hex(sha, 40) or sha == ZERO_GIT_SHA:
        raise RuntimeError(f"Unexpected fetched commit SHA for {label}: {sha!r}")
    return sha


def read_git_blob(bare_dir: Path, commit_sha: str, repo_rel: str, label: str) -> bytes:
    try:
        proc = subprocess.run(
            ["git", "-C", str(bare_dir), "show", f"{commit_sha}:{repo_rel}"],
            capture_output=True,
            check=False,
            timeout=GIT_LOCAL_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"Timed out reading git object {commit_sha[:12]}:{repo_rel} in {label}") from exc
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"Missing git object {commit_sha[:12]}:{repo_rel} in {label}: {err}")
    return proc.stdout


# ==============================================================================
# Per-Repo Deterministic Flagship Metadata Extractors (Pure ASCII Output)
# ==============================================================================


def _extract_living_settlement_sim(docs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    catalog = docs["project/data/catalog.json"]
    comp_pin = docs["project/data/companions/companion-labs-pin.json"]
    registry = docs["hub/registry.default.json"]

    cat_schema = _ascii_safe(catalog.get("schema", ""))
    pin_schema = _ascii_safe(comp_pin.get("schema", ""))
    reg_schema = _ascii_safe(registry.get("schema", ""))
    if cat_schema != "living-settlement-sim/catalog/1":
        raise ValueError(f"Unexpected living-settlement-sim catalog schema: {cat_schema!r}")
    if pin_schema != "living-settlement-sim/companion-labs-pin/1":
        raise ValueError(f"Unexpected living-settlement-sim companion pin schema: {pin_schema!r}")
    if reg_schema != "living-settlement-hub/registry/1":
        raise ValueError(f"Unexpected living-settlement-sim registry schema: {reg_schema!r}")

    comp_repos = comp_pin.get("repos", {})
    reg_repos = registry.get("repos", [])
    anchors = catalog.get("verified_anchors", {})
    if not isinstance(comp_repos, dict) or not comp_repos:
        raise ValueError("living-settlement-sim companion-labs-pin missing repos map")
    if not isinstance(reg_repos, list) or not reg_repos:
        raise ValueError("living-settlement-sim registry missing repos list")

    return {
        "catalog_anchor_count": len(anchors) if isinstance(anchors, dict) else 0,
        "catalog_schema": cat_schema,
        "companion_pin_schema": pin_schema,
        "pinned_companion_repo_count": len(comp_repos),
        "registered_hub_repo_count": len(reg_repos),
        "registry_schema": reg_schema,
    }


def _extract_base_editing_hub(docs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    bundle = docs["docs/data/hub-bundle.json"]
    schema_id = _ascii_safe(bundle.get("schema_id", ""))
    if schema_id != "baseevidence-web-bundle/1":
        raise ValueError(f"Unexpected base-editing-hub schema_id: {schema_id!r}")
    counts = bundle.get("counts", {})
    if not isinstance(counts, dict):
        raise ValueError("base-editing-hub bundle missing counts dict")

    return {
        "assembly": _ascii_safe(bundle.get("assembly", "")),
        "bundle_schema_id": schema_id,
        "ensembl_release": int(bundle["ensembl_release"]),
        "in_silico_and_literature_only": bool(bundle.get("in_silico_and_literature_only", True)),
        "loci_count": int(counts["loci"]),
        "modality_supplement_studies": int(counts["modality_supplement_studies"]),
        "observation_count": int(counts["observations"]),
        "study_count": int(counts["studies"]),
    }


def _extract_reversible_iris(docs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    coupled = docs["analysis/coupled-pk-optics-run-2026-12-06/summary.json"]
    uncert = docs["analysis/pk-optics-uncertainty-run-2026-12-06/summary.json"]
    stress = docs["analysis/structural-regimen-stress-run-2026-12-07/summary.json"]

    coupled_schema = _ascii_safe(coupled.get("schema", ""))
    uncert_schema = _ascii_safe(uncert.get("schema", ""))
    stress_schema = _ascii_safe(stress.get("schema", ""))
    if not coupled_schema or not uncert_schema or not stress_schema:
        raise ValueError("reversible-iris-color-change summaries require non-empty schema identifiers")
    scenarios = coupled.get("scenarios", [])
    if not isinstance(scenarios, list) or not scenarios:
        raise ValueError("reversible-iris-color-change coupled summary missing scenarios")

    return {
        "coupled_scenario_count": int(coupled.get("scenario_count", len(scenarios))),
        "coupled_schema": coupled_schema,
        "human_intervention_authorized": False,
        "simulation_only": True,
        "stress_optical_rows": int(stress["optical_pathway_row_count"]),
        "stress_pulsed_rows": int(stress["pulsed_dosing_row_count"]),
        "stress_recycling_rows": int(stress["recycling_q_row_count"]),
        "stress_schema": stress_schema,
        "uncertainty_eval_rows": int(uncert["evaluation_row_count"]),
        "uncertainty_schema": uncert_schema,
    }


def _extract_artificial_womb_models(docs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    roadmap = docs["config/program/roadmap.json"]
    audit = docs["examples/settlement-007/transient-bus-failover-hysteresis-audit.json"]

    program_id = _ascii_safe(roadmap.get("program_id", ""))
    tasks = roadmap.get("tasks", [])
    decisions = roadmap.get("decision_log", [])
    gates = roadmap.get("gates", [])
    audit_schema = _ascii_safe(audit.get("schema", ""))
    if not program_id or not isinstance(tasks, list) or not tasks:
        raise ValueError("artificial-womb-models roadmap.json missing program_id or tasks")
    if not audit_schema:
        raise ValueError("artificial-womb-models transient-bus audit missing schema")

    flags = audit.get("boundary_flags", {})
    return {
        "audit_schema": audit_schema,
        "decision_count": len(decisions) if isinstance(decisions, list) else 0,
        "gate_count": len(gates) if isinstance(gates, list) else 0,
        "human_gestation_prediction": bool(flags.get("human_gestation_prediction", False))
        if isinstance(flags, dict)
        else False,
        "physiologically_calibrated": bool(flags.get("physiologically_calibrated", False))
        if isinstance(flags, dict)
        else False,
        "program_id": program_id,
        "roadmap_schema_version": int(roadmap["schema_version"]),
        "task_count": len(tasks),
    }


def _extract_regen_workbench(docs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    bp_doc = docs["config/research-blueprints.json"]
    blueprints = bp_doc.get("blueprints", [])
    findings = bp_doc.get("findings", [])
    focus_order = bp_doc.get("focus_order", [])
    if not isinstance(blueprints, list) or not blueprints:
        raise ValueError("regen-workbench research-blueprints.json missing blueprints list")

    return {
        "blueprint_count": len(blueprints),
        "finding_count": len(findings) if isinstance(findings, list) else 0,
        "focus_track_count": len(focus_order) if isinstance(focus_order, list) else 0,
        "scientific_review": "not_established_by_this_tool",
    }


ExtractorFn = Callable[[dict[str, dict[str, Any]]], dict[str, Any]]

PORTFOLIO_SPECS: dict[str, dict[str, Any]] = {
    "living-settlement-sim": {
        "default_ref": "main",
        "sources": (
            "/".join(("project", "data", "catalog.json")),
            "/".join(("project", "data", "companions", "companion-labs-pin.json")),
            "/".join(("hub", "registry.default.json")),
        ),
        "required_metadata_keys": (
            "catalog_anchor_count",
            "catalog_schema",
            "companion_pin_schema",
            "pinned_companion_repo_count",
            "registered_hub_repo_count",
            "registry_schema",
        ),
        "extractor": _extract_living_settlement_sim,
    },
    "base-editing-hub": {
        "default_ref": "main",
        "sources": (
            "/".join(("docs", "data", "hub-bundle.json")),
        ),
        "required_metadata_keys": (
            "assembly",
            "bundle_schema_id",
            "ensembl_release",
            "in_silico_and_literature_only",
            "loci_count",
            "modality_supplement_studies",
            "observation_count",
            "study_count",
        ),
        "extractor": _extract_base_editing_hub,
    },
    "reversible-iris-color-change": {
        "default_ref": "main",
        "sources": (
            "/".join(("analysis", "coupled-pk-optics-run-2026-12-06", "summary.json")),
            "/".join(("analysis", "pk-optics-uncertainty-run-2026-12-06", "summary.json")),
            "/".join(("analysis", "structural-regimen-stress-run-2026-12-07", "summary.json")),
        ),
        "required_metadata_keys": (
            "coupled_scenario_count",
            "coupled_schema",
            "human_intervention_authorized",
            "simulation_only",
            "stress_optical_rows",
            "stress_pulsed_rows",
            "stress_recycling_rows",
            "stress_schema",
            "uncertainty_eval_rows",
            "uncertainty_schema",
        ),
        "extractor": _extract_reversible_iris,
    },
    "artificial-womb-models": {
        "default_ref": "main",
        "sources": (
            "/".join(("config", "program", "roadmap.json")),
            "/".join(("examples", "settlement-007", "transient-bus-failover-hysteresis-audit.json")),
        ),
        "required_metadata_keys": (
            "audit_schema",
            "decision_count",
            "gate_count",
            "human_gestation_prediction",
            "physiologically_calibrated",
            "program_id",
            "roadmap_schema_version",
            "task_count",
        ),
        "extractor": _extract_artificial_womb_models,
    },
    "regen-workbench": {
        "default_ref": "main",
        "sources": (
            "/".join(("config", "research-blueprints.json")),
        ),
        "required_metadata_keys": (
            "blueprint_count",
            "finding_count",
            "focus_track_count",
            "scientific_review",
        ),
        "extractor": _extract_regen_workbench,
    },
}

assert LOCKED_OUT_REPOS.isdisjoint(PORTFOLIO_SPECS.keys())


def _validate_pin_entry(repo_id: str, entry: Any) -> list[str]:
    errors: list[str] = []
    if repo_id in LOCKED_OUT_REPOS:
        return [f"{repo_id}: locked-out repository must never appear in {PORTFOLIO_PINS_REL}"]
    if not isinstance(entry, dict):
        return [f"{repo_id}: pin entry must be a JSON object"]
    spec = PORTFOLIO_SPECS[repo_id]
    if entry.get("source_repo") != repo_id:
        errors.append(f"{repo_id}: source_repo={entry.get('source_repo')!r} != {repo_id!r}")
    sha = entry.get("source_commit_sha")
    if not is_hex(sha, 40) or sha == ZERO_GIT_SHA:
        errors.append(f"{repo_id}: invalid 40-hex source_commit_sha={sha!r}")
    sref = entry.get("source_ref")
    if not isinstance(sref, str) or not sref.strip():
        errors.append(f"{repo_id}: missing source_ref")

    expected_sources = sorted(spec["sources"])
    src_files = entry.get("source_files")
    if not isinstance(src_files, dict) or sorted(src_files.keys()) != expected_sources:
        errors.append(f"{repo_id}: source_files mismatch (expected {expected_sources})")
    else:
        for srel, smeta in src_files.items():
            if not isinstance(smeta, dict):
                errors.append(f"{repo_id}:{srel}: source metadata must be a dict")
                continue
            sb = smeta.get("source_bytes")
            sh = smeta.get("source_sha256")
            if isinstance(sb, bool) or not isinstance(sb, int) or sb <= 0:
                errors.append(f"{repo_id}:{srel}: invalid source_bytes={sb!r}")
            if not is_hex(sh, 64):
                errors.append(f"{repo_id}:{srel}: invalid source_sha256={sh!r}")

    meta = entry.get("metadata")
    req_meta_keys = set(spec["required_metadata_keys"])
    if not isinstance(meta, dict) or not req_meta_keys.issubset(meta.keys()):
        errors.append(f"{repo_id}: metadata missing required keys {sorted(req_meta_keys)}")
    return errors


def _build_repo_pin_entry(repo_id: str, bare_dir: Path, commit_sha: str, source_ref: str) -> dict[str, Any]:
    spec = PORTFOLIO_SPECS[repo_id]
    sources_meta: dict[str, dict[str, Any]] = {}
    parsed_docs: dict[str, dict[str, Any]] = {}

    for src_rel in sorted(spec["sources"]):
        raw = read_git_blob(bare_dir, commit_sha, src_rel, repo_id)
        parsed = parse_upstream_json(f"{repo_id}:{src_rel}", raw)
        parsed_docs[src_rel] = parsed
        sources_meta[src_rel] = {
            "source_bytes": len(raw),
            "source_sha256": sha256_bytes(raw),
        }

    extractor: ExtractorFn = spec["extractor"]
    metadata = extractor(parsed_docs)
    entry: dict[str, Any] = {
        "metadata": metadata,
        "source_commit_sha": commit_sha,
        "source_files": sources_meta,
        "source_ref": source_ref,
        "source_repo": repo_id,
    }
    entry_bytes = render_json(entry).encode("ascii")
    validate_ascii_json_bytes(f"{PORTFOLIO_PINS_REL}:{repo_id}", entry_bytes)
    entry_errors = _validate_pin_entry(repo_id, entry)
    if entry_errors:
        raise ValueError("; ".join(entry_errors))
    return entry


def compute_csp_sha256(script_body: str) -> str:
    digest = hashlib.sha256(script_body.encode("utf-8")).digest()
    return "sha256-" + base64.b64encode(digest).decode("ascii")


def update_index_html_flagship_pins(html: str, repos_pin: dict[str, Any]) -> str:
    """Update embedded DATA.flagshipPins and refresh the CSP script-src SHA-256 hash."""
    m_data = EMBEDDED_DATA_RE.search(html)
    if m_data is None:
        raise ValueError(f"{INDEX_HTML_REL}: missing embedded 'const DATA = {{...}};' JSON payload")
    data = json.loads(m_data.group(2), parse_constant=_reject_json_constant)
    if not isinstance(data, dict):
        raise ValueError(f"{INDEX_HTML_REL}: embedded DATA must be a JSON object")

    ordered_pins = {rid: repos_pin[rid] for rid in sorted(repos_pin.keys())}
    data["flagshipPins"] = ordered_pins
    new_json = json.dumps(data, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    updated_html = html[: m_data.start(2)] + new_json + html[m_data.end(2) :]

    scripts = SCRIPT_BLOCK_RE.findall(updated_html)
    if not scripts:
        raise ValueError(f"{INDEX_HTML_REL}: no inline <script> block found")
    script_hashes = " ".join(f"'{compute_csp_sha256(s)}'" for s in scripts)

    m_csp = CSP_META_RE.search(updated_html)
    if m_csp is not None:
        csp_val = m_csp.group(3)
        if CSP_SCRIPT_SRC_RE.search(csp_val):
            new_csp_val = CSP_SCRIPT_SRC_RE.sub(lambda m: f"{m.group(1)}{script_hashes}", csp_val, count=1)
        else:
            sep = "" if csp_val.rstrip().endswith(";") else "; "
            new_csp_val = f"{csp_val.rstrip()}{sep}script-src {script_hashes};"
        updated_html = (
            updated_html[: m_csp.start(3)] + new_csp_val + updated_html[m_csp.end(3) :]
        )
    return updated_html


def validate_index_html_content(
    html: str,
    expected_flagship_pins: dict[str, Any] | None = None,
) -> list[str]:
    if not html.strip():
        return [f"empty {INDEX_HTML_REL}"]

    errors: list[str] = []
    if _has_host_path(html):
        errors.append(f"{INDEX_HTML_REL}: contains forbidden host path token")

    for stale in FORBIDDEN_STALE_SLUGS:
        if stale in html:
            errors.append(f"{INDEX_HTML_REL}: contains stale/excluded repository slug {stale!r}")

    if EXTERNAL_CDN_ASSET_RE.search(html):
        errors.append(f"{INDEX_HTML_REL}: contains external CDN script or stylesheet (must be zero-CDN offline)")

    for m_pages in GITHUB_PAGES_URL_RE.finditer(html):
        slug = m_pages.group(1)
        if slug not in VERIFIED_LIVE_EXPLORER_IDS:
            errors.append(
                f"{INDEX_HTML_REL}: links unverified/non-live GitHub Pages slug {slug!r} "
                f"(after verifying HTTP 200 on GitHub Pages, add {slug!r} to VERIFIED_LIVE_EXPLORER_IDS "
                f"in tools/sync_portfolio_status.py and update docs/index.html + README.md)"
            )

    m_data = EMBEDDED_DATA_RE.search(html)
    if m_data is None:
        errors.append(f"{INDEX_HTML_REL}: missing embedded 'const DATA = {{...}};' JSON payload")
        return errors

    try:
        data = json.loads(m_data.group(2), parse_constant=_reject_json_constant)
    except ValueError as exc:
        errors.append(f"{INDEX_HTML_REL}: invalid embedded DATA JSON: {exc}")
        return errors

    if not isinstance(data, dict):
        errors.append(f"{INDEX_HTML_REL}: embedded DATA must be a JSON object")
        return errors

    embedded_pins = data.get("flagshipPins")
    if not isinstance(embedded_pins, dict):
        errors.append(f"{INDEX_HTML_REL}: missing or non-object DATA.flagshipPins")
    elif expected_flagship_pins is not None and embedded_pins != expected_flagship_pins:
        errors.append(
            f"{INDEX_HTML_REL}: DATA.flagshipPins does not match {PORTFOLIO_PINS_REL} repos "
            "(re-run python3 -B tools/sync_portfolio_status.py --remote to sync both files)"
        )

    catalog = data.get("catalog")
    catalog_ids: set[str] = set()
    live_ids: set[str] = set()
    if not isinstance(catalog, list) or len(catalog) != EXPECTED_CATALOG_REPO_COUNT:
        actual_cc = len(catalog) if isinstance(catalog, list) else "non-list"
        errors.append(
            f"{INDEX_HTML_REL}: expected {EXPECTED_CATALOG_REPO_COUNT} repos in DATA.catalog, got {actual_cc}"
        )
    else:
        for idx, entry in enumerate(catalog):
            if not isinstance(entry, dict):
                errors.append(f"{INDEX_HTML_REL}: DATA.catalog[{idx}] must be an object")
                continue
            cid = entry.get("id")
            if not isinstance(cid, str) or not cid.strip():
                errors.append(f"{INDEX_HTML_REL}: DATA.catalog[{idx}] missing non-empty id")
                continue
            if cid in FORBIDDEN_STALE_SLUGS:
                errors.append(f"{INDEX_HTML_REL}: DATA.catalog[{idx}] uses forbidden slug {cid!r}")
            if cid in catalog_ids:
                errors.append(f"{INDEX_HTML_REL}: duplicate repo id {cid!r} in DATA.catalog")
            catalog_ids.add(cid)

            expected_repo_url = f"https://github.com/dylanstechmann/{cid}"
            if entry.get("repoUrl") != expected_repo_url:
                errors.append(
                    f"{INDEX_HTML_REL}: DATA.catalog[{cid}] repoUrl={entry.get('repoUrl')!r} != {expected_repo_url!r}"
                )

            for req_str in ("name", "domain", "statusLabel", "summary"):
                val = entry.get(req_str)
                if not isinstance(val, str) or not val.strip():
                    errors.append(f"{INDEX_HTML_REL}: DATA.catalog[{cid}] missing non-empty {req_str}")

            has_live = entry.get("hasLiveExplorer")
            live_url = entry.get("liveUrl")
            if not isinstance(has_live, bool):
                errors.append(f"{INDEX_HTML_REL}: DATA.catalog[{cid}] hasLiveExplorer must be bool")
            elif has_live:
                expected_live_url = f"https://dylanstechmann.github.io/{cid}/"
                if cid not in VERIFIED_LIVE_EXPLORER_IDS:
                    errors.append(f"{INDEX_HTML_REL}: DATA.catalog[{cid}] marks unverified repo as live")
                if live_url != expected_live_url:
                    errors.append(
                        f"{INDEX_HTML_REL}: DATA.catalog[{cid}] liveUrl={live_url!r} != {expected_live_url!r}"
                    )
                live_ids.add(cid)
            else:
                if live_url is not None:
                    errors.append(
                        f"{INDEX_HTML_REL}: DATA.catalog[{cid}] has hasLiveExplorer=false but non-null liveUrl={live_url!r}"
                    )

        if len(live_ids) != EXPECTED_LIVE_EXPLORER_COUNT or live_ids != VERIFIED_LIVE_EXPLORER_IDS:
            errors.append(
                f"{INDEX_HTML_REL}: live explorer set mismatch (got {len(live_ids)}/{EXPECTED_LIVE_EXPLORER_COUNT})"
            )

    repos = data.get("repos")
    if not isinstance(repos, list) or len(repos) != EXPECTED_INDEX_REPO_COUNT:
        actual_rc = len(repos) if isinstance(repos, list) else "non-list"
        errors.append(f"{INDEX_HTML_REL}: expected {EXPECTED_INDEX_REPO_COUNT} repos in DATA, got {actual_rc}")
        repo_ids: set[str] = set()
    else:
        repo_ids = set()
        for idx, r in enumerate(repos):
            if not isinstance(r, dict):
                errors.append(f"{INDEX_HTML_REL}: DATA.repos[{idx}] must be an object")
                continue
            rid = r.get("id")
            if not isinstance(rid, str) or not rid.strip():
                errors.append(f"{INDEX_HTML_REL}: DATA.repos[{idx}] missing non-empty id")
                continue
            if rid in FORBIDDEN_STALE_SLUGS:
                errors.append(f"{INDEX_HTML_REL}: DATA.repos[{idx}] uses stale id {rid!r}")
            if rid in repo_ids:
                errors.append(f"{INDEX_HTML_REL}: duplicate repo id {rid!r} in DATA.repos")
            if catalog_ids and rid not in catalog_ids:
                errors.append(f"{INDEX_HTML_REL}: DATA.repos[{idx}] id {rid!r} missing from DATA.catalog")
            repo_ids.add(rid)

    conns = data.get("connections")
    if not isinstance(conns, list) or len(conns) != EXPECTED_INDEX_EDGE_COUNT:
        actual_ec = len(conns) if isinstance(conns, list) else "non-list"
        errors.append(
            f"{INDEX_HTML_REL}: expected {EXPECTED_INDEX_EDGE_COUNT} edges in DATA.connections, got {actual_ec}"
        )
    elif repo_ids:
        for idx, edge in enumerate(conns):
            if not isinstance(edge, dict):
                errors.append(f"{INDEX_HTML_REL}: DATA.connections[{idx}] must be an object")
                continue
            src = edge.get("from")
            dst = edge.get("to")
            if src not in repo_ids or dst not in repo_ids:
                errors.append(f"{INDEX_HTML_REL}: broken graph edge at index {idx}: {src!r} -> {dst!r}")
            elif src == dst:
                errors.append(f"{INDEX_HTML_REL}: self-loop graph edge at index {idx}: {src!r}")

    scripts = SCRIPT_BLOCK_RE.findall(html)
    if not scripts:
        errors.append(f"{INDEX_HTML_REL}: no inline <script> block found")
        return errors

    m_csp = CSP_META_RE.search(html)
    if m_csp is None:
        errors.append(f"{INDEX_HTML_REL}: missing hash-pinned Content-Security-Policy <meta> tag")
    else:
        csp_content = m_csp.group(3)
        m_script_src = CSP_SCRIPT_SRC_RE.search(csp_content)
        if m_script_src is None:
            errors.append(f"{INDEX_HTML_REL}: Content-Security-Policy missing script-src directive")
        else:
            script_src_val = m_script_src.group(2)
            if "'unsafe-inline'" in script_src_val.lower() or "'unsafe-eval'" in script_src_val.lower():
                errors.append(f"{INDEX_HTML_REL}: Content-Security-Policy script-src must not allow unsafe-inline/unsafe-eval")
            declared_hashes = set(CSP_SHA256_TOKEN_RE.findall(script_src_val))
            actual_hashes = {compute_csp_sha256(s) for s in scripts}
            if declared_hashes != actual_hashes:
                errors.append(
                    f"{INDEX_HTML_REL}: Content-Security-Policy script-src SHA-256 hash mismatch "
                    f"(declared {sorted(declared_hashes)}, actual {sorted(actual_hashes)})"
                )

    combined_js = "\n;\n".join(scripts) + "\n"
    tmp_js_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tf:
            tf.write(combined_js)
            tmp_js_path = Path(tf.name)
        proc = subprocess.run(
            ["node", "--check", str(tmp_js_path)],
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
        if proc.returncode != 0:
            errors.append(f"{INDEX_HTML_REL}: node --check failed: {proc.stderr.strip()}")
    except (OSError, subprocess.TimeoutExpired) as exc:
        errors.append(f"{INDEX_HTML_REL}: failed to invoke node --check: {exc}")
    finally:
        if tmp_js_path is not None:
            tmp_js_path.unlink(missing_ok=True)

    return errors


def validate_index_html(
    index_path: Path,
    expected_flagship_pins: dict[str, Any] | None = None,
) -> list[str]:
    if not index_path.is_file():
        return [f"missing {INDEX_HTML_REL}"]
    try:
        html = index_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return [f"cannot read {INDEX_HTML_REL} as UTF-8: {exc}"]
    return validate_index_html_content(html, expected_flagship_pins=expected_flagship_pins)


def run_sync(
    *,
    repo_filter: list[str] | None = None,
    ref_overrides: dict[str, str] | None = None,
    dest_root: Path | None = None,
    remote_base: str = DEFAULT_REMOTE_BASE,
    require_green_ci: bool = False,
    keep_pin_on_skip: bool = False,
    ci_checker: CiCheckerFn | None = None,
) -> int:
    dest = REPO_ROOT if dest_root is None else dest_root
    pin_path = dest / PORTFOLIO_PINS_REL
    selected = sorted(repo_filter) if repo_filter else sorted(PORTFOLIO_SPECS.keys())
    overrides = ref_overrides or {}

    for rid in selected:
        if rid in LOCKED_OUT_REPOS or rid not in PORTFOLIO_SPECS:
            print(f"ERROR: repository {rid!r} is not in the allowlisted portfolio sync specs", file=sys.stderr)
            return 1

    prior_repos: dict[str, Any] = {}
    if pin_path.is_file():
        try:
            existing_pin = validate_ascii_json_bytes(PORTFOLIO_PINS_REL, pin_path.read_bytes())
            if isinstance(existing_pin.get("repos"), dict):
                prior_repos = {
                    k: v for k, v in existing_pin["repos"].items() if k in PORTFOLIO_SPECS
                }
        except Exception as exc:
            if repo_filter or keep_pin_on_skip:
                print(f"ERROR: cannot load existing {PORTFOLIO_PINS_REL}: {exc}", file=sys.stderr)
                return 1

    repos_pin: dict[str, Any] = dict(prior_repos) if (repo_filter or keep_pin_on_skip) else {}
    gh_owner = parse_github_owner_from_base(remote_base)
    skipped_count = 0

    for repo_id in selected:
        spec = PORTFOLIO_SPECS[repo_id]
        ref = overrides.get(repo_id, spec["default_ref"])
        old_entry = prior_repos.get(repo_id)

        try:
            remote_url = resolve_repo_remote_url(remote_base, repo_id)
            with tempfile.TemporaryDirectory(prefix=f"portfolio-pin-{repo_id}-") as tmp_bare:
                bare_dir = Path(tmp_bare)
                commit_sha = fetch_remote_commit_into_bare(bare_dir, remote_url, ref, repo_id)
                if require_green_ci:
                    if ci_checker is not None:
                        ci_ok, ci_detail = ci_checker(repo_id, commit_sha)
                    elif gh_owner is not None:
                        ci_ok, ci_detail = check_github_commit_ci(gh_owner, repo_id, commit_sha)
                    else:
                        ci_ok, ci_detail = (
                            False,
                            "cannot resolve GitHub owner from --remote-base for --require-green-ci",
                        )
                    if not ci_ok:
                        raise RuntimeError(f"upstream CI check failed: {ci_detail}")
                pin_entry = _build_repo_pin_entry(repo_id, bare_dir, commit_sha, ref)
        except Exception as exc:
            reason = str(exc)
            if keep_pin_on_skip and isinstance(old_entry, dict) and not _validate_pin_entry(repo_id, old_entry):
                old_sha = str(old_entry["source_commit_sha"])
                repos_pin[repo_id] = old_entry
                skipped_count += 1
                print(f"SKIPPED ({repo_id}): {reason} (kept existing pin {old_sha[:12]})")
                continue
            print(f"ERROR ({repo_id}): {reason}", file=sys.stderr)
            return 1

        repos_pin[repo_id] = pin_entry

    expected_all = sorted(PORTFOLIO_SPECS.keys())
    if sorted(repos_pin.keys()) != expected_all:
        print(
            f"ERROR: incomplete pin set {sorted(repos_pin.keys())} (expected all {expected_all})",
            file=sys.stderr,
        )
        return 1

    selected_set = set(selected)
    for rid in expected_all:
        if rid not in selected_set:
            retained_errs = _validate_pin_entry(rid, repos_pin.get(rid))
            if retained_errs:
                print(
                    f"ERROR: unselected retained pin for {rid!r} is invalid: {'; '.join(retained_errs)}",
                    file=sys.stderr,
                )
                return 1

    pin_payload: dict[str, Any] = {
        "repos": {rid: repos_pin[rid] for rid in sorted(repos_pin.keys())},
        "schema": PORTFOLIO_PINS_SCHEMA,
    }
    pin_bytes = render_json(pin_payload).encode("ascii")
    try:
        validate_ascii_json_bytes(PORTFOLIO_PINS_REL, pin_bytes)
    except Exception as exc:
        print(f"ERROR: invalid generated {PORTFOLIO_PINS_REL}: {exc}", file=sys.stderr)
        return 1

    index_path = dest / INDEX_HTML_REL
    updated_index_bytes: bytes | None = None
    if index_path.is_file():
        try:
            orig_html = index_path.read_text(encoding="utf-8")
            updated_html = update_index_html_flagship_pins(orig_html, pin_payload["repos"])
        except Exception as exc:
            print(f"ERROR: failed to update embedded flagshipPins in {INDEX_HTML_REL}: {exc}", file=sys.stderr)
            return 1
        index_errs = validate_index_html_content(
            updated_html, expected_flagship_pins=pin_payload["repos"]
        )
        if index_errs:
            for err in index_errs:
                print(f"ERROR: {err}", file=sys.stderr)
            return 1
        updated_index_bytes = updated_html.encode("utf-8")

    write_bytes_atomic(pin_path, pin_bytes)
    if updated_index_bytes is not None:
        write_bytes_atomic(index_path, updated_index_bytes)
    skip_suffix = f", {skipped_count} skipped (kept existing pins)" if skipped_count else ""
    index_suffix = f" and {INDEX_HTML_REL}" if updated_index_bytes is not None else ""
    print(
        f"SYNCED ({len(selected)} flagship repos{skip_suffix}): "
        f"wrote {PORTFOLIO_PINS_REL} ({len(pin_bytes)} bytes){index_suffix}"
    )
    return 0


def run_check(
    *,
    dest_root: Path | None = None,
    repo_filter: list[str] | None = None,
) -> int:
    dest = REPO_ROOT if dest_root is None else dest_root
    pin_path = dest / PORTFOLIO_PINS_REL
    index_path = dest / INDEX_HTML_REL

    if not pin_path.is_file():
        print(f"FAIL: missing pin file: {PORTFOLIO_PINS_REL}", file=sys.stderr)
        return 1

    pin_raw = pin_path.read_bytes()
    try:
        pin = validate_ascii_json_bytes(PORTFOLIO_PINS_REL, pin_raw)
    except Exception as exc:
        print(f"FAIL: invalid {PORTFOLIO_PINS_REL}: {exc}", file=sys.stderr)
        return 1

    errors: list[str] = []
    if pin.get("schema") != PORTFOLIO_PINS_SCHEMA:
        errors.append(f"{PORTFOLIO_PINS_REL}: schema={pin.get('schema')!r} != {PORTFOLIO_PINS_SCHEMA!r}")

    if pin_raw != render_json(pin).encode("ascii"):
        errors.append(f"{PORTFOLIO_PINS_REL}: formatting differs from canonical sorted ASCII JSON")

    repos_map = pin.get("repos")
    expected_repo_ids = sorted(PORTFOLIO_SPECS.keys())
    if not isinstance(repos_map, dict):
        errors.append(f"{PORTFOLIO_PINS_REL}: 'repos' must be a JSON object")
        repos_map = {}
    else:
        for locked in LOCKED_OUT_REPOS:
            if locked in repos_map:
                errors.append(f"{PORTFOLIO_PINS_REL}: locked-out repo {locked!r} must not be present")
        if sorted(repos_map.keys()) != expected_repo_ids:
            errors.append(
                f"{PORTFOLIO_PINS_REL}: 'repos' keys mismatch (expected {expected_repo_ids}, got {sorted(repos_map.keys())})"
            )

    selected = sorted(repo_filter) if repo_filter else expected_repo_ids
    for rid in selected:
        errors.extend(_validate_pin_entry(rid, repos_map.get(rid)))

    errors.extend(validate_index_html(index_path, expected_flagship_pins=repos_map))

    if errors:
        for err in errors:
            print(f"FAIL: {err}", file=sys.stderr)
        return 1

    print(
        f"OK (pinned-offline): verified {len(selected)} flagship pins in {PORTFOLIO_PINS_REL} "
        f"and {INDEX_HTML_REL} ({EXPECTED_CATALOG_REPO_COUNT} catalog repos, "
        f"{EXPECTED_LIVE_EXPLORER_COUNT} live explorers, {EXPECTED_INDEX_REPO_COUNT} graph nodes, "
        f"{EXPECTED_INDEX_EDGE_COUNT} edges, node --check OK)"
    )
    return 0


def _parse_ref_overrides(raw_refs: list[str]) -> dict[str, str]:
    overrides: dict[str, str] = {}
    for item in raw_refs:
        if "=" not in item:
            raise ValueError(f"--ref must use REPO_ID=REF syntax, got {item!r}")
        rid, ref = item.split("=", 1)
        rid = rid.strip()
        if rid in LOCKED_OUT_REPOS:
            raise ValueError(f"Repository {rid!r} is locked out by concurrency policy")
        if rid not in PORTFOLIO_SPECS:
            raise ValueError(f"Unknown flagship repo id in --ref: {rid!r} (expected one of {sorted(PORTFOLIO_SPECS)})")
        overrides[rid] = validate_git_ref(ref)
    return overrides


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Zero-touch remote portfolio pin sync and offline docs/index.html verifier."
    )
    parser.add_argument(
        "--remote",
        action="store_true",
        help="Fetch committed flagship metadata from remote Git into isolated temporary bare caches.",
    )
    parser.add_argument(
        "--remote-base",
        type=str,
        default=DEFAULT_REMOTE_BASE,
        help=f"Remote base URL or bare-repo parent directory (default: {DEFAULT_REMOTE_BASE}).",
    )
    parser.add_argument(
        "--require-green-ci",
        action="store_true",
        help="Require upstream GitHub commit check-runs to be completed and green.",
    )
    parser.add_argument(
        "--keep-pin-on-skip",
        action="store_true",
        help="Preserve an existing valid pin entry when a repo fails CI or ref/schema validation.",
    )
    parser.add_argument(
        "--repo",
        action="append",
        choices=sorted(PORTFOLIO_SPECS.keys()),
        default=None,
        help="Optional allowlisted flagship repo ID to sync/check (repeatable; defaults to all five).",
    )
    parser.add_argument(
        "--ref",
        action="append",
        default=[],
        help="Override git ref for a repo as REPO_ID=REF (repeatable; default: main).",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Validate docs/portfolio-pins.json and docs/index.html offline.",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Explicit pinned-offline verification flag (used with --check).",
    )
    args = parser.parse_args(argv)
    if args.offline and not args.check:
        parser.error("--offline can only be used together with --check")
    if args.check and (args.remote or args.require_green_ci or args.keep_pin_on_skip or args.ref):
        parser.error("--remote, --require-green-ci, --keep-pin-on-skip, and --ref cannot be used with --check")
    if not args.check and not args.remote:
        parser.error("specify --remote to pull pins from remote Git or --check --offline to validate offline")
    try:
        validate_remote_target(args.remote_base)
        args.ref_overrides = _parse_ref_overrides(args.ref)
    except ValueError as exc:
        parser.error(str(exc))
    return args


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    if args.check:
        return run_check(repo_filter=args.repo)
    return run_sync(
        repo_filter=args.repo,
        ref_overrides=args.ref_overrides,
        remote_base=args.remote_base,
        require_green_ci=args.require_green_ci,
        keep_pin_on_skip=args.keep_pin_on_skip,
    )


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
