"""Assemble demo.mp4 / demo-short.mp4 from the recorded footage (record.cjs), captions (captions.cjs) and
narration (tts.py). Only ffmpeg is used. Usage: python edit.py <rec_dir> <captions_dir> <voice_dir> <out_dir>"""
import json
import subprocess
import sys
from pathlib import Path

REC, CAP, VO, OUT = (Path(a) for a in sys.argv[1:5])
CLIPS = OUT / "clips"
CLIPS.mkdir(parents=True, exist_ok=True)
W, H, FPS, XF = 1920, 1080, 30, 0.5
marks = json.loads((REC / "marks.json").read_text())
# CAPTIONS_ONLY=1: no narration. Each step is held (last frame frozen) until its caption has had time to be read.
import os
CAPTIONS_ONLY = os.environ.get("CAPTIONS_ONLY") == "1"
READ = {c[0]: 1.0 + len(c[2]) / 17 for c in json.loads((Path(__file__).with_name("captions.json")).read_text())}
PREFIX = os.environ.get("PREFIX", "demo")


def run(args):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args], check=True)


def dur(f: Path) -> float:
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(f)]))


def zoom_filter(m, d):
    z = m.get("zoom")
    if not z:
        return f"scale={W}:{H}"
    b = z["box"]
    s = max(1.0, min(z["scale"], 0.92 / max(b["w"], 1e-3), 0.92 / max(b["h"], 1e-3)))
    if s < 1.08:
        return f"scale={W}:{H}"
    a = min(z["at"], max(0.0, d - 2.2))
    e = d - 0.15  # fully zoomed back out at the cut
    k = f"min(clip((t-{a:.2f})/0.8,0,1),clip(({e:.2f}-t)/0.8,0,1))"
    zf = f"(1+{s - 1:.3f}*({k})*({k})*(3-2*({k})))"
    cx, cy = b["x"] + b["w"] / 2, b["y"] + b["h"] / 2
    return (f"scale=w='trunc({W}*{zf}/2)*2':h='trunc({H}*{zf}/2)*2':eval=frame:flags=bicubic,"
            f"crop={W}:{H}:x='clip({cx:.4f}*iw-{W / 2},0,iw-{W})':y='clip({cy:.4f}*ih-{H / 2},0,ih-{H})'")


def make_clip(m) -> Path:
    out = CLIPS / f"{m['scene']}__{m['id']}.mp4"
    d = m["end"] - m["start"]
    src = REC / "raw" / f"{m['scene']}.mp4"
    vo = VO / f"{m['id']}.wav"
    delay = 400 if m.get("card") else 150
    hold = max(0.0, READ.get(m["id"], 0) - d) if CAPTIONS_ONLY else 0.0
    vf = zoom_filter(m, d) + (f",tpad=stop_mode=clone:stop_duration={hold:.3f}" if hold else "") + f",fps={FPS},format=yuv420p"
    inputs = ["-ss", f"{m['start']:.3f}", "-t", f"{d:.3f}", "-i", str(src), "-i", str(vo)]
    d += hold
    cap = CAP / f"{m['id']}.png"
    if not m.get("card") and cap.exists():
        inputs += ["-loop", "1", "-t", f"{d:.3f}", "-i", str(cap)]
        fc = (f"[0:v]{vf}[v0];[2:v]format=rgba,fade=in:st=0.15:d=0.35:alpha=1[c];"
              f"[v0][c]overlay=0:0:shortest=1[v];")
    else:
        fc = f"[0:v]{vf}[v];"
    if CAPTIONS_ONLY:  # silent audio track keeps the crossfade graph uniform; music is added afterwards
        i = inputs.index(str(vo))
        inputs[i - 1:i + 1] = ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    fc += f"[1:a]aresample=48000,aformat=channel_layouts=stereo,adelay={delay}|{delay},apad,atrim=0:{d:.3f}[a]"
    run([*inputs, "-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-t", f"{d:.3f}",
         "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-r", str(FPS), "-c:a", "aac", "-b:a", "160k", str(out)])
    return out


def concat_copy(files, out: Path):
    lst = out.with_suffix(".txt")
    lst.write_text("".join(f"file '{f}'\n" for f in files))
    run(["-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(out)])
    return out


def xfade_chain(files, out: Path, fade_edges=True):
    durs = [dur(f) for f in files]
    inputs = sum((["-i", str(f)] for f in files), [])
    fc, v, a, t = [], "0:v", "0:a", durs[0]
    for i in range(1, len(files)):
        off = t - XF
        fc.append(f"[{v}][{i}:v]xfade=transition=fade:duration={XF}:offset={off:.3f}[v{i}]")
        fc.append(f"[{a}][{i}:a]acrossfade=d={XF}[a{i}]")
        v, a, t = f"v{i}", f"a{i}", t + durs[i] - XF
    if fade_edges:
        fc.append(f"[{v}]fade=in:st=0:d=0.6,fade=out:st={t - 0.8:.3f}:d=0.8[vf]")
        fc.append(f"[{a}]afade=in:st=0:d=0.3,afade=out:st={t - 0.8:.3f}:d=0.8[af]")
        v, a = "vf", "af"
    run([*inputs, "-filter_complex", ";".join(fc), "-map", f"[{v}]", "-map", f"[{a}]",
         "-c:v", "libx264", "-preset", "slow", "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(FPS),
         "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)])
    return t


clip_of = {}
for m in marks:
    clip_of[(m["scene"], m["id"])] = make_clip(m)
    print("clip", m["scene"], m["id"], round(m["end"] - m["start"], 2))

# full video: scenes in recorded order (cards first, app scenes, then architecture/results/closing)
order = ["c_title", "c_problem", "c_mode", "s_exec", "s_meeting", "s_approve", "s_employee", "s_admin", "c_arch", "c_results", "c_closing"]
scene_files = []
for sc in order:
    beats = [clip_of[(m["scene"], m["id"])] for m in marks if m["scene"] == sc]
    scene_files.append(beats[0] if len(beats) == 1 else concat_copy(beats, CLIPS / f"scene_{sc}.mp4"))
total = xfade_chain(scene_files, OUT / f"{PREFIX}.mp4")
print(f"{PREFIX}.mp4", round(total, 1), "s")

short = [("c_title", "title"), ("s_meeting", "b_process"), ("s_meeting", "b_outcomes"), ("s_approve", "c_approvals"),
         ("s_approve", "c_jira"), ("s_employee", "d_inject"), ("c_closing", "closing")]
total_s = xfade_chain([clip_of[k] for k in short], OUT / f"{PREFIX}-short.mp4")
print(f"{PREFIX}-short.mp4", round(total_s, 1), "s")
