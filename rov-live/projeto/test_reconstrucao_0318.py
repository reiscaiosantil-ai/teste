"""0.3.18: EXPERIMENTAL generative reconstruction, export only, clearly marked."""
import cv2
import numpy as np

import reconstruct
from export_video import export


def test_sizes_limit_the_network_and_double_small_sources():
    assert reconstruct.sizes(960, 540) == ((640, 360), (1280, 720))
    assert reconstruct.sizes(1920, 1080) == ((640, 360), (1920, 1080))
    assert reconstruct.sizes(480, 270) == ((480, 270), (960, 540))


def test_reconstruction_removes_blocks_and_keeps_the_picture():
    rng = np.random.default_rng(3)
    clean = cv2.GaussianBlur(rng.integers(40, 210, (120, 160, 3), dtype=np.uint8), (0, 0), 5)
    blocky = cv2.resize(cv2.resize(clean, (20, 15), interpolation=cv2.INTER_AREA), (160, 120),
                        interpolation=cv2.INTER_NEAREST)
    out = reconstruct.Reconstructor('cpu').process(blocky)
    assert out.shape == (240, 320, 3)
    def steps(image):                      # mean jump across the 8-pixel block borders
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.float32)
        return float(np.abs(np.diff(gray, axis=1)).max(axis=1).mean())
    assert steps(out) < steps(cv2.resize(blocky, (320, 240), interpolation=cv2.INTER_NEAREST)) * .7
    same = cv2.resize(out, (160, 120), interpolation=cv2.INTER_AREA).astype(np.float32)
    assert float(np.abs(same - blocky).mean()) < 12       # same scene, not a new one


def test_export_excerpt_carries_the_notice(tmp_path):
    source, dest = tmp_path / 'a.mp4', tmp_path / 'b.mp4'
    writer = cv2.VideoWriter(str(source), cv2.VideoWriter_fourcc(*'mp4v'), 10, (160, 120))
    for i in range(12):
        writer.write(np.full((120, 160, 3), 60 + 10 * i, np.uint8))
    writer.release()
    count = export(str(source), str(dest), backend='cpu', reconstruct=True, start_s=.5, seconds=.3)
    assert count == 3
    capture = cv2.VideoCapture(str(dest))
    ok, frame = capture.read()
    assert ok and frame.shape == (240, 320, 3)
    # Started at the chosen second: brighter than the same export from frame 0.
    first = tmp_path / 'c.mp4'
    export(str(source), str(first), backend='cpu', reconstruct=True, seconds=.1)
    _, early = cv2.VideoCapture(str(first)).read()
    assert float(frame[40:120].mean()) > float(early[40:120].mean()) + 15
    band = frame[-22:, 40:-40].astype(np.float32)
    assert float(band.std()) > 12 and float(frame[40:120].astype(np.float32).std()) < 8
