"""0.3.15: a window of another program (QGroundControl) as video source."""
import multiprocessing as mp
import queue
import threading
import time

import numpy as np

import engine
import window_capture
from engine import Source


def test_off_windows_it_fails_cleanly():
    if window_capture.available():
        return
    assert window_capture.list_windows() == []
    capture = window_capture.WindowCapture("QGroundControl")
    assert not capture.isOpened() and "Windows" in capture.error
    assert capture.read() == (False, None)
    capture.release()


def test_find_window_prefers_handle_then_title_then_similar(monkeypatch):
    windows = [{"handle": 11, "title": "QGroundControl"}, {"handle": 12, "title": "QGroundControl"},
               {"handle": 13, "title": "Bloco de Notas"}]
    monkeypatch.setattr(window_capture, "list_windows", lambda own_pid=None: windows)
    assert window_capture.find_window("QGroundControl", 12) == 12
    assert window_capture.find_window("QGroundControl", 99) == 11
    assert window_capture.find_window("qgroundcontrol v4.4", 0) == 11
    assert window_capture.find_window("Outro programa", 0) == 0


class FakeWindow:
    """Stands in for WindowCapture: three frames, then the window closes."""
    mode = "janela"
    error = "A janela foi fechada."

    def __init__(self, title, handle=0, fps=30):
        self.title, self.handle, self.count = title, handle, 0

    def isOpened(self):
        return True

    def area(self):
        return 0, 0, 400, 300

    def get(self, _):
        return 30.

    def read(self):
        self.count += 1
        if self.count > 3:
            return False, None
        return True, np.full((300, 400, 3), 40 * self.count, np.uint8)

    def release(self):
        pass


def test_engine_reads_a_window_and_reports_its_loss(monkeypatch):
    monkeypatch.setattr(window_capture, "WindowCapture", FakeWindow)
    buffer = mp.RawArray("B", engine.MAX_BYTES)
    metadata = mp.RawArray("d", engine.METADATA)
    messages = queue.Queue()
    messages.cancel_join_thread = lambda: None
    source = Source("window", "QGroundControl", width=960, height=540, dshow_index=1234)
    engine.capture_worker(source, buffer, metadata, threading.Lock(), threading.Event(), messages)
    assert metadata[0] == 3 and (metadata[2], metadata[3]) == (300, 400)
    frame = np.frombuffer(buffer, np.uint8)[:300 * 400 * 3]
    assert int(frame[0]) == 120
    texts = []
    while not messages.empty():
        texts.append(messages.get())
    assert any(kind == "info" and "Janela aberta: 400 × 300" in text for kind, text in texts)
    assert any(kind == "fail" and "fechada" in text for kind, text in texts)


def test_interface_offers_the_window_source(qapp=None):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    import app as rov_app
    application = QApplication.instance() or QApplication([])
    window = rov_app.Window() if hasattr(rov_app, "Window") else rov_app.MainWindow()
    try:
        assert window.kind.itemText(3) == "Janela do computador"
        window.kind.setCurrentIndex(3)
        assert window.source_form.isRowVisible(window.window)
        assert not window.source_form.isRowVisible(window.device)
        assert not window.source_form.isRowVisible(window.path)
        window.kind.setCurrentIndex(0)
        assert not window.source_form.isRowVisible(window.window)
    finally:
        window.close()


def test_vision_mode_shows_only_the_treated_picture_and_restores():
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    import app as rov_app
    application = QApplication.instance() or QApplication([])
    window = rov_app.Window()
    try:
        window.show()
        window.view.setCurrentIndex(2)              # only the original
        window.panel.hide()                         # user had hidden the controls
        window.toggle_vision()
        assert window.isFullScreen() and window.enhanced.immersive
        assert window.enhanced.isVisible() and not window.original.isVisible()
        assert not window.status.isVisible() and not window.metrics.isVisible()
        assert not window.panel_btn.isVisible()
        window.enhanced.grab()                      # paints without a frame
        window.enhanced.set_frame(np.zeros((90, 160, 3), np.uint8))
        window.enhanced.grab()
        # Translucent controls: drawn while the mouse moved, clickable, then gone.
        panel = window.enhanced
        assert panel.hud_opacity() == 1. and len(panel.hud_zones) == 5
        labels = [label for _, label, _, _ in window.vision_controls()]
        assert labels[0] == "MELHORIA ON" and labels[3] == "GRAVAR" and labels[4].startswith("SAIR")
        before = window.visual.currentIndex()
        panel.hud_zones[1][1]()
        assert window.visual.currentIndex() == (before + 1) % len(rov_app.VISUALS)
        panel.hud_zones[0][1]()
        assert not window.enabled.isChecked() and window.vision_controls()[0][1] == "MELHORIA OFF"
        panel.hud_seen = time.perf_counter() - 10
        panel.grab()
        assert panel.hud_opacity() == 0. and panel.hud_zones == []
        window.leave_fullscreen()                   # Esc
        assert window.vision is None and not window.enhanced.immersive
        assert not window.isFullScreen()
        assert window.status.isVisible() and window.panel_btn.isVisible()
        assert not window.panel.isVisible()         # stays as the user left it
        assert window.original.isVisible() and not window.enhanced.isVisible()
    finally:
        window.close()


def test_failed_start_reports_the_real_cause(monkeypatch, tmp_path):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QMessageBox
    import app as rov_app
    application = QApplication.instance() or QApplication([])
    shown = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: shown.append(a[2]))
    monkeypatch.setattr(rov_app.capture_devices, "log_dir", lambda: tmp_path)
    def broken(*a, **k):
        raise OSError(1455, "O arquivo de paginação é muito pequeno")
    monkeypatch.setattr(rov_app, "Session", broken)
    window = rov_app.Window()
    try:
        window.kind.setCurrentIndex(0)
        window.connect_source()
        assert shown and "OSError" in shown[0] and "paginação" in shown[0]
        assert window.session is None
        assert "falha ao iniciar capture" in next(tmp_path.glob("*.log")).read_text(encoding="utf-8")
    finally:
        window.close()


def test_session_leaves_nothing_running_when_the_process_cannot_start(monkeypatch):
    closed = []
    class Live:
        def close(self):
            closed.append(True)
    monkeypatch.setattr(engine, "LiveAI", Live)
    spawn = mp.get_context("spawn")
    class Context:
        def __getattr__(self, name):
            real = getattr(spawn, name)
            if name != "Process":
                return real
            class Broken:
                def __init__(self, *a, **k):
                    pass
                def start(self):
                    raise OSError("sem memória")
            return Broken
    monkeypatch.setattr(engine.mp, "get_context", lambda kind: Context())
    try:
        engine.Session(Source("file", "x.mp4"))
        assert False
    except OSError:
        assert closed == [True]
