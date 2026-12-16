"""No real dialogs, credentials, provider calls or Windows credential operations."""

import sys
from unittest.mock import Mock

import pytest

from freefall import skydive_key as key

_SYNTHETIC = "sk-or-v1-" + "ab09" * 16
_masked_prompt = key._prompt


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    vault = Mock(CRED_TYPE_GENERIC=1, CRED_PERSIST_LOCAL_MACHINE=2)
    owner = Mock()
    prompt = Mock(return_value=_SYNTHETIC)
    monkeypatch.setattr(key, "_vault", lambda: vault)
    monkeypatch.setattr(key, "Ownership", lambda: owner)
    monkeypatch.setattr(key, "_prompt", prompt)
    return vault, owner, prompt


def test_saves_to_current_user_local_store(isolated, capsys):
    vault, owner, prompt = isolated

    def enter():
        owner.take.assert_called_once()
        owner.release.assert_not_called()
        return _SYNTHETIC

    prompt.side_effect = enter
    assert key.setup() is True
    owner.release.assert_called_once()
    vault.CredWrite.assert_called_once_with(
        {
            "TargetName": "Nimwing/OpenRouter/free",
            "Type": 1,
            "UserName": "Nimwing",
            "CredentialBlob": _SYNTHETIC,
            "Persist": 2,
        },
        0,
    )
    vault.CredRead.return_value = {"CredentialBlob": _SYNTHETIC.encode("utf-16-le")}
    assert key.read_key() == _SYNTHETIC
    vault.CredRead.assert_called_once_with("Nimwing/OpenRouter/free", 1, 0)
    assert capsys.readouterr() == ("", "")


def test_cancel_does_not_read_or_replace(isolated):
    vault, owner, prompt = isolated
    prompt.return_value = None
    assert key.setup() is False
    owner.release.assert_called_once()
    vault.CredRead.assert_not_called()
    vault.CredWrite.assert_not_called()


def test_prompt_hides_characters_and_does_not_read_clipboard(monkeypatch):
    tk = Mock()
    monkeypatch.setitem(sys.modules, "tkinter", tk)
    tk.simpledialog.askstring.return_value = None
    assert _masked_prompt() is None
    assert tk.simpledialog.askstring.call_args.kwargs["show"] == "•"
    tk.Tk.return_value.clipboard_get.assert_not_called()
    tk.Tk.return_value.destroy.assert_called_once()


def test_blocked_during_desktop_session(isolated):
    vault, owner, prompt = isolated
    owner.take.side_effect = RuntimeError("SkyDive session active")
    with pytest.raises(RuntimeError, match="session active"):
        key.setup()
    prompt.assert_not_called()
    owner.release.assert_not_called()
    vault.CredWrite.assert_not_called()


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "sk-or-v1-short",
        "x" * 64,
        _SYNTHETIC + "\n",
        _SYNTHETIC + " ",
        _SYNTHETIC[:-1],
        _SYNTHETIC + "a",
        _SYNTHETIC[:-1] + "A",
        _SYNTHETIC[:-1] + "z",
    ],
)
def test_rejects_invalid_input_before_write(isolated, bad):
    vault, owner, prompt = isolated
    prompt.return_value = bad
    with pytest.raises(RuntimeError, match="No key was saved"):
        key.setup()
    owner.release.assert_called_once()
    vault.CredWrite.assert_not_called()
    vault.CredRead.return_value = {"CredentialBlob": bad.encode("utf-16-le")}
    assert key.read_key() == ""


def test_vault_failures_are_sanitized(isolated, capsys):
    vault, owner, _ = isolated
    vault.CredWrite.side_effect = OSError(_SYNTHETIC)
    with pytest.raises(RuntimeError, match="could not save") as error:
        key.setup()
    owner.release.assert_called_once()
    assert _SYNTHETIC not in str(error.value)
    vault.CredRead.return_value = {"CredentialBlob": b"\x00"}
    assert key.read_key() == ""
    vault.CredRead.side_effect = OSError(_SYNTHETIC)
    assert key.read_key() == ""
    assert capsys.readouterr() == ("", "")
