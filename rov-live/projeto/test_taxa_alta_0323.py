"""0.3.23: high-rate path (per-frame affine map; GPU graph checked on CPU)."""
import time

import cv2
import numpy as np

import fast_path
from processing import Settings


def scene(width=640, height=360, seed=0):
    rng = np.random.default_rng(seed)
    image = cv2.GaussianBlur(rng.integers(0, 255, (height, width, 3), np.uint8), (0, 0), 4)
    cv2.rectangle(image, (80, 60), (300, 220), (40, 90, 60), -1)
    return image


def test_graph_matches_reference():
    frame = scene()
    mapping = fast_path.fit_map(frame, cv2.convertScaleAbs(frame, alpha=1.3, beta=-12))
    applier = fast_path.Applier("cpu")
    for sharp in (0., .4):
        difference = cv2.absdiff(applier.run(frame, mapping, sharp), fast_path.apply_map(frame, mapping, sharp))
        assert int(difference.max()) <= 1


def test_identity_keeps_the_frame():
    frame = scene()
    output = fast_path.Applier("cpu").run(frame, fast_path.IDENTITY, 0.)
    assert np.array_equal(output, frame)
    same = fast_path.apply_map(frame, fast_path.fit_map(frame, frame))
    assert int(cv2.absdiff(same, frame).max()) <= 1


def test_map_reproduces_a_treatment_at_full_resolution():
    full = scene(1280, 720, seed=3)
    small = cv2.resize(full, (640, 360), interpolation=cv2.INTER_AREA)
    treat = lambda image: cv2.convertScaleAbs(image, alpha=1.4, beta=-25)
    output = fast_path.apply_map(full, fast_path.fit_map(small, treat(small)))
    assert float(cv2.absdiff(output, treat(full)).mean()) < 2.5


def test_flat_areas_keep_texture():
    """A flat region must keep the global gain, not lose its fine texture."""
    frame = np.full((360, 640, 3), 100, np.uint8)
    frame[:, 320:] = 180
    gain = fast_path.fit_map(frame, cv2.convertScaleAbs(frame, alpha=1.5, beta=-40))[0, :3]
    assert float(gain.min()) > .65


class FakeAI:
    perf_level = 0

    def __init__(self):
        self.calls = []

    def process(self, frame, settings, seq, received):
        self.calls.append((frame.shape, settings.stabilize))
        return cv2.convertScaleAbs(frame, alpha=1.3, beta=5), {"ai_state": "applied", "filter_error": False,
                                                              "processor": "falso"}


def test_fast_path_follows_the_analysis():
    ai = FakeAI()
    path = fast_path.FastPath(ai, lambda backend, device: fast_path.Applier("cpu"))
    try:
        frame = scene(960, 540)
        settings = Settings(mode="ai", ai_realtime=True, ai_fast=True, stabilize=1.)
        first, info = path.process(frame, settings, 1, time.perf_counter())
        assert np.array_equal(first, frame) and info["ai_state"] == "waiting" and info["fast"]
        for seq in range(2, 60):
            time.sleep(.01)
            output, info = path.process(frame, settings, seq, time.perf_counter())
        target = cv2.convertScaleAbs(frame, alpha=1.3, beta=5)
        assert float(cv2.absdiff(output, target).mean()) < 3
        assert info["ai_state"] == "applied" and info["fast_gpu"] is False and "Taxa alta" in info["processor"]
        assert ai.calls and all(shape == (360, 640, 3) and stabilize == 0 for shape, stabilize in ai.calls)
        path.reset()
        again, info = path.process(frame, settings, 99, time.perf_counter())
        assert info["ai_state"] == "waiting"
    finally:
        path.close()
    assert not path.thread.is_alive()


def test_setting_reaches_the_engine(qtbot=None):
    assert Settings().ai_fast is False
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    import app
    application = QApplication.instance() or QApplication([])
    window = app.Window()
    try:
        window.ai_fast.setChecked(True)
        assert window.settings().ai_fast is True and window.settings().perf_max == 3
        window.ai_fast.setChecked(False)
        assert window.settings().ai_fast is False
        assert "120" in [window.fps.itemText(i) for i in range(window.fps.count())]
    finally:
        window.preferences.setValue("ai_fast", "false")
        window.close()


def test_gpu_serves_one_job_only():
    """0.3.24: per-frame step on the GPU -> network analysis on the CPU."""
    class GpuApplier(fast_path.Applier):
        def __init__(self, backend, device):
            super().__init__("cpu")
            self.pretend = True

        def run(self, frame, mapping, sharp=0.):
            output = super().run(frame, mapping, sharp)
            self.gpu = self.pretend
            return output

    class Recorder(FakeAI):
        def process(self, frame, settings, seq, received):
            self.backends = getattr(self, "backends", []) + [settings.backend]
            return super().process(frame, settings, seq, received)

    for pretend, expected in ((True, "cpu"), (False, "auto")):
        ai = Recorder()
        def factory(backend, device, pretend=pretend):
            applier = GpuApplier(backend, device)
            applier.pretend = applier.gpu = pretend
            return applier
        path = fast_path.FastPath(ai, factory)
        try:
            frame = scene(640, 360)
            for seq in range(1, 40):
                time.sleep(.01)
                path.process(frame, Settings(mode="ai", backend="auto", ai_fast=True), seq, time.perf_counter())
            assert ai.backends and set(ai.backends) == {expected}
        finally:
            path.close()


def test_size_change_rebuilds_the_session():
    applier = fast_path.Applier("cpu")
    for width, height in ((640, 360), (960, 540), (640, 360)):
        frame = scene(width, height)
        assert np.array_equal(applier.run(frame, fast_path.IDENTITY, 0.), frame)
        assert applier.size == (height, width)
