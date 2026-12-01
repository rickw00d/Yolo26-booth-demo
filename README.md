# YOLO26 Real-time AI Vision Booth Demo

**English** | [繁體中文](README.zh-TW.md) | [简体中文](README.zh-CN.md)

This is a trade-show booth demo that runs real-time object recognition from a USB camera. The front end is a full-screen browser dashboard and the back end is FastAPI. All AI runs on the device (Ultralytics YOLO26/YOLOE plus an Ollama vision-language model), so no internet connection is needed.
It was developed on a Windows laptop (RTX 4060 8GB) and has been ported to and tested on NVIDIA GB10.

## Features

| Feature | Description | Key |
|---|---|---|
| Object detection | YOLO26 detects 80 classes, with track IDs, motion trails and bilingual labels | `1` |
| Instance segmentation | Translucent object masks | `2` |
| Human pose | 17-keypoint skeleton | `3` |
| Multi-model | Segmentation and pose models run together | `4` |
| Open vocabulary | Type anything ("red cup, glasses", in English or Chinese). An LLM translates it and YOLOE finds it, with no retraining | `5` |
| Facial expression | Reads 8 facial expressions (neutral, happy, surprised, sad, angry, disgusted, afraid, contempt) on frontal faces with the FER+ model. Runs on the unblurred frame, so labels still show when face blur is on. Meant as an opt-in mode with its own notice | `6` |
| Ask AI | An on-device VLM looks at the live frame and streams its answer. Chinese answers are converted on the fly with OpenCC: `s2twp` for Traditional (Taiwan), `tw2sp` for Simplified (Mainland) | `D` (describe) |
| Item challenge | Show 5 requested items to the camera within 30 s, with score and leaderboard | `G` |
| CPU vs GPU | Runs the same frame on CPU and on GPU | `B` |
| Face blur | Pixelates every face, including people far away or facing away | `P` |
| Camera / stream | Switches between the USB camera and a live stream (e.g. a YouTube live cam) | `C` |
| Language toggle | Traditional Chinese / Simplified Chinese / English. Switches the UI, the on-video labels and the AI answer language together | `L` |
| Idle attract screen | Shows a greeting when nobody has been seen for a while | auto |
| Hide panel / Fullscreen / Snapshot | Snapshots are saved to `snapshots/` | `H` / `F` / `S` |

## Quick start (Windows)

```powershell
python -m venv .venv
.venv\Scripts\pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
.venv\Scripts\pip install -r requirements.txt
# A vision-capable Ollama model; the default config uses ornith-1.5:9b (Apache 2.0).
# Any other vision model works too, e.g. `ollama pull qwen2.5vl:7b`, then edit ollama.vlm_model.
.venv\Scripts\python run.py
```

Then open <http://localhost:8000> and press `F` for fullscreen.
At the booth, run `start_demo.bat` instead. It restarts the app automatically if it crashes.

- YOLO weights download on first use. **Before the show, switch through all six modes once while online.** The expression model (`emotion-ferplus-8.onnx`) is downloaded by `tools/prefetch_models.py`.
- To change the camera, edit `camera.index` in `config.yaml`. To use a stream or video file instead, see [Streams and video files](#streams-and-video-files).
- To change the default language, edit `ui.language` in `config.yaml` (`zh-TW`, `zh-CN` or `en`).

## Streams and video files

Besides the USB camera, the video can come from a network stream or a video file. Set `camera.stream` in `config.yaml`, then press `C` or click the **Source** button in the side panel to switch between the camera (`camera.index`) and the stream. The button is hidden when `camera.stream` is empty. Set `start_with_stream: true` to show the stream at startup.

| Source | Example |
|---|---|
| IP camera (RTSP, over TCP) | `rtsp://user:pass@192.168.1.10:554/stream1` |
| YouTube live, or a page that embeds one (resolved with yt-dlp) | `https://www.youtube.com/watch?v=…`, `https://guideme24.com/products/e369` |
| Direct media URL | `https://…/live.m3u8`, `http://…/video.mjpg` |
| Local video file (loops) | `videos/booth_loop.mp4` |

The default `camera.stream` is the Times Square live cam. Switching takes about 2 s to the stream and about 6.5 s back to the camera (the USB camera itself is slow to open), with a "Connecting…" notice in between.

API: `POST /api/camera/toggle` does the same as `C`. `POST /api/camera` with `{"index": "<url or file>"}` switches to any source, and `{"index": 0}` goes back to the camera.

- YouTube sends live video in chunks every few seconds, so streams are buffered for `stream_buffer_s` (6 s) and then played at a steady frame rate. Tested on GB10 with the Times Square stream above: 30 fps for 60 s with no stalls, and the full app ran at ~33 FPS.
- Streams are not mirrored (`stream_mirror: false`). Passwords and tokens in the URL are hidden from logs and the dashboard.
- A stream needs internet, so the booth is no longer offline-only. yt-dlp depends on YouTube's site and can break without notice; keep the USB camera as a fallback.
- **Rights**: check that you are allowed to show the stream publicly. YouTube's terms limit access outside their player, and a booth screen is a public display. Your own IP camera avoids both issues.
- The item challenge and Ask AI are designed for visitors in front of the camera, so they make less sense on a street view. People in a wide shot are small; raise `imgsz` (e.g. 1280) for better detection.

## Face blur

- Heads are located from the pose model's face keypoints (nose, eyes, ears), so no extra face model is needed.
- If a person is detected but no face keypoints are found (far away, facing away, in profile), the top of the person box is blurred instead. The design errs on the side of blurring more.
- Face positions from the last few frames are blurred too, so a face does not flash through when a single frame misses it.
- With `privacy.blur_vlm: true`, the frame sent to the VLM is blurred as well.
- Limitation: a person who is not detected at all (very small, or heavily occluded) is not blurred.

## Architecture

```
camera thread ─latest frame─▶ inference thread (YOLO track + face finding) ─▶ render thread (blur → draw → JPEG) ─▶ /stream
                                                                                  └─ stats / game logic ─▶ /api/stats
browser ── /api/ask ──▶ Ollama VLM (streaming)
        ── /api/vocab ─▶ Ollama translation → YOLOE.set_classes()
```

Inference and rendering run in separate threads, so the GPU never waits for the CPU to draw or encode.

| File | Purpose |
|---|---|
| `config.yaml` | All tunable settings |
| `config.gb10.yaml` | GB10 profile (merged on top of config.yaml) |
| `tools/` | Environment check, model prefetch, TensorRT export |
| `setup_gb10.sh` / `start_demo.sh` / `deploy/` / `docker/` | Linux setup, start, autostart, Docker fallback |
| `packaging/` | .deb package build script, installer scripts and the `yolo26-demo` command |
| `app/camera.py` | Threaded capture (USB camera, stream or video file) with auto-reconnect and stream buffering |
| `app/engine.py` | Model management, inference, render pipeline, stats, CPU/GPU benchmark |
| `app/privacy.py` | Face blur |
| `app/emotion.py` | Facial expression reading (face alignment from pose keypoints + FER+) |
| `app/render.py` | Neon corner boxes, masks, skeletons, trails, CJK text |
| `app/llm.py` | Ollama client (bilingual prompts) |
| `app/zhconv.py` | Streaming Traditional ↔ Simplified conversion (OpenCC `s2twp` / `tw2sp`) |
| `app/game.py` | Item challenge and leaderboard |
| `app/server.py` | FastAPI routes (`/api/debug/threads` shows each thread's stack if the video freezes) |
| `static/` | Front end (plain HTML/JS, no CDN, works offline) |

## Laptop measurements (RTX 4060 Laptop 8GB, 1280×720, 2026-11-26)

| Item | Result |
|---|---|
| Detection, yolo26s (face blur off) | ~30 FPS, 13–17 ms inference |
| Face blur on, people in frame | ~15–24 FPS |
| CPU vs GPU | 82 ms vs 13.8 ms (~5.9×) |
| Chinese → English vocabulary translation | ~1.2–1.5 s |

### VLM comparison on 8GB VRAM (running alongside YOLO, same frame)

| Model | Memory | Generation | Warm answer | Notes |
|---|---|---|---|---|
| qwen2.5vl:7b | 5.2 GB | 32 tok/s | 1–2.5 s | Misread "msi" on a box as "i2m". Occasionally uses non-Taiwanese characters |
| qwen3.5:2b | 2.3 GB | 64 tok/s | ~0.8 s | Fastest. Short answers, also misread "i2m" |
| **ornith-1.5:9b (default, Qwen3.5 architecture, Apache 2.0)** | 5.5 GB | 35–40 tok/s | ~2 s | Most accurate: read "msi" correctly, listed the most items, noticed a background person. Slow first image (~10 s) |

Known limitations:
- 8GB is nearly full with the VLM and YOLO loaded together (~7.5GB), so translation reuses the VLM instead of loading a second LLM.
- On Windows the MSMF backend is required. DSHOW only reaches 10 FPS at 720p.

## Porting to GB10

GB10 (DGX Spark, MSI EdgeXpert, etc.) is ARM64 and runs DGX OS (Ubuntu). The code is cross-platform. Everything that differs lives in [config.gb10.yaml](config.gb10.yaml), which lists only the fields that differ from `config.yaml` and is merged on top at startup, and in the setup scripts.

### One-click install (.deb)

```bash
./packaging/build_deb.sh                                   # build dist/yolo26-booth-demo_1.0.0_arm64.deb (~50 KB)
sudo apt install ./dist/yolo26-booth-demo_1.0.0_arm64.deb  # install (needs internet, ~10–20 min)
```

The package installs the app to `/opt/yolo26-booth-demo`, owned by the user who ran the install, so models, snapshots and config edits need no root. During installation it creates the Python environment (PyTorch cu130), downloads the YOLO models, and pulls the Ollama models if Ollama is already installed. The install log is at `/var/log/yolo26-booth-demo-install.log`.

| Command | What it does |
|---|---|
| App menu "YOLO26 Booth Demo", or `yolo26-demo --open` | Start and open the dashboard in the browser |
| `yolo26-demo` | Start only (restarts automatically if it crashes) |
| `yolo26-demo --check` | Environment check |
| `yolo26-demo --setup` | Rebuild the Python environment and download models (e.g. after installing without internet) |
| `yolo26-demo --export-trt` | TensorRT export |
| `yolo26-demo --autostart` | Start on boot + fullscreen kiosk (`--autostart --uninstall` to undo) |

`sudo apt remove yolo26-booth-demo` deletes the Python environment (~6 GB) and keeps models, snapshots, leaderboard and config; `sudo apt purge yolo26-booth-demo` deletes everything. Ollama is not part of the package.

### Steps (from source)

```bash
git clone https://github.com/rickw00d/Yolo26-booth-demo.git && cd Yolo26-booth-demo
./setup_gb10.sh                                              # apt packages, venv, PyTorch cu130, model download, env check
.venv/bin/python tools/export_trt.py --profile config.gb10.yaml   # TensorRT export (must run on the GB10 itself)
./start_demo.sh                                              # start, then open http://localhost:8000
./deploy/install_autostart.sh                                # optional: start on boot + fullscreen kiosk browser
```

- **Ollama**: install it first by following the [official instructions](https://ollama.com/download/linux). If `ornith-1.5:9b` is not in the online Ollama library, export it from the laptop and import it on the GB10 (unverified).
- **Environment check**: `tools/check_env.py` runs a real GPU workload, measures camera FPS, and checks fonts, Ollama models and weight files. It then lists anything that needs fixing.
- **Docker fallback**: if the native PyTorch or TensorRT install gives trouble, use `./docker/run_docker.sh`. It uses the official Ultralytics ARM64 image, which includes TensorRT.

### GB10 vs laptop settings

| Item | Laptop | GB10 |
|---|---|---|
| YOLO models | s size, loaded on demand | x size, all preloaded |
| Inference engine | PyTorch FP16 | TensorRT FP16 (falls back to `.pt` if no `.engine`) |
| Face blur | nano model, every 2nd frame | s model, every frame |
| Translation model | Shares the VLM (not enough VRAM) | Separate qwen3.5:2b |
| Camera backend | MSMF | V4L2 |

### GB10 verification (DGX OS / Ubuntu 24.04 aarch64, 2026-11-26)

| Item | Result |
|---|---|
| PyTorch | 2.14.1+cu130 aarch64 wheel installs natively; CUDA works on GB10 (compute capability 12.1) |
| GPU check (`tools/check_env.py`) | FP16 matrix multiply ~78 TFLOPS |
| Ultralytics | 8.4.219; all x-size weights, `yolo26s-pose`, `yoloe-26l-seg` and the MobileCLIP text encoder download |
| OpenCV | V4L2 and GStreamer camera backends available |
| Camera | USB camera opens through V4L2 at 1280×720 (`camera.index: 0`) |
| Ollama | 0.40.18; `ornith-1.5:9b` (VLM) and `qwen3.5:2b` (translation) installed; the app's requests to Ollama succeed |
| Fonts | Noto Sans CJK TC / SC found |
| Driver | 580.178.04, CUDA 13.0 |

Docker was not needed. `setup_gb10.sh` needs `sudo` for the apt step; everything else runs as a normal user.

### Notes

- Open vocabulary (YOLOE) has to change classes at any time, so it is not converted to TensorRT and runs slower than the other modes.
- On unified memory, `nvidia-smi` may report memory as N/A. The dashboard then shows system memory instead.
- Reference: [Ultralytics DGX Spark guide](https://docs.ultralytics.com/guides/nvidia-dgx-spark)

## Pre-show checklist

- [ ] All six modes switched through once and weights downloaded
- [ ] Detection and face blur tested under the booth lighting
- [ ] Full run with the network cable unplugged, to confirm offline operation
- [ ] Soak test of 8 hours or more
- [ ] Notice posted: "No images are stored; faces are blurred automatically"
- [ ] Leaderboard reset with `POST /api/game/reset_board`
