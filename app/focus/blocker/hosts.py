"""Блок сайтов в hosts: только собственные строки, без замены системного файла.

В первой версии: сам домен, www и m. Масок для прочих поддоменов нет.
"""

import codecs
import ctypes
import os
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from threading import RLock

from app.focus.domain.errors import BlockerError
from app.focus.domain.rules import normalize_domain

BEGIN = b"# TimeTracker-Focus BEGIN"
END = b"# TimeTracker-Focus END"
_MARKERS = {BEGIN: END, b"# NormDev-Focus BEGIN": b"# NormDev-Focus END"}


def system_hosts_path() -> Path:
    if sys.platform != "win32":
        raise BlockerError("Этот блокировщик сайтов поддерживает только Windows")
    return Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/drivers/etc/hosts"


def is_admin() -> bool:
    return sys.platform == "win32" and bool(ctypes.windll.shell32.IsUserAnAdmin())


def flush_dns() -> None:
    path = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/ipconfig.exe"
    try:
        subprocess.run(
            [str(path), "/flushdns"],
            check=True,
            timeout=10,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise BlockerError("Не удалось обновить кэш DNS. Повторите снятие ограничений") from exc


def strip_owned(data: bytes) -> bytes:
    """Сохраняет исходные байты, BOM и окончания строк вне собственных блоков."""
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) or b"\0" in data:
        raise BlockerError("Не удалось прочитать hosts: ожидается текст в ANSI или UTF-8")
    bom = codecs.BOM_UTF8 if data.startswith(codecs.BOM_UTF8) else b""
    body = data[len(bom) :]
    result = []
    expected_end: bytes | None = None
    for line in body.splitlines(keepends=True):
        marker = line.strip()
        if marker in _MARKERS:
            if expected_end is not None:
                raise BlockerError("В hosts повреждён блок TimeTracker. Файл не изменён")
            expected_end = _MARKERS[marker]
        elif marker in _MARKERS.values():
            if marker != expected_end:
                raise BlockerError("В hosts повреждён блок TimeTracker. Файл не изменён")
            expected_end = None
        elif expected_end is None:
            result.append(line)
    if expected_end is not None:
        raise BlockerError("В hosts не найден конец блока TimeTracker. Файл не изменён")
    return bom + b"".join(result)


def render_hosts(data: bytes, sites: Sequence[str]) -> bytes:
    clean = strip_owned(data)
    domains = tuple(dict.fromkeys(normalize_domain(value) for value in sites))
    if not domains:
        return clean
    newline = b"\r\n" if b"\r\n" in clean or b"\n" not in clean else b"\n"
    names = dict.fromkeys(
        name
        for domain in domains
        for name in (domain, f"www.{domain}", f"m.{domain}")
        if len(name) <= 253
    )
    # Другая запись для того же имени может оставить доступ к сайту.
    # Чужие строки не переписываем — сообщаем о конфликте до изменения файла.
    expected_names = {name.encode("ascii") for name in names}
    for line in clean.removeprefix(codecs.BOM_UTF8).splitlines():
        fields = line.split(b"#", 1)[0].split()
        if len(fields) > 1 and fields[0] not in {b"0.0.0.0", b"::"}:
            if any(host.lower().removesuffix(b".") in expected_names for host in fields[1:]):
                raise BlockerError(
                    "В hosts уже есть другая запись для выбранного сайта. "
                    "Файл не изменён — проверьте конфликтующие настройки"
                )
    lines = [BEGIN]
    for name in names:
        lines.extend((f"0.0.0.0 {name}".encode("ascii"), f":: {name}".encode("ascii")))
    lines.append(END)
    bom = codecs.BOM_UTF8 if clean.startswith(codecs.BOM_UTF8) else b""
    # Блок в начале после BOM: удаление восстанавливает и файл без конечного перевода строки.
    return bom + newline.join(lines) + newline + clean[len(bom) :]


class HostsBlocker:
    def __init__(self, path: Path, flush: Callable[[], None] = flush_dns) -> None:
        self.path = path
        self._flush = flush
        self._lock = RLock()
        self._dns_dirty = False

    def apply(self, sites: Sequence[str]) -> None:
        # Проверка ввода до открытия файла на запись.
        domains = tuple(normalize_domain(value) for value in sites)
        self._change(domains)

    def clear(self) -> None:
        self._change(())

    def _change(self, sites: Sequence[str]) -> None:
        with self._lock:
            try:
                # Для профиля только с программами не требуем права записи в чистый hosts.
                original = self.path.read_bytes()
                changed = render_hosts(original, sites)
                if changed == original:
                    if self._dns_dirty:
                        self._flush()
                        self._dns_dirty = False
                    return
                # r+b не создаёт файл и сохраняет его права доступа.
                with self.path.open("r+b") as file:
                    if sys.platform == "win32":
                        import msvcrt

                        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
                    try:
                        original = file.read()
                        changed = render_hosts(original, sites)
                        if changed != original:
                            try:
                                file.seek(0)
                                file.write(changed)
                                file.truncate()
                                file.flush()
                                os.fsync(file.fileno())
                            except OSError:
                                file.seek(0)
                                file.write(original)
                                file.truncate()
                                file.flush()
                                os.fsync(file.fileno())
                                raise
                            self._dns_dirty = True
                    finally:
                        if sys.platform == "win32":
                            file.seek(0)
                            msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
            except PermissionError as exc:
                raise BlockerError(
                    "Нет доступа к hosts. Запустите TimeTracker от имени администратора"
                ) from exc
            except OSError as exc:
                raise BlockerError(
                    "Не удалось изменить hosts. Проверьте доступ к файлу и повторите"
                ) from exc
            if self._dns_dirty:
                self._flush()
                self._dns_dirty = False
