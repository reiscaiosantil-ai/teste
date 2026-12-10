"""High-rate path (0.3.23): the goal is 120 fps on a PC with a dedicated GPU.

The full pipeline costs tens of milliseconds per frame. Here it runs in
parallel, on a reduced copy of the newest frame, only to MEASURE what the
treatment does (color, contrast, veil). That is summarized as a smooth local
affine map (gain and offset per color on a coarse grid). Each displayed frame
then costs a single small graph on the GPU: current pixel × gain + offset.

Every displayed pixel comes from the current camera frame. What is given up
at this rate: temporal noise reduction, particle suppression, stabilization
and motion-checked reuse of the correction (the map follows the scene with a
short delay instead).
"""
from dataclasses import replace
from pathlib import Path
import os
import threading
import time

import cv2
import numpy as np

from rov_ai import list_adapters, best_adapter, adapter_label, GPU_LOCK
from temporal_restore import working_frame

MODEL = Path(__file__).parent / "models" / "aplicar_rapido.onnx"
GRID = (320, 180)        # where the map is fitted (width, height)
ANALYSIS = (640, 360)    # frame given to the full pipeline
# 0.3.26: the classic local contrast changes over shorter distances than the
# network's correction; a tighter fit reproduces it better (measured).
CLASSIC_FIT = {"radius": 2, "eps": 10.}
IDENTITY = np.concatenate([np.ones((1, 3, GRID[1], GRID[0]), np.float32),
                           np.zeros((1, 3, GRID[1], GRID[0]), np.float32)], 1)


def fit_map(source, treated, radius=6, eps=40., low=.4, high=3.):
    """Local affine map that turns `source` into `treated` (guided-filter fit).

    Where the picture is flat the gain falls back to the global contrast
    gain, never to zero: fine texture of the full-resolution frame is kept.
    Returns float32 [1, 6, h, w]: gains then offsets, in the frame's BGR order.
    """
    i = cv2.resize(source, GRID, interpolation=cv2.INTER_AREA).astype(np.float32)
    p = cv2.resize(treated, GRID, interpolation=cv2.INTER_AREA).astype(np.float32)
    size = (2 * radius + 1, 2 * radius + 1)
    mean_i, mean_p = cv2.blur(i, size), cv2.blur(p, size)
    cov = cv2.blur(i * p, size) - mean_i * mean_p
    var = cv2.blur(i * i, size) - mean_i * mean_i
    overall = np.clip(cov.reshape(-1, 3).sum(0) / (var.reshape(-1, 3).sum(0) + 1e-3), .7, 2.2)
    gain = np.clip((cov + eps * overall) / (var + eps), low, high)
    offset = mean_p - gain * mean_i
    both = np.concatenate([cv2.blur(gain, size), cv2.blur(offset, size)], 2)
    return np.ascontiguousarray(both.transpose(2, 0, 1)[None], np.float32)


def apply_map(frame, mapping, sharp=0.):
    """Reference implementation in NumPy/OpenCV (tests; slow)."""
    h, w = frame.shape[:2]
    full = [cv2.resize(mapping[0, c], (w, h), interpolation=cv2.INTER_LINEAR) for c in range(6)]
    x = frame.astype(np.float32)
    if sharp:
        x = x + np.float32(sharp) * (x - cv2.blur(x, (3, 3), borderType=cv2.BORDER_REFLECT_101))
    y = x * np.dstack(full[:3]) + np.dstack(full[3:])
    return np.clip(y + .5, 0, 255).astype(np.uint8)


class Applier:
    """The per-frame graph on DirectML (GPU) when available, else on the CPU.

    0.3.24: the session is built for one frame size, with every dimension
    fixed (DirectML is most reliable with static shapes), and rebuilt if the
    size changes. ROV_FAST_APPLY=cpu forces the CPU.
    """
    def __init__(self, backend="auto", device_id=-1):
        import onnxruntime as ort
        self.ort = ort
        self.adapter, self.fallback, self.session, self.size = None, "", None, None
        self.device_id = None
        forced = os.environ.get("ROV_FAST_APPLY", "").lower() == "cpu"
        if backend == "auto" and not forced and "DmlExecutionProvider" in ort.get_available_providers():
            adapters = list_adapters()
            device_id = int(device_id)
            if device_id < 0:
                self.adapter = best_adapter(adapters)
                device_id = self.adapter["index"] if self.adapter else 0
            else:
                self.adapter = next((a for a in adapters if a["index"] == device_id), None)
            self.device_id = device_id
        self.gpu = self.device_id is not None
        self.providers = ["DmlExecutionProvider" if self.gpu else "CPUExecutionProvider"]

    def _options(self, height, width):
        opts = self.ort.SessionOptions()
        opts.execution_mode = self.ort.ExecutionMode.ORT_SEQUENTIAL
        opts.enable_mem_pattern = False
        opts.intra_op_num_threads = int(os.environ.get("ROV_FAST_THREADS", max(2, min(4, (os.cpu_count() or 4) - 2))))
        for name, value in (("H", height), ("W", width), ("h", GRID[1]), ("w", GRID[0])):
            opts.add_free_dimension_override_by_name(name, int(value))
        return opts

    def _build(self, height, width):
        self.session = None
        if self.gpu:
            try:
                with GPU_LOCK:
                    self.session = self.ort.InferenceSession(str(MODEL), sess_options=self._options(height, width),
                        providers=[("DmlExecutionProvider", {"device_id": self.device_id}), "CPUExecutionProvider"])
            except Exception as exc:
                self.fallback = f"DirectML indisponível ({type(exc).__name__}); usando CPU"
        if self.session is None:
            self.session = self.ort.InferenceSession(str(MODEL), sess_options=self._options(height, width),
                                                     providers=["CPUExecutionProvider"])
        self.providers = self.session.get_providers()
        self.gpu = self.providers[0] == "DmlExecutionProvider"
        if not self.gpu:
            self.adapter = None
        self.size = (height, width)

    @property
    def description(self):
        text = "GPU " + (adapter_label(self.adapter) if self.adapter else "DirectML") if self.gpu else "CPU"
        return text + (" • " + self.fallback if self.fallback else "")

    def run(self, frame, mapping, sharp=0.):
        frame = np.ascontiguousarray(frame)
        if self.size != frame.shape[:2]:
            self._build(*frame.shape[:2])
        feeds = {"frame": frame[None], "mapa": mapping, "nitidez": np.array([sharp], np.float32)}
        if self.gpu:
            with GPU_LOCK:
                return self.session.run(None, feeds)[0][0]
        return self.session.run(None, feeds)[0][0]


class FastPath:
    def __init__(self, live_ai, applier_factory=Applier):
        self.live_ai = live_ai
        self.factory = applier_factory
        self.applier, self.applier_key = None, None
        self.condition = threading.Condition()
        self.pending = None
        self.closed = False
        self.target = None          # newest fitted map
        self.current = None         # map being applied (eased toward target)
        self.info = {}
        self.analysis_ms, self.analysis_hz, self.analysis_at = 0., 0., 0.
        self.last_submit = 0.
        self.last_time = None
        self.failed = False
        self.mode = None
        self.classic = None         # 0.3.26: classic treatment, analysis thread only
        self.classic_time = None
        self.thread = threading.Thread(target=self._analyse, name="ROV-analise", daemon=True)
        self.thread.start()

    def reset(self):
        with self.condition:
            self.pending = self.target = self.current = None
            self.info = {}
        self.last_time = None

    def _analyse(self):
        count, window = 0, time.perf_counter()
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.closed or self.pending is not None)
                if self.closed:
                    return
                frame, settings, seq, received = self.pending
                self.pending = None
            try:
                start = time.perf_counter()
                small = working_frame(frame, *ANALYSIS)
                if settings.mode == "ai":
                    self.live_ai.perf_level = 0
                    treated, info = self.live_ai.process(small, settings, seq, received)
                    fit = {}
                else:
                    # 0.3.26: the classic treatment measured the same way.
                    if self.classic is None:
                        from processing import Enhancer
                        self.classic = Enhancer()
                    elapsed = 1 / 30 if self.classic_time is None else received - self.classic_time
                    if not 0 < elapsed < 1:
                        self.classic.reset()
                        elapsed = 1 / 30
                    self.classic_time = received
                    treated = self.classic.process(small, settings, elapsed)
                    info = {"ai_state": "applied", "filter_error": False, "processor": "Clássico"}
                    fit = CLASSIC_FIT
                mapping = fit_map(small, treated, **fit)
                now = time.perf_counter()
                count += 1
                with self.condition:
                    self.target, self.info = mapping, info
                    self.analysis_ms, self.analysis_at = (now - start) * 1000, now
                    if now - window >= .5:
                        self.analysis_hz, count, window = count / (now - window), 0, now
                    self.failed = False
            except Exception:
                with self.condition:
                    self.failed = True

    def on_gpu(self, settings):
        """Create the per-frame step for these settings; True when it runs on the GPU."""
        key = (settings.backend, settings.device_id)
        if self.applier is None or key != self.applier_key:
            self.applier, self.applier_key = self.factory(*key), key
        return self.applier.gpu

    def process(self, frame, settings, seq, received):
        """Treated frame and information, for the frame given (in order)."""
        start = time.perf_counter()
        self.on_gpu(settings)
        if settings.mode != self.mode:
            self.reset()               # never ease one treatment's map into another
            self.mode, self.classic_time = settings.mode, None
        classic = settings.mode != "ai"
        dt = .008 if self.last_time is None else min(.25, max(.001, start - self.last_time))
        self.last_time = start
        with self.condition:
            # 0.3.24: the GPU serves ONE of the two jobs. Two DirectML sessions
            # running at the same time crashed the process (access violation)
            # on a GeForce MX350. With the per-frame step on the GPU, the
            # network analysis runs on the CPU; with it on the CPU, the
            # analysis keeps the executor chosen by the operator.
            backend = "cpu" if self.applier.gpu else settings.backend
            # An analysis on the CPU competes with capture and display for the
            # same cores: a slower map update costs less than lost frames.
            interval = 1 / 30 if classic else 1 / 5 if backend == "cpu" else 1 / 15
            if self.pending is None and start - self.last_submit >= interval:
                # Stabilization would move the treated view away from the source.
                self.pending = (frame, replace(settings, stabilize=0., backend=backend), seq, received)
                self.last_submit = start
                self.condition.notify()
            target, info, failed = self.target, dict(self.info), self.failed
            analysis_ms, analysis_hz, analysis_at = self.analysis_ms, self.analysis_hz, self.analysis_at
        if target is not None:
            if self.current is None:
                self.current = IDENTITY
            # A new analysis eases in over ~0.1 s instead of popping.
            self.current = self.current + np.float32(1 - np.exp(-dt / .1)) * (target - self.current)
        mapping = IDENTITY if self.current is None else self.current
        output = self.applier.run(frame, mapping,
                                  0. if classic else min(1., getattr(settings, "ai_sharp", 0.) * 1.5))
        state = info.get("ai_state", "waiting") if target is not None else "waiting"
        if state not in ("applied", "global", "temporal", "black"):
            state = "applied" if target is not None else "waiting"
        info.update(ai_state=state, ai_ms=analysis_ms, ai_fps=analysis_hz,
                    ai_age_ms=(start - analysis_at) * 1000 if analysis_at else 0.,
                    filter_error=bool(failed or info.get("filter_error")), fast=True,
                    fast_gpu=self.applier.gpu, apply_ms=(time.perf_counter() - start) * 1000,
                    processor="Taxa alta • aplicação na " + self.applier.description +
                              " • análise " + str(info.get("processor", "iniciando")))
        info.pop("transfer_ms", None), info.pop("finish_ms", None), info.pop("temporal_ms", None)
        return output, info

    def close(self):
        with self.condition:
            self.closed = True
            self.pending = None
            self.condition.notify()
        self.thread.join(timeout=2)
