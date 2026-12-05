"""Схемы промежуточного отчета Григорьевой А. (подсистема цифровой концентрации).

Основа — схемы из ее отчета по практике (diplom_docs/_tools/diagrams.py); убраны
связи с другой подсистемой, этапы обозначены как «следующий этап».
"""

from pathlib import Path

from diagrams import ACTOR, ARROW, ASSOC, COMP, DEP, LBL, RETURN, TEXT, UC
from drawio import Diagram, table_label

OUT = Path(__file__).resolve().parents[2] / "anna" / "drafts" / "report"


def use_case():
    d = Diagram("Варианты использования")
    d.node("Подсистема управления цифровой концентрацией", 160, 20, 680, 600,
           "rounded=0;fillColor=none;verticalAlign=top;fontStyle=1;")
    user = d.node("Пользователь", 50, 280, 40, 80, ACTOR)
    trusted = d.node("Доверенное лицо", 920, 440, 40, 80, ACTOR)
    os_actor = d.node("Операционная<br>система", 920, 130, 40, 80, ACTOR)

    left = [
        "Управлять профилями концентрации",
        "Настроить списки сайтов и программ",
        "Привязать профиль к проекту или задаче",
        "Запустить концентрацию",
        "Завершить сессию досрочно",
        "Просмотреть историю сессий",
        "Управлять настройками и данными",
    ]
    uc = {}
    for i, text in enumerate(left):
        uc[text] = d.node(text, 190, 60 + i * 78, 260, 56, UC)
        d.edge(user, uc[text], style=ASSOC + "entryX=0;entryY=0.5;")

    right = {
        "apply": ("Применить ограничения", 70),
        "preview": ("Просмотреть ограничения перед запуском", 160),
        "notify": ("Уведомить о блокировке и оставшемся времени", 250),
        "restore": ("Восстановить строгий режим после перезапуска", 340),
        "password": ("Снять строгий режим по паролю", 440),
        "set_pw": ("Задать пароль доверенного лица", 530),
    }
    for key, (text, y) in right.items():
        uc[key] = d.node(text, 560, y, 250, 56, UC)

    side = ASSOC + "entryX=1;entryY=0.5;"
    d.edge(os_actor, uc["apply"], style=side)
    d.edge(os_actor, uc["restore"], style=side)
    d.edge(trusted, uc["password"], style=side)
    d.edge(trusted, uc["set_pw"], style=side)

    start = uc["Запустить концентрацию"]
    d.edge(start, uc["apply"], "«include»", DEP + LBL + "exitX=0.85;exitY=0.1;entryX=0.1;entryY=0.85;")
    d.edge(start, uc["preview"], "«include»", DEP + LBL + "exitX=0.95;exitY=0.25;entryX=0.05;entryY=0.75;")
    d.edge(start, uc["notify"], "«include»", DEP + LBL + "exitX=1;exitY=0.5;entryX=0;entryY=0.7;")
    d.edge(uc["password"], uc["Завершить сессию досрочно"], "«extend»",
           DEP + LBL + "exitX=0;exitY=0.5;entryX=1;entryY=0.5;")
    return d.save(OUT, "01_use_case")


def er_model():
    d = Diagram("Модель данных")
    grey = "rounded=0;align=left;verticalAlign=top;spacingLeft=6;spacingTop=2;fillColor=#EEEEEE;"
    box = "rounded=0;align=left;verticalAlign=top;spacingLeft=6;spacingTop=2;fillColor=#FFFFFF;"
    planned = box + "dashed=1;strokeColor=#888888;"

    def table(name, rows, x, y, w, style, note=""):
        h = 42 + 17 * len(rows)
        return d.node(table_label(name, rows, note), x, y, w, h, style)

    project = table("project", ["id: INTEGER PK", "name: TEXT", "…"], 20, 20, 210, grey,
                    "(справочник)")
    task = table("task", ["id: INTEGER PK", "project_id: FK → project", "name: TEXT", "…"],
                 20, 170, 210, grey, "(справочник)")
    profile = table("focus_profile", [
        "id: INTEGER PK", "name: TEXT UNIQUE", "duration_min: INTEGER",
        "mode: soft | strict", "site_mode: black | white", "app_mode: black | white",
        "unlock_policy: none | password", "project_id: FK → project NULL",
        "task_id: FK → task NULL", "created_at, updated_at: DATETIME",
    ], 310, 20, 280, box)
    rule = table("focus_rule", [
        "id: INTEGER PK", "profile_id: FK → focus_profile", "resource_type: site | app",
        "kind: list | exception", "value: TEXT (домен или путь к exe)", "title: TEXT",
    ], 680, 20, 270, box)
    session = table("focus_session", [
        "id: INTEGER PK", "profile_id: FK → focus_profile NULL", "profile_name: TEXT",
        "profile_snapshot: JSON", "mode: soft | strict", "task_id: FK → task NULL",
        "started_at: DATETIME (UTC)", "planned_end_at: DATETIME (UTC)",
        "ended_at: DATETIME NULL", "status: active | finished",
        "end_reason: completed | early_soft |", "      password | recovered NULL",
        "unlock_hash: TEXT NULL",
    ], 310, 290, 280, box)
    block = table("focus_block_event", [
        "id: INTEGER PK", "session_id: FK → focus_session", "occurred_at: DATETIME",
        "resource_type: site | app", "target: TEXT", "action: blocked | terminated",
    ], 680, 290, 270, box)
    bypass = table("focus_bypass_attempt", [
        "id: INTEGER PK", "session_id: FK → focus_session", "occurred_at: DATETIME",
        "attempt_type: TEXT", "details: TEXT", "prevented: BOOLEAN",
    ], 680, 480, 270, planned, "(следующий этап)")
    table("app_setting", ["key: TEXT PK", "value: TEXT", "ключи модуля: focus.*"],
          20, 380, 210, box)
    usage = table("site_usage", ["id: INTEGER PK", "started_at: DATETIME", "domain: TEXT",
                                 "seconds: INTEGER", "task_id: FK → task NULL"],
                  20, 500, 210, planned, "(следующий этап)")

    rel = "edgeStyle=orthogonalEdgeStyle;endFill=0;startFill=0;endSize=12;startSize=12;"
    one_many = rel + "startArrow=ERmandOne;endArrow=ERmany;"
    opt_many = rel + "startArrow=ERzeroToOne;endArrow=ERmany;"
    d.edge(project, task, style=one_many)
    d.edge(project, profile, style=opt_many + "exitX=1;exitY=0.3;entryX=0;entryY=0.15;")
    d.edge(task, profile, style=opt_many + "exitX=1;exitY=0.3;entryX=0;entryY=0.6;")
    d.edge(task, session, style=opt_many + "exitX=1;exitY=0.8;entryX=0;entryY=0.3;")
    d.edge(task, usage, style=opt_many + "exitX=0;exitY=0.7;entryX=0;entryY=0.3;",
           points=[(8, 290), (8, 560)])
    d.edge(profile, rule, style=one_many + "exitX=1;exitY=0.2;entryX=0;entryY=0.3;")
    d.edge(profile, session, style=opt_many)
    d.edge(session, block, style=one_many + "exitX=1;exitY=0.25;entryX=0;entryY=0.4;")
    d.edge(session, bypass, style=one_many + "exitX=1;exitY=0.8;entryX=0;entryY=0.4;")
    return d.save(OUT, "02_er_model")


def session_states():
    d = Diagram("Состояния сессии")
    st = "rounded=1;arcSize=30;fillColor=#FFFFFF;strokeColor=#333333;"
    start = d.node("", 30, 247, 26, 26, "ellipse;fillColor=#000000;strokeColor=#000000;")
    setup = d.node("Настройка и просмотр ограничений", 100, 230, 170, 60, st)
    active = d.node("<b>Активна</b><br>ограничения применены", 380, 230, 180, 60, st)
    recover = d.node("Восстановление при запуске приложения", 380, 520, 180, 60, st)
    done = d.node("Завершена по времени", 820, 40, 220, 50, st)
    early = d.node("Прервана досрочно<br>(мягкий режим)", 820, 235, 220, 50, st)
    pw = d.node("Снята по паролю<br>(строгий режим)", 820, 395, 220, 50, st)
    closed = d.node("Закрыта при восстановлении", 820, 525, 220, 50, st)
    end = d.node("", 1120, 295, 30, 30, "ellipse;shape=endState;fillColor=#000000;")

    lbl = ARROW + "verticalAlign=bottom;"
    d.edge(start, setup, style=ARROW)
    d.edge(setup, active, "запуск", lbl)
    d.edge(active, done, "время истекло / снять ограничения",
           lbl + "exitX=0.8;exitY=0;entryX=0;entryY=0.5;", points=[(524, 65)])
    d.edge(active, early, "«Завершить досрочно» / снять ограничения", lbl)
    d.edge(active, pw, "верный пароль / снять ограничения",
           lbl + "exitX=0.8;exitY=1;entryX=0;entryY=0.5;", points=[(524, 420)])
    d.edge(active, active, "", ARROW + "exitX=0.1;exitY=0;entryX=0.4;entryY=0;",
           points=[(398, 180), (452, 180)])
    d.node("доступ к запрещенному ресурсу /<br>блокировка и запись события",
           300, 135, 220, 40, TEXT.format("center"))
    d.edge(active, recover, "", ARROW + "exitX=0.2;exitY=1;entryX=0.2;entryY=0;")
    d.node("сбой или<br>перезапуск", 300, 385, 110, 40, TEXT.format("right"))
    d.edge(recover, active, "", ARROW + "exitX=0.6;exitY=0;entryX=0.6;entryY=1;")
    d.node("[строгий режим и время<br>не истекло] / применить снова", 494, 455, 200, 40,
           TEXT.format("left"))
    d.edge(recover, closed, "[мягкий режим или время истекло] /<br>снять ограничения", lbl)
    for s in (done, early, pw, closed):
        d.edge(s, end, style=ARROW + "edgeStyle=orthogonalEdgeStyle;")
    return d.save(OUT, "03_session_states")


def start_sequence():
    d = Diagram("Запуск и завершение сессии")
    names = ["Пользователь", "Окно запуска", "Сервис сессий", "БД",
             "Блокировщик сайтов", "Блокировщик программ"]
    life = "shape=umlLifeline;perimeter=lifelinePerimeter;container=0;collapsible=0;size=44;"
    cx = {}
    for i, n in enumerate(names):
        x = 20 + i * 165
        d.node(n, x, 20, 140, 690, life)
        cx[n] = x + 70

    def msg(a, b, y, text, ret=False):
        style = (RETURN if ret else ARROW) + "verticalAlign=bottom;" + LBL
        d.edge(label=text, style=style, src_pt=(cx[a], y), tgt_pt=(cx[b], y))

    msg("Пользователь", "Окно запуска", 100, "Начать с фокусом")
    msg("Окно запуска", "Сервис сессий", 140, "start(профиль, задача)")
    msg("Сервис сессий", "БД", 180, "создать сессию со снимком профиля")
    msg("Сервис сессий", "Блокировщик сайтов", 220, "apply(домены)")
    msg("Блокировщик сайтов", "Сервис сессий", 260, "hosts записан, кэш DNS сброшен", ret=True)
    msg("Сервис сессий", "Блокировщик программ", 300, "start(правила)")
    msg("Сервис сессий", "Окно запуска", 340, "сессия активна, обратный отсчет", ret=True)

    frame = "shape=umlFrame;whiteSpace=wrap;html=1;width=150;height=26;fillColor=none;"
    d.node("loop [каждую секунду]", 330, 370, 700, 110, frame)
    msg("Блокировщик программ", "Сервис сессий", 420, "on_blocked(программа)")
    msg("Сервис сессий", "БД", 460, "запись focus_block_event")

    d.node("opt [время истекло]", 180, 500, 850, 200, frame)
    msg("Сервис сессий", "Блокировщик сайтов", 550, "clear()")
    msg("Сервис сессий", "Блокировщик программ", 590, "stop()")
    msg("Сервис сессий", "БД", 630, "ended_at, end_reason = completed")
    msg("Сервис сессий", "Окно запуска", 670, "уведомление «Ограничения сняты»", ret=True)
    return d.save(OUT, "04_sequence_start")


ALL = (use_case, er_model, session_states, start_sequence)


if __name__ == "__main__":
    for fn in ALL:
        print(fn())
