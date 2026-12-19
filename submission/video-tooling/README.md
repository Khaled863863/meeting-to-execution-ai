# Demo video tooling (reproducible, free)

The demo video is a live recording of the real application, made automatically:

1. `tts.py`: narration with Piper (local TTS). Voice: `en-us-libritts-high`, speaker 2 (LibriTTS dataset, CC BY 4.0).
2. `record.cjs`: Playwright drives the running app (fresh seed via `reset-app.sh`) and captures Chromium screencast
   frames. Each step is held at least as long as its narration. Writes `marks.json` and screenshots.
3. `captions.cjs`: caption overlays. `cards/`: animated title, problem, architecture, results and closing cards
   (HTML/CSS, recorded the same way).
4. `edit.py`: ffmpeg cuts each step, applies smooth zooms, overlays captions, mixes narration, and joins scenes with
   crossfades into `demo.mp4` and `demo-short.mp4`.

```bash
python tts.py <piper> <voice.onnx> <vo_dir> 2
LOG=/dev/null ./reset-app.sh && node record.cjs <rec_dir> <vo_dir>/durations.json   # frontend on :3000
node captions.cjs <cap_dir> && python edit.py <rec_dir> <cap_dir> <vo_dir> <out_dir>
```

The published videos have no audio: the narration track was removed afterwards with
`ffmpeg -i demo.mp4 -map 0:v -c copy -an out.mp4`. The narration timing still paces each step, and the captions carry its text.
