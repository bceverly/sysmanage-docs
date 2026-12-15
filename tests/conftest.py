# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""Tests for the scripts/ tools: they import each other by bare name."""

import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

from release_fetch import Unreachable  # noqa: E402


class FakeFetch:
    """A Fetcher whose answers are a dict: URL -> bytes (200), None (404) or
    an exception instance (raised).  Unlisted URLs are 404 unless
    ``default`` says otherwise; every request is logged."""

    def __init__(self, answers=None, default=None):
        self.answers = dict(answers or {})
        self.default = default
        self.asked = []

    def get(self, url, headers=None, absent=None):  # noqa: ARG002
        self.asked.append(url)
        for key, answer in self.answers.items():
            if url == key or (key.endswith("*") and url.startswith(key[:-1])):
                if isinstance(answer, Exception):
                    raise answer
                return answer
        if isinstance(self.default, Exception):
            raise self.default
        return self.default

    def exists(self, url):
        return self.get(url) is not None


@pytest.fixture
def fake_fetch():
    return FakeFetch


@pytest.fixture
def down():
    return Unreachable("timed out")
