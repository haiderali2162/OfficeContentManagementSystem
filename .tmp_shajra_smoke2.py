from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer
from shajra.ui.main_window import MainWindow
app = QApplication([])
w = MainWindow(); w.show(); w._add_five_squares()
QTimer.singleShot(200, app.quit)
app.exec()
print("ok")
