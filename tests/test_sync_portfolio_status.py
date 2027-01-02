"""Stdlib unittest suite for tools/sync_portfolio_status.py, docs/portfolio-pins.json, and docs/index.html."""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools import sync_portfolio_status  # noqa: E402


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    )


def _init_work_and_bare_repo(root: Path, name: str, files: dict[str, dict[str, Any]]) -> tuple[Path, Path, str]:
    work = root / "work" / name
    work.mkdir(parents=True, exist_ok=True)
    _git(work, "init", "-b", "main")
    _git(work, "config", "user.email", "test@example.com")
    _git(work, "config", "user.name", "Portfolio Sync Test")
    for rel, obj in files.items():
        fp = work / rel
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    _git(work, "add", ".")
    _git(work, "commit", "-m", f"seed {name}")
    sha = _git(work, "rev-parse", "HEAD").stdout.strip()
    bare = root / "remotes" / f"{name}.git"
    bare.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "clone", "--bare", str(work), str(bare)], check=True, capture_output=True)
    _git(work, "remote", "add", "origin", str(bare))
    return work, bare, sha


def _make_synthetic_flagship_files(loci_count: int = 26, bp_count: int = 13) -> dict[str, dict[str, dict[str, Any]]]:
    return {
        "living-settlement-sim": {
            "project/data/catalog.json": {
                "schema": "living-settlement-sim/catalog/1",
                "verified_anchors": {"a1": 1, "a2": 2},
            },
            "project/data/companions/companion-labs-pin.json": {
                "schema": "living-settlement-sim/companion-labs-pin/1",
                "repos": {"anagen": {}, "base-editing-hub": {}},
            },
            "hub/registry.default.json": {
                "schema": "living-settlement-hub/registry/1",
                "repos": [{"id": f"r{i}"} for i in range(15)],
            },
        },
        "base-editing-hub": {
            "docs/data/hub-bundle.json": {
                "schema_id": "baseevidence-web-bundle/1",
                "assembly": "GRCh38 + IRGSP-1.0",
                "ensembl_release": 116,
                "in_silico_and_literature_only": True,
                "counts": {
                    "loci": loci_count,
                    "studies": 23,
                    "observations": 54,
                    "modality_supplement_studies": 13,
                },
            }
        },
        "reversible-iris-color-change": {
            "analysis/coupled-pk-optics-run-2026-12-06/summary.json": {
                "schema": "reversible-iris-color-change/coupled-pk-optics/1",
                "scenario_count": 12,
                "scenarios": [{"scenario_id": "s1"}],
            },
            "analysis/pk-optics-uncertainty-run-2026-12-06/summary.json": {
                "schema": "reversible-iris-color-change/pk-optics-uncertainty/1",
                "evaluation_row_count": 512,
            },
            "analysis/structural-regimen-stress-run-2026-12-07/summary.json": {
                "schema": "reversible-iris-color-change/structural-regimen-stress/1",
                "pulsed_dosing_row_count": 40,
                "recycling_q_row_count": 40,
                "optical_pathway_row_count": 36,
            },
        },
        "artificial-womb-models": {
            "config/program/roadmap.json": {
                "program_id": "surrogate-free-full-gestation",
                "schema_version": 1,
                "tasks": [{"id": f"T{i:02d}"} for i in range(1, 38)],
                "decision_log": [{"id": "D01"}],
                "gates": [{"id": "G1"}],
            },
            "examples/settlement-007/transient-bus-failover-hysteresis-audit.json": {
                "schema": "dimensionless-transient-bus-failover-hysteresis-audit/1",
                "boundary_flags": {
                    "human_gestation_prediction": False,
                    "physiologically_calibrated": False,
                },
            },
        },
        "regen-workbench": {
            "config/research-blueprints.json": {
                "blueprints": [{"id": f"bp_{i}"} for i in range(bp_count)],
                "findings": [{"id": "f1"}, {"id": "f2"}],
                "focus_order": ["dental", "hair"],
            }
        },
    }


class PortfolioStatusSyncTests(unittest.TestCase):
    def test_committed_portfolio_pins_index_html_and_readme_hygiene(self) -> None:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = sync_portfolio_status.run_check(dest_root=REPO_ROOT)
        self.assertEqual(rc, 0)
        self.assertIn("OK (pinned-offline)", buf.getvalue())
        self.assertIn("29 catalog repos", buf.getvalue())
        self.assertIn("13 live explorers", buf.getvalue())

        readme_text = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertFalse(sync_portfolio_status._has_host_path(readme_text))
        self.assertIn("experiments/settlement_artifacts/", readme_text)
        self.assertIn("experiments/settlement_runs/", readme_text)
        self.assertNotIn("pending Wave 5 PR", readme_text)
        self.assertNotIn("Wave 6 PR", readme_text)
        self.assertIn("personal hobby and learning", readme_text.lower())
        self.assertIn("ai coding", readme_text.lower())

        for forbidden in sync_portfolio_status.FORBIDDEN_STALE_SLUGS:
            self.assertNotIn(forbidden, readme_text)

        # Verify every live github.io link in README.md is in VERIFIED_LIVE_EXPLORER_IDS (no 404 links)
        # and that all 13 verified live explorers are linked in README.md.
        readme_pages_slugs = set(sync_portfolio_status.GITHUB_PAGES_URL_RE.findall(readme_text))
        self.assertEqual(readme_pages_slugs, set(sync_portfolio_status.VERIFIED_LIVE_EXPLORER_IDS))

        # Verify every repo in docs/index.html DATA.catalog is linked in README.md
        index_html = (REPO_ROOT / "docs" / "index.html").read_text(encoding="utf-8")
        m_data = sync_portfolio_status.EMBEDDED_DATA_RE.search(index_html)
        self.assertIsNotNone(m_data)
        data = json.loads(m_data.group(2))
        for entry in data["catalog"]:
            self.assertIn(f"https://github.com/dylanstechmann/{entry['id']}", readme_text)

        # Verify EXPECTED_LIVE_EXPLORER_COUNT is derived from VERIFIED_LIVE_EXPLORER_IDS
        self.assertEqual(
            sync_portfolio_status.EXPECTED_LIVE_EXPLORER_COUNT,
            len(sync_portfolio_status.VERIFIED_LIVE_EXPLORER_IDS),
        )

        # Verify DATA.repos avoids volatile sibling test counts, commit SHAs, wave tags, and expired dates
        self.assertNotIn("tag", data)
        for repo_node in data["repos"]:
            self.assertNotIn("head", repo_node)
            self.assertNotIn("tests", repo_node)
        for stale_token in ("33 / 751", "20 metrology tests", "2026-12-27", "2027-01-01", "s006 PV"):
            self.assertNotIn(stale_token, index_html)

    def test_remote_sync_ci_gate_and_keep_pin_on_skip_against_bare_repos(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dest = root / "dest-portfolio"
            (dest / "docs").mkdir(parents=True)
            shutil.copy2(REPO_ROOT / "docs" / "index.html", dest / "docs" / "index.html")

            files_by_repo = _make_synthetic_flagship_files(loci_count=26, bp_count=13)
            work_repos: dict[str, Path] = {}
            initial_shas: dict[str, str] = {}
            for rid, fdict in files_by_repo.items():
                w, _b, sha = _init_work_and_bare_repo(root, rid, fdict)
                work_repos[rid] = w
                initial_shas[rid] = sha

            remotes_dir = root / "remotes"

            # Empty dest + red CI with --keep-pin-on-skip must fail closed rather than write partial pins.
            err_buf = io.StringIO()
            with contextlib.redirect_stderr(err_buf):
                rc_empty_fail = sync_portfolio_status.run_sync(
                    dest_root=dest,
                    remote_base=str(remotes_dir),
                    require_green_ci=True,
                    keep_pin_on_skip=True,
                    ci_checker=lambda repo, _sha: (repo != "regen-workbench", "simulated red"),
                )
            self.assertEqual(rc_empty_fail, 1)
            self.assertFalse((dest / "docs" / "portfolio-pins.json").exists())

            # Green CI populates all 5 allowlisted flagship pins.
            out_buf = io.StringIO()
            with contextlib.redirect_stdout(out_buf):
                rc_init = sync_portfolio_status.run_sync(
                    dest_root=dest,
                    remote_base=str(remotes_dir),
                    require_green_ci=True,
                    ci_checker=lambda _repo, _sha: (True, "green"),
                )
            self.assertEqual(rc_init, 0)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(sync_portfolio_status.run_check(dest_root=dest), 0)

            pins_v1 = json.loads((dest / "docs" / "portfolio-pins.json").read_text(encoding="ascii"))
            self.assertEqual(sorted(pins_v1["repos"].keys()), sorted(sync_portfolio_status.PORTFOLIO_SPECS.keys()))
            for rid, sha in initial_shas.items():
                self.assertEqual(pins_v1["repos"][rid]["source_commit_sha"], sha)
            idx_data_v1 = json.loads(
                sync_portfolio_status.EMBEDDED_DATA_RE.search(
                    (dest / "docs" / "index.html").read_text(encoding="utf-8")
                ).group(2)
            )
            self.assertEqual(idx_data_v1["flagshipPins"], pins_v1["repos"])

            # Advance base-editing-hub (green) and regen-workbench (red/mid-refactor).
            beh_work = work_repos["base-editing-hub"]
            beh_bundle = files_by_repo["base-editing-hub"]["docs/data/hub-bundle.json"]
            beh_bundle["counts"]["loci"] = 28
            (beh_work / "docs/data/hub-bundle.json").write_text(
                json.dumps(beh_bundle, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
            _git(beh_work, "add", ".")
            _git(beh_work, "commit", "-m", "bump loci to 28")
            new_beh_sha = _git(beh_work, "rev-parse", "HEAD").stdout.strip()
            _git(beh_work, "tag", "-a", "v0.8.0-test", "-m", "test tag")
            _git(beh_work, "push", "origin", "main", "--tags")

            regen_work = work_repos["regen-workbench"]
            (regen_work / "config/research-blueprints.json").write_text(
                json.dumps({"blueprints": []}, indent=2) + "\n", encoding="utf-8"
            )
            _git(regen_work, "add", ".")
            _git(regen_work, "commit", "-m", "broken empty blueprints mid-refactor")
            _git(regen_work, "push", "origin", "main")

            # Without --keep-pin-on-skip, invalid schema / red CI fails closed without mutating pins.
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(
                    sync_portfolio_status.run_sync(
                        dest_root=dest,
                        remote_base=str(remotes_dir),
                        require_green_ci=True,
                        keep_pin_on_skip=False,
                        ci_checker=lambda _repo, _sha: (True, "green"),
                    ),
                    1,
                )
            pins_unchanged = json.loads((dest / "docs" / "portfolio-pins.json").read_text(encoding="ascii"))
            self.assertEqual(
                pins_unchanged["repos"]["base-editing-hub"]["source_commit_sha"],
                initial_shas["base-editing-hub"],
            )

            # With --keep-pin-on-skip, base-editing-hub advances (including via tag override) while regen keeps old pin.
            skip_stdout = io.StringIO()
            with contextlib.redirect_stdout(skip_stdout):
                rc_skip = sync_portfolio_status.run_sync(
                    ref_overrides={"base-editing-hub": "v0.8.0-test"},
                    dest_root=dest,
                    remote_base=str(remotes_dir),
                    require_green_ci=True,
                    keep_pin_on_skip=True,
                    ci_checker=lambda repo, _sha: (repo != "regen-workbench", "CI red on mid-refactor"),
                )
            self.assertEqual(rc_skip, 0)
            self.assertIn("SKIPPED (regen-workbench):", skip_stdout.getvalue())
            self.assertIn(f"(kept existing pin {initial_shas['regen-workbench'][:12]})", skip_stdout.getvalue())

            pins_v2 = json.loads((dest / "docs" / "portfolio-pins.json").read_text(encoding="ascii"))
            self.assertEqual(pins_v2["repos"]["base-editing-hub"]["source_commit_sha"], new_beh_sha)
            self.assertEqual(pins_v2["repos"]["base-editing-hub"]["metadata"]["loci_count"], 28)
            self.assertEqual(
                pins_v2["repos"]["regen-workbench"]["source_commit_sha"],
                initial_shas["regen-workbench"],
            )
            idx_data_v2 = json.loads(
                sync_portfolio_status.EMBEDDED_DATA_RE.search(
                    (dest / "docs" / "index.html").read_text(encoding="utf-8")
                ).group(2)
            )
            self.assertEqual(idx_data_v2["flagshipPins"], pins_v2["repos"])
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(sync_portfolio_status.run_check(dest_root=dest), 0)

            # Mutating portfolio-pins.json without syncing docs/index.html must fail run_check() closed.
            drifted = json.loads((dest / "docs" / "portfolio-pins.json").read_text(encoding="ascii"))
            drifted["repos"]["regen-workbench"]["source_commit_sha"] = "f" * 40
            (dest / "docs" / "portfolio-pins.json").write_text(
                sync_portfolio_status.render_json(drifted), encoding="ascii"
            )
            drift_err = io.StringIO()
            with contextlib.redirect_stderr(drift_err):
                self.assertEqual(sync_portfolio_status.run_check(dest_root=dest), 1)
            self.assertIn("DATA.flagshipPins does not match", drift_err.getvalue())

    def test_concurrency_lockout_guards_never_query_locked_out_repos(self) -> None:
        for locked in ("-".join(("humanoid", "robotics")), "uniStemCourseSimulators", "roboticThingAvoidance"):
            self.assertNotIn(locked, sync_portfolio_status.PORTFOLIO_SPECS)
            with self.assertRaises(ValueError):
                sync_portfolio_status.resolve_repo_remote_url("https://github.com/dylanstechmann", locked)
            with self.assertRaises(ValueError):
                sync_portfolio_status._parse_ref_overrides([f"{locked}=main"])
            ok, msg = sync_portfolio_status.check_github_commit_ci("dylanstechmann", locked, "a" * 40)
            self.assertFalse(ok)
            self.assertIn("locked out", msg)

    def test_check_github_commit_ci_states(self) -> None:
        sha = "b" * 40

        def _fake_gh(runs: list[dict[str, Any]], rc: int = 0) -> mock.MagicMock:
            payload = json.dumps({"total_count": len(runs), "check_runs": runs})
            return mock.MagicMock(
                return_value=subprocess.CompletedProcess(
                    args=["gh", "api"], returncode=rc, stdout=payload, stderr="err" if rc else ""
                )
            )

        with mock.patch.object(subprocess, "run", _fake_gh([])):
            self.assertTrue(sync_portfolio_status.check_github_commit_ci("dylanstechmann", "regen-workbench", sha)[0])

        with mock.patch.object(
            subprocess,
            "run",
            _fake_gh(
                [
                    {"name": "build", "status": "completed", "conclusion": "success"},
                    {"name": "deploy", "status": "completed", "conclusion": "skipped"},
                ]
            ),
        ):
            self.assertTrue(sync_portfolio_status.check_github_commit_ci("dylanstechmann", "base-editing-hub", sha)[0])

        for st in ("queued", "in_progress"):
            with mock.patch.object(subprocess, "run", _fake_gh([{"name": "test", "status": st, "conclusion": None}])):
                ok, _ = sync_portfolio_status.check_github_commit_ci("dylanstechmann", "base-editing-hub", sha)
                self.assertFalse(ok)

        for conc in ("failure", "cancelled", "timed_out", "action_required"):
            with mock.patch.object(
                subprocess, "run", _fake_gh([{"name": "test", "status": "completed", "conclusion": conc}])
            ):
                ok, _ = sync_portfolio_status.check_github_commit_ci("dylanstechmann", "base-editing-hub", sha)
                self.assertFalse(ok)

        # Cross-workflow same job name must NOT mask a failing workflow suite.
        with mock.patch.object(
            subprocess,
            "run",
            _fake_gh(
                [
                    {"id": 10, "name": "test", "status": "completed", "conclusion": "failure", "check_suite": {"id": 1}},
                    {"id": 20, "name": "test", "status": "completed", "conclusion": "success", "check_suite": {"id": 2}},
                ]
            ),
        ):
            ok, msg = sync_portfolio_status.check_github_commit_ci("dylanstechmann", "regen-workbench", sha)
            self.assertFalse(ok)
            self.assertIn("not green", msg)

        # Within the same check_suite, an in-progress rerun blocks as pending; a completed green rerun passes.
        with mock.patch.object(
            subprocess,
            "run",
            _fake_gh(
                [
                    {"id": 10, "name": "portable", "status": "completed", "conclusion": "failure", "check_suite": {"id": 5}},
                    {"id": 25, "name": "portable", "status": "in_progress", "conclusion": None, "check_suite": {"id": 5}},
                ]
            ),
        ):
            ok, msg = sync_portfolio_status.check_github_commit_ci("dylanstechmann", "regen-workbench", sha)
            self.assertFalse(ok)
            self.assertIn("pending", msg)

        with mock.patch.object(
            subprocess,
            "run",
            _fake_gh(
                [
                    {"id": 10, "name": "portable", "status": "completed", "conclusion": "failure", "check_suite": {"id": 5}},
                    {"id": 25, "name": "portable", "status": "completed", "conclusion": "success", "check_suite": {"id": 5}},
                ]
            ),
        ):
            ok, _ = sync_portfolio_status.check_github_commit_ci("dylanstechmann", "regen-workbench", sha)
            self.assertTrue(ok)

        # Truncated pagination (>1000 check-runs) must fail closed, never fail open.
        truncated_payload = json.dumps(
            {
                "total_count": 1005,
                "check_runs": [{"id": i, "name": f"j{i}", "status": "completed", "conclusion": "success"} for i in range(100)],
            }
        )
        with mock.patch.object(
            subprocess,
            "run",
            mock.MagicMock(
                return_value=subprocess.CompletedProcess(args=["gh", "api"], returncode=0, stdout=truncated_payload, stderr="")
            ),
        ):
            ok, msg = sync_portfolio_status.check_github_commit_ci("dylanstechmann", "regen-workbench", sha)
            self.assertFalse(ok)
            self.assertIn("truncated", msg)

    def test_stale_key_pruning_and_corrupt_unselected_pin_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dest = root / "dest-portfolio"
            (dest / "docs").mkdir(parents=True)
            shutil.copy2(REPO_ROOT / "docs" / "index.html", dest / "docs" / "index.html")
            for rid, fdict in _make_synthetic_flagship_files().items():
                _init_work_and_bare_repo(root, rid, fdict)
            remotes_dir = root / "remotes"

            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(
                    sync_portfolio_status.run_sync(dest_root=dest, remote_base=str(remotes_dir)),
                    0,
                )

            # Inject a stale retired repo key and verify --keep-pin-on-skip prunes it cleanly.
            pin_path = dest / "docs" / "portfolio-pins.json"
            doc = json.loads(pin_path.read_text(encoding="ascii"))
            doc["repos"]["retired-legacy-repo"] = {"source_repo": "retired-legacy-repo"}
            pin_path.write_text(sync_portfolio_status.render_json(doc), encoding="ascii")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(
                    sync_portfolio_status.run_sync(
                        dest_root=dest, remote_base=str(remotes_dir), keep_pin_on_skip=True
                    ),
                    0,
                )
            cleaned = json.loads(pin_path.read_text(encoding="ascii"))
            self.assertNotIn("retired-legacy-repo", cleaned["repos"])

            # Corrupt an unselected repo entry and verify partial --repo sync fails closed.
            cleaned["repos"]["regen-workbench"]["source_commit_sha"] = "not-hex"
            pin_path.write_text(sync_portfolio_status.render_json(cleaned), encoding="ascii")
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(
                    sync_portfolio_status.run_sync(
                        repo_filter=["base-editing-hub"],
                        dest_root=dest,
                        remote_base=str(remotes_dir),
                    ),
                    1,
                )

    def test_validate_index_html_catches_graph_slug_hostpath_and_js_errors(self) -> None:
        orig_html = (REPO_ROOT / "docs" / "index.html").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as td:
            idx = Path(td) / "index.html"
            idx.write_text(orig_html, encoding="utf-8")
            self.assertEqual(sync_portfolio_status.validate_index_html(idx), [])

            # Stale slug rejected
            stale_slug = "-".join(("iris", "color", "without", "contacts"))
            idx.write_text(orig_html + f"\n<!-- {stale_slug} -->\n", encoding="utf-8")
            errs = sync_portfolio_status.validate_index_html(idx)
            self.assertTrue(any(stale_slug in e for e in errs))

            # Broken edge rejected
            broken_edge_html = orig_html.replace(
                '"to":"open-construction-equipment"', '"to":"nonexistent-target-repo"', 1
            )
            idx.write_text(broken_edge_html, encoding="utf-8")
            errs = sync_portfolio_status.validate_index_html(idx)
            self.assertTrue(any("broken graph edge" in e for e in errs))

            # Host path rejected
            host_leak = "/" + "workspace/secret-path"
            idx.write_text(orig_html + f"\n<!-- {host_leak} -->\n", encoding="utf-8")
            errs = sync_portfolio_status.validate_index_html(idx)
            self.assertTrue(any("forbidden host path" in e for e in errs))

            # Syntax error in <script> caught by node --check
            bad_js_html = orig_html.replace("initEvents();", "function ((( broken syntax;", 1)
            idx.write_text(bad_js_html, encoding="utf-8")
            errs = sync_portfolio_status.validate_index_html(idx)
            self.assertTrue(any("node --check failed" in e for e in errs))

            # Unverified/404 github.io link rejected with remediation guidance (synthetic slug)
            bad_pages_html = orig_html + "\n<!-- https://dylanstechmann.github.io/nonexistent-unverified-repo/ -->\n"
            idx.write_text(bad_pages_html, encoding="utf-8")
            errs = sync_portfolio_status.validate_index_html(idx)
            self.assertTrue(any("unverified/non-live GitHub Pages slug" in e for e in errs))
            self.assertTrue(any("VERIFIED_LIVE_EXPLORER_IDS" in e for e in errs))

            # Deleted stub / private repo slug rejected
            for excluded in ("car-sim-data-pipeline", "ai-robot-parenting", "uniStemCourseSimulators-scope-guard"):
                idx.write_text(orig_html + f"\n<!-- {excluded} -->\n", encoding="utf-8")
                errs = sync_portfolio_status.validate_index_html(idx)
                self.assertTrue(any(excluded in e for e in errs))

            # External CDN assets rejected in both attribute orders
            cdn_cases = [
                ("script-src", '<script src="https://cdn.example.com/lib.js"></script>'),
                ("link-rel-then-href", '<link rel="stylesheet" href="https://cdn.example.com/app.css">'),
                ("link-href-then-rel", '<link href="https://cdn.example.com/app.css" rel="stylesheet">'),
                ("link-protocol-relative", '<link href="//cdn.example.com/app.css" rel="stylesheet">'),
            ]
            for label, tag in cdn_cases:
                with self.subTest(cdn_case=label):
                    cdn_html = orig_html.replace("</head>", f"{tag}</head>", 1)
                    idx.write_text(cdn_html, encoding="utf-8")
                    errs = sync_portfolio_status.validate_index_html(idx)
                    self.assertTrue(any("external CDN" in e for e in errs), f"failed to catch {label}: {errs}")

    def test_validate_index_html_negative_catalog_flagship_and_csp_rules(self) -> None:
        orig_html = (REPO_ROOT / "docs" / "index.html").read_text(encoding="utf-8")
        pins = json.loads((REPO_ROOT / "docs" / "portfolio-pins.json").read_text(encoding="ascii"))["repos"]
        m_data = sync_portfolio_status.EMBEDDED_DATA_RE.search(orig_html)
        self.assertIsNotNone(m_data)
        base_data = json.loads(m_data.group(2))

        def _splice(mutated_data: dict[str, Any]) -> str:
            payload = json.dumps(mutated_data, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
            html_out = orig_html[: m_data.start(2)] + payload + orig_html[m_data.end(2) :]
            # Refresh CSP hash so each subtest isolates the intended validation failure.
            scripts = sync_portfolio_status.SCRIPT_BLOCK_RE.findall(html_out)
            hashes = " ".join(f"'{sync_portfolio_status.compute_csp_sha256(s)}'" for s in scripts)
            m_csp = sync_portfolio_status.CSP_META_RE.search(html_out)
            assert m_csp is not None
            new_csp = sync_portfolio_status.CSP_SCRIPT_SRC_RE.sub(
                lambda m: f"{m.group(1)}{hashes}", m_csp.group(3), count=1
            )
            return html_out[: m_csp.start(3)] + new_csp + html_out[m_csp.end(3) :]

        def _mut_wrong_count(d: dict[str, Any]) -> None:
            d["catalog"].pop()

        def _mut_non_object(d: dict[str, Any]) -> None:
            d["catalog"][0] = "not-a-dict"

        def _mut_duplicate_id(d: dict[str, Any]) -> None:
            d["catalog"][-1]["id"] = d["catalog"][0]["id"]

        def _mut_bad_repo_url(d: dict[str, Any]) -> None:
            d["catalog"][0]["repoUrl"] = "https://github.com/other/repo"

        def _mut_empty_summary(d: dict[str, Any]) -> None:
            d["catalog"][0]["summary"] = "   "

        def _mut_non_bool_live(d: dict[str, Any]) -> None:
            d["catalog"][0]["hasLiveExplorer"] = "yes"

        def _mut_unverified_live(d: dict[str, Any]) -> None:
            target = next(e for e in d["catalog"] if not e["hasLiveExplorer"])
            target["hasLiveExplorer"] = True
            target["liveUrl"] = f"https://dylanstechmann.github.io/{target['id']}/"

        def _mut_live_url_mismatch(d: dict[str, Any]) -> None:
            target = next(e for e in d["catalog"] if e["hasLiveExplorer"])
            target["liveUrl"] = "https://dylanstechmann.github.io/wrong-slug/"

        def _mut_non_live_with_url(d: dict[str, Any]) -> None:
            target = next(e for e in d["catalog"] if not e["hasLiveExplorer"])
            target["liveUrl"] = "https://dylanstechmann.github.io/base-editing-hub/"

        def _mut_live_set_mismatch(d: dict[str, Any]) -> None:
            target = next(e for e in d["catalog"] if e["hasLiveExplorer"])
            target["hasLiveExplorer"] = False
            target["liveUrl"] = None

        def _mut_flagship_drift(d: dict[str, Any]) -> None:
            d["flagshipPins"]["regen-workbench"]["source_commit_sha"] = "e" * 40

        def _mut_missing_flagship(d: dict[str, Any]) -> None:
            del d["flagshipPins"]

        cases: list[tuple[str, Any, str]] = [
            ("wrong-catalog-count", _mut_wrong_count, "expected 29 repos in DATA.catalog"),
            ("non-object-entry", _mut_non_object, "must be an object"),
            ("duplicate-id", _mut_duplicate_id, "duplicate repo id"),
            ("bad-repo-url", _mut_bad_repo_url, "repoUrl="),
            ("empty-summary", _mut_empty_summary, "missing non-empty summary"),
            ("non-bool-live", _mut_non_bool_live, "hasLiveExplorer must be bool"),
            ("unverified-live", _mut_unverified_live, "marks unverified repo as live"),
            ("live-url-mismatch", _mut_live_url_mismatch, "liveUrl="),
            ("non-live-with-url", _mut_non_live_with_url, "hasLiveExplorer=false but non-null liveUrl"),
            ("live-set-mismatch", _mut_live_set_mismatch, "live explorer set mismatch"),
            ("flagship-pins-drift", _mut_flagship_drift, "DATA.flagshipPins does not match"),
            ("missing-flagship-pins", _mut_missing_flagship, "missing or non-object DATA.flagshipPins"),
        ]

        with tempfile.TemporaryDirectory() as td:
            idx = Path(td) / "index.html"
            for name, mutator, expected_substr in cases:
                with self.subTest(case=name):
                    cloned = json.loads(json.dumps(base_data))
                    mutator(cloned)
                    idx.write_text(_splice(cloned), encoding="utf-8")
                    errs = sync_portfolio_status.validate_index_html(idx, expected_flagship_pins=pins)
                    self.assertTrue(
                        any(expected_substr in e for e in errs),
                        f"case {name}: expected {expected_substr!r} in {errs}",
                    )

            # CSP checks: missing meta, unsafe-inline, and stale script hash
            with self.subTest(case="missing-csp"):
                no_csp = sync_portfolio_status.CSP_META_RE.sub("", orig_html, count=1)
                idx.write_text(no_csp, encoding="utf-8")
                errs = sync_portfolio_status.validate_index_html(idx, expected_flagship_pins=pins)
                self.assertTrue(any("missing hash-pinned Content-Security-Policy" in e for e in errs))

            with self.subTest(case="unsafe-inline-csp"):
                unsafe_csp = orig_html.replace("script-src 'sha256-", "script-src 'unsafe-inline' 'sha256-", 1)
                idx.write_text(unsafe_csp, encoding="utf-8")
                errs = sync_portfolio_status.validate_index_html(idx, expected_flagship_pins=pins)
                self.assertTrue(any("must not allow unsafe-inline" in e for e in errs))

            with self.subTest(case="stale-csp-hash"):
                stale_csp = sync_portfolio_status.CSP_SHA256_TOKEN_RE.sub("'sha256-AAAA'", orig_html, count=1)
                idx.write_text(stale_csp, encoding="utf-8")
                errs = sync_portfolio_status.validate_index_html(idx, expected_flagship_pins=pins)
                self.assertTrue(any("SHA-256 hash mismatch" in e for e in errs))

    def test_fetch_remote_commit_enforces_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            bare = Path(td)
            seen_timeouts: list[object] = []

            def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
                seen_timeouts.append((cmd[3] if len(cmd) > 3 else "", kwargs.get("timeout")))
                if "fetch" in cmd:
                    raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout", 0))
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

            with mock.patch.object(subprocess, "run", side_effect=fake_run):
                with self.assertRaises(RuntimeError) as ctx:
                    sync_portfolio_status.fetch_remote_commit_into_bare(
                        bare, "https://github.com/dylanstechmann/regen-workbench.git", "main", "regen-workbench"
                    )
            self.assertIn("Timed out after 120s", str(ctx.exception))
            self.assertTrue(any(t == 120 for _, t in seen_timeouts))

    def test_inline_script_node_runtime_smoke(self) -> None:
        index_html = (REPO_ROOT / "docs" / "index.html").read_text(encoding="utf-8")
        scripts = sync_portfolio_status.SCRIPT_BLOCK_RE.findall(index_html)
        self.assertEqual(len(scripts), 1)
        script_src = scripts[0]

        harness = r"""
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');

class FakeElement {
  constructor(tag, id = '') {
    this.tagName = tag.toUpperCase();
    this.id = id;
    this.className = '';
    this.dataset = {};
    this.attributes = {};
    this.style = {};
    this.children = [];
    this.options = [];
    this.listeners = {};
    this.value = '';
    this.checked = false;
    this.hidden = false;
    this.tabIndex = 0;
    this.textContent = '';
    this._innerHTML = '';
    this.focused = false;
  }
  get innerHTML() { return this._innerHTML; }
  set innerHTML(val) {
    this._innerHTML = String(val);
    this.children = [];
    if (this.id === 'arch-svg') {
      const re = /class="repo-node"\s+data-repo="([^"]+)"/g;
      let m;
      while ((m = re.exec(this._innerHTML)) !== null) {
        const g = new FakeElement('g');
        g.className = 'repo-node';
        g.dataset.repo = m[1];
        this.children.push(g);
      }
    }
    if (this.id === 'catalog-grid' && this._innerHTML.includes('empty-reset-btn')) {
      const btn = ensureEl('empty-reset-btn', 'button');
      this.children.push(btn);
    }
  }
  setAttribute(k, v) { this.attributes[k] = String(v); }
  getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attributes, k) ? this.attributes[k] : null; }
  appendChild(el) {
    this.children.push(el);
    if (this.tagName === 'SELECT' && el.tagName === 'OPTION') this.options.push(el);
    return el;
  }
  append(...els) { els.forEach((e) => this.appendChild(e)); }
  addEventListener(type, fn) {
    if (!this.listeners[type]) this.listeners[type] = [];
    this.listeners[type].push(fn);
  }
  dispatch(type, evt = {}) {
    for (const fn of (this.listeners[type] || [])) {
      fn({ target: this, preventDefault() {}, ...evt });
    }
  }
  focus() {
    document.activeElement = this;
    this.focused = true;
  }
  querySelectorAll(sel) {
    if (sel === '.chip') return this.children.filter((c) => c.className.split(' ').includes('chip'));
    if (sel === '.repo-node') return this.children.filter((c) => c.className === 'repo-node');
    if (sel === 'input[type="checkbox"]') {
      const out = [];
      for (const c of this.children) {
        if (c.tagName === 'INPUT') out.push(c);
        for (const gc of c.children) { if (gc.tagName === 'INPUT') out.push(gc); }
      }
      return out;
    }
    return [];
  }
  querySelector(sel) {
    const m = sel.match(/^\.repo-node\[data-repo="([^"]+)"\]$/);
    if (m) return this.children.find((c) => c.className === 'repo-node' && c.dataset.repo === m[1]) || null;
    const all = this.querySelectorAll(sel);
    return all[0] || null;
  }
}

const byId = new Map();
function ensureEl(id, tag = 'div') {
  if (!byId.has(id)) byId.set(id, new FakeElement(tag, id));
  return byId.get(id);
}

const ids = [
  'theme-toggle', 'pin-source-meta', 'flagship-pin-grid',
  'tab-catalog', 'tab-map', 'tab-vc', 'tab-physics',
  'panel-catalog', 'panel-map', 'panel-vc', 'panel-physics',
  'catalog-search', 'catalog-search-clear', 'live-only-toggle', 'catalog-sort',
  'catalog-domain-chips', 'catalog-count', 'catalog-reset', 'catalog-grid',
  'layer-checks', 'edge-checks', 'zoom-out', 'zoom-label', 'zoom-in', 'zoom-reset',
  'arch-svg-viewport', 'arch-svg', 'arch-empty-state', 'arch-reset-layers', 'node-inspector',
  'domain-chips', 'adapter-select', 'vc-kpis', 'adapter-grid', 'fixture-tbody',
  'physics-presets', 'o2-slider', 'o2-slider-val', 'o2-feas-badge', 'o2-summary-line',
  'o2-svg', 'o2-metrics', 'fission-slider', 'fission-slider-val', 'bus-card-title',
  'bus-save-badge', 'bus-summary-line', 'bus-bars', 'bus-metrics',
  'fl-slider', 'fl-slider-val', 'fl-pass-badge', 'fl-summary-line', 'fl-metrics',
];
ids.forEach((id) => ensureEl(id, id.endsWith('select') ? 'select' : 'div'));

const tabs = [
  ['tab-catalog', 'panel-catalog'],
  ['tab-map', 'panel-map'],
  ['tab-vc', 'panel-vc'],
  ['tab-physics', 'panel-physics'],
].map(([id, panel]) => { const el = ensureEl(id, 'button'); el.dataset.panel = panel; return el; });
const panels = ['panel-catalog', 'panel-map', 'panel-vc', 'panel-physics'].map((id) => ensureEl(id, 'section'));

const licBtns = ['all', 'permissive'].map((v) => { const b = new FakeElement('button'); b.dataset.lic = v; return b; });
const archBtns = ['ppa', 'mode_a', 'mode_b'].map((v) => { const b = new FakeElement('button'); b.dataset.arch = v; return b; });
const sinkBtns = ['50K', '200K', '240K'].map((v) => { const b = new FakeElement('button'); b.dataset.sink = v; return b; });
const siteBtns = ['moon-subsurface', 'mars-subsurface'].map((v) => { const b = new FakeElement('button'); b.dataset.busSite = v; return b; });
const squallBtns = ['nominal', 'squall'].map((v) => { const b = new FakeElement('button'); b.dataset.squall = v; return b; });
const colorSchemeMeta = new FakeElement('meta');

const document = {
  documentElement: new FakeElement('html'),
  activeElement: null,
  getElementById(id) { return ensureEl(id); },
  createElement(tag) { return new FakeElement(tag); },
  querySelector(sel) {
    if (sel === 'meta[name="color-scheme"]') return colorSchemeMeta;
    return null;
  },
  querySelectorAll(sel) {
    if (sel === '[role="tab"]') return tabs;
    if (sel === '[role="tabpanel"]') return panels;
    if (sel === '[data-lic]') return licBtns;
    if (sel === '[data-arch]') return archBtns;
    if (sel === '[data-sink]') return sinkBtns;
    if (sel === '[data-bus-site]') return siteBtns;
    if (sel === '[data-squall]') return squallBtns;
    return [];
  },
};

const storage = new Map();
const sandbox = {
  console,
  Math,
  Number,
  String,
  Boolean,
  Array,
  Object,
  Map,
  Set,
  URLSearchParams,
  structuredClone,
  document,
  localStorage: {
    getItem(k) { return storage.has(k) ? storage.get(k) : null; },
    setItem(k, v) { storage.set(k, String(v)); },
  },
  window: {
    location: { protocol: 'file:', hash: '' },
    matchMedia: () => ({ matches: false }),
  },
};
sandbox.globalThis = sandbox;

const scriptSource = fs.readFileSync(0, 'utf8');
const ctx = vm.createContext(sandbox);
vm.runInContext(scriptSource + '\n;globalThis.__exports = { DATA, state, initEvents, renderCatalog, renderArchMap, resetCatalogFilters, computeO2Point };', ctx);
const ex = sandbox.__exports;

// 1. Catalog initial render, chip focus preservation (in-place aria-pressed), search & reset focus
assert.equal(ex.DATA.catalog.length, 29);
assert.equal(ensureEl('catalog-count').textContent, 'Showing 29 of 29 repositories (13 with live explorers)');
const chipsBefore = [...ensureEl('catalog-domain-chips').children];
assert.equal(chipsBefore.length, 6);
chipsBefore[1].focus();
chipsBefore[1].dispatch('click');
assert.strictEqual(ensureEl('catalog-domain-chips').children[1], chipsBefore[1], 'chip button must be updated in place');
assert.equal(chipsBefore[1].getAttribute('aria-pressed'), 'true');
assert.strictEqual(document.activeElement, chipsBefore[1]);
ex.resetCatalogFilters();
assert.strictEqual(document.activeElement, ensureEl('catalog-search'));
assert.equal(ensureEl('catalog-count').textContent, 'Showing 29 of 29 repositories (13 with live explorers)');

// 2. Architecture map node selection restores focus + empty-layer state & recovery
const nodes = ensureEl('arch-svg').querySelectorAll('.repo-node');
assert.equal(nodes.length, 14);
const targetNode = nodes.find((n) => n.dataset.repo === 'anagen');
assert.ok(targetNode);
targetNode.dispatch('click');
assert.equal(ex.state.selectedRepo, 'anagen');
assert.equal(document.activeElement && document.activeElement.dataset.repo, 'anagen');
assert.ok(ensureEl('node-inspector').innerHTML.includes('anagen'));

for (const k of Object.keys(ex.state.layers)) ex.state.layers[k] = false;
ex.renderArchMap();
assert.equal(ensureEl('arch-svg-viewport').hidden, true);
assert.equal(ensureEl('arch-empty-state').hidden, false);
ensureEl('arch-reset-layers').dispatch('click');
assert.equal(ensureEl('arch-svg-viewport').hidden, false);
assert.equal(ensureEl('arch-empty-state').hidden, true);
assert.equal(ensureEl('arch-svg').querySelectorAll('.repo-node').length, 14);

// 3. Theme toggle keeps static label while toggling aria-pressed
const themeBtn = ensureEl('theme-toggle');
assert.equal(themeBtn.textContent, 'Dark Theme');
assert.equal(themeBtn.getAttribute('aria-pressed'), 'false');
themeBtn.dispatch('click');
assert.equal(themeBtn.textContent, 'Dark Theme');
assert.equal(themeBtn.getAttribute('aria-pressed'), 'true');

// 4. Physics computeO2Point + aria-valuetext
const ptBase = ex.computeO2Point(53.9, 'ppa', '50K');
assert.equal(ptBase.feasible, true);
assert.equal(ptBase.solidC180, 0);
assert.ok(Number.isFinite(ptBase.totalDry258Kg) && ptBase.totalDry258Kg > 0);
const ptHighPpa = ex.computeO2Point(75.0, 'ppa', '50K');
assert.equal(ptHighPpa.feasible, true);
assert.equal(ptHighPpa.beatsTankOnly, true);
const ptInfeas = ex.computeO2Point(82.0, 'ppa', '50K');
assert.equal(ptInfeas.feasible, false);
const ptModeA = ex.computeO2Point(83.1, 'mode_a', '200K');
assert.equal(ptModeA.feasible, true);
assert.ok(ptModeA.solidC180 > 0);
assert.ok((ensureEl('o2-slider').getAttribute('aria-valuetext') || '').includes('53.9%'));
assert.ok((ensureEl('fission-slider').getAttribute('aria-valuetext') || '').includes('25 kWe Hybrid'));
assert.ok((ensureEl('fl-slider').getAttribute('aria-valuetext') || '').includes('140 kWh'));
console.log('NODE_SMOKE_OK');
"""
        proc = subprocess.run(
            ["node", "-e", harness],
            input=script_src,
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
        self.assertEqual(proc.returncode, 0, f"Node runtime smoke failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}")
        self.assertIn("NODE_SMOKE_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
