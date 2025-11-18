import sys
import re
import threading
from PyQt5.QtWidgets import (
    QApplication, QWidget, QPushButton, QVBoxLayout, QLabel,
    QTextEdit, QFileDialog, QMessageBox, QHBoxLayout, QCheckBox,
    QDialog, QProgressBar
)
from PyQt5.QtGui import QFont
from PyQt5.QtCore import Qt, pyqtSignal, QObject, QThread

import speech_recognition as sr
from pydub import AudioSegment
from docx import Document


# -------------------------------------------------------------
# Worker Thread for Audio Upload
# -------------------------------------------------------------
class FileWorker(QObject):
    finished = pyqtSignal(str)
    error = pyqtSignal(str)

    def __init__(self, file_path, recognizer):
        super().__init__()
        self.file_path = file_path
        self.recognizer = recognizer

    def run(self):
        wav_out = "converted.wav"

        try:
            sound = AudioSegment.from_file(self.file_path)
            sound = sound.set_channels(1).set_frame_rate(16000)
            sound.export(wav_out, format="wav")
        except Exception:
            self.error.emit("Audio conversion failed.")
            return

        try:
            with sr.AudioFile(wav_out) as src:
                audio = self.recognizer.record(src)
                text = self.recognizer.recognize_google(audio, language="kn-IN")
        except Exception as e:
            self.error.emit(str(e))
            return

        self.finished.emit(text)


# -------------------------------------------------------------
# Processing Popup Dialog
# -------------------------------------------------------------
class ProcessingDialog(QDialog):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Processing Audio…")
        self.setFixedSize(350, 120)
        self.setWindowFlags(Qt.WindowStaysOnTopHint | Qt.CustomizeWindowHint)

        layout = QVBoxLayout()
        label = QLabel("Transcribing, please wait…")
        label.setAlignment(Qt.AlignCenter)
        label.setFont(QFont("Segoe UI", 12))

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)

        layout.addWidget(label)
        layout.addWidget(self.progress)
        self.setLayout(layout)


# -------------------------------------------------------------
class WebStyleSpeechUI(QWidget):

    text_signal = pyqtSignal(str)
    status_signal = pyqtSignal(str)

    def __init__(self):
        super().__init__()

        self.recognizer = sr.Recognizer()
        self.listening = False
        self.thread = None
        self.continue_paragraph = False
        self.processing_popup = None

        self.init_ui()

        self.text_signal.connect(self.append_text)
        self.status_signal.connect(self.update_status)

    # --------------------------------------------------------
    # SMART KANNADA PUNCTUATION
    # --------------------------------------------------------
    def add_punctuation(self, text):
        t = text.strip()

        if len(t) > 14 and not t.endswith(("?", ".", "!", "।")):
            t += "."

        if any(q in t for q in ["ಯಾವ", "ಯಾವುದು", "ಏಕೆ", "ಎಷ್ಟು", "ಎಲ್ಲಿ", "ಯಾರು"]):
            if not t.endswith("?"):
                t = t.rstrip(".") + "?"

        t = re.sub(r"\s+\.", ".", t)
        t = re.sub(r"\s+\?", "?", t)

        return t.strip()

    # --------------------------------------------------------
    def init_ui(self):
        self.setWindowTitle("Speech to Text Conversion - Kannada")
        self.setGeometry(200, 50, 900, 800)

        self.setStyleSheet("""
            QWidget { background-color: white; font-family: 'Segoe UI'; color: #222; }
            QPushButton {
                background-color: #2ecc71; color: white;
                padding: 12px 22px; border-radius: 30px;
                font-size: 18px; font-weight: bold;
            }
            QPushButton:hover { background-color: #27ae60; }
            QTextEdit {
                background-color: #f2f2f2; border: 2px solid #ddd;
                padding: 15px; border-radius: 10px; font-size: 17px;
            }
        """)

        main = QVBoxLayout()
        main.setAlignment(Qt.AlignTop | Qt.AlignHCenter)
        main.setContentsMargins(60, 40, 60, 40)
        self.setLayout(main)

        title = QLabel("Speech to Text Conversion")
        title.setFont(QFont("Georgia", 36, QFont.Bold))
        title.setAlignment(Qt.AlignCenter)
        main.addWidget(title)
        main.addSpacing(20)

        # Buttons
        row = QHBoxLayout()
        row.setAlignment(Qt.AlignCenter)

        start_btn = QPushButton("Start")
        start_btn.setFixedWidth(150)
        start_btn.clicked.connect(self.start_listening)

        stop_btn = QPushButton("Stop")
        stop_btn.setFixedWidth(150)
        stop_btn.clicked.connect(self.stop_listening)

        clear_btn = QPushButton("Clear")
        clear_btn.setFixedWidth(150)
        clear_btn.clicked.connect(self.clear_text)

        export_btn = QPushButton("Export to DOCX")
        export_btn.setFixedWidth(180)
        export_btn.clicked.connect(self.export_doc)

        upload_btn = QPushButton("Upload Audio")
        upload_btn.setFixedWidth(180)
        upload_btn.clicked.connect(self.transcribe_file)

        for btn in [start_btn, stop_btn, clear_btn, export_btn, upload_btn]:
            row.addWidget(btn)
            row.addSpacing(20)

        main.addLayout(row)
        main.addSpacing(30)

        self.continue_check = QCheckBox("Continue same paragraph")
        self.continue_check.setFont(QFont("Segoe UI", 12))
        self.continue_check.stateChanged.connect(
            lambda: self.set_continue_mode(self.continue_check.isChecked())
        )
        main.addWidget(self.continue_check)

        main.addSpacing(30)

        self.textbox = QTextEdit()
        self.textbox.setPlaceholderText("Transcription will appear here…")
        self.textbox.setMinimumHeight(400)
        main.addWidget(self.textbox)

        self.status_label = QLabel("Status: Idle")
        self.status_label.setFont(QFont("Segoe UI", 11))
        self.status_label.setAlignment(Qt.AlignCenter)
        self.status_label.setStyleSheet("color: #555;")
        main.addWidget(self.status_label)

    # --------------------------------------------------------
    def clear_text(self):
        self.textbox.clear()

    def set_continue_mode(self, enabled):
        self.continue_paragraph = enabled

    def update_status(self, msg):
        self.status_label.setText(msg)

    # --------------------------------------------------------
    # LIVE MICROPHONE
    # --------------------------------------------------------
    def listen_live(self):
        with sr.Microphone() as source:
            self.status_signal.emit("Status: Listening…")
            while self.listening:
                try:
                    self.recognizer.adjust_for_ambient_noise(source, duration=0.3)
                    audio = self.recognizer.listen(source, phrase_time_limit=5)
                    text = self.recognizer.recognize_google(audio, language="kn-IN")
                    self.text_signal.emit(self.add_punctuation(text))
                except Exception as e:
                    print("Mic Error:", e)

        self.status_signal.emit("Status: Stopped")

    def start_listening(self):
        if not self.listening:
            self.listening = True
            threading.Thread(target=self.listen_live, daemon=True).start()

    def stop_listening(self):
        self.listening = False

    # --------------------------------------------------------
    # AUDIO FILE TRANSCRIPTION WITH QTHREAD
    # --------------------------------------------------------
    def transcribe_file(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self, "Select Audio File", "",
            "Audio Files (*.wav *.mp3 *.m4a *.aac *.ogg *.flac)"
        )
        if not file_path:
            return

        self.processing_popup = ProcessingDialog()
        self.processing_popup.show()

        self.worker = FileWorker(file_path, self.recognizer)
        self.thread = QThread()

        self.worker.moveToThread(self.thread)

        self.thread.started.connect(self.worker.run)
        self.worker.finished.connect(self.on_file_done)
        self.worker.error.connect(self.on_file_error)

        self.thread.start()

    def on_file_done(self, text):
        self.processing_popup.close()
        self.thread.quit()
        self.thread.wait()

        self.text_signal.emit(self.add_punctuation(text))

    def on_file_error(self, msg):
        self.processing_popup.close()
        self.thread.quit()
        self.thread.wait()

        QMessageBox.warning(self, "Error", msg)

    # --------------------------------------------------------
    def append_text(self, newtext):
        curr = self.textbox.toPlainText()
        updated = (curr + " " + newtext) if self.continue_paragraph else (curr + "\n\n" + newtext)
        self.textbox.setPlainText(updated.strip())
        self.textbox.moveCursor(self.textbox.textCursor().End)

    # --------------------------------------------------------
    def export_doc(self):
        text = self.textbox.toPlainText().strip()
        if not text:
            QMessageBox.warning(self, "Empty", "No text to export!")
            return

        file_path, _ = QFileDialog.getSaveFileName(
            self, "Save Transcript", "", "Word Document (*.docx)"
        )
        if file_path:
            doc = Document()
            doc.add_paragraph(text)
            doc.save(file_path)
            QMessageBox.information(self, "Saved", "DOCX file saved successfully!")


# --------------------------------------------------------
# RUN APP
# --------------------------------------------------------
if __name__ == "__main__":
    app = QApplication(sys.argv)
    win = WebStyleSpeechUI()
    win.show()
    sys.exit(app.exec_())
