# base44_v2_fixed.py
# Base44 v2 (Fixed) — Shows feedback results immediately after scan
# Save and run: python base44_v2_fixed.py
#
# Requirements:
#   pip install pyqt5

import sys
import platform
import threading
import os
import subprocess
try:
    import speech_recognition as sr
except Exception:
    sr = None
from PyQt5 import QtWidgets, QtCore, QtGui

# ---------------------------
# Utility functions
# ---------------------------
def list_windows_drives():
    drives = []
    if platform.system() == "Windows":
        for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            p = f"{letter}:/"
            if os.path.exists(p):
                drives.append(p)
    else:
        drives = ["/"]
        for base in ("/mnt", "/media"):
            if os.path.exists(base):
                for entry in os.listdir(base):
                    full = os.path.join(base, entry)
                    if os.path.isdir(full):
                        drives.append(full)
    return drives


def open_path(path):
    try:
        if platform.system() == "Windows":
            os.startfile(path)
        elif platform.system() == "Darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception as e:
        QtWidgets.QMessageBox.warning(None, "Open error", f"Cannot open:\n{path}\n\n{e}")


def reveal_in_folder(path):
    try:
        if platform.system() == "Windows":
            subprocess.Popen(f'explorer /select,"{path}"')
        elif platform.system() == "Darwin":
            subprocess.Popen(["open", "-R", path])
        else:
            folder = os.path.dirname(path)
            subprocess.Popen(["xdg-open", folder])
    except Exception as e:
        QtWidgets.QMessageBox.warning(None, "Reveal error", f"Cannot reveal:\n{path}\n\n{e}")


# ---------------------------
# Scanner thread
# ---------------------------
class SystemScanner(QtCore.QObject):
    progress = QtCore.pyqtSignal(int, int)
    finished = QtCore.pyqtSignal(list)
    status = QtCore.pyqtSignal(str)

    def __init__(self, drives, exclude_windows=True):
        super().__init__()
        self._stop_event = threading.Event()
        self.drives = drives
        self.exclude_windows = exclude_windows

    def stop(self):
        self._stop_event.set()

    def run_scan(self):
        items = []
        scanned = 0
        found = 0
        self.status.emit(f"Scanning {len(self.drives)} drive(s)...")
        safe_excludes = {"C:\\Windows", "C:\\Windows\\System32"} if platform.system() == "Windows" else set()

        for drive in self.drives:
            if self._stop_event.is_set():
                break
            for root, dirs, files in os.walk(drive, topdown=True, onerror=lambda e: None):
                if self._stop_event.is_set():
                    break
                # add folders
                try:
                    folder_display = os.path.basename(root) or root
                    items.append((True, folder_display.lower(), folder_display, root))
                    found += 1
                except Exception:
                    pass
                for d in dirs:
                    if self._stop_event.is_set():
                        break
                    try:
                        full = os.path.join(root, d)
                        items.append((True, d.lower(), d, full))
                        found += 1
                    except Exception:
                        continue
                for f in files:
                    if self._stop_event.is_set():
                        break
                    try:
                        full = os.path.join(root, f)
                        items.append((False, f.lower(), f, full))
                        found += 1
                    except Exception:
                        continue
                scanned += 1
                if scanned % 200 == 0:
                    self.progress.emit(scanned, found)

        self.progress.emit(scanned, found)
        self.finished.emit(items)
        self.status.emit("Scan finished" if not self._stop_event.is_set() else "Scan cancelled")


# ---------------------------
# Main UI
# ---------------------------
class Base44Window(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Base44 — System Search (Manual Scan)")
        self.resize(820, 520)
        self.index = []
        self.scanner_thread = None
        self.scanner_worker = None
        self._build_ui()

    def _build_ui(self):
        main = QtWidgets.QVBoxLayout(self)
        
        # Add controls layout
        row2 = QtWidgets.QHBoxLayout()
        main.addLayout(row2)
        
        self.search_edit = QtWidgets.QLineEdit()
        self.search_edit.setPlaceholderText("Type to search...")
        self.search_edit.textChanged.connect(self.on_search_text)
        row2.addWidget(self.search_edit, stretch=5)
        
        # Add voice button
        self.voice_btn = QtWidgets.QPushButton("🎤")
        if sr is None:
            self.voice_btn.setEnabled(False)
            self.voice_btn.setToolTip("Voice search unavailable — install SpeechRecognition & PyAudio")
        else:
            self.voice_btn.setToolTip("Voice Search")
            self.voice_btn.clicked.connect(self.start_voice_command)
        row2.addWidget(self.voice_btn)

        self.filter_combo = QtWidgets.QComboBox()
        self.filter_combo.addItems(["All", "Files", "Folders", "Images", "PDFs"])
        self.filter_combo.currentIndexChanged.connect(self.on_search_text)
        row2.addWidget(self.filter_combo, stretch=1)
        
        main.addLayout(row2)

        # --- Scan controls (Start / Cancel) and progress bar ---
        scan_row = QtWidgets.QHBoxLayout()
        self.start_btn = QtWidgets.QPushButton("Start Scan")
        self.start_btn.clicked.connect(self.on_start_scan)
        scan_row.addWidget(self.start_btn)

        self.cancel_btn = QtWidgets.QPushButton("Cancel Scan")
        self.cancel_btn.clicked.connect(self.on_cancel_scan)
        self.cancel_btn.setEnabled(False)
        scan_row.addWidget(self.cancel_btn)

        self.progress_bar = QtWidgets.QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("")
        scan_row.addWidget(self.progress_bar, stretch=1)

        main.addLayout(scan_row)
        # --- end scan controls ---

        self.list_widget = QtWidgets.QListWidget()
        self.list_widget.itemActivated.connect(self.on_item_activated)
        main.addWidget(self.list_widget, stretch=1)

        status_row = QtWidgets.QHBoxLayout()
        self.status_label = QtWidgets.QLabel("Ready")
        status_row.addWidget(self.status_label)
        self.count_label = QtWidgets.QLabel("0 items indexed")
        status_row.addStretch()
        status_row.addWidget(self.count_label)
        main.addLayout(status_row)

    # --------------------------
    # Scan control
    # --------------------------
    def on_start_scan(self):
        self.index = []
        self.list_widget.clear()
        self.count_label.setText("Indexing...")
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("Scanning...")

        drives = list_windows_drives()
        if not drives:
            QtWidgets.QMessageBox.warning(self, "No drives found", "No drives found on this system.")
            return

        self.scanner_worker = SystemScanner(drives, exclude_windows=True)
        self.scanner_worker.progress.connect(self.on_scan_progress)
        self.scanner_worker.finished.connect(self.on_scan_finished)
        self.scanner_worker.status.connect(self.on_scan_status)

        # Run in background
        self.scanner_thread = threading.Thread(target=self.scanner_worker.run_scan, daemon=True)
        self.scanner_thread.start()

        self.start_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.status_label.setText("Scanning... (press Cancel to stop)")

    def on_cancel_scan(self):
        if self.scanner_worker:
            self.scanner_worker.stop()
            self.status_label.setText("Cancelling scan...")
            self.cancel_btn.setEnabled(False)

    def on_scan_progress(self, scanned_count, found_count):
        val = min(100, int((scanned_count % 1000) / 10))
        self.progress_bar.setValue(val)
        self.count_label.setText(f"{found_count} items found")

    def on_scan_status(self, text):
        self.status_label.setText(text)

    def on_scan_finished(self, items):
        self.index = items
        self.count_label.setText(f"{len(self.index)} items indexed")
        self.progress_bar.setValue(100)
        self.progress_bar.setFormat("Scan finished")
        self.start_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        self.status_label.setText("Scan finished. Type to search.")
        # Automatically show search results if search text exists
        if self.search_edit.text().strip():
            self.on_search_text(self.search_edit.text())

    # --------------------------
    # Search & UI
    # --------------------------
    def on_search_text(self, text=None):
        q = (text if text is not None else self.search_edit.text()).strip().lower()
        self.list_widget.clear()
        if not q:
            self.status_label.setText("Type something to search...")
            return

        f = self.filter_combo.currentText()
        results = []
        for is_folder, name_lower, display_name, full_path in self.index:
            if q in name_lower:
                if f == "All":
                    results.append((is_folder, display_name, full_path))
                elif f == "Files" and not is_folder:
                    results.append((is_folder, display_name, full_path))
                elif f == "Folders" and is_folder:
                    results.append((is_folder, display_name, full_path))
                elif f == "Images" and not is_folder and full_path.lower().endswith((".png", ".jpg", ".jpeg", ".bmp", ".gif")):
                    results.append((is_folder, display_name, full_path))
                elif f == "PDFs" and not is_folder and full_path.lower().endswith(".pdf"):
                    results.append((is_folder, display_name, full_path))

        if not results:
            self.list_widget.addItem("No results found.")
            self.status_label.setText("No results found.")
            return

        for is_folder, name, full_path in results[:500]:
            prefix = "📁" if is_folder else "📄"
            item = QtWidgets.QListWidgetItem(f"{prefix} {name}\n{full_path}")
            item.setData(QtCore.Qt.UserRole, full_path)
            item.setData(QtCore.Qt.UserRole + 1, is_folder)
            self.list_widget.addItem(item)

        self.status_label.setText(f"{len(results)} matches found")

    def on_item_activated(self, item):
        path = item.data(QtCore.Qt.UserRole)
        is_folder = item.data(QtCore.Qt.UserRole + 1)
        menu = QtWidgets.QMenu()
        open_act = menu.addAction("Open")
        reveal_act = menu.addAction("Reveal in folder")
        copy_act = menu.addAction("Copy path")
        act = menu.exec_(QtGui.QCursor.pos())
        if act == open_act:
            open_path(path)
        elif act == reveal_act:
            reveal_in_folder(path)
        elif act == copy_act:
            QtWidgets.QApplication.clipboard().setText(path)

    def start_voice_command(self):
        if sr is None:
            QtWidgets.QMessageBox.information(
                self, "Voice not available",
                "speech_recognition or PyAudio not installed.\n\n"
                "Install (in VS Code terminal) with:\n\n"
                "python -m pip install SpeechRecognition\n"
                "python -m pip install pipwin\n"
                "python -m pipwin install pyaudio\n\n"
                "If pipwin fails, download a PyAudio wheel for your Python version from:\n"
                "https://www.lfd.uci.edu/~gohlke/pythonlibs/#pyaudio\nand then run:\n\n"
                "python -m pip install C:\\path\\to\\PyAudio‑<version>.whl"
            )
            return

        # non-blocking: run recognition in a background thread and update UI on completion
        self.status_label.setText("Listening... (speak now)")
        threading.Thread(target=self._voice_recognize_thread, daemon=True).start()

    def _voice_recognize_thread(self):
        err = "Unknown error"
        text = None
        audio = None

        # if sr available, enumerate mics and try to record/recognize from a usable device
        try:
            r = sr.Recognizer()
            r.dynamic_energy_threshold = True

            # list mic names (may throw if PyAudio not present)
            try:
                mic_names = sr.Microphone.list_microphone_names()
            except Exception:
                mic_names = []

            # prefer non-loopback devices, but try all if needed
            tried = []
            for idx, name in enumerate(mic_names):
                tried.append(f"{idx}: {name}")
            # if no mic list, try default Microphone() once
            mic_indices = range(len(mic_names)) if mic_names else [None]

            for mi in mic_indices:
                try:
                    if mi is None:
                        src = sr.Microphone()
                    else:
                        src = sr.Microphone(device_index=mi)
                    with src as source:
                        r.adjust_for_ambient_noise(source, duration=0.8)
                        audio = r.listen(source, timeout=6, phrase_time_limit=6)
                    # try recognition
                    try:
                        text = r.recognize_google(audio)
                        err = ""
                        break
                    except sr.UnknownValueError:
                        err = "Could not understand audio (no speech recognized)"
                    except sr.RequestError as e:
                        err = f"Speech recognition service error: {e}"
                except Exception as e:
                    # record last exception but continue trying other devices
                    err = f"Microphone device error: {e}"
                    continue

        except Exception as e:
            err = f"Speech setup error: {e}"

        # save captured audio so you can play it if recognition failed
        if text is None and audio is not None:
            try:
                fname = os.path.join(os.path.expanduser("~"), "Downloads", "last_voice.wav")
                with open(fname, "wb") as f:
                    f.write(audio.get_wav_data())
                err += f"\nCaptured audio saved to: {fname}"
            except Exception:
                pass

        # show results on the GUI thread; if text found, fill search and run search
        def finish():
            if text:
                # put recognized text into search box and trigger search
                self.search_edit.setText(text)
                # call on_search_text explicitly to update results immediately
                try:
                    self.on_search_text(text)
                except Exception:
                    pass
                self.status_label.setText(f"Voice: {text}")
            else:
                # show useful diagnostic info (mic list + error)
                info = err
                try:
                    mic_list = sr.Microphone.list_microphone_names() if sr is not None else []
                    if mic_list:
                        info = f"Mic devices:\n" + "\n".join([f"{i}: {n}" for i, n in enumerate(mic_list)]) + "\n\n" + info
                except Exception:
                    pass
                self.status_label.setText("Voice: no result")
                QtWidgets.QMessageBox.information(self, "Voice result / diagnostics", info)
        QtCore.QTimer.singleShot(0, finish)


# ---------------------------
# Run app
# ---------------------------
def main():
    app = QtWidgets.QApplication(sys.argv)
    win = Base44Window()
    win.show()
    sys.exit(app.exec_())

if __name__ == "__main__":
    main()

    