# Kinesis Studio

A personal animation studio that runs entirely on one Windows PC with an 8GB NVIDIA card.
It turns stored voices, characters and sounds plus a written story into a finished 1080p video, with a hardware monitor and an emergency stop.

**Status:** the studio app (`studio/`) makes a video from a written story, with narration, off-screen lines and lip-sync. The first full trial is next. `stages/` holds the older command-line pilot.

Each scene has one approved background. Every shot of the scene uses it, from the front or from another camera (left, right, above, below). Other cameras are real camera moves through the measured 3D shape of the picture, so objects keep their place. Characters are cut out of the picture the model draws and put on that untouched background, so the light is the same in every shot.

A spoken line can run over several shots ("The line before keeps going"). Whisper finds the time of each word, and pictures change at word starts. The pace **Fast talk** removes the silence around lines and moves the camera. **Suggest cuts** adds pictures to one line with fixed rules.

The look **Comic film** draws rounded 3D characters with strong coloured light. Its printed dots and shifted colours are calculated onto the finished video, so they never flicker. The framing **Action, wide lens** makes big poses near the camera with speed blur behind them. A talking shot first gets its movement and then its mouth, so hands keep hold of things.

Music is uploaded, not generated. Only use music that you are allowed to use.

## Needs

- Windows 11, NVIDIA card with 8GB, 32GB RAM and a 32GB page file, about 80GB of free disk space
- Git, [uv](https://docs.astral.sh/uv/), and FFmpeg 8 with the `whisper` filter

## Setup

1. `uv sync`
2. In Git Bash, run `. scripts/env.sh` so that every download stays in this folder.
3. Install ComfyUI in `tools/ComfyUI` with its environment in `tools/comfy-env`. Add ComfyUI-GGUF, VideoHelperSuite, KJNodes and ComfyUI-MMAudio to its `custom_nodes` folder.
4. Install Chatterbox in `tools/voice-env` (Python 3.11).
5. `uv run python scripts/download_models.py <group>` for each group in `config/models.json`.
6. Run `start_studio.bat`. It opens http://127.0.0.1:8500 in the browser.

To close the studio, press Ctrl+C in its window. Every model program it started ends with it. An unfinished job waits for **Resume** the next time.

The app listens on this PC only. It stops every render by itself when the card or memory reaches the limits in `config/safety.json`.

Tests: `uv run pytest`

## Licences of the models

FLUX.2 Klein 9B, MoGe and MMAudio are for non-commercial use only. Only clone a voice that is yours or that you have permission to use.
