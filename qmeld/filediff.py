"""2/3-pane file comparison view: editing, chunk actions, navigation, saving."""
from __future__ import annotations

import os
from bisect import bisect_right
from functools import partial

from PySide6.QtCore import QEvent, QFileSystemWatcher, QTimer, Qt, Signal
from PySide6.QtGui import QAction, QKeySequence, QTextCursor
from PySide6.QtWidgets import QApplication, QFileDialog, QGridLayout, QInputDialog, QMessageBox, QWidget

from qmeld.chunkmap import ChunkMap
from qmeld.detailpane import MAX_LINES, DetailPane
from qmeld.editor import DiffEditor
from qmeld.fileio import FileInfo, changed_on_disk, decode, decode_as, disk_mtime, save_file
from qmeld.findbar import FindBar
from qmeld.gutter import ActionGutter, ActionMode
from qmeld.infobar import InfoBar
from qmeld import syntax, theme
from qmeld.inline import inline_ranges, to_segments, utf16_col
from qmeld.linkmap import LinkMap
from qmeld.model import CompareOptions, ComparisonModel
from qmeld.panestatus import PaneHeader, PaneStatus, encoding_name
from qmeld.scrollsync import SCROLLBAR_INFLUENCE, calc_syncpoint, map_line

PANE_LEFT, PANE_RIGHT = -1, 1
#: What QTextCursor.selectedText() uses for line breaks.
PARAGRAPH_SEP = chr(0x2029)


def block_lines(editor: DiffEditor) -> list[str]:
    doc = editor.document()
    return [doc.findBlockByNumber(i).text() for i in range(doc.blockCount())]


class FileDiffView(QWidget):
    #: Emitted when any pane's modified flag or path changes.
    state_changed = Signal()
    #: Emitted when the "change 2 of 8" summary may have changed.
    progress_changed = Signal()
    #: Emitted with the pane number after that pane was written to disk.
    saved = Signal(int)

    def __init__(
        self,
        texts: list[str],
        paths: list[str | None] | None = None,
        infos: list[FileInfo] | None = None,
        auto_merge: bool = False,
        parent=None,
        options: CompareOptions | None = None,
        model: ComparisonModel | None = None,
        documents: list | None = None,
    ):
        """``model`` and ``documents`` (filled ``QTextDocument``s) come from ``bigopen``,
        which prepares them off the GUI thread; ``texts`` is then not used."""
        super().__init__(parent)
        n = len(texts) if model is None else model.num_panes
        self.model = model or ComparisonModel(texts, auto_merge=auto_merge, options=options)
        if auto_merge and n == 3 and model is None:
            self.model.auto_merge_middle()
            texts = self.model.texts
        self.paths: list[str | None] = list(paths) if paths else [None] * n
        self.infos = list(infos) if infos else [FileInfo() for _ in range(n)]
        self.editors = [DiffEditor(self) for _ in range(n)]
        self.headers = [PaneHeader(self) for _ in range(n)]
        self.labels = [h.label for h in self.headers]
        self.statuses = [PaneStatus(self) for _ in range(n)]
        self.focus_pane = 0
        #: Pane captions and tab title to show instead of the file names.
        self.label_overrides: list[str | None] = [None] * n
        self.tab_title: str | None = None
        self.highlighters: list[syntax.SyntaxHighlighter | None] = [None] * n
        self._syntax = False
        #: Panes written to disk at least once.
        self.saved_panes: set[int] = set()
        #: File the merge result must reach to count as saved (``-o`` / $MERGED);
        #: saving it elsewhere with Save As does not satisfy a merge tool.
        self.merge_target: str | None = self.paths[1] if n == 3 else None
        #: Unresolved conflicts in the result as last written to disk.
        self.saved_unresolved = 0
        #: Times an edit could not be applied incrementally (should stay 0).
        self.resync_count = 0
        self._syncing = False
        #: Names of the panes in a merge (Local, Result, Remote), or None.
        self.roles: list[str] | None = None
        #: The user closed the merge with conflicts left and asked for a failure status.
        self.merge_abandoned = False
        self._read_only: set[int] = set()

        self._chunk_timer = QTimer(self)
        self._chunk_timer.setSingleShot(True)
        self._chunk_timer.setInterval(0)
        self._chunk_timer.timeout.connect(self.update_chunks)

        #: Index of the change under the cursor (in the focused pane).
        self.cursor_chunk: int | None = None
        self.action_mode = ActionMode.Replace
        self.chunkmaps = [ChunkMap(self, i) for i in range(n)]
        self.gutters: list[ActionGutter] = []
        self.linkmaps: list[LinkMap] = []

        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.setRowStretch(1, 1)
        col = 0
        for i, (ed, text) in enumerate(zip(self.editors, texts if documents is None else [None] * n)):
            if documents is not None:
                documents[i].setDefaultFont(ed.font())
                ed.setDocument(documents[i])
                ed.refresh_for_document()
            else:
                ed.setPlainText(text)
            if ed.document().blockCount() != len(self.model.lines[i]):
                self._resync_pane(i)
            ed.document().setModified(False)
            ed.document().contentsChange.connect(partial(self._on_contents_change, i))
            ed.document().modificationChanged.connect(self._on_state_changed)
            ed.scrolled.connect(partial(self._sync_vscroll, i))
            ed.scrolled.connect(self.queue_draw)
            ed.cursorPositionChanged.connect(self._update_cursor_chunk)
            ed.cursorPositionChanged.connect(partial(self._update_position, i))
            ed.focused.connect(partial(self._set_focus_pane, i))
            ed.inline_provider = partial(self.inline_segments, i)
            self.headers[i].save_clicked.connect(partial(self._save_pane, i))
            layout.addWidget(self.headers[i], 0, col)
            layout.addWidget(ed, 1, col)
            layout.addWidget(self.statuses[i], 2, col)
            layout.setColumnStretch(col, 1)
            layout.addWidget(self.chunkmaps[i], 1, col + 1)
            col += 2
            if i < n - 1:
                # Meld's order: source->target gutter, link map, then back.
                forward = ActionGutter(self, i, i + 1)
                link = LinkMap(self, i, i + 1)
                backward = ActionGutter(self, i + 1, i)
                for w in (forward, link, backward):
                    layout.addWidget(w, 1, col)
                    col += 1
                self.gutters += [forward, backward]
                self.linkmaps.append(link)
        #: mtime of a file the user chose to keep as it is, per pane: asked again
        #: only when the file changes once more.
        self._kept_mtime: dict[int, int] = {}
        self.changebar = InfoBar("&Reload", "&Ignore", self)
        layout.addWidget(self.changebar, 4, 0, 1, col)
        self.changebar.accepted.connect(self.reload_changed)
        self.changebar.dismissed.connect(self.keep_changed)
        self.detail = DetailPane(n, self)
        self.detail.hide()
        layout.addWidget(self.detail, 5, 0, 1, col)
        self.findbar = FindBar(self)
        layout.addWidget(self.findbar, 3, 0, 1, col)
        self.findbar.find_requested.connect(self._find)
        self.findbar.pattern_edited.connect(lambda: self._find(True, incremental=True))
        self.findbar.closed.connect(lambda: self.editors[self.focus_pane].setFocus())
        self.findbar.replace_requested.connect(self.replace_current)
        self.findbar.replace_all_requested.connect(self.replace_all_matches)
        self._update_labels()
        self._make_actions()
        for i, status in enumerate(self.statuses):
            status.reload_requested.connect(partial(self.reload_with_encoding, i))
            status.save_encoding_requested.connect(partial(self.set_save_encoding, i))
            status.eol_requested.connect(partial(self.set_eol, i))
        if n == 3:
            for ed in self.editors:
                ed.extra_menu_actions = lambda: [self._actions[f"take-{k}"] for k in
                                                 ("left", "left-right", "right-left", "right")] + [self._actions["restore-base"]]
        if auto_merge and n == 3:
            self.set_roles(["Local", "Result", "Remote"])
            # Only the merge result is edited; it differs from any file on disk.
            self.set_read_only([0, 2])
            self.editors[1].document().setModified(True)
        self._remember_conflicts()
        self._remember_baseline()
        self._settled_pairs: dict = {}
        self.update_chunks()
        self.apply_theme()
        if app := QApplication.instance():
            app.installEventFilter(self)
        self._start_watching()

    # -- syntax highlighting ------------------------------------------------

    def syntax_enabled(self) -> bool:
        return self._syntax

    def set_syntax_highlighting(self, enabled: bool) -> None:
        """Highlight each pane by the language of its file name."""
        self._syntax = enabled
        for i, ed in enumerate(self.editors):
            old = self.highlighters[i]
            if old is not None:
                old.setDocument(None)
                old.deleteLater()
                self.highlighters[i] = None
            lexer = syntax.lexer_for(self.paths[i]) if enabled else None
            if lexer is not None:
                dark = theme.is_dark(ed.palette().base().color())
                self.highlighters[i] = syntax.SyntaxHighlighter(ed.document(), lexer, dark)

    # -- basic state --------------------------------------------------------

    @property
    def num_panes(self) -> int:
        return len(self.editors)

    def _set_focus_pane(self, pane: int) -> None:
        self.focus_pane = pane

    def is_modified(self, pane: int | None = None) -> bool:
        if pane is not None:
            return self.editors[pane].document().isModified()
        return any(ed.document().isModified() for ed in self.editors)

    def modified_panes(self) -> list[int]:
        return [i for i in range(self.num_panes) if self.is_modified(i)]

    def _on_state_changed(self) -> None:
        self._update_labels()
        self.state_changed.emit()

    def set_labels(self, labels: list[str | None], title: str | None = None) -> None:
        self.label_overrides = list(labels)
        self.tab_title = title
        self._update_labels()
        self.state_changed.emit()

    def _update_labels(self) -> None:
        for i, label in enumerate(self.labels):
            name = self.paths[i]
            text = self.label_overrides[i] or (os.path.normpath(name) if name else "<unnamed>")
            if self.is_modified(i):
                text += " *"
            label.setText(text)
            label.setToolTip(name or "")
            self.headers[i].save_button.setEnabled(self.is_modified(i))
            role = (self.roles[i] if self.roles else "")
            if i in self._read_only:
                role = f"{role} · read only" if role else "Read only"
            self.headers[i].set_role(role, accent=bool(self.roles) and i == 1)
            lexer = syntax.lexer_for(name)
            self.statuses[i].set_file(
                self.infos[i].encoding,
                self.infos[i].eol,
                lexer.name if lexer else "Plain Text",
                guessed=self.infos[i].guessed,
            )
            self.statuses[i].set_reload_enabled(bool(name) and os.path.exists(name))

    def _save_pane(self, pane: int) -> None:
        if not self.save(pane):
            self.save_as(pane)

    def set_roles(self, roles: list[str] | None) -> None:
        """Name the panes of a merge; shown in the box above each one."""
        self.roles = roles
        self._update_labels()

    def compare_options(self) -> CompareOptions:
        return self.model.options

    def set_compare_options(self, options: CompareOptions) -> None:
        """What counts as a difference (white space, case, blank lines)."""
        if options == self.model.options:
            return
        self.model.set_options(options)
        self.update_chunks()

    def progress_text(self) -> str:
        """"Change 2 of 8 · 1 conflict", for the toolbar."""
        text = self._progress_core()
        note = self.model.options.summary()
        if note:
            text = f"{text} · {note}"
        if self.line_endings_differ():
            text += " · line endings differ"
        return text

    def _progress_core(self) -> str:
        total = self.model.differ.diff_count()
        if total == 0:
            return "No changes"
        cur = self.cursor_chunk
        text = f"Change {cur + 1} of {total}" if cur is not None else f"{total} changes"
        conflicts = self.unresolved_count()
        if conflicts:
            text += f" · {conflicts} unresolved conflict{'s' if conflicts != 1 else ''}"
        return text

    def _update_position(self, pane: int) -> None:
        cur = self.editors[pane].textCursor()
        self.statuses[pane].set_position(cur.blockNumber() + 1, cur.positionInBlock() + 1)

    def set_display_actions(self, actions: list[QAction]) -> None:
        """What the Display button of each pane offers (shared with the menus)."""
        for status in self.statuses:
            status.set_display_actions(actions)

    def update_chunks(self) -> None:
        differ = self.model.differ
        open_conflicts = self.unresolved_changes()
        settled = self.settled_changes()
        for i, ed in enumerate(self.editors):
            indexed = self.model.pane_chunks_indexed(i)
            ed.set_chunks(
                [chunk for _index, chunk in indexed],
                dimmed=[chunk for index, chunk in indexed if index in settled],
            )
            self.chunkmaps[i].set_chunks(indexed, open_conflicts, settled)
        self._settled_pairs = {
            (lm.left, lm.right): {
                c for c in (differ.get_chunk(i, lm.left, lm.right) for i in settled) if c is not None
            }
            for lm in self.linkmaps
        }
        for gutter in self.gutters:
            gutter.set_chunks(
                list(differ.paired_all_single_changes(gutter.source, gutter.target))
            )
        self._index_inline_chunks()
        self._update_cursor_chunk()
        self.queue_draw()

    # -- inline (character-level) highlighting ------------------------------
    #
    # Meld highlights every replace chunk in the background. Here it is done
    # lazily for the chunks on screen only, so the cost of an edit does not
    # grow with the number of changes in the file.

    def _lines_text(self, pane: int, start: int, end: int) -> str:
        """Lines [start, end) like Meld's get_text between line iterators."""
        lines = self.model.lines[pane]
        text = "\n".join(lines[start:end])
        return text + "\n" if start < end and end < len(lines) else text

    def _index_inline_chunks(self) -> None:
        """Replace chunks per (middle, other) pair, sorted for bisecting.

        Chunks are monotonic in both panes, so one sort order serves both.
        """
        self._inline_chunks: dict[int, list] = {}
        self._inline_starts: dict[int, tuple[list[int], list[int]]] = {}
        self._inline_done: dict = {}
        for other in (0,) if self.num_panes == 2 else (0, 2):
            chunks = [
                c
                for c in self.model.differ.paired_all_single_changes(1, other)
                if c.tag == "replace"
            ]
            self._inline_chunks[other] = chunks
            self._inline_starts[other] = (
                [c.start_a for c in chunks],
                [c.start_b for c in chunks],
            )

    def _chunk_segments(self, other: int, chunk) -> dict[int, dict[int, list]]:
        """``{pane: {line: [(col_lo, col_hi)]}}`` for one replace chunk."""
        key = (other, chunk)
        done = self._inline_done.get(key)
        if done is not None:
            return done
        texts = (
            self._lines_text(1, chunk.start_a, chunk.end_a),
            self._lines_text(other, chunk.start_b, chunk.end_b),
        )
        ranges = inline_ranges(*texts)
        result: dict[int, dict[int, list]] = {1: {}, other: {}}
        for pane, first, text, rs in (
            (1, chunk.start_a, texts[0], ranges[0]),
            (other, chunk.start_b, texts[1], ranges[1]),
        ):
            lines = self.model.lines[pane]
            for k, lo, hi in to_segments(text, rs):
                line = first + k
                result[pane].setdefault(line, []).append(
                    (utf16_col(lines[line], lo), utf16_col(lines[line], hi))
                )
        self._inline_done[key] = result
        return result

    def inline_segments(self, pane: int, first: int, last: int) -> dict[int, list]:
        """Highlight columns for lines ``first..last`` of ``pane``."""
        out: dict[int, list] = {}
        for other, chunks in self._inline_chunks.items():
            if pane not in (1, other):
                continue
            starts = self._inline_starts[other][0 if pane == 1 else 1]
            i = max(bisect_right(starts, first) - 1, 0)
            while i < len(chunks) and starts[i] <= last:
                chunk = chunks[i]
                end = chunk.end_a if pane == 1 else chunk.end_b
                if end > first:
                    out.update(self._chunk_segments(other, chunk)[pane])
                i += 1
        return out

    def queue_draw(self, *_ignored) -> None:
        """Repaint everything that depends on scroll position or chunks."""
        for w in (*self.gutters, *self.linkmaps, *self.chunkmaps):
            w.update()

    # -- current chunk and action mode --------------------------------------

    def _update_cursor_chunk(self) -> None:
        pane = self.focus_pane
        self.cursor_chunk = self.model.locate(pane, self.cursor_line(pane))[0]
        for i, ed in enumerate(self.editors):
            ed.set_current_chunk(self.model.pane_chunk(self.cursor_chunk, i))
        self.queue_draw()
        if hasattr(self, "_actions"):
            self._update_take_actions()
        self._update_detail()
        self.progress_changed.emit()

    def patch_text(self, context: int = 3, style: str = "unified") -> str | None:
        """The first pane turned into the second, as a unified diff (edits included).
        None for a three-way comparison; "" when the two are the same."""
        if self.num_panes != 2:
            return None
        from qmeld import patch

        names = [os.path.basename(p) if p else f"pane{i + 1}" for i, p in enumerate(self.paths)]
        return patch.unified(self.editors[0].text(), self.editors[1].text(), names[0], names[1], context, style=style)

    def report_html(self, only_differences: bool = False) -> str:
        """The comparison as it is now (edits included) as an HTML page."""
        from qmeld import report

        names = [
            self.label_overrides[i] or self.paths[i] or "<unnamed>" for i in range(self.num_panes)
        ]
        return report.file_report(
            [ed.text() for ed in self.editors],
            names,
            options=self.model.options,
            only_differences=only_differences,
            roles=self.roles,
        )

    def apply_theme(self) -> None:
        """Background, text and diff colours of the chosen theme."""
        for ed in self.editors:
            theme.apply_to(ed)
        theme.apply_to(self.detail)
        for box in self.detail.boxes:
            theme.apply_to(box)
        self.detail._shown = None
        self._update_detail()
        if self._syntax:
            self.set_syntax_highlighting(True)  # the style may depend on the theme
        for ed in self.editors:
            ed.viewport().update()
        self.queue_draw()

    # -- detail pane ----------------------------------------------------------

    def set_detail_pane(self, show: bool) -> None:
        self.detail.setVisible(show)
        if show:
            self._update_detail()

    def detail_pane_shown(self) -> bool:
        return not self.detail.isHidden()

    def _update_detail(self) -> None:
        if self.detail.isHidden():
            return
        index = self.cursor_chunk
        if index is None:
            self.detail.clear()
            return
        conflict = index in self.model.differ.conflicts
        captions, texts, tags = [], [], []
        for i in range(self.num_panes):
            chunk = self.model.pane_chunk(index, i)
            lines_of = i
            if chunk is None and self.num_panes == 3:
                # This side did not change here: it reads as the middle does
                chunk, lines_of = self.model.pane_chunk(index, 1), 1
            if chunk is None:
                text, tag = None, None
            else:
                lines = self.model.lines[lines_of][chunk.start_a:chunk.end_a]
                if len(lines) > MAX_LINES:
                    lines = lines[:MAX_LINES] + [f"… {len(lines) - MAX_LINES} more lines"]
                text = "\n".join(lines) if lines else None
                tag = None if lines_of != i else ("conflict" if conflict else chunk.tag)
            name = self.roles[i] if self.roles else os.path.basename(self.paths[i] or "") or f"Pane {i + 1}"
            captions.append(name)
            texts.append(text)
            tags.append(tag)
        self.detail.set_change(captions, texts, tags, self.editors[0].font())

    def current_chunk_for(self, from_pane: int, to_pane: int):
        """The cursor's change, as seen from ``from_pane`` towards ``to_pane``."""
        if self.cursor_chunk is None:
            return None
        return self.model.differ.get_chunk(self.cursor_chunk, from_pane, to_pane)

    def _set_keymask(self, modifiers) -> None:
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            mode = ActionMode.Delete
        elif modifiers & Qt.KeyboardModifier.ControlModifier:
            mode = ActionMode.Insert
        else:
            mode = ActionMode.Replace
        if mode != self.action_mode:
            self.action_mode = mode
            for gutter in self.gutters:
                gutter.update()

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            key = event.key()
            if key in (Qt.Key.Key_Shift, Qt.Key.Key_Control):
                mods = event.modifiers()
                if kind == QEvent.Type.KeyRelease:
                    # The released key's own modifier is still set on release.
                    mods &= ~(
                        Qt.KeyboardModifier.ShiftModifier
                        if key == Qt.Key.Key_Shift
                        else Qt.KeyboardModifier.ControlModifier
                    )
                self._set_keymask(mods)
        elif kind == QEvent.Type.WindowDeactivate:
            self._set_keymask(Qt.KeyboardModifier.NoModifier)
        return False

    # -- keeping the model in step with the editors -------------------------

    def _resync_pane(self, pane: int) -> None:
        """Rebuild a pane's lines from its blocks and re-diff everything."""
        self.resync_count += 1
        self.model.lines[pane] = block_lines(self.editors[pane])
        self.model.refresh()

    def _on_contents_change(self, pane: int, pos: int, removed: int, added: int):
        doc = self.editors[pane].document()
        old = self.model.lines[pane]
        first = doc.findBlock(pos).blockNumber()
        end = min(pos + added, doc.characterCount() - 1)
        last = doc.findBlock(end).blockNumber()
        touched = last - first + 1
        old_count = touched - (doc.blockCount() - len(old))
        if old_count < 1 or first + old_count > len(old):
            self._resync_pane(pane)
        else:
            new_lines = [doc.findBlockByNumber(i).text() for i in range(first, last + 1)]
            self.model.apply_edit(pane, first, old_count, new_lines)
        self._chunk_timer.start()

    def flush(self) -> None:
        """Apply any pending repaint of chunk colours now."""
        self._chunk_timer.stop()
        self.update_chunks()

    # -- scrolling ----------------------------------------------------------

    def _sync_vscroll(self, master: int, _value: int = 0) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            self._do_sync(master)
        finally:
            self._syncing = False

    def _do_sync(self, master: int) -> None:
        # Positions are in lines, fractional: the panes scroll by pixels.
        ed = self.editors[master]
        lh = ed.line_height()
        page = ed.visible_lines()
        value = ed.line_position()
        upper = ed.pixel_maximum() / lh + page
        syncpoint = calc_syncpoint(value, 0, upper, page)
        target = value + page * syncpoint
        master_len = ed.document().blockCount()

        for i in SCROLLBAR_INFLUENCE[master][: self.num_panes - 1]:
            other = self.editors[i]
            other_len = other.document().blockCount()
            other_line = map_line(
                self.model.differ.pair_changes(master, i), target, master_len, other_len
            )
            opage = other.visible_lines()
            val = other_line - opage * syncpoint
            other.stop_scrolling()
            other.scroll_to_pixel(val * other.line_height())
            if i == 1:
                # The middle pane becomes the reference for the remaining one.
                master, target = 1, other_line

    # -- navigation ---------------------------------------------------------

    def cursor_line(self, pane: int) -> int:
        return self.editors[pane].textCursor().blockNumber()

    def go_to_chunk(self, index: int | None, pane: int | None = None) -> None:
        if index is None:
            return
        pane = self.focus_pane if pane is None else pane
        line = self.model.chunk_start(index, pane)
        if line is None:
            for other in range(self.num_panes):
                line = self.model.chunk_start(index, other)
                if line is not None:
                    pane = other
                    break
        if line is None:
            return
        ed = self.editors[pane]
        block = ed.document().findBlockByNumber(min(line, ed.document().blockCount() - 1))
        cur = ed.textCursor()
        cur.setPosition(block.position())
        ed.setTextCursor(cur)
        ed.centerCursor()
        ed.setFocus()

    def next_diff(self) -> None:
        pane = self.focus_pane
        _cur, _prev, nxt = self.model.locate(pane, self.cursor_line(pane))
        self.go_to_chunk(nxt, pane)

    def prev_diff(self) -> None:
        pane = self.focus_pane
        _cur, prev, _nxt = self.model.locate(pane, self.cursor_line(pane))
        self.go_to_chunk(prev, pane)

    def _conflict_target(self, forward: bool) -> int | None:
        conflicts = self.model.differ.conflicts
        pane = self.focus_pane
        cur, prev, nxt = self.model.locate(pane, self.cursor_line(pane))
        if forward:
            ref = cur + 1 if cur is not None else nxt
            return next((c for c in conflicts if ref is not None and c >= ref), None)
        ref = cur - 1 if cur is not None else prev
        return next((c for c in reversed(conflicts) if ref is not None and c <= ref), None)

    def next_conflict(self) -> None:
        self.go_to_chunk(self._conflict_target(True), self.focus_pane)

    def prev_conflict(self) -> None:
        self.go_to_chunk(self._conflict_target(False), self.focus_pane)

    def next_pane(self, step: int = 1) -> None:
        self.editors[(self.focus_pane + step) % self.num_panes].setFocus()

    # -- chunk actions (ported from Meld's FileDiff) ------------------------

    def _action_chunk(self, src: int, dst: int):
        if not (0 <= src < self.num_panes and 0 <= dst < self.num_panes):
            return None
        idx = self.model.locate(self.focus_pane, self.cursor_line(self.focus_pane))[0]
        if idx is None:
            return None
        return self.model.differ.get_chunk(idx, src, dst)

    def _action_panes(self, direction: int, reverse: bool = False):
        src = self.focus_pane
        dst = src + direction
        return (dst, src) if reverse else (src, dst)

    def _run_replace(self, src: int, dst: int) -> None:
        chunk = self._action_chunk(src, dst)
        if chunk is not None:
            self.replace_chunk(src, dst, chunk)

    def _run_copy(self, direction: int, copy_up: bool) -> None:
        src, dst = self._action_panes(direction)
        chunk = self._action_chunk(src, dst)
        if chunk is not None:
            self.copy_chunk(src, dst, chunk, copy_up)

    def push_left(self) -> None:
        src, dst = (1, 0) if self.num_panes == 2 else self._action_panes(PANE_LEFT)
        self._run_replace(src, dst)

    def push_right(self) -> None:
        src, dst = (0, 1) if self.num_panes == 2 else self._action_panes(PANE_RIGHT)
        self._run_replace(src, dst)

    def pull_left(self) -> None:
        self._run_replace(*self._action_panes(PANE_LEFT, reverse=True))

    def pull_right(self) -> None:
        self._run_replace(*self._action_panes(PANE_RIGHT, reverse=True))

    def delete_change(self) -> None:
        pane = self.focus_pane
        idx = self.model.locate(pane, self.cursor_line(pane))[0]
        if idx is None:
            return
        chunk = self.model.differ.get_chunk(idx, pane)
        if chunk is not None:
            self.delete_chunk(pane, chunk)

    @staticmethod
    def _insert_at_line(cursor: QTextCursor, ed: DiffEditor, line: int, text: str):
        """Meld's insert_at_line: past the last line, add a linebreak first."""
        if line >= ed.document().blockCount():
            text = "\n" + text
        cursor.setPosition(ed.line_pos(line))
        cursor.insertText(text)

    def _place_cursor(self, ed: DiffEditor, line: int) -> None:
        cur = ed.textCursor()
        cur.setPosition(ed.line_pos(line))
        ed.setTextCursor(cur)

    def set_read_only(self, panes) -> None:
        """Make panes uneditable (repository copies): typing and chunk actions."""
        panes = set(panes)
        self._read_only = panes
        for i, ed in enumerate(self.editors):
            ed.setReadOnly(i in panes)
        self._update_labels()

    def replace_chunk(self, src: int, dst: int, chunk) -> None:
        if self.editors[dst].isReadOnly():
            return
        s, d = self.editors[src], self.editors[dst]
        t0 = s.line_text(chunk.start_a, chunk.end_a)
        cur = QTextCursor(d.document())
        cur.beginEditBlock()
        cur.setPosition(d.line_pos(chunk.start_b))
        cur.setPosition(d.line_pos(chunk.end_b), QTextCursor.MoveMode.KeepAnchor)
        cur.removeSelectedText()
        self._insert_at_line(cur, d, chunk.start_b, t0)
        cur.endEditBlock()
        self._place_cursor(d, chunk.start_b)

    def copy_chunk(self, src: int, dst: int, chunk, copy_up: bool) -> None:
        if self.editors[dst].isReadOnly():
            return
        s, d = self.editors[src], self.editors[dst]
        t0 = s.line_text(chunk.start_a, chunk.end_a)
        cur = QTextCursor(d.document())
        cur.beginEditBlock()
        if copy_up:
            if (
                chunk.end_a >= s.document().blockCount()
                and chunk.start_b < d.document().blockCount()
            ):
                t0 += "\n"
            self._insert_at_line(cur, d, chunk.start_b, t0)
        else:
            self._insert_at_line(cur, d, chunk.end_b, t0)
        cur.endEditBlock()

    # -- taking a change into the result, whichever pane has the cursor ---------

    TAKE_KINDS = ("left", "right", "left-right", "right-left")

    def _side_chunks(self):
        """The left and right versions of the change under the cursor, as chunks
        against the result (None where that side did not change it)."""
        differ = self.model.differ
        i = self.cursor_chunk
        return differ.get_chunk(i, 0, 1), differ.get_chunk(i, 2, 1)

    def can_take(self, kind: str) -> bool:
        """Whether ``take`` would do something for the change under the cursor."""
        if self.num_panes != 3 or self.cursor_chunk is None or self.editors[1].isReadOnly():
            return False
        left, right = self._side_chunks()
        if kind == "left":
            return left is not None
        if kind == "right":
            return right is not None
        # Both only when the two sides changed the same lines of the result
        return (
            left is not None
            and right is not None
            and (left.start_b, left.end_b) == (right.start_b, right.end_b)
        )

    def _replace_result_lines(self, start: int, end: int, lines: list[str]) -> None:
        """Replace lines [start, end) of the result with ``lines`` (one edit)."""
        ed = self.editors[1]
        doc = ed.document()
        count = doc.blockCount()
        cur = QTextCursor(doc)
        cur.beginEditBlock()
        if start == end:
            if lines:
                if start >= count:
                    cur.setPosition(doc.characterCount() - 1)
                    cur.insertText("\n" + "\n".join(lines))
                else:
                    cur.setPosition(ed.line_pos(start))
                    cur.insertText("\n".join(lines) + "\n")
        elif lines:
            last = doc.findBlockByNumber(end - 1)
            cur.setPosition(ed.line_pos(start))
            cur.setPosition(last.position() + last.length() - 1, QTextCursor.MoveMode.KeepAnchor)
            cur.insertText("\n".join(lines))
        else:
            if end < count:
                first, stop = ed.line_pos(start), ed.line_pos(end)
            else:  # the last lines have no newline of their own: take the one before
                first, stop = max(ed.line_pos(start) - 1, 0), doc.characterCount() - 1
            cur.setPosition(first)
            cur.setPosition(stop, QTextCursor.MoveMode.KeepAnchor)
            cur.removeSelectedText()
        cur.endEditBlock()

    def take(self, kind: str) -> bool:
        """Put the left side, the right side, or both (in the given order) into the
        result in place of the change under the cursor; one undo step.

        Unlike the push and pull actions these do not depend on which pane has
        the cursor. When both sides made the very same change it is kept once.
        """
        if kind not in self.TAKE_KINDS or not self.can_take(kind):
            return False
        left, right = self._side_chunks()
        lines = self.model.lines
        from_left = lines[0][left.start_a : left.end_a] if left else None
        from_right = lines[2][right.start_a : right.end_a] if right else None
        if kind == "left":
            new, ref = from_left, left
        elif kind == "right":
            new, ref = from_right, right
        else:
            pieces = [from_left, from_right] if kind == "left-right" else [from_right, from_left]
            new = pieces[0] + ([] if pieces[0] == pieces[1] else pieces[1])
            ref = left
        self._replace_result_lines(ref.start_b, ref.end_b, list(new))
        self._place_cursor(self.editors[1], ref.start_b)
        return True

    def take_all_conflicts(self, kind: str) -> int:
        """Take the left or the right side for every conflict still open; one undo
        step. Returns how many were settled."""
        if kind not in ("left", "right") or self.num_panes != 3 or self.editors[1].isReadOnly():
            return 0
        differ, lines = self.model.differ, self.model.lines
        pane = 0 if kind == "left" else 2
        todo = []
        for index in self.open_conflicts():
            side = differ.get_chunk(index, pane, 1)
            if side is None:
                continue
            todo.append((side.start_b, side.end_b, list(lines[pane][side.start_a : side.end_a])))
        if not todo:
            return 0
        doc = self.editors[1].document()
        cur = QTextCursor(doc)
        cur.beginEditBlock()
        for start, end, new in sorted(todo, reverse=True):  # bottom first: line numbers above stay valid
            self._replace_result_lines(start, end, new)
        cur.endEditBlock()
        return len(todo)

    def _result_edits(self):
        """How the result differs from what it held when the comparison opened:
        (original start, end, current start, end) for each differing stretch."""
        import difflib

        matcher = difflib.SequenceMatcher(None, self._original_result, self.model.lines[1], autojunk=False)
        return [(i1, i2, j1, j2) for tag, i1, i2, j1, j2 in matcher.get_opcodes() if tag != "equal"]

    def restore_base(self) -> bool:
        """Put back what the result held at the change under the cursor when the
        comparison opened (the base), undoing any take or hand edit there."""
        if self.num_panes != 3 or self.cursor_chunk is None or self.editors[1].isReadOnly():
            return False
        chunk = self.model.pane_chunk(self.cursor_chunk, 1)
        if chunk is None:
            return False
        s, e = chunk.start_a, chunk.end_a
        hits = [
            edit for edit in self._result_edits()
            if (edit[2] < e and edit[3] > s) or (edit[2] == edit[3] and s <= edit[2] <= e)
        ]
        if not hits:
            return False
        i1, i2 = min(h[0] for h in hits), max(h[1] for h in hits)
        j1, j2 = min(h[2] for h in hits), max(h[3] for h in hits)
        self._replace_result_lines(j1, j2, list(self._original_result[i1:i2]))
        self._place_cursor(self.editors[1], j1)
        return True

    def _update_take_actions(self) -> None:
        for kind in self.TAKE_KINDS:
            self._actions[f"take-{kind}"].setEnabled(self.can_take(kind))
        self._actions["restore-base"].setEnabled(
            self.num_panes == 3 and self.cursor_chunk is not None and not self.editors[1].isReadOnly()
        )

    def delete_chunk(self, src: int, chunk) -> None:
        ed = self.editors[src]
        if ed.isReadOnly():
            return
        start = ed.line_pos(chunk.start_a)
        if chunk.end_a >= ed.document().blockCount():
            # At the end of the buffer remove the previous newline instead,
            # because the last line has none.
            start = max(start - 1, 0)
        cur = QTextCursor(ed.document())
        cur.setPosition(start)
        cur.setPosition(ed.line_pos(chunk.end_a), QTextCursor.MoveMode.KeepAnchor)
        cur.removeSelectedText()

    def _replace_text(self, pane: int, text: str) -> None:
        """Replace a pane's whole text as one undoable edit."""
        ed = self.editors[pane]
        if ed.isReadOnly():
            return
        self._syncing = True
        try:
            cur = QTextCursor(ed.document())
            cur.beginEditBlock()
            cur.select(QTextCursor.SelectionType.Document)
            cur.insertText(text)
            cur.endEditBlock()
        finally:
            self._syncing = False
        self._sync_vscroll(0)

    def merge_all_changes(self) -> None:
        if self.num_panes == 3:
            self._replace_text(1, self.model.merge_all())

    def pull_all_changes(self, direction: int) -> None:
        src, dst = self._action_panes(direction, reverse=True)
        if 0 <= src < self.num_panes and 0 <= dst < self.num_panes:
            self._replace_text(dst, self.model.merge_pair(src, dst))

    # -- encodings and line endings -----------------------------------------

    def reload_with_encoding(self, pane: int, codec: str | None) -> bool:
        """Read the pane's file again as ``codec`` (when the guess was wrong), or
        with the encoding detected anew when ``codec`` is None."""
        path = self.paths[pane]
        if not path or not os.path.exists(path):
            self.report_error("Cannot reload", "This pane has no file on disk to read again.")
            return False
        if self.is_modified(pane) and not self.confirm_discard_edits(pane):
            return False
        try:
            with open(path, "rb") as f:
                data = f.read()
                mtime = os.fstat(f.fileno()).st_mtime_ns
            text, info = decode(data) if codec is None else decode_as(data, codec)
        except (UnicodeDecodeError, LookupError):
            self.report_error(
                "Cannot reload", f"{os.path.basename(path)} cannot be read as {encoding_name(codec or 'utf-8')}."
            )
            return False
        except OSError as err:
            self.report_error("Cannot reload", f"{path}\n\n{err.strerror or err}")
            return False
        info.mtime_ns = mtime
        ed = self.editors[pane]
        read_only = ed.isReadOnly()
        ed.setReadOnly(False)
        self._replace_text(pane, text)
        ed.setReadOnly(read_only)
        ed.document().clearUndoRedoStacks()
        ed.document().setModified(False)
        self.infos[pane] = info
        if self.num_panes == 3 and not self.is_modified(1):
            # what was open and what counts as settled are measured from the text
            self._remember_conflicts()
            self._remember_baseline()
        self.update_chunks()
        self._update_labels()
        self.progress_changed.emit()
        self.state_changed.emit()
        return True

    # -- files changed by another program ------------------------------------

    #: Editors save in several writes, so wait for the dust to settle.
    WATCH_DELAY_MS = 300

    def _start_watching(self) -> None:
        self._watcher = QFileSystemWatcher(self)
        self._watch_timer = QTimer(self)
        self._watch_timer.setSingleShot(True)
        self._watch_timer.setInterval(self.WATCH_DELAY_MS)
        self._watch_timer.timeout.connect(self._disk_settled)
        self._watcher.fileChanged.connect(lambda _p: self._watch_timer.start())
        self._watcher.directoryChanged.connect(lambda _p: self._watch_timer.start())
        self._sync_watched()

    def _sync_watched(self) -> None:
        """Watch each pane's file, and its folder too: many editors save by
        writing a new file and renaming it over the old one, which ends the
        watch on the file itself."""
        wanted = set()
        for path in self.paths:
            if path and os.path.exists(path):
                wanted.add(os.path.abspath(path))
                wanted.add(os.path.dirname(os.path.abspath(path)))
        have = set(self._watcher.files()) | set(self._watcher.directories())
        gone = [p for p in have - wanted]
        if gone:
            self._watcher.removePaths(gone)
        new = [p for p in wanted - have]
        if new:
            self._watcher.addPaths(new)

    def _disk_settled(self) -> None:
        """A watched file changed and stayed quiet: reload the panes nobody has
        edited, and ask about the others."""
        self._sync_watched()
        for pane in self.changed_panes():
            if not self.is_modified(pane):
                self.reload_with_encoding(pane, None)
        self.check_external_changes()

    def changed_panes(self) -> list[int]:
        """Panes whose file was modified on disk since it was read and that the
        user has not already said to leave alone."""
        found = []
        for i, path in enumerate(self.paths):
            if not path or not changed_on_disk(path, self.infos[i]):
                continue
            if self._kept_mtime.get(i) == disk_mtime(path):
                continue
            found.append(i)
        return found

    def check_external_changes(self) -> list[int]:
        """Show the notice if a file was changed by another program (called when
        the window is activated or the tab is shown). Returns the panes."""
        panes = self.changed_panes()
        if not panes:
            self.changebar.hide()
        else:
            names = ", ".join(os.path.basename(self.paths[i]) for i in panes)
            edited = any(self.is_modified(i) for i in panes)
            text = (f"{names} was changed by another program." if len(panes) == 1
                    else f"{names}: these files were changed by another program.")
            if edited:
                text += " Reloading replaces your unsaved changes."
            self.changebar.show_message(text)
        return panes

    def reload_changed(self) -> None:
        for i in self.changed_panes():
            self.reload_with_encoding(i, None)
        self.check_external_changes()

    def keep_changed(self) -> None:
        for i in self.changed_panes():
            self._kept_mtime[i] = disk_mtime(self.paths[i])
        self.changebar.hide()

    def confirm_discard_edits(self, pane: int) -> bool:
        box = QMessageBox(
            QMessageBox.Icon.Warning,
            "Discard changes?",
            "Reading the file again replaces the changes made in this pane.",
            parent=self,
        )
        ok = box.addButton("&Discard Changes", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        return box.clickedButton() is ok

    def set_save_encoding(self, pane: int, codec: str) -> bool:
        """Write the pane with another encoding the next time it is saved."""
        text = self.editors[pane].text()
        try:
            text.encode(codec)
        except UnicodeEncodeError as err:
            self.report_error(
                "Cannot change the encoding",
                f"{encoding_name(codec)} cannot store “{err.object[err.start:err.end]}”. Nothing was changed.",
            )
            return False
        except LookupError:
            return False
        info = self.infos[pane]
        if info.encoding.replace("_", "-") != codec.replace("_", "-"):
            info.encoding, info.guessed = codec, False
            self.editors[pane].document().setModified(True)
        self._update_labels()
        self.state_changed.emit()
        return True

    def set_eol(self, pane: int, eol: str) -> None:
        """Write the pane with these line endings the next time it is saved."""
        info = self.infos[pane]
        if info.eol != eol:
            info.eol = eol
            self.editors[pane].document().setModified(True)
        self._update_labels()
        self.progress_changed.emit()
        self.state_changed.emit()

    def line_endings_differ(self) -> bool:
        """Whether files of the comparison use different line endings (the text
        is compared with them removed, so this is not a difference otherwise)."""
        eols = {self.infos[i].eol for i in range(self.num_panes) if self.infos[i].mtime_ns is not None}
        return len(eols) > 1

    # -- saving -------------------------------------------------------------

    def set_merge_output(self, path: str, info: FileInfo | None = None) -> None:
        """Make the middle pane save to ``path`` (Meld's ``--output``)."""
        assert self.num_panes >= 2
        self.paths[1] = path
        self.merge_target = path if self.num_panes == 3 else None
        self._sync_watched()
        if info is not None:
            self.infos[1] = info
        if self.num_panes == 3 and self.roles is None:
            self.set_roles(["Local", "Result", "Remote"])
        self._update_labels()
        self.state_changed.emit()

    def _conflict_text(self, index: int) -> tuple[str, ...] | None:
        chunk = self.model.pane_chunk(index, 1)
        if chunk is None:
            return None
        return tuple(self.model.lines[1][chunk.start_a : chunk.end_a])

    def change_signature(self, index: int):
        """What each pane holds at change ``index``: its lines there, or None
        where the pane agrees with the middle one."""
        out = []
        for pane in range(self.num_panes):
            chunk = self.model.differ.get_chunk(index, pane)
            out.append(None if chunk is None else tuple(self.model.lines[pane][chunk.start_a : chunk.end_a]))
        return tuple(out)

    def _remember_baseline(self) -> None:
        """The changes as the comparison opened. Whatever differs from them later
        has been dealt with (taken from a side, or edited by hand)."""
        self._baseline: set = set()
        self._original_result = list(self.model.lines[1]) if self.num_panes == 3 else []
        self._baseline_options = self.model.options
        if self.num_panes == 3:
            differ = self.model.differ
            self._baseline = {self.change_signature(i) for i in range(differ.diff_count())}

    def settled_changes(self) -> set[int]:
        """Numbers of the changes of a three-way merge that are no longer open:
        taken from a side or edited since the comparison opened. They are drawn
        faded so only what is left to decide keeps its colour."""
        if self.num_panes != 3 or self.model.options != self._baseline_options:
            return set()
        open_now = self.unresolved_changes()
        return {
            i
            for i in range(self.model.differ.diff_count())
            if i not in open_now and self.change_signature(i) not in self._baseline
        }

    def is_settled(self, left: int, right: int, chunk) -> bool:
        return chunk in self._settled_pairs.get((left, right), ())

    def _remember_conflicts(self) -> None:
        """Note what the result held where the two sides conflicted at the start.

        Meld calls a change a conflict whenever both sides differ from the
        result, which stays true after the user has settled it by hand, so the
        engine alone cannot say what is still open.
        """
        self._open_conflicts: set[tuple[str, ...]] = set()
        if self.num_panes == 3 and not self.model.auto_merge:
            for index in self.model.differ.conflicts:
                text = self._conflict_text(index)
                if text is not None:
                    self._open_conflicts.add(text)

    def unresolved_count(self) -> int:
        """Conflicts the result has not settled yet: those whose text in the
        result is still what it was when the comparison opened, plus lines an
        automatic merge marked ``(??)``. Zero for anything but a three-way merge."""
        if self.num_panes != 3:
            return 0
        marked = sum(1 for line in self.model.lines[1] if line.startswith("(??)"))
        return len(self.open_conflicts()) + marked

    def unresolved_changes(self) -> set[int]:
        """Numbers of the changes still open: unsettled conflicts, and changes
        that hold a line an automatic merge marked ``(??)``."""
        if self.num_panes != 3:
            return set()
        out = self.open_conflicts()
        lines = self.model.lines[1]
        marked = [n for n, line in enumerate(lines) if line.startswith("(??)")]
        if marked:
            for index, chunk in self.model.pane_chunks_indexed(1):
                if any(chunk.start_a <= n < max(chunk.end_a, chunk.start_a + 1) for n in marked):
                    out.add(index)
        return out

    def open_conflicts(self) -> set[int]:
        """Numbers of the conflicting changes the result has not settled."""
        if self.num_panes != 3:
            return set()
        return {
            index
            for index in self.model.differ.conflicts
            if self._conflict_text(index) in self._open_conflicts
        }

    def merge_saved(self) -> bool:
        """Whether the merge result (middle pane of a 3-way) was ever saved."""
        return self.num_panes == 3 and 1 in self.saved_panes

    def save(self, pane: int, path: str | None = None) -> bool:
        """Write a pane to disk. Returns False if it has no path."""
        path = path or self.paths[pane]
        if not path:
            return False
        ed = self.editors[pane]
        info = self.infos[pane]
        if path == self.paths[pane] and changed_on_disk(path, info) and not self.confirm_overwrite(path):
            return False
        try:
            save_file(path, ed.text(), info)
        except UnicodeEncodeError as err:
            self.report_error(
                "Cannot save",
                f"{os.path.basename(path)} is encoded as {info.encoding}, which cannot store "
                f"“{err.object[err.start:err.end]}”. Nothing was written.",
            )
            return False
        except OSError as err:
            self.report_error("Cannot save", f"{path}\n\n{err.strerror or err}")
            return False
        renamed = path != self.paths[pane]
        self.paths[pane] = path
        self._sync_watched()
        if pane != 1 or self.num_panes != 3 or self.merge_target in (None, path):
            self.saved_panes.add(pane)
        if pane == 1 and self.num_panes == 3:
            self.saved_unresolved = self.unresolved_count()
        ed.document().setModified(False)
        self._update_labels()
        self.check_external_changes()
        self.state_changed.emit()
        if renamed and self._syntax:
            self.set_syntax_highlighting(True)
        self.saved.emit(pane)
        return True

    def confirm_overwrite(self, path: str) -> bool:
        """The file changed on disk since it was read: overwrite it anyway?"""
        box = QMessageBox(
            QMessageBox.Icon.Warning,
            "File changed on disk",
            f"{path} was modified by another program after it was opened.\n"
            "Saving now replaces those changes.",
            parent=self,
        )
        ok = box.addButton("&Overwrite", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        return box.clickedButton() is ok

    def report_error(self, title: str, text: str) -> None:
        QMessageBox.critical(self, title, text)

    def save_as(self, pane: int) -> bool:
        """Ask for a file name and write the pane there."""
        start = self.paths[pane] or ""
        path, _filter = QFileDialog.getSaveFileName(self, "Save as", start)
        return bool(path) and self.save(pane, path)

    def save_all(self) -> bool:
        return all(self.save(i) for i in self.modified_panes())

    # -- find, go to line, line numbers -------------------------------------

    def open_find(self, replace: bool = False) -> None:
        sel = self.editors[self.focus_pane].textCursor().selectedText()
        initial = sel if sel and PARAGRAPH_SEP not in sel and len(sel) < 100 else ""
        self.findbar.set_replace_enabled(not self.editors[self.focus_pane].isReadOnly())
        self.findbar.open_bar(initial, replace=replace)

    def open_replace(self) -> None:
        self.open_find(replace=True)

    def _replace_args(self) -> tuple[str, str, dict] | None:
        bar = self.findbar
        ed = self.editors[self.focus_pane]
        if not bar.pattern():
            return None
        if ed.isReadOnly():
            bar.set_status("This pane is read only", error=True)
            return None
        return bar.pattern(), bar.replace_text(), bar.options()

    def replace_current(self) -> None:
        """Replace the selected match and move on to the next one. With no match
        selected, it only finds the next."""
        args = self._replace_args()
        if args is None:
            return
        ed = self.editors[self.focus_pane]
        try:
            replaced = ed.replace_selection(args[0], args[1], **args[2])
        except ValueError as e:
            self.findbar.set_status(f"Invalid regex: {e}", error=True)
            return
        self._find(True)
        if replaced and self.findbar.status.text() == "Not found":
            self.findbar.set_status("Replaced; no more matches")

    def replace_all_matches(self) -> int:
        args = self._replace_args()
        if args is None:
            return 0
        ed = self.editors[self.focus_pane]
        try:
            count = ed.replace_all(args[0], args[1], **args[2])
        except ValueError as e:
            self.findbar.set_status(f"Invalid regex: {e}", error=True)
            return 0
        self.findbar.set_status(
            f"Replaced {count} match{'es' if count != 1 else ''}" if count else "Not found",
            error=not count,
        )
        return count

    def _find(self, forward: bool = True, incremental: bool = False) -> None:
        pattern = self.findbar.pattern()
        if not pattern:
            self.findbar.set_status("")
            return
        try:
            found, wrapped = self.editors[self.focus_pane].find_text(
                pattern,
                forward=forward,
                from_selection_start=incremental,
                **self.findbar.options(),
            )
        except ValueError as e:
            self.findbar.set_status(f"Invalid regex: {e}", error=True)
            return
        if not found:
            self.findbar.set_status("Not found", error=True)
        else:
            self.findbar.set_status("Wrapped around" if wrapped else "")

    def find_next(self) -> None:
        if self.findbar.pattern():
            self._find(True)
        else:
            self.open_find()

    def find_previous(self) -> None:
        if self.findbar.pattern():
            self._find(False)
        else:
            self.open_find()

    def goto_line(self, pane: int, line: int) -> None:
        """Move the cursor to 1-based ``line`` of ``pane`` and show it."""
        ed = self.editors[pane]
        count = ed.document().blockCount()
        block = ed.document().findBlockByNumber(min(max(line, 1), count) - 1)
        cur = ed.textCursor()
        cur.setPosition(block.position())
        ed.setTextCursor(cur)
        ed.centerCursor()
        ed.setFocus()

    def ask_goto_line(self) -> None:
        pane = self.focus_pane
        count = self.editors[pane].document().blockCount()
        line, ok = QInputDialog.getInt(
            self, "Go to line", "Line number:", self.cursor_line(pane) + 1, 1, count
        )
        if ok:
            self.goto_line(pane, line)

    def apply_editor_prefs(self, prefs) -> None:
        for ed in self.editors:
            ed.apply_prefs(prefs)
        self.queue_draw()

    def set_line_numbers(self, show: bool) -> None:
        for ed in self.editors:
            ed.set_line_numbers(show)
        self.queue_draw()

    def set_show_whitespace(self, show: bool) -> None:
        for ed in self.editors:
            ed.set_show_whitespace(show)

    def whitespace_shown(self) -> bool:
        return self.editors[0].whitespace_shown()

    def line_numbers_shown(self) -> bool:
        return self.editors[0].line_numbers_shown()

    # -- actions (the bindings from Meld's accelerators.py) -----------------
    #
    # Each command is one QAction, so a menu can reuse it without the
    # shortcut becoming ambiguous.

    def action(self, name: str) -> QAction:
        return self._actions[name]

    def _make_actions(self) -> None:
        table = [
            # name, menu text, keys, slot
            ("save", "&Save", ("Ctrl+S",), lambda: self.save(self.focus_pane)),
            ("save-all", "Save A&ll", ("Ctrl+Shift+L",), self.save_all),
            ("find", "&Find…", ("Ctrl+F",), self.open_find),
            ("replace", "&Replace…", ("Ctrl+H",), self.open_replace),
            ("find-next", "Find &Next", ("Ctrl+G", "F3"), self.find_next),
            ("find-previous", "Find &Previous", ("Ctrl+Shift+G", "Shift+F3"), self.find_previous),
            ("go-to-line", "&Go to Line…", ("Ctrl+I",), self.ask_goto_line),
            ("next-change", "&Next Change", ("Alt+Down", "Ctrl+D"), self.next_diff),
            ("previous-change", "&Previous Change", ("Alt+Up", "Ctrl+E"), self.prev_diff),
            ("next-conflict", "Next &Conflict", ("Ctrl+K",), self.next_conflict),
            ("previous-conflict", "Previous Conflic&t", ("Ctrl+J",), self.prev_conflict),
            ("next-pane", "Next Pane", ("Alt+PgDown",), lambda: self.next_pane(1)),
            ("previous-pane", "Previous Pane", ("Alt+PgUp",), lambda: self.next_pane(-1)),
            ("push-left", "Push Change &Left", ("Alt+Left",), self.push_left),
            ("push-right", "Push Change &Right", ("Alt+Right",), self.push_right),
            ("pull-left", "Pull Change from L&eft", ("Alt+Shift+Right",), self.pull_left),
            ("pull-right", "Pull Change from R&ight", ("Alt+Shift+Left",), self.pull_right),
            ("copy-left-up", "Copy Above Left", ("Alt+[",), lambda: self._run_copy(PANE_LEFT, True)),
            ("copy-right-up", "Copy Above Right", ("Alt+]",), lambda: self._run_copy(PANE_RIGHT, True)),
            ("copy-left-down", "Copy Below Left", ("Alt+;",), lambda: self._run_copy(PANE_LEFT, False)),
            ("copy-right-down", "Copy Below Right", ("Alt+'",), lambda: self._run_copy(PANE_RIGHT, False)),
            ("delete-change", "&Delete Change", ("Alt+Delete",), self.delete_change),
            ("take-left", "Take &Left", ("Ctrl+1",), lambda: self.take("left")),
            ("take-left-right", "Take Both, Left &then Right", ("Ctrl+2",), lambda: self.take("left-right")),
            ("take-right-left", "Take Both, Right then Le&ft", (), lambda: self.take("right-left")),
            ("take-right", "Take &Right", ("Ctrl+3",), lambda: self.take("right")),
            ("restore-base", "Restore &Base", ("Ctrl+4",), self.restore_base),
            ("take-all-left", "Take Left for All &Unresolved Conflicts", (), lambda: self.take_all_conflicts("left")),
            ("take-all-right", "Take Right for All Unresolved Conf&licts", (), lambda: self.take_all_conflicts("right")),
            ("merge-all", "&Merge All Non-conflicting", (), self.merge_all_changes),
            ("pull-all-left", "Pull All from Left", (), lambda: self.pull_all_changes(PANE_LEFT)),
            ("pull-all-right", "Pull All from Right", (), lambda: self.pull_all_changes(PANE_RIGHT)),
        ]
        self._actions: dict[str, QAction] = {}
        for name, text, keys, slot in table:
            act = QAction(text, self)
            act.setShortcuts([QKeySequence(k) for k in keys])
            act.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            act.triggered.connect(lambda _checked=False, slot=slot: slot())
            self.addAction(act)
            self._actions[name] = act
