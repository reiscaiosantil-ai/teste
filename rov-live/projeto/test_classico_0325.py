"""0.3.25: faster classic mode (luminance-only veil removal, sparser estimate)."""
import cv2
import numpy as np

from processing import Enhancer, Settings

CLASSIC = Settings(True, .8, 0., .15, 1.3, .8, False, "classic")


def scene(width=640, height=360, seed=0):
    rng = np.random.default_rng(seed)
    image = cv2.GaussianBlur(rng.integers(40, 200, (height, width, 3), np.uint8), (0, 0), 5)
    image[:, :, 2] //= 2                      # underwater: little red
    cv2.rectangle(image, (80, 60), (300, 220), (40, 90, 60), -1)
    return image


def test_veil_removal_changes_luminance_only():
    frame = scene()
    output = Enhancer()._dehaze(frame, .8, 1 / 30)
    before, after = (cv2.cvtColor(image, cv2.COLOR_BGR2YCrCb).astype(int) for image in (frame, output))
    middle = (after[:, :, 0] > 8) & (after[:, :, 0] < 247)   # away from clipping
    assert int(np.abs(after[:, :, 1:] - before[:, :, 1:])[middle].max()) <= 3
    assert float(np.abs(after[:, :, 0] - before[:, :, 0]).mean()) > 1


def test_veil_estimate_follows_video_time():
    """Refreshed about 30 times per second of video, whatever the frame rate."""
    frame = scene()
    for fps, expected in ((30, 30), (60, 30), (120, 30)):
        enhancer, calls = Enhancer(), []
        original = enhancer._veil_estimate
        enhancer._veil_estimate = lambda *args: (calls.append(1), original(*args))[1]
        for _ in range(fps):
            enhancer.process(frame, CLASSIC, 1 / fps)
        assert expected - 3 <= len(calls) <= expected + 3


def test_cut_and_size_change_refresh_the_estimate():
    enhancer = Enhancer()
    enhancer.process(scene(), CLASSIC, 1 / 120)
    first = enhancer.veil_map
    enhancer.process(scene(960, 540), CLASSIC, 1 / 120)
    assert enhancer.veil_size == (540, 960) and enhancer.veil_map is not first
    enhancer.reset()
    assert enhancer.veil_map is None


def test_output_is_stable_between_estimates():
    """Same frame, 120 fps: reusing the estimate must not make the picture flicker."""
    enhancer, frame = Enhancer(), scene()
    outputs = [enhancer.process(frame, CLASSIC, 1 / 120) for _ in range(40)]
    assert float(cv2.absdiff(outputs[-1], outputs[-2]).mean()) < .6
    assert outputs[-1].shape == frame.shape and outputs[-1].dtype == np.uint8


def test_classic_through_the_high_rate_path():
    """0.3.26: the classic look, measured on a reduced copy and applied per frame."""
    import time
    import fast_path
    path = fast_path.FastPath(None, lambda backend, device: fast_path.Applier("cpu"))
    try:
        frame = scene(960, 540)
        settings = Settings(True, .8, 0., .15, 1.3, .8, False, "classic", ai_fast=True)
        for seq in range(1, 70):
            time.sleep(.01)
            output, info = path.process(frame, settings, seq, time.perf_counter())
        direct = Enhancer()
        for _ in range(20):
            reference = direct.process(frame, settings, 1 / 30)
        assert info["fast"] and info["ai_state"] == "applied" and "Clássico" in info["processor"]
        # The look (smooth part of the change) is reproduced; pixel-level
        # noise is amplified differently and is not compared.
        smooth = lambda a, b: float(np.abs(cv2.GaussianBlur(a.astype(np.float32) - b.astype(np.float32),
                                                            (0, 0), 4)).mean())
        assert smooth(output, reference) < .4 * smooth(frame, reference)
        # Switching treatment starts from a clean map.
        path.mode = "ai"
        _, info = path.process(frame, settings, 100, time.perf_counter())
        assert info["ai_state"] == "waiting"
    finally:
        path.close()


def test_engine_uses_the_path_for_classic_only_on_gpu():
    import fast_path

    class Stub:
        def __init__(self, gpu):
            self.gpu = gpu

    for gpu in (True, False):
        path = fast_path.FastPath(None, lambda backend, device, gpu=gpu: Stub(gpu))
        try:
            assert path.on_gpu(Settings(mode="classic", ai_fast=True)) is gpu
        finally:
            path.close()
