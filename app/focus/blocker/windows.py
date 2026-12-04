"""Составной блокировщик Windows. Подключается явно, не включается при импорте."""

from collections.abc import Callable

from app.focus.blocker.base import Limits
from app.focus.blocker.hosts import HostsBlocker, is_admin, system_hosts_path
from app.focus.blocker.processes import ProcessBlocker
from app.focus.domain.errors import BlockerError
from app.focus.domain.rules import normalize_domain


class WindowsBlocker:
    simulated = False

    def __init__(
        self,
        hosts: HostsBlocker | None = None,
        processes: ProcessBlocker | None = None,
        admin_check: Callable[[], bool] = is_admin,
    ) -> None:
        self.hosts = hosts if hosts is not None else HostsBlocker(system_hosts_path())
        self.processes = processes if processes is not None else ProcessBlocker()
        self._admin_check = admin_check

    @property
    def warnings(self) -> tuple[str, ...]:
        return tuple(issue.message for issue in self.processes.last_scan.issues)

    def apply(self, limits: Limits) -> None:
        sites = tuple(normalize_domain(value) for value in limits.sites)
        apps = self.processes.validate(limits.apps, mode=limits.app_mode)
        if sites and not self._admin_check():
            raise BlockerError(
                "Для блокировки сайтов запустите TimeTracker от имени администратора"
            )
        self.processes.clear()
        self.hosts.apply(sites)
        self.processes.apply(apps, mode=limits.app_mode)
        result = self.processes.poll()
        if result.issues:
            raise BlockerError(result.issues[0].message)

    def poll(self) -> None:
        self.processes.poll()

    def clear(self) -> None:
        # Отключаем контроль программ сразу, даже если hosts временно недоступен.
        self.processes.clear()
        self.hosts.clear()
