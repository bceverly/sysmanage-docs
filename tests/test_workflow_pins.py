# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""The publishing workflows run on a named runner image (audit 2026-12-21).

deploy.yml prints the PDFs with Playwright's --with-deps and the image's own
python3, and prune-r2.yml deletes from the package repository; on
ubuntu-latest both would change when GitHub moves -latest to a new Ubuntu.
The check workflows stay on ubuntu-latest on purpose, as the early warning.
"""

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
