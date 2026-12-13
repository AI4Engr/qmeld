"""The Preferences dialog: editor, appearance and folder filters."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtCore import QRectF
from PySide6.QtGui import QFont, QFontDatabase, QPainter
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFontComboBox,
    QFormLayout,
    QLabel,
    QHBoxLayout,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from qmeld._vendor.meld.filters import FilterEntry
from qmeld import theme as themes
from qmeld.editor import default_font
from qmeld.prefs import (
    EditorPrefs,
    available_themes,
    system_ui_font,
    themes_dir,
    load_editor_prefs,
    load_filters,
    save_editor_prefs,
    save_filters,
    settings,
)
from qmeld.dirtree import default_name_filters, default_text_filters

COLOR_SCHEMES = (("system", "Same as system"), ("light", "Light"), ("dark", "Dark"))


class ThemePreview(QWidget):
    """A few lines painted in a theme's colours: equal, inserted, changed, conflicting."""

    SAMPLE = (
        ("  def total(items):", None, ()),
        ("+     return sum(items)", "insert", ()),
        ("-     return sum(items) + tax", "replace", ((22, 26),)),
        ("!     return sum(items) * rate", "conflict", ()),
        ("  print(total(prices))", None, ()),
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self._theme = None
        self.setMinimumHeight(110)
        self.setFont(default_font())

    def set_theme(self, theme) -> None:
        self._theme = theme
        self.update()

    def colors(self):
        """``(background, text, fills by kind, inline colour)`` as the theme shows them."""
        t = self._theme
        pal = self.palette()
        base = t.base if t is not None and t.base is not None else pal.base().color()
        text = t.text if t is not None and t.text is not None else pal.text().color()
        dark = themes.is_dark(base)
        if t is not None and t.colors is not None:
            fills = t.colors
        else:
            fills = themes.DARK if dark else themes.LIGHT
        if t is not None and t.inline is not None:
            inline = t.inline
        else:
            inline = themes.INLINE_DARK if dark else themes.INLINE_LIGHT
        return base, text, fills, inline

    def paintEvent(self, event) -> None:
        base, text, fills, inline = self.colors()
        p = QPainter(self)
        p.fillRect(self.rect(), base)
        height = self.fontMetrics().lineSpacing() + 2
        char = self.fontMetrics().horizontalAdvance("0")
        for row, (line, kind, marks) in enumerate(self.SAMPLE):
            rect = QRectF(0, row * height + 4, self.width(), height)
            if kind:
                p.fillRect(rect, fills[kind].fill)
                p.fillRect(QRectF(0, rect.top(), self.width(), 1), fills[kind].line)
                p.fillRect(QRectF(0, rect.bottom() - 1, self.width(), 1), fills[kind].line)
            for lo, hi in marks:
                p.fillRect(QRectF(6 + lo * char, rect.top() + 1, (hi - lo) * char, height - 2), inline)
            p.setPen(text)
            p.drawText(rect.adjusted(6, 0, 0, 0), int(Qt.AlignmentFlag.AlignVCenter), line)
        p.setPen(self.palette().mid().color())
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        p.end()


class FilterTable(QWidget):
    """An editable list of filters: active, name, pattern."""

    def __init__(self, kind: str, entries: list[FilterEntry], defaults, parent=None):
        super().__init__(parent)
        self.kind = kind
        self._defaults = defaults
        self._type = FilterEntry.SHELL if kind == "name" else FilterEntry.REGEX
        self.table = QTableWidget(0, 3, self)
        self.table.setHorizontalHeaderLabels(["Active", "Name", "Pattern" if kind == "name" else "Regular expression"])
        header = self.table.horizontalHeader()
        header.setStretchLastSection(True)
        header.setSectionResizeMode(0, header.ResizeMode.ResizeToContents)
        self.table.setColumnWidth(1, 160)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        add = QPushButton("&Add", self)
        remove = QPushButton("&Remove", self)
        reset = QPushButton("Re&set to Defaults", self)
        add.clicked.connect(lambda: self.add_row("", True, ""))
        remove.clicked.connect(self.remove_selected)
        reset.clicked.connect(self.reset)
        buttons = QHBoxLayout()
        for b in (add, remove, reset):
            buttons.addWidget(b)
        buttons.addStretch(1)
        layout = QVBoxLayout(self)
        layout.addWidget(self.table)
        layout.addLayout(buttons)
        self.set_entries(entries)

    def set_entries(self, entries: list[FilterEntry]) -> None:
        self.table.setRowCount(0)
        for f in entries:
            self.add_row(f.label, f.active, f.filter_string)

    def add_row(self, label: str, active: bool, pattern: str) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        check = QTableWidgetItem()
        check.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
        check.setCheckState(Qt.CheckState.Checked if active else Qt.CheckState.Unchecked)
        self.table.setItem(row, 0, check)
        self.table.setItem(row, 1, QTableWidgetItem(label))
        self.table.setItem(row, 2, QTableWidgetItem(pattern))

    def remove_selected(self) -> None:
        for row in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(row)

    def reset(self) -> None:
        self.set_entries(self._defaults())

    def rows(self) -> list[tuple[str, bool, str]]:
        out = []
        for r in range(self.table.rowCount()):
            out.append(
                (
                    self.table.item(r, 1).text().strip(),
                    self.table.item(r, 0).checkState() == Qt.CheckState.Checked,
                    self.table.item(r, 2).text().strip(),
                )
            )
        return out

    def invalid_rows(self) -> list[int]:
        """Rows with a pattern that does not compile (empty names count too)."""
        bad = []
        for i, (label, _active, pattern) in enumerate(self.rows()):
            if not label or not pattern or not FilterEntry.check_filter(pattern, self._type):
                bad.append(i)
        return bad

    def entries(self) -> list[FilterEntry]:
        return [FilterEntry.new_from_gsetting(r, self._type) for r in self.rows()]


class PreferencesDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Preferences")
        s = settings()
        prefs = load_editor_prefs(s)

        editor = QWidget()
        form = QFormLayout(editor)
        self.system_font = QCheckBox("Use the default fixed-width font")
        self.system_font.setChecked(not prefs.font_family)
        self.font_box = QFontComboBox()
        self.font_box.setFontFilters(QFontComboBox.FontFilter.MonospacedFonts)
        fixed = default_font()
        self.font_box.setCurrentFont(QFont(prefs.font_family or fixed.family()))
        self.font_size = QSpinBox()
        self.font_size.setRange(4, 72)
        self.font_size.setValue(prefs.font_size or fixed.pointSize() or 10)
        self.tab_width = QSpinBox()
        self.tab_width.setRange(1, 32)
        self.tab_width.setValue(prefs.tab_width)
        self.system_font.toggled.connect(self._update_font_enabled)
        self._update_font_enabled()
        form.addRow(self.system_font)
        form.addRow("Editor &font:", self.font_box)
        form.addRow("&Size:", self.font_size)
        form.addRow("&Tab width:", self.tab_width)
        self.smooth = QCheckBox("&Smooth mouse wheel scrolling")
        self.smooth.setChecked(prefs.smooth_scroll)
        form.addRow(self.smooth)

        look = QWidget()
        look_form = QFormLayout(look)
        self.scheme = QComboBox()
        for key, label in COLOR_SCHEMES:
            self.scheme.addItem(label, key)
        current = s.value("ui/color_scheme", "system", type=str)
        self.scheme.setCurrentIndex(max(0, self.scheme.findData(current)))
        look_form.addRow("&Color scheme:", self.scheme)
        self.ui_system_font = QCheckBox("Use the system font")
        ui_family = s.value("ui/font_family", "", type=str)
        ui_size = s.value("ui/font_size", 0, type=int)
        self.ui_system_font.setChecked(not ui_family and not ui_size)
        self.ui_font_box = QFontComboBox()
        system = system_ui_font()
        self.ui_font_box.setCurrentFont(QFont(ui_family or system.family()))
        self.ui_font_size = QSpinBox()
        self.ui_font_size.setRange(6, 36)
        self.ui_font_size.setValue(ui_size or system.pointSize() or 9)
        self.ui_system_font.toggled.connect(self._update_ui_font_enabled)
        self._update_ui_font_enabled()
        look_form.addRow("Interface font:", self.ui_system_font)
        look_form.addRow("&Font:", self.ui_font_box)
        look_form.addRow("Si&ze:", self.ui_font_size)
        self.theme_box = QComboBox()
        self.themes = available_themes()
        for name in self.themes:
            self.theme_box.addItem(name, name)
        chosen = s.value("ui/theme", themes.DEFAULT_THEME, type=str)
        self.theme_box.setCurrentIndex(max(0, self.theme_box.findData(chosen)))
        self.preview = ThemePreview()
        look_form.addRow("&Theme:", self.theme_box)
        look_form.addRow(self.preview)
        folder, problems = themes_dir(), themes.load_user_themes(themes_dir())[1]
        note = QLabel(f"Your own themes: JSON files in {folder}")
        note.setWordWrap(True)
        note.setEnabled(False)
        look_form.addRow(note)
        if problems:
            warn = QLabel("Not usable: " + "; ".join(problems))
            warn.setWordWrap(True)
            look_form.addRow(warn)
        self.theme_box.currentIndexChanged.connect(self._theme_changed)
        self._theme_changed()

        saved = s.value("folders/filters_saved", False, type=bool)
        self.name_filters = FilterTable(
            "name", load_filters("name", s) if saved else default_name_filters(), default_name_filters
        )
        self.text_filters = FilterTable(
            "text", load_filters("text", s) if saved else default_text_filters(), default_text_filters
        )

        tabs = QTabWidget()
        tabs.addTab(editor, "Editor")
        tabs.addTab(look, "Appearance")
        tabs.addTab(self.name_filters, "File Name Filters")
        tabs.addTab(self.text_filters, "Text Filters")
        self.tabs = tabs

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(tabs)
        layout.addWidget(self.buttons)
        self.resize(560, 420)

    def selected_theme(self):
        return self.themes[self.theme_box.currentData()]

    def _theme_changed(self, _index: int = 0) -> None:
        theme = self.selected_theme()
        self.preview.set_theme(theme)
        # a theme that is light or dark decides that itself
        self.scheme.setEnabled(theme.scheme is None)
        self.scheme.setToolTip("" if theme.scheme is None else "The theme sets this")

    def _update_ui_font_enabled(self) -> None:
        for w in (self.ui_font_box, self.ui_font_size):
            w.setEnabled(not self.ui_system_font.isChecked())

    def _update_font_enabled(self) -> None:
        self.font_box.setEnabled(not self.system_font.isChecked())

    def editor_prefs(self) -> EditorPrefs:
        family = "" if self.system_font.isChecked() else self.font_box.currentFont().family()
        return EditorPrefs(
            family, self.font_size.value(), self.tab_width.value(), self.smooth.isChecked()
        )

    def accept(self) -> None:
        for index, table in ((2, self.name_filters), (3, self.text_filters)):
            bad = table.invalid_rows()
            if bad:
                from PySide6.QtWidgets import QMessageBox

                self.tabs.setCurrentIndex(index)
                table.table.selectRow(bad[0])
                QMessageBox.warning(
                    self,
                    "Invalid filter",
                    f"Row {bad[0] + 1} needs a name and a valid pattern.",
                )
                return
        s = settings()
        save_editor_prefs(self.editor_prefs(), s)
        s.setValue("ui/color_scheme", self.scheme.currentData())
        s.setValue("ui/theme", self.theme_box.currentData())
        system = self.ui_system_font.isChecked()
        s.setValue("ui/font_family", "" if system else self.ui_font_box.currentFont().family())
        s.setValue("ui/font_size", 0 if system else self.ui_font_size.value())
        save_filters("name", self.name_filters.entries(), s)
        save_filters("text", self.text_filters.entries(), s)
        s.setValue("folders/filters_saved", True)
        super().accept()
