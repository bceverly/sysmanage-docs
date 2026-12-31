# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""scripts/site_digest.py and the hourly deploy that skips when nothing changed.

deploy.yml rebuilt and redeployed the whole site every hour, whether or not
anything had changed.  A scheduled run now stops after the Download page when
its digest matches the live site's; every other trigger still deploys.
"""

import json
from pathlib import Path

import yaml

import site_digest as sd

DEPLOY = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "deploy.yml"


def _state(generated, confirmed, version="3.16.1.13"):
    return json.dumps({
        "schema": 1,
        "generated": generated,
        "current": {"server": version},
        "published": {},
        "rows": {"server|deb|amd64": {"version": version, "last_confirmed": confirmed,
                                      "first_seen": {version: "2026-12-30T10:00:00Z"}}},
    })


def _site(tmp_path, state, page="<p>Every link checked on 2026-12-31</p>"):
    root = tmp_path / "_site"
    (root / "download").mkdir(parents=True, exist_ok=True)
    (root / "index.html").write_text("<h1>SysManage</h1>", encoding="utf-8")
    (root / "download" / "index.html").write_text(page, encoding="utf-8")
    (root / "download" / "state.json").write_text(state, encoding="utf-8")
    return root


def test_per_run_times_do_not_change_the_digest(tmp_path):
    one = sd.digest(_site(tmp_path / "a", _state("2026-12-31T10:41:00Z", "2026-12-31T10:41:00Z")))
    two = sd.digest(_site(tmp_path / "b", _state("2026-12-31T11:41:00Z", "2026-12-31T11:41:00Z")))
    assert one == two


def test_a_new_release_changes_the_digest(tmp_path):
    old = sd.digest(_site(tmp_path / "a", _state("t1", "t1")))
    new = sd.digest(_site(tmp_path / "b", _state("t1", "t1", version="3.16.1.14")))
    assert old != new


def test_the_checked_on_date_changes_the_digest(tmp_path):
    state = _state("t1", "t1")
    today = sd.digest(_site(tmp_path / "a", state))
    tomorrow = sd.digest(_site(tmp_path / "b", state, page="<p>Every link checked on 2027-01-01</p>"))
    assert today != tomorrow


def test_the_commit_changes_the_digest(tmp_path):
    root = _site(tmp_path, _state("t1", "t1"))
    assert sd.digest(root, "abc") != sd.digest(root, "def")


def test_a_renamed_file_changes_the_digest(tmp_path):
    root = _site(tmp_path, _state("t1", "t1"))
    before = sd.digest(root)
    (root / "index.html").rename(root / "home.html")
    assert sd.digest(root) != before


def test_the_digest_file_is_left_out(tmp_path):
    root = _site(tmp_path, _state("t1", "t1"))
    before = sd.digest(root, "abc")
    (root / sd.DIGEST_NAME).write_text("old\n", encoding="utf-8")
    assert sd.digest(root, "abc") == before


def test_unreadable_state_is_hashed_as_it_is():
    assert sd.normalize_state(b"not json") == b"not json"
    assert sd.normalize_state(b"[1, 2]") == b"[1, 2]"


def test_cli_writes_and_prints_the_digest(tmp_path, capsys):
    root = _site(tmp_path, _state("t1", "t1"))
    assert sd.main([str(root), "--extra", "abc", "--write"]) == 0
    printed = capsys.readouterr().out.strip()
    assert printed == sd.digest(root, "abc")
    assert (root / sd.DIGEST_NAME).read_text(encoding="utf-8").strip() == printed
    assert sd.main([str(tmp_path / "missing")]) == 2


def _build_steps():
    workflow = yaml.safe_load(DEPLOY.read_text(encoding="utf-8"))
    return workflow, workflow["jobs"]["build"]["steps"]


def test_only_the_schedule_can_skip():
    _workflow, steps = _build_steps()
    decide = next(s for s in steps if s.get("id") == "changed")
    script = decide["run"]
    assert '[ "$EVENT" = schedule ]' in script
    assert 'echo "changed=false"' in script
    # A missing live digest deploys.
    assert '[ -n "$live" ]' in script
    assert decide["env"]["EVENT"] == "${{ github.event_name }}"
    assert decide["env"]["SHA"] == "${{ github.sha }}"


def test_the_digest_comes_after_everything_that_varies():
    _workflow, steps = _build_steps()
    names = [s.get("name", "") for s in steps]
    decide = names.index("Decide whether to deploy")
    for earlier in ("Build the Download page", "Set the docs version to the shipped release",
                    "Collect the alerts"):
        assert names.index(earlier) < decide
    for later in ("Build the search index", "Build the whitepaper PDFs", "Upload artifact"):
        index = names.index(later)
        assert index > decide
        assert steps[index]["if"] == "steps.changed.outputs.changed == 'true'"


def test_deploy_waits_on_the_decision_and_issues_do_not():
    workflow, _steps = _build_steps()
    jobs = workflow["jobs"]
    assert jobs["build"]["outputs"]["changed"] == "${{ steps.changed.outputs.changed }}"
    assert jobs["deploy"]["if"] == "needs.build.outputs.changed == 'true'"
    assert "changed" not in jobs["issues"].get("if", "")
