"""Join the finished videos of several runs into one (system Python, ffmpeg): for a video with more than one
character. One run has one character (script2video.py --target), so each character's part is made as its own run
and the parts are put one after the other here. Picture and sound are encoded once more, so parts of different
sizes or with and without sound still join (a silent part gets silence).

  python tools\\join_runs.py OUT_NAME RUN [RUN...]        -> runs\\OUT_NAME\\OUT_NAME.mp4
"""
import os
import subprocess
import sys

RUNS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runs")


def probe(path, what):
    return subprocess.run(["ffprobe", "-v", "error", *what, "-of", "csv=p=0", path], capture_output=True, text=True).stdout.strip()


def join(out_name, runs):
    vids = [os.path.join(RUNS, r, r + ".mp4") for r in runs]
    for v in vids:
        if not os.path.exists(v):
            sys.exit(f"{v} not found")
    w, h = probe(vids[0], ["-select_streams", "v:0", "-show_entries", "stream=width,height"]).split(",")[:2]
    inputs, parts = [], []
    for i, v in enumerate(vids):
        inputs += ["-i", v]
        parts.append(f"[{i}:v]scale={w}:{h},setsar=1,fps=30,format=yuv420p[v{i}]")
        if probe(v, ["-select_streams", "a", "-show_entries", "stream=index"]):
            parts.append(f"[{i}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[a{i}]")
        else:
            dur = probe(v, ["-show_entries", "format=duration"])
            parts.append(f"anullsrc=r=48000:cl=stereo,atrim=end={dur}[a{i}]")
    parts.append("".join(f"[v{i}][a{i}]" for i in range(len(vids))) + f"concat=n={len(vids)}:v=1:a=1[v][a]")
    folder = os.path.join(RUNS, out_name)
    os.makedirs(folder, exist_ok=True)
    out = os.path.join(folder, out_name + ".mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", ";".join(parts), "-map", "[v]", "-map", "[a]",
                    "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags",
                    "+faststart", out], check=True)
    open(os.path.join(folder, "parts.txt"), "w", encoding="utf-8").write("\n".join(runs) + "\n")
    return out


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    print("DONE", join(sys.argv[1], sys.argv[2:]))
