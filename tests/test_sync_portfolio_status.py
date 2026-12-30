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
        m_data = sync_portfolio_status.re.search(r"const\s+DATA\s*=\s*(\{.*?\});\s*\r?\n", index_html)
        self.assertIsNotNone(m_data)
        data = json.loads(m_data.group(1))
        for entry in data["catalog"]:
            self.assertIn(f"https://github.com/dylanstechmann/{entry['id']}", readme_text)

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
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(sync_portfolio_status.run_check(dest_root=dest), 0)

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

            # Unverified/404 github.io link rejected
            bad_pages_html = orig_html + "\n<!-- https://dylanstechmann.github.io/artificial-womb-models/ -->\n"
            idx.write_text(bad_pages_html, encoding="utf-8")
            errs = sync_portfolio_status.validate_index_html(idx)
            self.assertTrue(any("unverified/non-live GitHub Pages slug" in e for e in errs))

            # Deleted stub / private repo slug rejected
            for excluded in ("car-sim-data-pipeline", "ai-robot-parenting", "uniStemCourseSimulators-scope-guard"):
                idx.write_text(orig_html + f"\n<!-- {excluded} -->\n", encoding="utf-8")
                errs = sync_portfolio_status.validate_index_html(idx)
                self.assertTrue(any(excluded in e for e in errs))

            # External CDN asset rejected
            cdn_html = orig_html.replace("</head>", '<script src="https://cdn.example.com/lib.js"></script></head>', 1)
            idx.write_text(cdn_html, encoding="utf-8")
            errs = sync_portfolio_status.validate_index_html(idx)
            self.assertTrue(any("external CDN" in e for e in errs))


if __name__ == "__main__":
    unittest.main()
