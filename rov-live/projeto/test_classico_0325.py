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
