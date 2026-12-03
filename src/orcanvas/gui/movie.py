"""Write animations (GIF, MP4) from rendered frames, and drive the viewer to render them.

GIF needs only Pillow. MP4 (H.264) needs an ffmpeg executable: the one bundled with the
optional ``imageio-ffmpeg`` package (``pip install orcanvas[video]``), else ``ffmpeg`` on PATH.
Frames are streamed: MP4 frames go straight to ffmpeg; GIF frames are kept as 8-bit palette
images (one byte per pixel) until the file is written.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

import numpy as np

#: GIF frames are held in memory; above this many the export is refused (use MP4)
GIF_MAX_FRAMES = 1500


def ffmpeg_executable() -> str | None:
    """Path of an ffmpeg that can write H.264, or None."""
    try:
        import imageio_ffmpeg  # type: ignore[import-not-found]

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).is_file():
            return exe
    except Exception:  # noqa: BLE001 - not installed or no binary for this platform
        pass
    return shutil.which("ffmpeg")


def mp4_available() -> bool:
    return ffmpeg_executable() is not None


class MovieError(RuntimeError):
    pass


class MovieWriter:
    """Collects RGB frames (H, W, 3 uint8) of one size and writes a GIF or an MP4."""

    def __init__(self, path: str | Path, fps: float, *, loop: bool = True) -> None:
        self.path = Path(path)
        self.fps = max(1.0, float(fps))
        self.loop = loop
        self.kind = self.path.suffix.lower().lstrip(".")
        if self.kind not in ("gif", "mp4"):
            raise MovieError(f"unsupported animation format {self.path.suffix!r} (use .gif or .mp4)")
        self.count = 0
        self._size: tuple[int, int] | None = None     # (w, h) after making it even (MP4)
        self._gif: list = []
        self._palette = None
        self._proc: subprocess.Popen | None = None
        self._tmp = self.path.with_name(self.path.name + ".part")

    # ------------------------------------------------------------------ frames
    def add(self, rgb: np.ndarray) -> None:
        arr = np.ascontiguousarray(np.asarray(rgb)[..., :3], dtype=np.uint8)
        h, w = arr.shape[:2]
        if self._size is None:
            if self.kind == "mp4":       # yuv420p needs even sizes
                w, h = w - (w % 2), h - (h % 2)
            self._size = (w, h)
            if self.kind == "mp4":
                self._start_ffmpeg()
        w, h = self._size
        if arr.shape[1] < w or arr.shape[0] < h:
            raise MovieError(f"frame {self.count + 1} is smaller than the first one")
        arr = np.ascontiguousarray(arr[:h, :w])
        if self.kind == "gif":
            if self.count >= GIF_MAX_FRAMES:
                raise MovieError(f"a GIF is limited to {GIF_MAX_FRAMES} frames; use MP4 or a larger stride")
            self._add_gif(arr)
        else:
            try:
                assert self._proc is not None and self._proc.stdin is not None
                self._proc.stdin.write(arr.tobytes())
            except (BrokenPipeError, OSError) as exc:
                raise MovieError(f"ffmpeg stopped: {self._ffmpeg_error() or exc}") from exc
        self.count += 1

    def prime_palette(self, samples: list[np.ndarray]) -> None:
        """GIF: one palette for the whole film, from sample frames (no colour flicker)."""
        if self.kind != "gif" or not samples:
            return
        from PIL import Image

        tiles = [np.ascontiguousarray(np.asarray(a)[..., :3], dtype=np.uint8) for a in samples]
        h = min(t.shape[0] for t in tiles)
        mosaic = np.concatenate([t[:h] for t in tiles], axis=1)
        self._palette = Image.fromarray(mosaic, "RGB").quantize(colors=255, method=Image.Quantize.MEDIANCUT)

    def _add_gif(self, arr: np.ndarray) -> None:
        from PIL import Image

        img = Image.fromarray(arr, "RGB")
        if self._palette is None:
            self.prime_palette([arr])
        self._gif.append(img.quantize(palette=self._palette, dither=Image.Dither.NONE))

    def _start_ffmpeg(self) -> None:
        exe = ffmpeg_executable()
        if exe is None:
            raise MovieError("MP4 needs ffmpeg (pip install imageio-ffmpeg, or ffmpeg on PATH)")
        w, h = self._size
        cmd = [exe, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
               "-r", f"{self.fps:g}", "-i", "-", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
               "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-f", "mp4", str(self._tmp)]
        kw = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
        self._proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.PIPE, **kw)

    def _ffmpeg_error(self) -> str:
        if self._proc is None or self._proc.stderr is None:
            return ""
        try:
            self._proc.wait(timeout=5)
            return self._proc.stderr.read().decode("utf-8", "replace").strip()[-400:]
        except Exception:  # noqa: BLE001
            return ""

    # ------------------------------------------------------------------ finish
    def close(self) -> Path:
        """Write the file (atomically: a ``.part`` file is renamed at the end)."""
        if self.count == 0:
            self.abort()
            raise MovieError("no frames")
        if self.kind == "gif":
            first, rest = self._gif[0], self._gif[1:]
            first.save(str(self._tmp), format="GIF", save_all=True, append_images=rest,
                       duration=max(20, int(round(1000.0 / self.fps))), loop=0 if self.loop else 1,
                       disposal=1, optimize=False)
            self._gif = []
        else:
            assert self._proc is not None and self._proc.stdin is not None
            self._proc.stdin.close()
            rc = self._proc.wait()
            if rc != 0:
                err = self._proc.stderr.read().decode("utf-8", "replace").strip()[-400:] if self._proc.stderr else ""
                self._tmp.unlink(missing_ok=True)
                raise MovieError(f"ffmpeg failed ({rc}): {err}")
        self._tmp.replace(self.path)
        return self.path

    def abort(self) -> None:
        """Stop and leave no file behind."""
        self._gif = []
        if self._proc is not None:
            try:
                if self._proc.stdin is not None:
                    self._proc.stdin.close()
            except OSError:
                pass
            try:
                self._proc.kill()
                self._proc.wait(timeout=5)
            except Exception:  # noqa: BLE001
                pass
        self._tmp.unlink(missing_ok=True)


# ---------------------------------------------------------------------- captions
def draw_caption(rgb: np.ndarray, text: str, *, scale: float = 1.0, dark_background: bool = False) -> np.ndarray:
    """``rgb`` with ``text`` in the lower-left corner (Latin text; Pillow's own font)."""
    if not text:
        return rgb
    from PIL import Image, ImageDraw, ImageFont

    img = Image.fromarray(np.ascontiguousarray(rgb[..., :3]), "RGB")
    size = max(int(round(13 * scale)), img.height // 34)     # readable on large frames too
    try:
        font = ImageFont.load_default(size=size)
    except TypeError:                      # Pillow < 10.1
        font = ImageFont.load_default()
    d = ImageDraw.Draw(img)
    pad = max(int(round(8 * scale)), size // 2)
    _x0, y0, _x1, y1 = d.textbbox((0, 0), text, font=font)
    colour = (235, 235, 235) if dark_background else (30, 41, 59)
    d.text((pad, img.height - pad - (y1 - y0) - y0), text, fill=colour, font=font)
    return np.asarray(img)


# ---------------------------------------------------------------------- frame sources
@dataclass
class MovieFrame:
    coords: np.ndarray
    caption: str = ""


def vibration_frames(eq: np.ndarray, mode: np.ndarray, amplitude: float, *, periods: int, per_period: int,
                     caption: str = "") -> list[MovieFrame]:
    """``periods`` full periods of ``eq + amplitude * sin(phase) * mode`` (loops seamlessly)."""
    n = max(1, int(periods)) * max(4, int(per_period))
    eq = np.asarray(eq, float)
    mode = np.asarray(mode, float)
    return [MovieFrame(eq + amplitude * np.sin(2 * np.pi * k / per_period) * mode, caption) for k in range(n)]


def trajectory_indices(n_frames: int, start: int, end: int, stride: int, *, bounce: bool = False) -> list[int]:
    """Frame numbers start..end (inclusive, 0-based) every ``stride``; ``bounce`` plays back again."""
    if n_frames <= 0:
        return []
    start = min(max(0, start), n_frames - 1)
    end = min(max(start, end), n_frames - 1)
    idx = list(range(start, end + 1, max(1, stride)))
    if idx[-1] != end:
        idx.append(end)
    if bounce and len(idx) > 2:
        idx += idx[-2:0:-1]
    return idx


def auto_stride(n: int, target: int = 300) -> int:
    return max(1, int(np.ceil(n / max(1, target))))


# ---------------------------------------------------------------------- rendering
def render_movie(viewer, frames: Iterable[MovieFrame], writer: MovieWriter, *, scale: int = 1,
                 background: str = "white", rebond: bool = False, captions: bool = True,
                 fit_all: bool = True, progress: Callable[[int], bool] | None = None) -> int:
    """Render ``frames`` with ``viewer`` into ``writer``. ``fit_all`` zooms out so that every frame
    stays in view. ``progress(i)`` returns False to cancel (the writer is then aborted). Returns the number of frames written. The caller restores
    the geometry shown afterwards."""
    frames = list(frames)
    pts = np.concatenate([np.asarray(f.coords, float) for f in frames]) if (fit_all and frames) else None
    with viewer.movie_session(background=background, fit_points=pts):
        try:
            if writer.kind == "gif" and frames:
                samples = []
                for k in sorted({0, len(frames) // 2, len(frames) - 1}):
                    viewer.update_coordinates(frames[k].coords, rebond=rebond)
                    img = viewer.capture_frame(scale=scale)
                    if captions and frames[k].caption:
                        img = draw_caption(img, frames[k].caption, scale=scale,
                                           dark_background=viewer.movie_dark_background)
                    samples.append(img)
                writer.prime_palette(samples)
            for i, fr in enumerate(frames):
                if progress is not None and not progress(i):
                    writer.abort()
                    return -1
                viewer.update_coordinates(fr.coords, rebond=rebond)
                img = viewer.capture_frame(scale=scale)
                if captions and fr.caption:
                    img = draw_caption(img, fr.caption, scale=scale, dark_background=viewer.movie_dark_background)
                writer.add(img)
        except BaseException:
            writer.abort()
            raise
    writer.close()
    return writer.count

