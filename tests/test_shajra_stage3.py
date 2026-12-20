"""Stage 3 tests for Shajra undo/split/edit helpers."""

from __future__ import annotations

from decimal import Decimal

from shajra.models.project import GridSettings, ShajraProject
from shajra.services.geometry_service import generate_square
from shajra.services.undo_service import UndoRedoStack


def test_undo_redo_stack_round_trip():
    project = ShajraProject()
    stack = UndoRedoStack()
    stack.push(project)
    project.squares.append(generate_square(1, 0, 0, GridSettings()))
    undone = stack.undo(project)
    assert undone is not None
    assert undone.squares == []
    redone = stack.redo(undone)
    assert redone is not None
    assert len(redone.squares) == 1
