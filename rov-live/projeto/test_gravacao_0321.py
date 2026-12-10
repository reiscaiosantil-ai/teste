"""0.3.21: live recording of the treated and the original picture."""
import time

import cv2
import numpy as np

import recorder


def count(path):
    capture = cv2.VideoCapture(str(path))
    frames, last = 0, None
    while True:
        ok, frame = capture.read()
        if not ok:
            return frames, last, capture.get(cv2.CAP_PROP_FPS)
        frames, last = frames + 1, frame


def test_recorder_keeps_real_time_with_irregular_frames(tmp_path):
    rec = recorder.Recorder(tmp_path, fps=20, stamp="teste")
    start = time.perf_counter()
    for i, pause in enumerate([.02, .02, .25, .02, .02, .15, .02]):   # two slow frames
        rec.add(np.full((121, 161, 3), 30 * i, np.uint8), np.full((121, 161, 3), 200, np.uint8))
        time.sleep(pause)
    elapsed = time.perf_counter() - start
    paths = rec.stop()
    assert [p.name for p in paths] == ["rov_live_teste_tratado.mp4", "rov_live_teste_original.mp4"]
    frames, last, fps = count(paths[0])
    assert abs(fps - 20) < .5 and last.shape == (120, 160, 3)      # even size
    assert abs(frames - elapsed * 20) <= 3                           # file length = real time
    assert count(paths[1])[0] == frames and not rec.error
    assert abs(float(count(paths[1])[1].mean()) - 200) < 6


def test_recorder_survives_a_size_change_and_reports_a_bad_folder(tmp_path):
    rec = recorder.Recorder(tmp_path, fps=20, original=False, stamp="a")
    rec.add(np.zeros((120, 160, 3), np.uint8))
    time.sleep(.06)
    rec.add(np.zeros((90, 200, 3), np.uint8))                      # window resized
    paths = rec.stop()
    assert len(paths) == 1 and count(paths[0])[1].shape == (120, 160, 3)
    bad = recorder.Recorder(tmp_path / "nao" / "existe", fps=20, stamp="b")
    bad.add(np.zeros((120, 160, 3), np.uint8))
    assert bad.stop() == [] and "criar" in bad.error


def test_interface_records_what_is_shown(monkeypatch, tmp_path):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    import app as rov_app
    application = QApplication.instance() or QApplication([])
    monkeypatch.setattr(rov_app.capture_devices, "log_dir", lambda: tmp_path / "logs")
    window = rov_app.Window()
    try:
        window.toggle_record()                                      # nothing connected
        assert window.recorder is None and "conecte" in window.export_status.text()
        window.session = object()
        packet = {"original": np.full((120, 160, 3), 90, np.uint8),
                  "enhanced": np.full((120, 160, 3), 150, np.uint8), "mode": "ai"}
        window.current = packet
        window.toggle_record()
        assert window.recorder is not None and window.vision_controls()[3][1].startswith("REC ")
        for _ in range(4):
            window.render_packet(packet)
            time.sleep(.05)
        assert window.record_btn.text().startswith("■")
        window.session = None
        window.disconnect()                                         # stops and saves
        assert window.recorder is None and "Gravação salva" in window.export_status.text()
        files = sorted(p.name for p in (tmp_path / "gravacoes").glob("*.mp4"))
        assert len(files) == 2 and files[0].endswith("_original.mp4")
        assert abs(float(count(tmp_path / "gravacoes" / files[1])[1].mean()) - 150) < 6
    finally:
        window.session = None
        window.close()
