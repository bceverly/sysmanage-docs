# Copyright (c) 2024-2026 Bryan Everly
# Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0).
# See the LICENSE file in the project root for the full terms.

"""The agent capability tables: read from the code, and a drift fails."""

import build_agentcap as agentcap

POLICY = '''
ALL = "all"
INVENTORY = "inventory"
COMMAND_CLASSES: Dict[str, FrozenSet[str]] = {
    INVENTORY: frozenset({"get_system_info", "check_updates"}),
    "scripts": frozenset({"execute_script"}),
}
'''

WORDS = {
    "classes": [{"id": "inventory", "text": "Read only."},
                {"id": "scripts", "text": "Code to run, see <code>x</code>."}],  # fmt: skip
    "wrappers": {"generic_command": "unwrapped first"},
    "powerful": [{"key": "scripts", "feature": "Scripts", "commands": ["execute_script"],
                  "switch": "<code>script_execution.enabled</code>"}],  # fmt: skip
}


def _data(**over):
    data = {"classes": agentcap.policy_classes(POLICY),
            "commands": ["check_updates", "execute_script", "generic_command", "get_system_info"],
            "deliberate_rce": ["execute_script"]}  # fmt: skip
    data.update(over)
    return data


def test_policy_classes_resolves_constant_keys_and_sorts():
    assert agentcap.policy_classes(POLICY) == {
        "inventory": ["check_updates", "get_system_info"],
        "scripts": ["execute_script"],
    }


def test_consistent_data_has_no_errors():
    assert not agentcap.validate(_data(), WORDS)


def test_a_new_class_without_words_fails():
    classes = dict(_data()["classes"], backups=["backup_run"])
    errors = agentcap.validate(_data(classes=classes, commands=_data()["commands"] + ["backup_run"]), WORDS)
    assert any("class backups has no words" in e for e in errors)


def test_an_unclassed_command_that_is_not_a_wrapper_fails():
    errors = agentcap.validate(_data(commands=_data()["commands"] + ["new_thing"]), WORDS)
    assert any("new_thing has no class" in e for e in errors)


def test_a_powerful_command_in_no_row_fails():
    errors = agentcap.validate(_data(deliberate_rce=["execute_script", "check_updates"]), WORDS)
    assert any("check_updates is in no powerful row" in e for e in errors)


def test_a_row_naming_an_unknown_command_fails():
    words = dict(WORDS, powerful=[dict(WORDS["powerful"][0], commands=["execute_script", "gone"])])
    assert any("gone is not a classed" in e for e in agentcap.validate(_data(), words))


def test_tables_take_commands_and_class_from_the_code(monkeypatch):
    monkeypatch.setattr(agentcap, "load", _data)
    monkeypatch.setattr(agentcap, "load_words", lambda: WORDS)
    classes = agentcap.classes_table()
    assert "<code>check_updates</code>, <code>get_system_info</code>" in classes
    assert 'data-i18n="security_agentcap.classes.scripts" data-i18n-html' in classes
    powerful = agentcap.powerful_table()
    assert "<td><code>scripts</code></td>" in powerful
    assert 'data-i18n="security_agentcap.powerful.scripts">Scripts</td>' in powerful


def test_check_source_skips_without_the_code(tmp_path, capsys):
    assert agentcap.check_source(tmp_path / "missing.py", tmp_path / "missing.yaml") == 0
    assert "[SKIP]" in capsys.readouterr().out


def test_check_source_fails_on_drift(tmp_path, monkeypatch):
    policy = tmp_path / "command_policy.py"
    policy.write_text(POLICY, encoding="utf-8")
    inventory = tmp_path / "inv.yaml"
    inventory.write_text("commands:\n  execute_script: {deliberate_rce: true}\n", encoding="utf-8")
    monkeypatch.setattr(agentcap, "load", lambda: {"classes": {}, "commands": [], "deliberate_rce": []})
    assert agentcap.check_source(policy, inventory) == 1
    monkeypatch.setattr(agentcap, "load", lambda: agentcap.from_sources(policy, inventory))
    assert agentcap.check_source(policy, inventory) == 0
