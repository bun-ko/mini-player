# starts the program
import sys

from PySide6.QtWidgets import QApplication, QLabel, QMainWindow


app = QApplication(sys.argv)

window = QMainWindow()
window.setWindowTitle("My Music Player")
window.resize(900, 600)

message = QLabel("Welcome to your music library!")
message.setStyleSheet("font-size: 20px;")
message.setAlignment(
    __import__("PySide6.QtCore", fromlist=["Qt"]).Qt.AlignmentFlag.AlignCenter
)

window.setCentralWidget(message)
window.show()

sys.exit(app.exec())
