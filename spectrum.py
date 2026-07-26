#!/usr/bin/env python3
"""spectrum — a real-time audio spectrum visualizer and player for the terminal.

Two modes:

    python spectrum.py                 # live: visualize your default input/mic
    python spectrum.py song.wav        # play an audio file and visualize it

Playback + file decoding uses soundfile (libsndfile), so WAV/FLAC/OGG work out
of the box. Live mode captures whatever your default input device hears.

Both modes need numpy + sounddevice; file playback also needs soundfile.
"""
from __future__ import annotations

import argparse
import shutil
import sys
import threading
import time

try:
    import numpy as np
except ImportError:  # pragma: no cover
    np = None

try:
    import sounddevice as sd
except ImportError:  # pragma: no cover
    sd = None

try:
    import soundfile as sf
except ImportError:  # pragma: no cover
    sf = None

FFT_SIZE = 2048            # samples fed to each FFT
FMIN, FMAX = 30.0, 16000.0  # frequency range spread across the bars
BLOCKS = " ▁▂▃▄▅▆▇█"       # partial vertical blocks (9 levels)

RESET = "\x1b[0m"
HIDE_CURSOR = "\x1b[?25l"
SHOW_CURSOR = "\x1b[?25h"
CLEAR = "\x1b[2J"
HOME = "\x1b[H"


class Ring:
    """A tiny lock-guarded rolling buffer of the most recent mono samples."""

    def __init__(self, size: int):
        self.buf = np.zeros(size, dtype=np.float32)
        self.lock = threading.Lock()

    def push(self, block: "np.ndarray") -> None:
        n = len(block)
        with self.lock:
            if n >= len(self.buf):
                self.buf = block[-len(self.buf):].astype(np.float32)
            else:
                self.buf = np.roll(self.buf, -n)
                self.buf[-n:] = block

    def snapshot(self) -> "np.ndarray":
        with self.lock:
            return self.buf.copy()


def compute_bars(samples: "np.ndarray", sr: int, nbars: int) -> "np.ndarray":
    """FFT the window and fold it into `nbars` log-spaced frequency bands (0..1)."""
    windowed = samples * np.hanning(len(samples))
    spec = np.abs(np.fft.rfft(windowed))
    freqs = np.fft.rfftfreq(len(samples), 1.0 / sr)

    edges = np.logspace(np.log10(FMIN), np.log10(min(FMAX, sr / 2)), nbars + 1)
    bars = np.zeros(nbars, dtype=np.float32)
    for i in range(nbars):
        mask = (freqs >= edges[i]) & (freqs < edges[i + 1])
        if mask.any():
            bars[i] = spec[mask].mean()

    bars = 20.0 * np.log10(bars + 1e-6)   # to dB
    bars = np.clip((bars + 60.0) / 60.0, 0.0, 1.0)  # map ~[-60,0] dB -> [0,1]
    return bars


def color_for(frac: float) -> str:
    """Green (bottom) -> yellow -> red (top) gradient for a spectrum-analyzer look."""
    if frac < 0.5:
        r = int(2 * frac * 255)
        g = 255
    else:
        r = 255
        g = int((1.0 - frac) * 2 * 255)
    return f"\x1b[38;2;{r};{g};{40}m"


def render(bars: "np.ndarray", rows: int, cols: int, bar_w: int, header: str) -> str:
    nbars = len(bars)
    lines = [header, ""]
    for r in range(rows - 1, -1, -1):            # top row down to bottom
        frac_pos = (r + 0.5) / rows
        color = color_for(frac_pos)
        cells = []
        for v in bars:
            level = int(round(np.clip(v * rows - r, 0.0, 1.0) * 8))
            cells.append(BLOCKS[level] * bar_w)
        lines.append(color + "".join(cells) + RESET)
    # trim each line to terminal width just in case
    return "\n".join(line[:cols + 20] for line in lines)


def make_header(mode: str, extra: str = "") -> str:
    bar = "\x1b[38;2;120;200;255m"
    return f"{bar}♪ spectrum{RESET}  ·  {mode}{('  ·  ' + extra) if extra else ''}  ·  Ctrl-C to quit"


# --------------------------------------------------------------------------- #
# Shared visualizer loop
# --------------------------------------------------------------------------- #
def visualize(ring: Ring, sr: int, mode: str, progress=None, fps: int = 30) -> None:
    smoothed = None
    auto_max = 1e-6
    sys.stdout.write(HIDE_CURSOR + CLEAR)
    budget = 1.0 / fps
    try:
        while True:
            if progress is not None and progress.get("done"):
                break
            t0 = time.time()
            size = shutil.get_terminal_size((100, 30))
            rows = max(6, size.lines - 4)
            bar_w = 2
            nbars = max(8, (size.columns) // bar_w)

            bars = compute_bars(ring.snapshot(), sr, nbars)

            # auto-gain so quiet and loud tracks both fill the display
            peak = float(bars.max())
            auto_max = max(peak, auto_max * 0.96)
            if auto_max > 1e-4:
                bars = np.clip(bars / auto_max, 0.0, 1.0)

            # attack fast, decay slow -> lively but smooth bars
            if smoothed is None or len(smoothed) != nbars:
                smoothed = bars
            else:
                smoothed = np.where(bars > smoothed, bars,
                                    smoothed * 0.80 + bars * 0.20)

            extra = progress["text"] if progress else ""
            frame = render(smoothed, rows, size.columns, bar_w,
                           make_header(mode, extra))
            sys.stdout.write(HOME + frame)
            sys.stdout.flush()

            dt = time.time() - t0
            if dt < budget:
                time.sleep(budget - dt)
    except KeyboardInterrupt:
        pass
    finally:
        sys.stdout.write(SHOW_CURSOR + RESET + "\n")
        sys.stdout.flush()


# --------------------------------------------------------------------------- #
# Live (microphone / input device) mode
# --------------------------------------------------------------------------- #
def run_live(args) -> int:
    sr = args.rate
    ring = Ring(FFT_SIZE)

    def cb(indata, frames, time_info, status):  # noqa: ARG001
        ring.push(indata[:, 0].copy())

    try:
        with sd.InputStream(channels=1, samplerate=sr, blocksize=1024, callback=cb):
            visualize(ring, sr, "live input")
    except Exception as e:  # noqa: BLE001
        sys.exit(f"Could not open input device: {e}")
    return 0


# --------------------------------------------------------------------------- #
# File playback mode
# --------------------------------------------------------------------------- #
def fmt_time(sec: float) -> str:
    return f"{int(sec) // 60}:{int(sec) % 60:02d}"


def run_play(path: str, args) -> int:
    if sf is None:
        sys.exit("File playback needs soundfile.  Install it with:  pip install soundfile")
    try:
        data, sr = sf.read(path, dtype="float32", always_2d=True)
    except Exception as e:  # noqa: BLE001
        sys.exit(f"Could not read audio file: {e}")

    frames_total = len(data)
    duration = frames_total / sr
    mono = data.mean(axis=1)
    ring = Ring(FFT_SIZE)
    progress = {"pos": 0, "done": False, "text": ""}

    def cb(outdata, frames, time_info, status):  # noqa: ARG001
        i = progress["pos"]
        chunk = data[i:i + frames]
        n = len(chunk)
        outdata[:n] = chunk
        if n < frames:
            outdata[n:] = 0
            raise sd.CallbackStop
        ring.push(mono[i:i + frames])
        progress["pos"] = i + frames
        played = progress["pos"] / sr
        filled = int(24 * played / duration) if duration else 0
        bar = "█" * filled + "─" * (24 - filled)
        progress["text"] = f"{fmt_time(played)} {bar} {fmt_time(duration)}"

    def on_finish():
        progress["done"] = True

    try:
        with sd.OutputStream(channels=data.shape[1], samplerate=sr,
                             blocksize=1024, callback=cb, finished_callback=on_finish):
            visualize(ring, sr, f"playing {path.split('/')[-1]}", progress)
    except Exception as e:  # noqa: BLE001
        sys.exit(f"Could not open output device: {e}")
    return 0


def main() -> int:
    if np is None or sd is None:
        sys.exit("This needs numpy and sounddevice.  Install them with:  "
                 "pip install -r requirements.txt")

    p = argparse.ArgumentParser(
        description="Real-time terminal audio spectrum visualizer and player.")
    p.add_argument("file", nargs="?", default=None,
                   help="audio file to play (WAV/FLAC/OGG). Omit for live input.")
    p.add_argument("-r", "--rate", type=int, default=44100,
                   help="sample rate for live input mode (default: 44100)")
    args = p.parse_args()

    if args.file:
        return run_play(args.file, args)
    return run_live(args)


if __name__ == "__main__":
    raise SystemExit(main())
