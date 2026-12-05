"""Схемы промежуточного отчета Закусилова Д. (подсистема учета времени и аналитики).

Стиль повторяет схемы Григорьевой А. (diplom_docs/_tools/diagrams.py), чтобы отчеты
выглядели единообразно. Запуск: .venv/bin/python diagrams.py
"""

from pathlib import Path

from drawio import Diagram, table_label

OUT = Path(__file__).resolve().parent

ACTOR = "shape=umlActor;verticalLabelPosition=bottom;verticalAlign=top;"
UC = "ellipse;fillColor=#FFFFFF;strokeColor=#333333;"
ASSOC = "endArrow=none;"
DEP = "dashed=1;endArrow=open;endSize=10;"
GROUP = "rounded=1;arcSize=3;fillColor=#F5F5F5;strokeColor=#666666;verticalAlign=top;fontStyle=1;"
COMP = "rounded=1;fillColor=#FFFFFF;strokeColor=#333333;"
OTHER = "rounded=1;fillColor=#EEEEEE;strokeColor=#666666;"
PLANNED = "rounded=1;dashed=1;fillColor=#FFFFFF;strokeColor=#888888;fontColor=#444444;"
ARROW = "endArrow=block;endFill=1;"
RETURN = "dashed=1;endArrow=open;"
LBL = "labelBackgroundColor=#FFFFFF;"
ORTHO = "edgeStyle=orthogonalEdgeStyle;"
TEXT = "text;align={};verticalAlign=middle;"


def journey_map():
    d = Diagram("Карта путей пользователя")
    box = COMP + "arcSize=8;"
    w, h = 200, 90

    def path(code, title, jobs, hyps, x, y, style=box):
        label = f"<b>{code}. {title}</b><br>{jobs}<br><i>Гипотезы: {hyps}</i>"
        return d.node(label, x, y, w, h, style)

    p1 = path("П1", "Первый запуск", "J05 · P0", "H02, H05, H06", 20, 20)
    p2 = path("П2", "Рабочий день", "J01, J02 · P0", "H02, H03, H06, H07, H10", 340, 20)
    p3 = path("П3", "Исправление истории", "J01, J02 · P0", "H01, H09", 660, 20)
    p4 = path("П4", "Отчет заказчику", "J03, J05 · P0", "H04, H05", 980, 20)
    p5 = path("П5", "Оценка работы", "J04 · P1", "H08", 820, 220)
    p6 = path("П6", "Обзор и аналитика", "задача не подтверждена", "нет, нужны интервью",
              340, 220, PLANNED + "arcSize=8;")

    lab = ARROW + "verticalAlign=bottom;"
    d.edge(p1, p2, "после<br>настройки", lab)
    d.edge(p2, p3, "итог дня", lab)
    d.edge(p3, p4, "подтвержденная<br>история", lab)
    d.edge(p3, p5, "архив", ARROW + LBL + ORTHO + "exitX=0.75;exitY=1;entryX=0.25;entryY=0;")
    d.edge(p4, p5, "архив", ARROW + LBL + ORTHO + "exitX=0.5;exitY=1;entryX=0.75;entryY=0;")
    data = DEP + ORTHO
    d.edge(p2, p6, "", data + "exitX=0.5;exitY=1;entryX=0.5;entryY=0;")
    d.edge(p3, p6, "данные", data + LBL + "exitX=0.25;exitY=1;entryX=1;entryY=0.3;")
    d.edge(p5, p6, "", data + "exitX=0;exitY=0.7;entryX=1;entryY=0.7;")
    d.node("сплошная стрелка – порядок путей;&nbsp;&nbsp;пунктир – данные для аналитики;"
           "&nbsp;&nbsp;пунктирная рамка – путь без основания в исследовании",
           20, 340, 1160, 24, TEXT.format("left"))
    return d.save(OUT, "01_journey_map")


def use_case():
    d = Diagram("Варианты использования")
    d.node("Подсистема учета рабочего времени и аналитики активности", 160, 20, 680, 690,
           "rounded=0;fillColor=none;verticalAlign=top;fontStyle=1;")
    user = d.node("Пользователь", 50, 320, 40, 80, ACTOR)
    os_actor = d.node("Операционная<br>система", 920, 210, 40, 80, ACTOR)

    left = [
        "Управлять проектами и задачами",
        "Запустить, приостановить, остановить таймер",
        "Сменить задачу",
        "Добавить или исправить запись",
        "Восстановить пропущенный интервал",
        "Подтвердить день",
        "Просмотреть статистику",
        "Сформировать отчет",
        "Управлять сбором данных",
    ]
    uc = {}
    for i, text in enumerate(left):
        uc[text] = d.node(text, 190, 60 + i * 72, 260, 56, UC)
        d.edge(user, uc[text], style=ASSOC + "entryX=0;entryY=0.5;")

    right = {
        "idle": ("Обработать бездействие", 80),
        "unfinished": ("Уточнить незавершенную сессию", 190),
        "check": ("Проверить границы и перекрытия", 300),
        "activity": ("Записать активность приложений", 410),
        "stats": ("Рассчитать итоги и план-факт", 500),
        "preview": ("Проверить состав экспорта", 590),
    }
    for key, (text, y) in right.items():
        uc[key] = d.node(text, 560, y, 250, 56, UC)

    side = ASSOC + "entryX=1;entryY=0.5;"
    d.edge(os_actor, uc["idle"], style=side)
    d.edge(os_actor, uc["activity"], style=side)

    timer = uc["Запустить, приостановить, остановить таймер"]
    d.edge(uc["idle"], timer, "«extend»", DEP + LBL + "exitX=0;exitY=0.5;")
    d.edge(uc["unfinished"], timer, "«extend»", DEP + LBL + "exitX=0;exitY=0.5;")
    d.edge(uc["Добавить или исправить запись"], uc["check"], "«include»",
           DEP + LBL + "exitX=1;exitY=0.5;entryX=0;entryY=0.4;")
    d.edge(uc["Восстановить пропущенный интервал"], uc["check"], "«include»",
           DEP + LBL + "exitX=0.95;exitY=0.25;entryX=0.05;entryY=0.75;")
    d.edge(uc["Сформировать отчет"], uc["preview"], "«include»", DEP + LBL)
    d.edge(uc["Просмотреть статистику"], uc["stats"], "«include»", DEP + LBL)
    d.edge(uc["Сформировать отчет"], uc["stats"], "«include»",
           DEP + LBL + "exitX=0.95;exitY=0.25;entryX=0.05;entryY=0.75;")
    d.edge(uc["Восстановить пропущенный интервал"], uc["activity"], "«include»",
           DEP + LBL + "exitX=0.95;exitY=0.75;entryX=0;entryY=0.5;")
    return d.save(OUT, "02_use_case")


def er_model():
    d = Diagram("Модель данных")
    grey = "rounded=0;align=left;verticalAlign=top;spacingLeft=6;spacingTop=2;fillColor=#EEEEEE;"
    box = "rounded=0;align=left;verticalAlign=top;spacingLeft=6;spacingTop=2;fillColor=#FFFFFF;"
    planned = box + "dashed=1;strokeColor=#888888;"

    def table(name, rows, x, y, w, style, note=""):
        h = 42 + 17 * len(rows)
        return d.node(table_label(name, rows, note), x, y, w, h, style)

    project = table("project", [
        "id: INTEGER PK", "name: TEXT", "client: TEXT NULL", "description: TEXT NULL",
        "status: active | on_hold | completed", "planned_minutes: INTEGER NULL",
        "color: TEXT", "archived_at: DATETIME NULL", "created_at: DATETIME",
    ], 40, 30, 270, box)
    report = table("report", [
        "id: INTEGER PK", "project_id: FK → project NULL", "period_start, period_end: DATE",
        "grouping: TEXT", "options: JSON", "created_at: DATETIME",
    ], 400, 30, 300, planned, "(следующий этап)")
    category = table("resource_category", [
        "id: INTEGER PK", "kind: app | site", "pattern: TEXT",
        "category: work | distracting | neutral", "project_id: FK → project NULL",
    ], 790, 30, 280, planned, "(следующий этап)")
    task = table("task", [
        "id: INTEGER PK", "project_id: FK → project", "name: TEXT",
        "state: not_started | in_progress | done", "planned_minutes: INTEGER NULL",
        "created_at: DATETIME",
    ], 40, 270, 270, box)
    entry = table("time_entry", [
        "id: INTEGER PK", "task_id: FK → task", "started_at: DATETIME (UTC)",
        "ended_at: DATETIME NULL (NULL – учет идет)", "source: timer | manual | restored",
        "is_estimate: BOOLEAN", "note: TEXT NULL", "last_seen_at: DATETIME",
        "created_at, updated_at: DATETIME",
    ], 400, 270, 300, box)
    idle = table("idle_period", [
        "id: INTEGER PK", "time_entry_id: FK → time_entry", "started_at, ended_at: DATETIME",
        "resolution: pending | work | break |", "      partial | other_task",
        "counted_minutes: INTEGER NULL", "reassigned_task_id: INTEGER NULL",
    ], 790, 270, 280, planned, "(следующий этап)")
    change = table("entry_change", [
        "id: INTEGER PK", "time_entry_id: INTEGER NULL", "changed_at: DATETIME",
        "action: create | edit | split |", "      reassign | delete",
        "before, after: JSON", "reason: TEXT NULL",
    ], 400, 520, 300, planned, "(следующий этап)")
    table("day_review", ["day: DATE PK", "confirmed_at: DATETIME NULL",
                         "unlocked_at: DATETIME NULL"], 790, 520, 280, planned, "(следующий этап)")
    table("activity_sample", [
        "id: INTEGER PK", "started_at: DATETIME", "seconds: INTEGER", "app: TEXT",
        "window_title: TEXT NULL", "domain: TEXT NULL",
    ], 40, 470, 270, planned, "(следующий этап)")
    table("app_setting", ["key: TEXT PK", "value: TEXT", "порог и режим бездействия,",
          "уровень сбора"], 790, 650, 280, box)

    rel = "edgeStyle=orthogonalEdgeStyle;endFill=0;startFill=0;endSize=12;startSize=12;"
    one_many = rel + "startArrow=ERmandOne;endArrow=ERmany;"
    opt_many = rel + "startArrow=ERzeroToOne;endArrow=ERmany;"
    d.edge(project, task, style=one_many)
    d.edge(project, report, style=opt_many + "exitX=1;exitY=0.3;entryX=0;entryY=0.3;")
    d.edge(project, category, style=opt_many + "exitX=0.8;exitY=0;entryX=0.5;entryY=0;",
           points=[(256, 12), (930, 12)])
    d.edge(task, entry, style=one_many + "exitX=1;exitY=0.3;entryX=0;entryY=0.2;")
    d.edge(entry, idle, style=one_many + "exitX=1;exitY=0.2;entryX=0;entryY=0.2;")
    d.edge(entry, change, style=opt_many + "exitX=0.5;exitY=1;entryX=0.5;entryY=0;")
    return d.save(OUT, "03_er_model")


def timer_states():
    d = Diagram("Состояния таймера")
    st = "rounded=1;arcSize=30;fillColor=#FFFFFF;strokeColor=#333333;"
    start = d.node("", 30, 262, 26, 26, "ellipse;fillColor=#000000;strokeColor=#000000;")
    stopped = d.node("<b>Остановлен</b><br>открытой записи нет", 100, 245, 180, 60, st)
    running = d.node("<b>Идет учет</b><br>открыта запись задачи", 500, 245, 190, 60, st)
    paused = d.node("<b>Пауза</b><br>задача запомнена", 500, 480, 190, 60, st)
    idle = d.node("<b>Спорный интервал</b><br>нет ввода дольше порога", 900, 245, 210, 60, st)
    unfinished = d.node("<b>Незавершенная сессия</b><br>запись осталась открытой", 100, 30,
                        210, 60, st)

    lab = ARROW + "verticalAlign=bottom;" + LBL
    d.edge(start, stopped, style=ARROW)
    d.edge(stopped, running, "старт(задача) /<br>открыть запись",
           lab + "exitX=1;exitY=0.3;entryX=0;entryY=0.3;")
    d.edge(running, stopped, "стоп / закрыть запись",
           lab + "exitX=0;exitY=0.75;entryX=1;entryY=0.75;verticalAlign=top;")
    d.edge(running, paused, "", ARROW + "exitX=0.25;exitY=1;entryX=0.25;entryY=0;")
    d.node("пауза /<br>закрыть запись", 380, 375, 160, 40, TEXT.format("right"))
    d.edge(paused, running, "", ARROW + "exitX=0.75;exitY=0;entryX=0.75;entryY=1;")
    d.node("продолжить / открыть<br>новую запись той же<br>задачи", 650, 370,
           200, 56, TEXT.format("left"))
    d.edge(paused, stopped, "стоп", lab + "exitX=0;exitY=0.5;entryX=0.5;entryY=1;" + ORTHO)
    d.edge(running, running, "", ARROW + "exitX=0.3;exitY=0;entryX=0.7;entryY=0;",
           points=[(557, 200), (633, 200)])
    d.node("смена задачи / закрыть<br>запись, открыть новую", 645, 160, 230, 40,
           TEXT.format("left"))
    d.edge(running, idle, "[режим «спрашивать»] нет ввода<br>дольше порога / спорный интервал",
           lab + "exitX=1;exitY=0.3;entryX=0;entryY=0.3;")
    d.edge(idle, running, "возврат / решение пользователя<br>(см. рисунок 5)",
           lab + "exitX=0;exitY=0.75;entryX=1;entryY=0.75;verticalAlign=top;")
    d.edge(running, paused, "", ARROW + "exitX=0.9;exitY=1;entryX=1;entryY=0.5;" + ORTHO,
           points=[(671, 340), (900, 340), (900, 510)])
    d.node("[режим «автопауза»] нет ввода<br>дольше порога / закрыть запись<br>"
           "на последней активности", 910, 455, 230, 56, TEXT.format("left"))
    d.edge(running, unfinished, "", ARROW + "exitX=0.1;exitY=0;entryX=1;entryY=0.5;" + ORTHO,
           points=[(519, 60)])
    d.node("закрытие приложения,<br>сон, сбой", 325, 66, 180, 40, TEXT.format("left"))
    d.edge(unfinished, stopped, "", ARROW + "exitX=0.4;exitY=1;entryX=0.4;entryY=0;")
    d.node("при запуске / уточнить конец<br>(по умолчанию – последняя<br>активность)", 200,
           130, 200, 56, TEXT.format("left"))
    d.node("Инвариант: в любой момент открыта не более одной записи time_entry", 100, 580, 700,
           24, TEXT.format("left") + "fontStyle=2;")
    return d.save(OUT, "04_timer_states")


def idle_activity():
    d = Diagram("Обработка бездействия")
    act = "rounded=1;arcSize=40;fillColor=#FFFFFF;strokeColor=#333333;"
    dec = "rhombus;fillColor=#FFFFFF;strokeColor=#333333;"
    start = d.node("", 312, 10, 26, 26, "ellipse;fillColor=#000000;strokeColor=#000000;")
    running = d.node("Учет идет, отслеживается время последнего ввода", 215, 60, 220, 50, act)
    q_idle = d.node("Нет ввода<br>дольше порога?", 250, 140, 150, 80, dec)
    q_mode = d.node("Режим<br>обработки", 250, 260, 150, 80, dec)
    autopause = d.node("Закрыть запись на моменте последней активности", 20, 380, 210, 56, act)
    notify = d.node("При возврате – уведомление «Учет на паузе»", 20, 470, 210, 56, act)
    mark = d.node("Отметить интервал как спорный (idle_period: pending)", 420, 380, 230, 56, act)
    back = d.node("Пользователь вернулся к компьютеру", 420, 470, 230, 50, act)
    dialog = d.node("Диалог «Вас не было N минут»; несколько отсутствий – один вопрос",
                    420, 550, 230, 60, act)
    q_answer = d.node("Ответ", 460, 645, 150, 80, dec)

    answers = [
        ("Работа: учесть интервал целиком", 20),
        ("Перерыв: исключить интервал", 230),
        ("Частично: учесть выбранную часть", 440),
        ("Другая задача: переназначить интервал", 650),
        ("Решить позже: интервал остается спорным в итоге дня", 860),
    ]
    boxes = [d.node(t, x, 770, 195, 60, act) for t, x in answers]
    recalc = d.node("Пересчитать итоги дня, записать решение", 420, 880, 230, 50, act)
    end = d.node("", 520, 965, 30, 30, "ellipse;shape=endState;fillColor=#000000;")
    end2 = d.node("", 110, 560, 30, 30, "ellipse;shape=endState;fillColor=#000000;")

    lab = ARROW + LBL
    d.edge(start, running, style=ARROW)
    d.edge(running, q_idle, style=ARROW)
    d.edge(q_idle, running, "нет", lab + "exitX=1;exitY=0.5;entryX=1;entryY=0.5;" + ORTHO,
           points=[(470, 180), (470, 85)])
    d.edge(q_idle, q_mode, "да", lab)
    d.edge(q_mode, autopause, "автопауза", lab + "exitX=0;exitY=0.5;entryX=0.5;entryY=0;" + ORTHO)
    d.edge(q_mode, mark, "спрашивать<br>(по умолчанию)",
           lab + "exitX=1;exitY=0.5;entryX=0.5;entryY=0;" + ORTHO)
    d.edge(autopause, notify, style=ARROW)
    d.edge(notify, end2, style=ARROW)
    d.edge(mark, back, style=ARROW)
    d.edge(back, dialog, style=ARROW)
    d.edge(dialog, q_answer, style=ARROW)
    for b in boxes:
        d.edge(q_answer, b, style=ARROW + "exitX=0.5;exitY=1;entryX=0.5;entryY=0;" + ORTHO)
        d.edge(b, recalc, style=ARROW + "exitX=0.5;exitY=1;entryX=0.5;entryY=0;" + ORTHO)
    d.edge(recalc, end, style=ARROW)
    return d.save(OUT, "05_idle_activity")


ALL = (journey_map, use_case, er_model, timer_states, idle_activity)


if __name__ == "__main__":
    for fn in ALL:
        print(fn())
