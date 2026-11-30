"""Проверка правил первой версии: домены и полные пути к Windows-программам.

Эти функции не меняют hosts и не запускают/завершают программы.
"""

import ipaddress
import ntpath
import re
from pathlib import PureWindowsPath
from urllib.parse import urlsplit

from app.focus.domain.errors import ValidationError

_DOMAIN_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z")


def normalize_domain(value: str) -> str:
    """Из URL или домена получить имя без www, пути и порта, в ASCII/IDNA."""
    raw = value.strip()
    error = ValidationError("Укажите домен сайта, например example.com", field="sites")
    if not raw or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in raw):
        raise error
    if "\\" in raw:
        raise error
    try:
        url = urlsplit(raw if "://" in raw else f"//{raw}")
        if url.scheme and url.scheme.lower() not in {"http", "https"}:
            raise error
        if url.username is not None or url.password is not None:
            raise error
        if url.port is not None and not 1 <= url.port <= 65535:
            raise error
        host = (url.hostname or "").removesuffix(".")
        host = host.encode("idna").decode("ascii").lower().removeprefix("www.")
    except (ValueError, UnicodeError) as exc:
        raise error from exc

    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise error
    labels = host.split(".")
    if (
        len(host) > 253
        or len(labels) < 2
        or labels[-1].isdigit()
        or any(_DOMAIN_LABEL.fullmatch(label) is None for label in labels)
    ):
        raise error
    return host


def normalize_app_path(value: str) -> str:
    """Полный путь к exe, нормализованный для сравнения путей Windows.

    Наличие файла не проверяется: сохранённый профиль остаётся читаемым после
    удаления или переноса программы. Перед реальной блокировкой ProcessBlocker
    отдельно проверяет существование файла и защищённый перечень.
    """
    raw = value.strip()
    path = PureWindowsPath(raw)
    error = ValidationError("Выберите полный путь к программе с расширением .exe", field="apps")
    if (
        not path.is_absolute()
        or path.suffix.lower() != ".exe"
        or any(ord(c) < 32 or ord(c) == 127 for c in raw)
        or any(c in '<>"|?*:' for part in path.parts[1:] for c in part)
        or raw.startswith(("\\\\?\\", "\\\\.\\"))
    ):
        raise error
    result = ntpath.normcase(ntpath.normpath(raw))
    if len(result) > 500:
        raise ValidationError("Путь должен быть не длиннее 500 символов", field="apps")
    return result
