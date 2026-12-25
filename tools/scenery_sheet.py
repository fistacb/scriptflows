"""Contact sheet of stills with their file names as labels (system Python + ffmpeg, no extra library).

  python scenery_sheet.py OUT.png IMG [IMG ...] [--cols 3] [--width 640]
"""
import os
import subprocess
import sys

FONT = "C\\:/Windows/Fonts/meiryob.ttc"


def sheet(out, images, cols=3, width=640):
    cmd, parts = ["ffmpeg", "-y", "-loglevel", "error"], []
    for i, p in enumerate(images):
        cmd += ["-i", p]
        label = os.path.splitext(os.path.basename(p))[0]
        parts.append(f"[{i}:v]scale={width}:-2,drawtext=fontfile='{FONT}':text='{label}':fontsize=22:fontcolor=white:"
                     f"box=1:boxcolor=black@0.6:boxborderw=8:x=12:y=12[v{i}]")
    layout = "|".join(f"{'+'.join(['w0'] * (i % cols)) or '0'}_{'+'.join(['h0'] * (i // cols)) or '0'}" for i in range(len(images)))
    parts.append("".join(f"[v{i}]" for i in range(len(images))) + f"xstack=inputs={len(images)}:layout={layout}:fill=black[out]")
    if len(images) == 1:
        parts[-1] = "[v0]copy[out]"
    subprocess.run(cmd + ["-filter_complex", ";".join(parts), "-map", "[out]", "-frames:v", "1", out], check=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    cols = int(a.pop(a.index("--cols") + 1)) if "--cols" in a else 3
    width = int(a.pop(a.index("--width") + 1)) if "--width" in a else 640
    a = [x for x in a if x not in ("--cols", "--width")]
    sheet(a[0], a[1:], cols, width)
    print("SHEET", a[0])
