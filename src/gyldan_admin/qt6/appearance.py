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
    QWidget#row, QTableView::item {{ border-bottom: 1px solid {t.panel}; padding: 4px; }}
    QLabel[objectName~="mono"], QPlainTextEdit, QLineEdit#mono {{
        font-family: "Cascadia Mono", "Consolas", monospace;
    }}
    QLabel#hero {{ font-size: {round(1.65 * size)}px; font-weight: bold; }}
    QLabel#title, QLabel#key, QLabel#section, QLabel[objectName~="error"] {{ font-weight: bold; }}
    QLabel#brand, QPushButton#link {{ color: {t.accent}; }}
    QLabel[objectName~="chip"] {{
        background: {t.panel}; border: 1px solid {t.accent}; border-radius: 8px; padding: 2px 8px;
    }}
    QPushButton, QLineEdit, QPlainTextEdit, QComboBox, QComboBox QAbstractItemView {{
        background: {t.canvas}; color: {t.text}; border: 1px solid {t.panel};
        border-radius: 5px; padding: 5px 8px;
    }}
    QPushButton#item, QPushButton#link {{ text-align: left; }}
    QPushButton#ghost, QPushButton#link, QPushButton#item {{ background: {t.window}; }}
    QPushButton:hover, QComboBox:hover {{ background: {states["hover"]}; border-color: {t.accent}; }}
    QPushButton#primary, QPushButton:checked, QPushButton:pressed {{
        background: {t.accent}; color: {t.on_accent}; border-color: {t.accent};
    }}
    QPushButton:focus, QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{
        border: 1px solid {t.accent};
    }}
    QPushButton:disabled, QComboBox:disabled {{ color: {states["grip"]}; background: {t.panel}; }}
    QLineEdit, QPlainTextEdit, QComboBox QAbstractItemView, QTableView {{
        selection-background-color: {states["selected"]}; selection-color: {states["selected_text"]};
    }}
    QScrollBar {{ background: {t.canvas}; }}
    QScrollBar::handle {{ background: {states["grip"]}; min-width: 20px; min-height: 20px; }}
    QScrollBar::handle:hover {{ background: {t.accent}; }}
    """
