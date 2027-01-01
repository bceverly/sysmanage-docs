# Copyright (c) 2024-2027 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""The publishing workflows run on a named runner image (audit 2026-12-21).

deploy.yml prints the PDFs with Playwright's --with-deps and the image's own
python3, and prune-r2.yml deletes from the package repository; on
ubuntu-latest both would change when GitHub moves -latest to a new Ubuntu.
The check workflows stay on ubuntu-latest on purpose, as the early warning.
"""

import re
from pathlib import Path

import pytest

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"


@pytest.mark.parametrize("name", ["deploy.yml", "prune-r2.yml"])
def test_publish_jobs_name_their_runner(name):
    lines = (WORKFLOWS / name).read_text(encoding="utf-8").splitlines()
    runners = [
        line.split(":", 1)[1].strip()
        for line in lines
        if line.strip().startswith("runs-on:")
    ]
    assert runners
    assert all(runner == "ubuntu-26.04" for runner in runners), runners


# Secrets a job may read without the `release` environment: CI-only tokens
# (tests, coverage, scanners, the automation app).  Signing keys, publish and
# store credentials and DOCS_REPO_TOKEN must sit behind `release`, whose
# branch rule and reviewers GitHub enforces whatever a branch's copy of the
# workflow says (ROADMAP 28.14, sysmanage docs/security/build-boxes.md).
_NO_ENVIRONMENT_OK = {
    "GITHUB_TOKEN",
    # The automation app (dependabot-auto-merge.yml, dependabot-watch.yml),
    # as in sysmanage's list.
    "SYSMANAGE_APP_CLIENT_ID",
    "SYSMANAGE_APP_PRIVATE_KEY",
}
_KNOWN_EXCEPTIONS = {}


def _workflow_jobs(path):
    """``{job: text}`` for each top-level job of a workflow file."""
    text = path.read_text(encoding="utf-8")
    if "\njobs:\n" not in text:
        return {}
    body = text.split("\njobs:\n", 1)[1]
    parts = re.split(r"\n  (?=[A-Za-z0-9_-]+:\n)", "\n" + body)
    return {p.split(":", 1)[0].strip(): p for p in parts if p.strip()}


def test_publish_secrets_sit_behind_the_release_environment():
    offenders = []
    for path in sorted(WORKFLOWS.glob("*.yml")):
        for job, text in _workflow_jobs(path).items():
            secrets = set(re.findall(r"secrets\.([A-Z0-9_]+)", text))
            if re.search(r"^    environment:\s*release\b", text, re.M):
                continue
            allowed = _NO_ENVIRONMENT_OK | _KNOWN_EXCEPTIONS.get((path.name, job), set())
            if secrets - allowed:
                offenders.append(f"{path.name}:{job}: {sorted(secrets - allowed)}")
    assert not offenders, offenders
