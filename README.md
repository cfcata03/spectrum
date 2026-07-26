# spectrum

![Python](https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white)
![NumPy](https://img.shields.io/badge/NumPy-013243?style=flat-square&logo=numpy&logoColor=white)
![sounddevice](https://img.shields.io/badge/sounddevice-PortAudio-orange?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-yellow?style=flat-square)

A real-time **audio spectrum visualizer** and player for the terminal. It draws
a classic bar-graph spectrum analyzer with a green→yellow→red gradient, log-spaced
frequency bands, auto-gain, and smooth attack/decay animation — either from a
file it plays back, or live from whatever your microphone/input device hears.

## Demo

![spectrum demo](assets/demo.svg)

> A single rendered frame. The bars animate in real time — record an animated GIF
> with [`vhs`](https://github.com/charmbracelet/vhs) or
> [asciinema](https://asciinema.org/) and drop it in above.

## Features

- **Two modes** — play an audio file, or visualize live input in real time
- **FFT spectrum** folded into log-spaced bands (matches how we hear pitch)
- **Auto-gain** so quiet and loud tracks both fill the display
- **Attack/decay smoothing** for lively-but-smooth bars, plus a peak color gradient
- **Playback progress bar** with elapsed / total time in file mode
- Resizes live to your terminal — bar count and height follow the window
- WAV / FLAC / OGG playback via **soundfile** (libsndfile)

## Install

```bash
pip install -r requirements.txt
```

> `sounddevice` needs PortAudio. It ships with the wheel on macOS/Windows; on
> Linux install it with `sudo apt install libportaudio2`.

## Usage

```bash
python spectrum.py                 # live: visualize your default mic/input
python spectrum.py song.wav        # play a file and visualize it
python spectrum.py track.flac
python spectrum.py -r 48000        # live mode at a specific sample rate
```

Press **Ctrl-C** to quit.

> **Tip:** to visualize music that's *already playing* on your computer, point
> your system's input at a loopback device (e.g. BlackHole on macOS, or
> "Stereo Mix" on Windows) and run live mode.

## How it works

Audio flows through a small lock-guarded ring buffer of the most recent 2048
samples. Each frame the visualizer takes a snapshot, applies a Hann window, runs
an `rfft`, and averages the magnitudes into log-spaced frequency bands from 30 Hz
up. Bands are converted to dB, normalized by a slowly-decaying running peak
(auto-gain), then rendered with partial block characters (`▁▂▃▄▅▆▇█`) so each bar
has sub-cell resolution. In file mode the same buffer is fed from the playback
callback, keeping the bars perfectly in sync with what you hear.

## Requirements

- Python 3.8+
- A terminal with 24-bit color support
