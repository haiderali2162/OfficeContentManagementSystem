from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer
from shajra.ui.main_window import MainWindow
app = QApplication([])
w = MainWindow(); w.show(); w._add_five_squares()
# simulate select/move/split
w.canvas.selected_square = 1
w.canvas.selected_killa = "13"
w._on_canvas_select(1, "13")
w._split_selected_killa()
w._undo_action()
w._redo_action()
QTimer.singleShot(100, app.quit)
app.exec()
print("ok")
