"""The Preferences dialog: editor, appearance and folder filters."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFontComboBox,
    QFormLayout,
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
from qmeld.prefs import (
    EditorPrefs,
    load_editor_prefs,
    load_filters,
    save_editor_prefs,
    save_filters,
    settings,
)
from qmeld.dirtree import default_name_filters, default_text_filters

COLOR_SCHEMES = (("system", "Same as system"), ("light", "Light"), ("dark", "Dark"))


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
        self.system_font = QCheckBox("Use the system fixed-width font")
        self.system_font.setChecked(not prefs.font_family)
        self.font_box = QFontComboBox()
        self.font_box.setFontFilters(QFontComboBox.FontFilter.MonospacedFonts)
        fixed = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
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
        save_filters("name", self.name_filters.entries(), s)
        save_filters("text", self.text_filters.entries(), s)
        s.setValue("folders/filters_saved", True)
        super().accept()
