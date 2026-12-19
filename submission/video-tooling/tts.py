"""Synthesize narration with Piper (local, free). Voice: en-us-libritts-high (LibriTTS, CC BY 4.0)."""
import json, subprocess, sys, wave
from pathlib import Path
piper, model, out = sys.argv[1], sys.argv[2], Path(sys.argv[3])
speaker = sys.argv[4] if len(sys.argv) > 4 else "0"
out.mkdir(parents=True, exist_ok=True)
durs = {}
for b in json.load(open(Path(__file__).with_name("narration.json"))):
    wav = out / f"{b['id']}.wav"
    subprocess.run([piper, "-m", model, "-s", speaker, "--length-scale", "0.97", "--sentence-silence", "0.25", "-f", str(wav)],
                   input=b["text"].encode(), check=True, capture_output=True)
    with wave.open(str(wav)) as w:
        durs[b["id"]] = round(w.getnframes() / w.getframerate(), 2)
json.dump(durs, open(out / "durations.json", "w"), indent=1)
print(sum(durs.values()), durs)
