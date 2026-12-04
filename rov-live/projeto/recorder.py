"""Live recording (0.3.21): the treated picture and the original, side by
side in time, as two MP4 files without audio.

Frames reach the screen at an irregular rate, but a video file has a fixed
one. The recorder keeps real time: for each new frame it writes as many
copies as the clock asks for (usually one, sometimes two after a slow frame,
none when frames come faster than the file rate). Encoding runs on its own
thread with a short queue; if the computer cannot keep up, frames are
dropped from the file (and repeated in time) instead of delaying the live
picture.
"""
import queue
import threading
import time
from pathlib import Path

import cv2


def folder(base):
    """Recordings folder beside the logs folder (pendrive or temp)."""
    path = Path(base).parent / "gravacoes"
    try:
        path.mkdir(parents=True, exist_ok=True)
        return path
    except OSError:
        return Path(base)


class Recorder:
    def __init__(self, directory, fps=25, original=True, stamp=None):
        self.fps = float(fps)
        stamp = stamp or time.strftime("%Y%m%d_%H%M%S")
        directory = Path(directory)
        self.paths = {"tratado": directory / f"rov_live_{stamp}_tratado.mp4"}
        if original:
            self.paths["original"] = directory / f"rov_live_{stamp}_original.mp4"
        self.writers = {}
        self.sizes = {}
        self.queue = queue.Queue(maxsize=4)
        self.started = None
        self.written = 0
        self.dropped = 0
        self.error = ""
        self.thread = threading.Thread(target=self._run, name="ROV-gravacao", daemon=True)
        self.thread.start()

    def seconds(self):
        return 0. if self.started is None else time.perf_counter() - self.started

    def add(self, treated, original=None):
        """Called for each new frame shown; never blocks the interface."""
        now = time.perf_counter()
        if self.started is None:
            self.started = now
        try:
            self.queue.put_nowait((now, {"tratado": treated, "original": original}))
        except queue.Full:
            self.dropped += 1

    def _write(self, name, frame, copies):
        if frame is None or name not in self.paths:
            return
        writer = self.writers.get(name)
        if writer is None:
            h, w = frame.shape[:2]
            size = (w - w % 2, h - h % 2)
            writer = cv2.VideoWriter(str(self.paths[name]), cv2.VideoWriter_fourcc(*"mp4v"),
                                     self.fps, size)
            if not writer.isOpened():
                raise RuntimeError("Não foi possível criar " + self.paths[name].name)
            self.writers[name], self.sizes[name] = writer, size
        size = self.sizes[name]
        if (frame.shape[1], frame.shape[0]) != size:
            # The source changed size (a resized window): keep the file's size.
            frame = cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
        for _ in range(copies):
            writer.write(frame)

    def _run(self):
        try:
            while True:
                item = self.queue.get()
                if item is None:
                    break
                moment, frames = item
                due = int((moment - self.started) * self.fps) + 1
                copies = min(max(0, due - self.written), int(self.fps * 2))
                if copies:
                    for name, frame in frames.items():
                        self._write(name, frame, copies)
                    self.written += copies
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__
        finally:
            for writer in self.writers.values():
                writer.release()

    def stop(self):
        """Finish the files; returns the paths actually written."""
        try:
            self.queue.put(None, timeout=2)
        except queue.Full:
            pass
        self.thread.join(timeout=10)
        return [path for name, path in self.paths.items() if name in self.writers and path.exists()]
