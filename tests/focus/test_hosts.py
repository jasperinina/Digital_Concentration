import codecs
import subprocess
from pathlib import Path

import pytest

from app.focus.blocker.hosts import BEGIN, END, HostsBlocker, flush_dns, render_hosts, strip_owned
from app.focus.domain.errors import BlockerError, ValidationError


@pytest.mark.parametrize(
    "original",
    [
        b"",
        b"127.0.0.1 localhost",
        b"# custom\r\n127.0.0.1 localhost\r\n",
        b"# other tool\n10.0.0.1 work.example\n",
        codecs.BOM_UTF8 + "# Личные записи\n".encode(),
        b"# ANSI \xcf\xf0\xe8\xe2\xe5\xf2\r\n10.0.0.2 dev.local",
    ],
)
def test_remove_own_block_preserves_original_bytes(original):
    blocked = render_hosts(original, ("example.com",))
    assert b"0.0.0.0 example.com" in blocked
    assert strip_owned(blocked) == original


def test_expands_only_known_hosts_and_deduplicates():
    result = render_hosts(b"", ("https://www.example.com/path", "example.com"))
    for host in (b"example.com", b"www.example.com", b"m.example.com"):
        assert result.count(b"0.0.0.0 " + host + b"\r\n") == 1
        assert result.count(b":: " + host + b"\r\n") == 1
    assert b"*.example.com" not in result


def test_replacing_rules_keeps_external_edits(tmp_path):
    path = tmp_path / "hosts"
    path.write_bytes(b"127.0.0.1 localhost")
    flushes = []
    blocker = HostsBlocker(path, lambda: flushes.append(True))
    blocker.apply(("example.com",))
    with path.open("ab") as file:
        file.write(b"\r\n10.0.0.5 added-by-user")
    blocker.apply(("vk.com",))
    assert b"0.0.0.0 example.com" not in path.read_bytes()
    assert b"0.0.0.0 vk.com" in path.read_bytes()
    blocker.clear()
    blocker.clear()
    assert path.read_bytes() == b"127.0.0.1 localhost\r\n10.0.0.5 added-by-user"
    assert len(flushes) == 3


@pytest.mark.parametrize(
    "data",
    [
        BEGIN + b"\n127.0.0.1 localhost",
        END + b"\n",
        BEGIN + b"\n" + BEGIN + b"\n" + END,
        BEGIN + b"\n# NormDev-Focus END\n",
        codecs.BOM_UTF16_LE + b"x\0",
    ],
)
def test_malformed_blocks_are_not_rewritten(tmp_path, data):
    path = tmp_path / "hosts"
    path.write_bytes(data)
    blocker = HostsBlocker(path, lambda: pytest.fail("must not flush"))
    with pytest.raises(BlockerError):
        blocker.clear()
    assert path.read_bytes() == data


def test_legacy_block_can_be_removed():
    data = b"# user\n# NormDev-Focus BEGIN\n0.0.0.0 example.com\n# NormDev-Focus END\n# tail"
    assert strip_owned(data) == b"# user\n# tail"


@pytest.mark.parametrize(
    "mapping",
    [
        b"10.0.0.1 example.com",
        b"127.0.0.1 WWW.EXAMPLE.COM.",
        b"2001:db8::1 other.test example.com # user entry",
    ],
)
def test_conflicting_user_mapping_is_reported_without_overwriting(tmp_path, mapping):
    path = tmp_path / "hosts"
    path.write_bytes(mapping)
    with pytest.raises(BlockerError, match="другая запись"):
        HostsBlocker(path, lambda: None).apply(("example.com",))
    assert path.read_bytes() == mapping


def test_invalid_input_never_changes_file(tmp_path):
    path = tmp_path / "hosts"
    path.write_bytes(b"# user")
    with pytest.raises(ValidationError):
        HostsBlocker(path, lambda: None).apply(("example.com\n127.0.0.1 evil",))
    assert path.read_bytes() == b"# user"


def test_clear_clean_file_does_not_require_write_access(tmp_path, monkeypatch):
    path = tmp_path / "hosts"
    path.write_bytes(b"# user")
    original_open = Path.open

    def guarded_open(self, mode="r", *args, **kwargs):
        if self == path and mode == "r+b":
            raise PermissionError("read only")
        return original_open(self, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guarded_open)
    blocker = HostsBlocker(path, lambda: None)
    blocker.clear()
    with pytest.raises(BlockerError, match="администратора"):
        blocker.apply(("example.com",))
    assert path.read_bytes() == b"# user"


def test_failed_dns_flush_can_be_retried_after_file_already_changed(tmp_path):
    path = tmp_path / "hosts"
    path.write_bytes(b"# user")
    blocker = HostsBlocker(path, lambda: None)
    blocker.apply(("example.com",))

    def fail():
        raise BlockerError("DNS unavailable")

    blocker._flush = fail
    with pytest.raises(BlockerError):
        blocker.clear()
    assert path.read_bytes() == b"# user"
    calls = []
    blocker._flush = lambda: calls.append(True)
    blocker.clear()
    assert calls == [True]


def test_failed_write_sync_rolls_back_original_file(tmp_path, monkeypatch):
    path = tmp_path / "hosts"
    path.write_bytes(b"# user\n127.0.0.1 localhost")
    calls = []

    def fail_once(_fd):
        calls.append(True)
        if len(calls) == 1:
            raise OSError("disk error")

    monkeypatch.setattr("app.focus.blocker.hosts.os.fsync", fail_once)
    with pytest.raises(BlockerError):
        HostsBlocker(path, lambda: None).apply(("example.com",))
    assert path.read_bytes() == b"# user\n127.0.0.1 localhost"


def test_missing_hosts_is_not_created(tmp_path):
    path = tmp_path / "missing"
    with pytest.raises(BlockerError):
        HostsBlocker(path, lambda: None).apply(("example.com",))
    assert not path.exists()


def test_dns_flush_uses_explicit_command_without_shell(monkeypatch):
    calls = []
    monkeypatch.setattr(
        "app.focus.blocker.hosts.subprocess.run",
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )
    flush_dns()
    args, kwargs = calls[0]
    assert args[0][-1] == "/flushdns"
    assert args[0][0].endswith("ipconfig.exe")
    assert not kwargs.get("shell", False)
    assert kwargs["timeout"] == 10


def test_dns_failure_is_reported(monkeypatch):
    def fail(*args, **kwargs):
        raise subprocess.CalledProcessError(1, "test")

    monkeypatch.setattr("app.focus.blocker.hosts.subprocess.run", fail)
    with pytest.raises(BlockerError, match="DNS"):
        flush_dns()
