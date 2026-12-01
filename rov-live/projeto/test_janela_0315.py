"""0.3.15: a window of another program (QGroundControl) as video source."""
import multiprocessing as mp
import queue
import threading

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
    assert any(kind == "info" and "Janela aberta" in text for kind, text in texts)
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
