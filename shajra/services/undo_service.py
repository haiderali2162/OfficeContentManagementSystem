"""Simple undo/redo stack for Shajra projects (snapshot-based)."""

from __future__ import annotations

from dataclasses import dataclass

from shajra.models.project import ShajraProject
from shajra.services.project_store import project_from_dict, project_to_dict


@dataclass
class UndoRedoStack:
    _undo: list[dict]
    _redo: list[dict]

    def __init__(self) -> None:
        self._undo = []
        self._redo = []

    def push(self, project: ShajraProject) -> None:
        self._undo.append(project_to_dict(project))
        self._redo.clear()

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self, current: ShajraProject) -> ShajraProject | None:
        if not self._undo:
            return None
        self._redo.append(project_to_dict(current))
        return project_from_dict(self._undo.pop())

    def redo(self, current: ShajraProject) -> ShajraProject | None:
        if not self._redo:
            return None
        self._undo.append(project_to_dict(current))
        return project_from_dict(self._redo.pop())
