"""Workbench themes as data, rendered to one application style sheet.

Widgets opt into a style with a class word in ``objectName`` (for example
``objectName="chip ok"``); the sheet matches with ``[objectName~="chip"]``.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Palette:
    name: str
    bg: str
    panel: str
    raised: str
    border: str
    text: str
    muted: str
    faint: str
    accent: str
    accent_text: str
    ok: str
    warn: str
    error: str
    link: str
    select: str
    flash: str
    number: str


DARK = Palette(
    name="dark", bg="#0e1116", panel="#151a22", raised="#1c232e", border="#262f3d",
    text="#dde3ee", muted="#8b96aa", faint="#5b667a", accent="#e2b04a", accent_text="#1a1405",
    ok="#4cc38a", warn="#e5a13a", error="#f0616d", link="#6cb6ff", select="#243347",
    flash="#3a3214", number="#b6c2ff",
)

LIGHT = Palette(
    name="light", bg="#f4f5f8", panel="#ffffff", raised="#eef0f5", border="#d5dae4",
    text="#1c2330", muted="#5f6b80", faint="#96a0b3", accent="#a9760c", accent_text="#ffffff",
    ok="#19794a", warn="#a8650a", error="#c22f3d", link="#1f63c4", select="#dbe7fb",
    flash="#fbf0c9", number="#3847a8",
)

PALETTES = {"dark": DARK, "light": LIGHT}


def palette(name: str) -> Palette:
    return PALETTES.get(name, DARK)


_SHEET = """
* { font-family: "Segoe UI", "Inter", "Helvetica Neue", sans-serif; font-size: 13px; }
QWidget { background: transparent; color: %(text)s; }
QMainWindow, QDialog, QMenu { background: %(bg)s; }
QToolTip { background: %(raised)s; color: %(text)s; border: 1px solid %(border)s; padding: 4px 6px; }

QSplitter::handle { background: %(bg)s; }
QSplitter::handle:horizontal { width: 5px; }
QSplitter::handle:vertical { height: 5px; }
QSplitter::handle:hover { background: %(accent)s; }

QTabWidget::pane { border: 1px solid %(border)s; border-radius: 6px; background: %(panel)s; top: -1px; }
QTabWidget[dropTarget="true"]::pane { border: 1px solid %(accent)s; background: %(select)s; }
QTabBar { background: transparent; qproperty-drawBase: 0; }
QTabBar::tab { background: transparent; color: %(muted)s; padding: 7px 12px 7px 12px; margin-right: 2px;
               border: 1px solid transparent; border-bottom: none;
               border-top-left-radius: 6px; border-top-right-radius: 6px; }
QTabBar::tab:hover { color: %(text)s; background: %(raised)s; }
QTabBar::tab:selected { color: %(text)s; background: %(panel)s; border-color: %(border)s;
                        border-top: 2px solid %(accent)s; }
QToolButton[objectName="tab-close"] { background: transparent; border: none; border-radius: 4px;
                                      color: %(faint)s; font-size: 15px; padding: 0px 4px 2px 4px; margin-left: 4px; }
QToolButton[objectName="tab-close"]:hover { background: %(border)s; color: %(text)s; }

QWidget[objectName~="surface"], QScrollArea, QScrollArea > QWidget > QWidget { background: %(panel)s; }
QScrollArea { border: none; }
QWidget[objectName~="bar"] { background: %(panel)s; border-bottom: 1px solid %(border)s; }
QWidget[objectName~="rail"] { background: %(panel)s; border-right: 1px solid %(border)s; }
QWidget[objectName~="strip"] { background: %(panel)s; border-top: 1px solid %(border)s; }
QWidget[objectName~="card"] { background: %(raised)s; border: 1px solid %(border)s; border-radius: 6px; }
QWidget[objectName~="row"] { background: transparent; border-bottom: 1px solid %(border)s; }
QLabel { background: transparent; }
QLabel[objectName~="brand"] { color: %(accent)s; font-size: 15px; font-weight: 700; letter-spacing: 2px; }
QLabel[objectName~="title"] { font-size: 16px; font-weight: 600; }
QLabel[objectName~="section"] { color: %(faint)s; font-size: 11px; font-weight: 700; letter-spacing: 1px;
                                padding-top: 6px; }
QLabel[objectName~="muted"] { color: %(muted)s; }
QLabel[objectName~="faint"] { color: %(faint)s; }
QLabel[objectName~="mono"] { font-family: "Cascadia Mono", "Consolas", monospace; font-size: 12px; }
QLabel[objectName~="key"] { color: %(muted)s; font-weight: 600; }
QLabel[objectName~="number"] { color: %(number)s; font-family: "Cascadia Mono", "Consolas", monospace; }
QLabel[objectName~="error"] { color: %(error)s; }
QLabel[objectName~="warn"] { color: %(warn)s; }
QLabel[objectName~="ok"] { color: %(ok)s; }
QLabel[objectName~="chip"] { max-height: 18px; background: %(raised)s; border: 1px solid %(border)s; border-radius: 9px;
                             padding: 1px 9px; font-size: 12px; }
QLabel[objectName~="pad"] { padding: 10px 14px; }
QLabel[objectName~="hero"] { font-size: 22px; font-weight: 600; }

QPushButton { background: %(raised)s; color: %(text)s; border: 1px solid %(border)s; border-radius: 5px;
              padding: 5px 12px; }
QPushButton:hover { border-color: %(accent)s; }
QPushButton:pressed { background: %(select)s; }
QPushButton:disabled { color: %(faint)s; border-color: %(border)s; background: transparent; }
QPushButton[objectName~="primary"] { background: %(accent)s; color: %(accent_text)s; border-color: %(accent)s;
                                     font-weight: 600; }
QPushButton[objectName~="primary"]:disabled { background: %(raised)s; color: %(faint)s; border-color: %(border)s; }
QPushButton[objectName~="ghost"] { background: transparent; border-color: transparent; color: %(muted)s; }
QPushButton[objectName~="ghost"]:hover { color: %(text)s; background: %(raised)s; }
QPushButton[objectName~="link"] { background: transparent; border: none; color: %(link)s; text-align: left;
                                  padding: 2px 0px; }
QPushButton[objectName~="link"]:hover { text-decoration: underline; }
QPushButton[objectName~="item"] { background: transparent; border: 1px solid transparent; text-align: left;
                                  padding: 6px 10px; border-radius: 5px; }
QPushButton[objectName~="item"]:hover { background: %(raised)s; }
QPushButton[objectName~="item"]:checked { background: %(select)s; border-color: %(border)s;
                                          border-left: 2px solid %(accent)s; }
QPushButton[objectName~="tool"] { background: transparent; border: 1px solid transparent; border-radius: 8px;
                                  padding: 8px 2px; color: %(muted)s; font-size: 11px; }
QPushButton[objectName~="tool"]:hover { background: %(raised)s; color: %(text)s; border-color: %(border)s; }

QLineEdit, QComboBox, QPlainTextEdit { background: %(bg)s; border: 1px solid %(border)s; border-radius: 5px;
                                       padding: 5px 8px; selection-background-color: %(select)s;
                                       selection-color: %(text)s; }
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus { border-color: %(accent)s; }
QComboBox::drop-down { border: none; width: 20px; }
QComboBox QAbstractItemView { background: %(raised)s; border: 1px solid %(border)s;
                              selection-background-color: %(select)s; selection-color: %(text)s; outline: 0; }
QPlainTextEdit { font-family: "Cascadia Mono", "Consolas", monospace; font-size: 12px; }
QLineEdit[objectName~="mono"] { font-family: "Cascadia Mono", "Consolas", monospace; font-size: 12px; }

QTableView { background: %(panel)s; alternate-background-color: %(bg)s; border: none; gridline-color: transparent;
             selection-background-color: %(select)s; selection-color: %(text)s; outline: 0; }
QTableView::item { padding: 4px 8px; border-bottom: 1px solid %(border)s; }
QHeaderView { background: %(panel)s; }
QHeaderView::section { background: %(panel)s; color: %(muted)s; border: none;
                       border-bottom: 1px solid %(border)s; padding: 6px 8px; font-weight: 600; }
QTableCornerButton::section { background: %(panel)s; border: none; }

QScrollBar:vertical { background: transparent; width: 10px; margin: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 0; }
QScrollBar::handle { background: %(border)s; border-radius: 4px; min-height: 24px; min-width: 24px; }
QScrollBar::handle:hover { background: %(faint)s; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
"""


def style_sheet(name: str) -> str:
    colors = palette(name)
    return _SHEET % {field: getattr(colors, field) for field in colors.__dataclass_fields__}
