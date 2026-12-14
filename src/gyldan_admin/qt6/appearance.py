"""Style native panel controls directly from Gryth Settings."""

from functools import lru_cache

from gryth_pyrolyze.appearance import Appearance


@lru_cache(maxsize=32)
def panel_sheet(appearance: Appearance) -> str:
    t = appearance.palette
    states = t.tab_colors()
    size = max(9, round(13 * appearance.zoom * appearance.font_scale / 10))
    return f"""
    QWidget {{ color: {t.text}; font-size: {size}px; }}
    QWidget#surface, QScrollArea, QTableView, QHeaderView, QTableCornerButton::section {{
        background: {t.window}; border: none;
    }}
    QWidget#bar, QWidget#card, QHeaderView::section {{
        background: {t.panel}; color: {t.text}; border: none; padding: 5px;
    }}
    QWidget#row, QTableView::item {{ border-bottom: 1px solid {t.border}; padding: 4px; }}
    QLabel[objectName~="mono"], QPlainTextEdit, QLineEdit#mono {{
        font-family: "Cascadia Mono", "Consolas", monospace;
    }}
    QLabel#hero {{ font-size: {round(1.65 * size)}px; font-weight: bold; }}
    QLabel#title, QLabel#key, QLabel#section, QLabel[objectName~="error"] {{ font-weight: bold; }}
    QLabel[objectName~="ok"] {{ color: {t.ok}; }}
    QLabel[objectName~="warn"] {{ color: {t.warn}; }}
    QLabel[objectName~="error"] {{ color: {t.error}; }}
    QLabel[objectName~="muted"] {{ color: {t.muted}; }}
    QLabel[objectName~="faint"] {{ color: {t.faint}; }}
    QLabel[objectName~="number"] {{ color: {t.number}; }}
    QLabel#brand {{ color: {t.accent}; }}
    QPushButton#link {{ color: {t.link}; }}
    QLabel[objectName~="chip"] {{
        max-height: 18px; background: {t.panel}; border: 1px solid {t.border}; border-radius: 9px; padding: 1px 9px;
    }}
    QPushButton, QLineEdit, QPlainTextEdit, QComboBox, QComboBox QAbstractItemView {{
        background: {t.canvas}; color: {t.text}; border: 1px solid {t.border};
        border-radius: 5px; padding: 5px 8px;
    }}
    QPushButton#item, QPushButton#link {{ text-align: left; }}
    QPushButton#ghost, QPushButton#link, QPushButton#item {{ background: {t.window}; }}
    QPushButton:hover, QComboBox:hover {{ background: {states["hover"]}; border-color: {t.accent}; }}
    QPushButton#primary, QPushButton:checked, QPushButton:pressed {{
        background: {t.accent}; color: {t.on_accent}; border-color: {t.accent};
    }}
    QPushButton#item:hover {{ background: {t.panel}; color: {t.text}; }}
    QPushButton#item:checked, QPushButton#item:pressed {{
        background: {t.selection or t.panel}; color: {t.text};
        border-color: {t.border}; border-left: 2px solid {t.accent};
    }}
    QPushButton#item:focus {{ border-color: {t.accent}; }}
    QPushButton:focus, QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{
        border: 1px solid {t.accent};
    }}
    QPushButton:disabled, QComboBox:disabled {{ color: {t.muted}; background: {t.panel}; }}
    QLineEdit, QPlainTextEdit, QComboBox QAbstractItemView, QTableView {{
        selection-background-color: {t.selection or states["selected"]}; selection-color: {t.text if t.selection else states["selected_text"]};
    }}
    QWidget#handleTree {{ background: {t.window}; }}
    QWidget#handleTree QPushButton#item {{
        background: {t.panel}; color: {t.text}; border: 1px solid {t.border};
        font-family: "Cascadia Mono", "Consolas", monospace; padding: 6px 9px; border-radius: 6px;
    }}
    QWidget#handleTree QPushButton#item:hover, QWidget#handleTree QPushButton#item:focus {{
        border-color: {t.accent}; background: {states["hover"]};
    }}
    QWidget#handleTree QPushButton#item:checked,
    QWidget#handleTree QPushButton#item:checked:hover,
    QWidget#handleTree QPushButton#item:checked:focus {{
        background: {t.selection or t.panel}; color: {t.text}; border-color: {t.accent};
        border-left: 3px solid {t.accent}; padding-left: 7px; font-weight: bold;
    }}
    QWidget#identityRow {{ background: transparent; }}
    QPushButton#copyHandle {{
        background: transparent; color: {t.link}; border: none; padding: 3px; text-align: right;
    }}
    QPushButton#copyHandle:hover, QPushButton#copyHandle:focus {{ text-decoration: underline; }}
    QWidget#handleDetails {{ background: {t.canvas}; border-top: 1px solid {t.border}; }}
    QWidget#handleTree QLabel, QWidget#treeSpacer {{ background: transparent; }}
    QLabel#handleHeading, QLabel#handleName {{ font-size: {size + 3}px; font-weight: 600; }}
    QLabel#handleCaption {{ color: {t.muted}; font-weight: bold; font-size: {size - 1}px; }}
    QLabel#handleHint {{ color: {t.muted}; padding: 2px 0 6px; }}
    QLabel#handleKey {{ color: {t.muted}; padding-top: 7px; }}
    QLabel#handleValue {{ font-family: "Cascadia Mono", "Consolas", monospace; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
    QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
    QScrollBar::handle {{ background: {t.border}; border-radius: 4px; min-height: 24px; min-width: 24px; }}
    QScrollBar::handle:hover {{ background: {t.faint}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    """
