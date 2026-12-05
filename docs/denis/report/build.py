"""Сборка промежуточного отчета: схемы draw.io -> PNG, Markdown -> docx, затем Word
находит переносы таблиц (для подписей «Продолжение таблицы N»), обновляет оглавление
и сохраняет документ. PDF — только с флагом --pdf.

Запуск из папки docs/denis/report (отчет не должен быть открыт в Word):
    .venv/bin/python build.py                 # отчет Закусилова Д.
    .venv/bin/python build.py anna            # отчет Григорьевой А.
    .venv/bin/python build.py --no-diagrams   # без перерисовки схем
    .venv/bin/python build.py --no-word       # без Word: переносы и оглавление не обновляются
    .venv/bin/python build.py --pdf           # дополнительно сохранить PDF рядом с docx
"""

import shutil
import subprocess
import sys
from pathlib import Path

import diagrams
import diagrams_anna
import md2docx
from md2docx import convert

DOCS = Path(__file__).resolve().parents[2]  # папка docs
REPORTS = {
    "denis": {
        "source": DOCS / "denis" / "report" / "report.md",
        "target": DOCS / "denis" / "ПрИ_401_Закусилов_Д_С_Промежуточный_отчет.docx",
        "student": "Закусилов",
        "title": md2docx.SUPERVISOR_NIKOLAEV,
        "diagrams": diagrams.ALL,
    },
    "anna": {
        "source": DOCS / "anna" / "drafts" / "report" / "report.md",
        "target": DOCS / "anna" / "drafts" / "report" / "Григорьева_А_Д_Промежуточный_отчет.docx",
        "student": "Григорьева",
        "title": {},
        "diagrams": diagrams_anna.ALL,
    },
}
# Word из App Store работает в песочнице и свободно открывает файлы только в своем контейнере
WORD_DIR = Path.home() / "Library/Containers/com.microsoft.Word/Data"
TITLE_TABLES = 1  # таблицы титульного листа перед таблицами отчета

PAGES_SCRIPT = """
with timeout of 300 seconds
tell application "Microsoft Word"
  open POSIX file "{path}"
  set d to document "{name}"
  repaginate d
  set out to ""
  repeat with k from 1 to count of tables of d
    set t to table k of d
    set rowline to ""
    repeat with i from 1 to count of rows of t
      set pg to get range information (text object of (row i of t)) ¬
        information type active end page number
      set rowline to rowline & pg & ","
    end repeat
    set out to out & rowline & linefeed
  end repeat
  close d saving no
  return out
end tell
end timeout
"""

FINAL_SCRIPT = """
with timeout of 300 seconds
tell application "Microsoft Word"
  open POSIX file "{path}"
  set d to document "{name}"
  repaginate d
  update (table of contents 1 of d)
  repaginate d
  update (table of contents 1 of d)
  save d
{export}  close d saving no
end tell
end timeout
"""


def word_copy(docx: Path) -> Path:
    work = WORD_DIR / "tt_report.docx"
    shutil.copy(docx, work)
    return work


def row_pages(docx: Path) -> list[list[int]]:
    work = word_copy(docx)
    out = subprocess.run(
        ["osascript", "-e", PAGES_SCRIPT.format(path=work, name=work.name)],
        check=True, capture_output=True, text=True,
    ).stdout
    work.unlink()
    return [[int(p) for p in line.strip(",").split(",") if p] for line in out.split("\n")
            if line.strip()]


def find_breaks(docx: Path, parts, breaks: dict) -> bool:
    """Добавляет в breaks строки, с которых таблица переходит на новую страницу."""
    added = False
    pages = row_pages(docx)[TITLE_TABLES:]
    for (number, start), rows in zip(parts, pages):
        for j in range(1, len(rows)):  # rows[0] — заголовок части
            if rows[j] > rows[j - 1]:
                logical = start + j - 1
                if logical not in breaks.setdefault(number, set()):
                    breaks[number].add(logical)
                    added = True
                break  # дальше строки сдвинутся, проверим на следующем проходе
    return added


def finalize_in_word(docx: Path, with_pdf: bool = False) -> Path:
    work = word_copy(docx)
    pdf = WORD_DIR / "tt_report.pdf"
    export = f'  save as d file name "{pdf}" file format format PDF\n' if with_pdf else ""
    subprocess.run(
        ["osascript", "-e", FINAL_SCRIPT.format(path=work, name=work.name, export=export)],
        check=True,
    )
    shutil.move(str(work), docx)
    if not with_pdf:
        return docx
    target_pdf = docx.with_suffix(".pdf")
    shutil.move(str(pdf), target_pdf)
    return target_pdf


if __name__ == "__main__":
    report = REPORTS["anna" if "anna" in sys.argv else "denis"]
    SOURCE, TARGET = report["source"], report["target"]
    md2docx.STUDENT = report["student"]
    md2docx.TITLE_PARAGRAPHS.update(report["title"])
    if "--no-diagrams" not in sys.argv:
        for fn in report["diagrams"]:
            print(fn())
    breaks: dict[int, set[int]] = {}
    parts = convert(SOURCE, TARGET, breaks)
    if "--no-word" not in sys.argv:
        for _ in range(6):
            if not find_breaks(TARGET, parts, breaks):
                break
            parts = convert(SOURCE, TARGET, breaks)
        print("переносы таблиц:", {k: sorted(v) for k, v in breaks.items() if v})
        print(finalize_in_word(TARGET, with_pdf="--pdf" in sys.argv))
    print(TARGET)
