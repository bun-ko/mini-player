import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from src.ui.window import PlayerWindow

# starts application, loads the QSS stylesheet
def main() -> int:
    app = QApplication(sys.argv)
    style_path = Path(__file__).parent / "assets" / "style" / "itunes.qss"
    app.setStyleSheet(style_path.read_text(encoding="utf-8"))

    window = PlayerWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
