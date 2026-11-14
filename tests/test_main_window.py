from app.core.main_window import MainWindow


def test_main_window_has_sidebar_sections(qtbot, session_factory):
    window = MainWindow(session_factory)
    qtbot.addWidget(window)

    titles = [item.title() for item in window.sidebar.items.values()]
    assert titles == [
        "Сегодня",
        "История",
        "Проекты",
        "Отчёты",
        "Статистика",
        "Фокус",
        "Настройки",
    ]
    assert window.sidebar.current() == "today"


def test_focus_section_keeps_concentration_tabs(qtbot, session_factory):
    window = MainWindow(session_factory)
    qtbot.addWidget(window)

    window.sidebar.select("focus")

    assert window.pages.currentWidget() is window.page_by_section["focus"]
    focus_tabs = [window.focus_tabs.tabText(i) for i in range(window.focus_tabs.count())]
    assert focus_tabs == ["Профили", "Активная сессия", "История"]
