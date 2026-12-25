# compare_frames.py - side-by-side check of two videos: full frame + face crop per frame (one row per frame)
#   python compare_frames.py OLD.mp4 "OLD label" NEW.mp4 "NEW label" OUT.png 120:820,250,1120,550 200:812,400,1112,700 ...
# crop boxes are in 1920x1080 pixels (both videos are scaled to 1920x1080 first). Pick them from f<N>.png of face_stills.py:
# the face moves with the dance, so check every box on the frame before trusting the sheet.
import subprocess, os, sys, tempfile
from PIL import Image, ImageDraw, ImageFont
OLD, OLDL, NEW, NEWL, OUTP = sys.argv[1:6]
CROP = {}
for s in sys.argv[6:]:
    f, b = s.split(":"); CROP[int(f)] = tuple(int(x) for x in b.split(","))
TMP = tempfile.mkdtemp(prefix="cmp_")
def grab(mp4, f, tag):
    p = os.path.join(TMP, f"{tag}_{f}.png")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", mp4, "-vf", f"select=eq(n\\,{f-1}),scale=1920:1080:flags=lanczos", "-frames:v", "1", p], check=True)
    return Image.open(p).convert("RGB")
try: font = ImageFont.truetype(r"C:\Windows\Fonts\meiryo.ttc", 28)
except Exception: font = ImageFont.load_default()
W, FH, CS, PAD, TH = 960, 540, 540, 10, 44
rows = []
for f, box in CROP.items():
    row = Image.new("RGB", (2 * (W + CS) + 3 * PAD, FH + TH), (24, 24, 24)); d = ImageDraw.Draw(row); x = 0
    for tag, mp4, lab in (("old", OLD, OLDL), ("new", NEW, NEWL)):
        im = grab(mp4, f, tag)
        row.paste(im.resize((W, FH), Image.LANCZOS), (x, TH)); row.paste(im.crop(box).resize((CS, CS), Image.LANCZOS), (x + W, TH))
        d.text((x + 8, 6), f"f{f}  {lab}", fill=(255, 255, 255), font=font); x += W + CS + PAD
    rows.append(row)
out = Image.new("RGB", (rows[0].width, sum(r.height for r in rows) + PAD * (len(rows) - 1)), (0, 0, 0)); y = 0
for r in rows: out.paste(r, (0, y)); y += r.height + PAD
out.save(OUTP); print(OUTP, out.size)
