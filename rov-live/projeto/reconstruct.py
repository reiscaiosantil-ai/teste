"""EXPERIMENTAL generative reconstruction for offline export (0.3.18).

Unlike every other stage of ROV Live, this one INVENTS detail: a compact
Real-ESRGAN network (realesr-general-x4v3, BSD-3-Clause) redraws edges and
textures from what it learned on other images. The picture looks cleaner and
sharper, but a crack, weld or plate number may differ from reality. It is
never used live or by default, and the exported video carries a visible
notice. Runs offline from models/realesr_general_x4v3.onnx.
"""
import os
import time
from pathlib import Path

import cv2
import numpy as np

MODEL = Path(__file__).parent / 'models' / 'realesr_general_x4v3.onnx'
NOTICE = 'RECONSTRUCAO EXPERIMENTAL - CONTEM DETALHE GERADO POR IA'


def sizes(width, height, limit=640):
    """(network input size, output size). The frame is reduced to at most
    `limit` wide for the network (cost grows with area); the result is twice
    that size, or the source size when the source is larger. Even numbers."""
    scale = min(1., limit / width)
    nw, nh = max(16, round(width * scale)), max(16, round(height * scale))
    ow, oh = (2 * nw, 2 * nh) if 2 * nw > width else (width, height)
    return (nw, nh), (ow - ow % 2, oh - oh % 2)


class Reconstructor:
    def __init__(self, backend='auto', device_id=0, limit=640):
        import onnxruntime as ort
        if not MODEL.is_file():
            raise RuntimeError('Modelo de reconstrução ausente (models/realesr_general_x4v3.onnx).')
        self.limit = int(limit)
        options = ort.SessionOptions()
        options.intra_op_num_threads = int(os.environ.get('ROV_RECON_THREADS', max(1, (os.cpu_count() or 2) - 1)))
        self.session = None
        self.note = ''
        if backend == 'auto' and 'DmlExecutionProvider' in ort.get_available_providers():
            try:
                dml = ort.SessionOptions()
                dml.enable_mem_pattern = False
                dml.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
                self.session = ort.InferenceSession(str(MODEL), sess_options=dml, providers=[
                    ('DmlExecutionProvider', {'device_id': max(0, int(device_id))}), 'CPUExecutionProvider'])
            except Exception as exc:
                self.note = f'DirectML indisponível ({type(exc).__name__}); usando CPU'
        if self.session is None:
            self.session = ort.InferenceSession(str(MODEL), sess_options=options,
                                                providers=['CPUExecutionProvider'])
        self.options = options
        self.providers = self.session.get_providers()
        self.milliseconds = 0.

    def process(self, frame):
        """BGR uint8 in, reconstructed BGR uint8 out (size from sizes())."""
        h, w = frame.shape[:2]
        (nw, nh), (ow, oh) = sizes(w, h, self.limit)
        small = frame if (nw, nh) == (w, h) else cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_AREA)
        tensor = np.ascontiguousarray(small[:, :, ::-1].transpose(2, 0, 1)[None], np.float32) / 255
        start = time.perf_counter()
        try:
            result = self.session.run(None, {'input': tensor})[0]
        except Exception as exc:
            if self.providers[0] == 'CPUExecutionProvider':
                raise
            # The GPU driver refused this size: continue on the CPU.
            import onnxruntime as ort
            self.note = f'GPU falhou ({type(exc).__name__}); usando CPU'
            self.session = ort.InferenceSession(str(MODEL), sess_options=self.options,
                                                providers=['CPUExecutionProvider'])
            self.providers = self.session.get_providers()
            result = self.session.run(None, {'input': tensor})[0]
        self.milliseconds = (time.perf_counter() - start) * 1000
        image = np.clip(result[0].transpose(1, 2, 0)[:, :, ::-1] * 255 + .5, 0, 255).astype(np.uint8)
        return cv2.resize(image, (ow, oh), interpolation=cv2.INTER_AREA)


def stamp(frame):
    """Visible notice on every exported frame: this picture has generated detail."""
    h, w = frame.shape[:2]
    scale = max(.4, w / 1900)
    thickness = max(1, round(scale * 1.6))
    (tw, th), base = cv2.getTextSize(NOTICE, cv2.FONT_HERSHEY_SIMPLEX, scale, thickness)
    x, y = (w - tw) // 2, h - base - max(6, h // 90)
    band = frame[y - th - 6:y + base + 4, x - 10:x + tw + 10]
    cv2.addWeighted(band, .35, np.zeros_like(band), .65, 0, dst=band)
    cv2.putText(frame, NOTICE, (x, y), cv2.FONT_HERSHEY_SIMPLEX, scale, (120, 220, 255), thickness, cv2.LINE_AA)
    return frame
