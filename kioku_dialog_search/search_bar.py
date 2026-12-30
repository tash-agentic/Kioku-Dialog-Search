"""Reusable Qt6 search bar for Anki's Add-ons and Manage Note Types dialogs."""

from __future__ import annotations

import logging
from collections.abc import Callable

from PyQt6.QtCore import QEvent, QObject, Qt
from PyQt6.QtGui import QKeyEvent, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .filter_engine import StatusFilter, format_count
from .safety import fail_open, rollback

logger = logging.getLogger("kioku_dialog_search")

_CONTROL_HEIGHT = 28
_VERTICAL_GAP = 3
_CLEAR = "×"


class DialogSearchBar(QWidget):
    """Top-pinned live search field with optional status pills."""

    def __init__(
        self,
        dialog: QWidget,
        *,
        show_status: bool,
        on_change: Callable[[], None],
    ) -> None:
        super().__init__(dialog)
        try:
            self._build(dialog, show_status, on_change)
        except Exception:
            # A failed constructor never returns a handle to the controller.
            rollback(self.hide, lambda: self.setParent(None), self.deleteLater)
            raise

    def _build(self, dialog, show_status, on_change):
        self._dialog = dialog
        self._on_change = on_change
        self._show_status = bool(show_status)
        self._status = StatusFilter.ALL
        self.setObjectName("kiokuDialogSearchBar")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)

        self._edit = QLineEdit(self)
        self._edit.setObjectName("kiokuSearchEdit")
        self._edit.setPlaceholderText("Search")
        self._edit.setClearButtonEnabled(False)
        self._edit.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self._edit.setMinimumHeight(_CONTROL_HEIGHT)
        self._edit.setAccessibleName("Search")
        self._edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self._clear_btn = QPushButton(_CLEAR, self)
        self._clear_btn.setObjectName("kiokuSearchClear")
        self._clear_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._clear_btn.setAutoDefault(False)
        self._clear_btn.setDefault(False)
        self._clear_btn.setFixedSize(40, _CONTROL_HEIGHT)
        # Anki's Windows theme adds 25px padding per side, which hides the ×.
        self._clear_btn.setStyleSheet("QPushButton { padding: 0; font-size: 20px; }")
        self._clear_btn.setAccessibleName("Clear search")
        self._clear_btn.setToolTip("Clear search")

        self._count = QLabel(format_count(0, 0), self)
        self._count.setObjectName("kiokuSearchCount")
        self._count.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._count.setAccessibleName("Match count")
        self._count.setAlignment(
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight
        )
        self._count.setMinimumWidth(56)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, _VERTICAL_GAP)
        root.setSpacing(_VERTICAL_GAP)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        row.addWidget(self._edit, 1)
        row.addWidget(self._clear_btn, 0)
        row.addWidget(self._count, 0)
        root.addLayout(row)

        self._pills: dict[StatusFilter, QPushButton] = {}
        if self._show_status:
            pill_row = QHBoxLayout()
            pill_row.setContentsMargins(0, 0, 0, 0)
            pill_row.setSpacing(6)
            group = QButtonGroup(self)
            group.setExclusive(True)
            for status, label in (
                (StatusFilter.ALL, "All"),
                (StatusFilter.ENABLED, "Enabled"),
                (StatusFilter.DISABLED, "Disabled"),
            ):
                pill = QPushButton(label, self)
                pill.setCheckable(True)
                pill.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                pill.setAutoDefault(False)
                pill.setDefault(False)
                pill.setMinimumHeight(_CONTROL_HEIGHT)
                pill.setMinimumWidth(72)
                pill.setAccessibleName(label)
                group.addButton(pill)
                pill_row.addWidget(pill, 0)
                self._pills[status] = pill
                pill.clicked.connect(self._make_pill_handler(status))
            pill_row.addStretch(1)
            root.addLayout(pill_row)
            self._pills[StatusFilter.ALL].setChecked(True)

        self._edit.textChanged.connect(self._handle_text_changed)
        self._clear_btn.clicked.connect(self._handle_clear)

        shortcut = QShortcut(QKeySequence(QKeySequence.StandardKey.Find), self)
        shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        shortcut.activated.connect(self._handle_find)
        self._shortcut = shortcut

        self._watch(dialog)

    @property
    def query(self) -> str:
        return self._edit.text()

    @property
    def status(self) -> StatusFilter:
        if not self._show_status:
            return StatusFilter.ALL
        return self._status

    def set_count(self, visible, total) -> None:
        # Reserve space for the widest count so typing cannot move the field.
        width = self._count.fontMetrics().horizontalAdvance(format_count(total, total))
        self._count.setMinimumWidth(max(56, width))
        self._count.setText(format_count(visible, total))

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        try:
            event_type = event.type()
            if event_type == QEvent.Type.ChildAdded:
                child = event.child()
                if isinstance(child, QWidget) and self._belongs_to_dialog(child):
                    self._watch(child)
                return False
            if event_type not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
                return False
            if not isinstance(event, QKeyEvent) or not self._is_plain_escape(event):
                return False
            if not self._belongs_to_dialog(watched):
                return False
            if not self.query:
                return False
            if event_type == QEvent.Type.ShortcutOverride:
                event.accept()
                return True
            self._clear_query()
            event.accept()
            return True
        except Exception:
            logger.exception("search bar event filter failed open")
            return False

    def _make_pill_handler(self, status: StatusFilter):
        @fail_open
        def _handler(_checked: bool = False) -> None:
            self._status = status
            self._notify()

        return _handler

    @fail_open
    def _handle_text_changed(self, _text: str = "") -> None:
        self._notify()

    @fail_open
    def _handle_clear(self, _checked: bool = False) -> None:
        self._clear_query()

    @fail_open
    def _handle_find(self) -> None:
        self._edit.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self._edit.selectAll()

    def _notify(self) -> None:
        self._on_change()

    def _clear_query(self) -> None:
        if self._edit.text():
            self._edit.clear()

    def _is_plain_escape(self, event: QKeyEvent) -> bool:
        if event.key() != Qt.Key.Key_Escape:
            return False
        mods = event.modifiers()
        blocked = (
            Qt.KeyboardModifier.ControlModifier
            | Qt.KeyboardModifier.AltModifier
            | Qt.KeyboardModifier.MetaModifier
        )
        return not bool(mods & blocked)

    def _belongs_to_dialog(self, watched: QObject) -> bool:
        # Nested dialogs are parented children but have their own window.
        return isinstance(watched, QWidget) and watched.window() is self._dialog

    def _watch(self, widget: QWidget) -> None:
        widget.installEventFilter(self)
        for child in widget.findChildren(QWidget):
            if self._belongs_to_dialog(child):
                child.installEventFilter(self)


def insert_bar(dialog, bar, list_widget, preferred_layout, anchor=None) -> None:
    """Find a vertical slot directly above the list or its containing grid."""
    for root in (preferred_layout, dialog.layout()):
        if root is not None:
            slot = _find_slot(root, list_widget, anchor)
            if slot is not None:
                layout, index = slot
                layout.insertWidget(index, bar)
                bar.show()
                return
    raise RuntimeError("No vertical layout above the dialog list")


def _find_slot(layout: QLayout, widget, anchor, enclosing=None):
    for index in range(layout.count()):
        item = layout.itemAt(index)
        slot = (layout, index) if isinstance(layout, QVBoxLayout) else enclosing
        nested = item.layout()
        if item.widget() is widget or (anchor is not None and nested is anchor):
            return slot
        if nested is not None:
            found = _find_slot(nested, widget, anchor, slot)
            if found is not None:
                return found
    return None
