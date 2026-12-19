import json, subprocess, os, re, sys
from PIL import Image, ImageDraw, ImageFont, ImageFilter

S = os.path.dirname(os.path.abspath(__file__))
B = f"{S}/build"; os.makedirs(B, exist_ok=True)
RAW = f"{S}/raw"; PX = f"{S}/px"
FD = "/usr/share/fonts/opentype/inter/"
W, H, FPS = 1080, 1920, 30
ORANGE = (217, 105, 79)
GRADE = "eq=contrast=1.07:saturation=1.12:gamma=0.98,colorbalance=rs=0.04:bs=-0.05:rm=0.03:bm=-0.03,vignette=PI/5"
PREVIEW = "--preview" in sys.argv

def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode: print(" ".join(cmd)); print(r.stderr[-3000:]); sys.exit(1)

def font(name, size): return ImageFont.truetype(FD + name, size)

# ---------------------------------------------------------------- cut list
words = json.load(open(f"{S}/words.json"))
DROP = [(0.0, 1.0), (27.65, 30.15), (47.3, 52.9)]
def dropped(t): return any(a <= t < b for a, b in DROP)

iv = []
for s, e, w in words:
    if dropped(s): continue
    a, b = max(0, s - 0.06), e + 0.12
    for da, db in DROP:
        if a < db <= b or a < da < b:
            if s >= db: a = db
            else: b = min(b, da)
    if iv and a - iv[-1][1] < 0.3: iv[-1][1] = max(iv[-1][1], b)
    else: iv.append([a, b])
iv[-1][1] = min(iv[-1][1] + 0.3, 102.4)
# sub-shots: split kept intervals at word gaps every ~4-6s, alternate punch-in zoom, frame on host face
faces = [(t, x, y) for t, x, y in json.load(open(f"{S}/faces.json")) if x]
def face_at(a, b):
    xs = sorted(x for t, x, y in faces if a <= t <= b); ys = sorted(y for t, x, y in faces if a <= t <= b)
    if not xs: return 510, 870
    return xs[len(xs)//2], ys[len(ys)//2]
ivs = [tuple(x) for x in iv]
K = []; zi = 0
for a, b in ivs:
    cuts = [a]
    for s_, e_, w_ in words:
        if a < s_ < b and s_ - cuts[-1] > 4.2 and b - s_ > 2.0:
            prev_end = max([e2 for s2, e2, _ in words if e2 <= s_ + 0.01] or [s_])
            cuts.append((prev_end + s_) / 2)
    cuts.append(b)
    for j in range(len(cuts) - 1):
        sa, sb = cuts[j], cuts[j+1]
        fx, fy = face_at(sa, sb)
        z = 1.0 if sa < 2.6 else (1.22, 1.45)[zi]
        K.append((sa, sb, z, fx, fy)); zi ^= 1
AUDIO_IV = ivs

# ---------------------------------------------------------------- hook (trickshot IMG_6720)
HOOK_SRC, HOOK_A, HOOK_B, HOOK_SP = "IMG_6720", 6.2, 13.45, 1.7
HOOK = (HOOK_B - HOOK_A) / HOOK_SP

def omap(t):
    """main source time -> output time"""
    acc = HOOK
    for a, b, *_ in K:
        if t < a: return acc
        if t <= b: return acc + t - a
        acc += b - a
    return acc
MAIN_END = omap(1e9)

# ---------------------------------------------------------------- render main segments from 4K
def crop_for(z, fx, fy):
    cw, ch = int(2160 / z) // 2 * 2, int(3840 / z) // 2 * 2
    x = min(max(0, 2 * fx - cw // 2), 2160 - cw)
    y = min(max(0, int(2 * fy - 0.33 * ch)), 3840 - ch)
    return f"crop={cw}:{ch}:{x}:{y},scale={W}:{H}:flags=lanczos"

seglist = []
import shutil
REUSE = "--reuse" in sys.argv
for f_ in os.listdir(B):
    if not REUSE and (f_.startswith("seg_") or f_.startswith("aud_")): os.remove(f"{B}/{f_}")
frames_acc = 0.0; t_acc = 0.0
for i, (a, b, z, fx, fy) in enumerate(K):
    out = f"{B}/seg_{i:03d}.mkv"; seglist.append(out)
    # frame-exact durations so video and audio stay in sync
    t_acc += b - a; nfr = round(t_acc * FPS) - round(frames_acc)
    frames_acc += nfr
    if REUSE and os.path.exists(out): continue
    run(["ffmpeg", "-y", "-v", "error", "-ss", f"{a:.3f}", "-i", f"{RAW}/IMG_6721.MOV", "-an",
         "-vf", f"{crop_for(z, fx, fy)},{GRADE},fps={FPS},format=yuv420p", "-frames:v", str(nfr),
         "-c:v", "libx264", "-preset", "fast", "-crf", "14", out])
auds = []
for i, (a, b) in enumerate(AUDIO_IV):
    d = b - a; out = f"{B}/aud_{i:03d}.wav"; auds.append(out)
    if REUSE and os.path.exists(out): continue
    run(["ffmpeg", "-y", "-v", "error", "-ss", f"{a:.3f}", "-t", f"{d:.3f}", "-i", f"{RAW}/IMG_6721.MOV", "-vn",
         "-af", f"aresample=48000,afade=t=in:d=0.015,afade=t=out:st={max(0,d-0.02):.3f}:d=0.02", "-ac", "2", "-c:a", "pcm_s16le", out])

run(["ffmpeg", "-y", "-v", "error", "-ss", str(HOOK_A), "-t", f"{HOOK_B-HOOK_A:.3f}", "-i", f"{PX}/{HOOK_SRC}.mp4",
     "-vf", f"setpts=(PTS-STARTPTS)/{HOOK_SP},{GRADE},fps={FPS},format=yuv420p",
     "-af", f"atempo={HOOK_SP},aresample=48000,volume=1.6,afade=t=out:st={HOOK-0.15:.3f}:d=0.15",
     "-c:v", "libx264", "-preset", "fast", "-crf", "14", "-c:a", "pcm_s16le", "-ac", "2", f"{B}/hook.mkv"])

run(["ffmpeg", "-y", "-v", "error", "-i", f"{B}/hook.mkv", "-vn", "-c:a", "pcm_s16le", f"{B}/aud_hook.wav"])
run(["ffmpeg", "-y", "-v", "error", "-i", f"{B}/hook.mkv", "-an", "-c:v", "copy", f"{B}/vhook.mkv"])
with open(f"{B}/vconcat.txt", "w") as f:
    for p in [f"{B}/vhook.mkv"] + seglist: f.write(f"file '{p}'\n")
with open(f"{B}/aconcat.txt", "w") as f:
    for p in [f"{B}/aud_hook.wav"] + auds: f.write(f"file '{p}'\n")
run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", f"{B}/vconcat.txt",
     "-f", "concat", "-safe", "0", "-i", f"{B}/aconcat.txt", "-map", "0:v", "-map", "1:a",
     "-c:v", "copy", "-c:a", "pcm_s16le", f"{B}/base.mkv"])

# ---------------------------------------------------------------- b-roll windows
WX, WY, WW, WH = 108, 260, 864, 1536
BROLL = [  # (clip, clip_start, speed, main_src_start, main_src_end or None=natural length)
    ("IMG_6711", 1.2, 1.4, 2.75, None),
    ("IMG_6712", 1.5, 1.5, 13.7, 16.15),
    ("IMG_6713", 1.6, 1.4, 78.15, None),
    ("IMG_6699", 4.4, 1.5, None, 90.35),
]
CLIPLEN = {"IMG_6711": 4.97, "IMG_6712": 6.78, "IMG_6713": 9.07, "IMG_6699": 10.97}
windows = []; prev_end = None
for clip, cs, sp, ms, me in BROLL:
    t0 = omap(ms) if ms is not None else prev_end
    natural = (CLIPLEN[clip] - cs) / sp
    t1 = omap(me) if me is not None else t0 + natural
    t1 = min(t1, t0 + natural)
    out = f"{B}/br_{clip}.mp4"
    run(["ffmpeg", "-y", "-v", "error", "-ss", str(cs), "-i", f"{PX}/{clip}.mp4", "-an",
         "-vf", f"setpts=(PTS-STARTPTS)/{sp},scale={WW}:{WH},{GRADE},fps={FPS},format=yuv420p",
         "-t", f"{t1-t0:.3f}", "-c:v", "libx264", "-crf", "15", "-preset", "fast", out])
    windows.append((out, t0, t1)); prev_end = t1

mask = Image.new("L", (WW, WH), 0)
ImageDraw.Draw(mask).rounded_rectangle([0, 0, WW-1, WH-1], 44, fill=255); mask.save(f"{B}/mask.png")
sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
ImageDraw.Draw(sh).rounded_rectangle([WX-6, WY+18, WX+WW+6, WY+WH+30], 50, fill=(0, 0, 0, 170))
sh.filter(ImageFilter.GaussianBlur(28)).save(f"{B}/shadow.png")

# ---------------------------------------------------------------- PNG overlays
def shadow_text(img, xy, text, fnt, fill=(255,255,255), blur=6, off=3, alpha=150, anchor="la"):
    lay = Image.new("RGBA", img.size, (0,0,0,0))
    ImageDraw.Draw(lay).text((xy[0], xy[1]+off), text, font=fnt, fill=(0,0,0,alpha), anchor=anchor)
    img.alpha_composite(lay.filter(ImageFilter.GaussianBlur(blur)))
    ImageDraw.Draw(img).text(xy, text, font=fnt, fill=fill, anchor=anchor)

# hook title: starburst + big heavy type, like the reference
import math
img = Image.new("RGBA", (W, H), (0,0,0,0))
burst = Image.new("RGBA", (W, H), (0,0,0,0)); bd = ImageDraw.Draw(burst)
cx, cy = 300, 330
for k in range(14):
    ang = k * 2 * math.pi / 14
    p1 = (cx + 70*math.cos(ang-0.12), cy + 70*math.sin(ang-0.12))
    p2 = (cx + 330*math.cos(ang), cy + 330*math.sin(ang))
    p3 = (cx + 70*math.cos(ang+0.12), cy + 70*math.sin(ang+0.12))
    bd.polygon([p1, p2, p3], fill=ORANGE + (235,))
bd.ellipse([cx-90, cy-90, cx+90, cy+90], fill=ORANGE + (235,))
img.alpha_composite(burst)
shadow_text(img, (70, 190), "TON PRARAM", font("InterDisplay-Black.otf", 128))
shadow_text(img, (70, 320), "LIMITED", font("InterDisplay-Black.otf", 150))
shadow_text(img, (78, 500), "Black Plate", font("InterDisplay-SemiBoldItalic.otf", 84))
shadow_text(img, (82, 610), "Review by Acap  ·  Immortal Cue", font("Inter-Bold.otf", 40))
img.save(f"{B}/hook_title.png")

def badge(n, text, path):
    img = Image.new("RGBA", (W, 200), (0,0,0,0))
    f = font("InterDisplay-ExtraBold.otf", 66)
    tw = ImageDraw.Draw(img).textlength(text, font=f)
    total = 84 + 22 + tw; x0 = (W - total) / 2; cy = 100
    lay = Image.new("RGBA", img.size, (0,0,0,0)); ld = ImageDraw.Draw(lay)
    ld.ellipse([x0, cy-42+4, x0+84, cy+42+4], fill=(0,0,0,130))
    img.alpha_composite(lay.filter(ImageFilter.GaussianBlur(6)))
    d = ImageDraw.Draw(img)
    d.ellipse([x0, cy-42, x0+84, cy+42], fill=ORANGE + (255,))
    d.text((x0+42, cy+2), str(n), font=font("InterDisplay-Black.otf", 56), fill="white", anchor="mm")
    shadow_text(img, (x0+84+22, cy+2), text, f, anchor="lm")
    img.save(path)

STEPS = [  # (n, text, main src time)
    (1, "Logo Black Plate", 20.08),
    (2, "Spec", 39.2),
    (3, "Harga RM8,500", 52.98),
    (4, "Dapat One Set", 60.24),
    (5, "Official HQ sahaja", 84.3),
]
badges = []
for n, text, t in STEPS:
    p = f"{B}/badge{n}.png"; badge(n, text, p)
    badges.append((p, omap(t), omap(t) + 3.2))

# spec card (light floating window like the reference's app window)
cw_, ch_ = 820, 430
card = Image.new("RGBA", (cw_+80, ch_+80), (0,0,0,0))
lay = Image.new("RGBA", card.size, (0,0,0,0))
ImageDraw.Draw(lay).rounded_rectangle([40, 52, 40+cw_, 52+ch_], 36, fill=(0,0,0,150))
card.alpha_composite(lay.filter(ImageFilter.GaussianBlur(18)))
d = ImageDraw.Draw(card)
d.rounded_rectangle([40, 40, 40+cw_, 40+ch_], 36, fill=(250, 248, 244, 255))
for i, c in enumerate([(255,95,87), (254,188,46), (40,200,64)]):
    d.ellipse([80+i*34, 72, 100+i*34, 92], fill=c)
d.text((80, 118), "TON PRARAM LIMITED", font=font("Inter-Bold.otf", 34), fill=ORANGE)
rows = [("Berat", "17.60 oz"), ("Ferrule", "9.5 mm"), ("Panjang", '57"'), ("Edisi", "Limited · 1 batang")]
for i, (k, v) in enumerate(rows):
    y = 180 + i * 68
    d.text((80, y), k, font=font("Inter-SemiBold.otf", 40), fill=(120, 114, 108))
    d.text((40+cw_-40, y), v, font=font("InterDisplay-ExtraBold.otf", 44), fill=(30, 28, 26), anchor="ra")
    if i < len(rows)-1: d.line([80, y+56, 40+cw_-40, y+56], fill=(228, 224, 218), width=2)
card.save(f"{B}/spec.png")
SPEC = (omap(39.85), omap(47.2))

# end card
img = Image.new("RGBA", (W, 420), (0,0,0,0))
shadow_text(img, (W/2, 120), "Ingat snooker,", font("InterDisplay-SemiBoldItalic.otf", 70), anchor="mm")
shadow_text(img, (W/2, 230), "ingat IMMORTAL CUE", font("InterDisplay-Black.otf", 92), anchor="mm")
shadow_text(img, (W/2, 330), "HQ Kota Damansara  ·  Ton Praram Limited", font("Inter-Bold.otf", 38), fill=(255, 214, 200), anchor="mm")
img.save(f"{B}/end.png")
END = (omap(99.6), MAIN_END)

# ---------------------------------------------------------------- captions (ASS)
FIX = {"short": "shot", "brunch": "branch", "cota": "Kota", "ton": "Ton", "parah": "Praram", "param": "Praram",
       "q": "cue", "chop": "chalk", "soul": "sold", "senuka": "snooker", "pemainat": "peminat", "-pemainat": "-peminat",
       "eru": "urat", "ferris": "ferrule", "immortal": "Immortal", "limited": "Limited", "black": "Black",
       "plate": "Plate", "hq": "HQ", "okey": "okay", "oz": "oz", "mancara": "Damansara", "kota": "Kota"}
SKIP = {"4x4", "jajan"}
toks = []
i = 0
clean = lambda w: re.sub(r"[.,!?]+$", "", w)
while i < len(words):
    s, e, w = words[i]; lw = clean(w).lower()
    nxt = [clean(x[2]).lower() for x in words[i+1:i+4]]
    if lw == "lapan" and nxt[:2] == ["ribu", "lima"]:
        toks.append([s, words[i+3][1], "RM8,500"]); i += 4; continue
    if lw == "in" and nxt[:1] == ["motor"]:
        toks.append([s, words[i+2][1], "Immortal Cue"]); i += 3; continue
    if lw == "kota" and nxt[:2] == ["dan", "mancara"]:
        toks.append([s, words[i+2][1], "Kota Damansara"]); i += 3; continue
    if lw in SKIP: i += 1; continue
    if toks and w.startswith("-") and len(w) > 1:
        toks[-1][2] += FIX.get(lw, clean(w)); toks[-1][1] = e; i += 1; continue
    if toks and re.match(r"^\.\d", w) and re.match(r"^\d+$", toks[-1][2]):
        toks[-1][2] += clean(w); toks[-1][1] = e; i += 1; continue
    out = FIX.get(lw, clean(w))
    if out == "5.7": out = '57"'
    toks.append([s, e, out]); i += 1
for t in toks:
    if t[2] == "5": t[2] = "5"
# merge "5" ".7" handled above -> "5.7"
for t in toks:
    if t[2] == "5.7": t[2] = '57"'
    if t[2] == "9.5mm": t[2] = "9.5 mm"
    if t[2] == "17.60": t[2] = "17.60"
    if t[2].lower() == "cue" and toks.index(t) > 0 and toks[toks.index(t)-1][2] == "Immortal": t[2] = "Cue"
toks = [t for t in toks if not dropped(t[0])]

HI = {"Ton", "Praram", "Limited", "Black", "Plate", "RM8,500", "17.60", "oz", "9.5 mm", '57"', "one", "set",
      "Immortal", "Cue", "Immortal Cue", "HQ", "case", "extension", "chalk", "sold", "Kota Damansara", "Kota", "Damansara", "shot"}

chunks = []; cur = []
for t in toks:
    if cur:
        txt = " ".join(x[2] for x in cur + [t])
        gap = t[0] - cur[-1][1]
        cut = any(cur[-1][1] <= a and t[0] >= a for a, b in AUDIO_IV[1:]) and gap > 0.25
        if len(cur) >= 3 or len(txt) > 17 or gap > 0.45 or cut:
            chunks.append(cur); cur = []
    cur.append(t)
chunks.append(cur)

def ts(x):
    h = int(x // 3600); m = int(x % 3600 // 60); s = x % 60
    return f"{h}:{m:02d}:{s:05.2f}"

ass = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 2", "",
       "[V4+ Styles]",
       "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
       "Style: Cap,Inter Display ExtraBold,82,&H00FFFFFF,&H00FFFFFF,&H00000000,&H90000000,0,0,0,0,100,100,0,0,1,0,4,5,60,60,0,1",
       "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
OR = "&H4F69D9&"
for ci, ch in enumerate(chunks):
    st = omap(ch[0][0])
    nxt = omap(chunks[ci+1][0][0]) if ci + 1 < len(chunks) else MAIN_END
    en = min(nxt, omap(ch[-1][1]) + 0.35)
    if st >= END[0]: break
    # progressive reveal: each word lights up when spoken, upcoming words dim
    times = [omap(w[0]) for w in ch] + [en]
    for k in range(len(ch)):
        a, b = max(st, times[k]), times[k+1]
        if b - a < 0.02: continue
        parts = []
        for j, w in enumerate(ch):
            col = OR if w[2] in HI else "&HFFFFFF&"
            alpha = "&H00&" if j <= k else "&H58&"
            parts.append(f"{{\\c{col}\\1a{alpha}}}{w[2]}")
        pop = r"\fscx92\fscy92\t(0,90,\fscx100\fscy100)" if k == 0 else ""
        ass.append(f"Dialogue: 0,{ts(a)},{ts(b)},Cap,,0,0,0,,{{\\pos({W//2},1215){pop}}}" + " ".join(parts))
open(f"{B}/caps.ass", "w").write("\n".join(ass) + "\n")

# ---------------------------------------------------------------- final composite
inp = ["-i", f"{B}/base.mkv"]
fc = []
n = 1
fc.append(f"[0:v]split=2[m0][mb]")
fc.append(f"[mb]boxblur=24:2,eq=brightness=-0.12:saturation=0.8[blur]")
en_win = "+".join(f"between(t,{a:.3f},{b:.3f})" for _, a, b in windows)
fc.append(f"[m0][blur]overlay=enable='{en_win}'[v0]")
inp += ["-loop", "1", "-i", f"{B}/shadow.png"]; sh_i = n; n += 1
fc.append(f"[v0][{sh_i}:v]overlay=enable='{en_win}':shortest=1[v1]")
inp += ["-loop", "1", "-i", f"{B}/mask.png"]; mk_i = n; n += 1
fc.append(f"[{mk_i}:v]format=gray,split={len(windows)}" + "".join(f"[mk{i}]" for i in range(len(windows))))
last = "v1"
for i, (p, a, b) in enumerate(windows):
    inp += ["-i", p]; bi = n; n += 1
    fc.append(f"[{bi}:v]format=yuva420p[bv{i}];[bv{i}][mk{i}]alphamerge,setpts=PTS-STARTPTS+{a:.3f}/TB[bw{i}]")
    fc.append(f"[{last}][bw{i}]overlay={WX}:{WY}:eof_action=pass:enable='between(t,{a:.3f},{b:.3f})'[w{i}]")
    last = f"w{i}"
def png_overlay(path, a, b, x, y, tag, fade=0.18):
    global n, last
    inp.extend(["-loop", "1", "-t", f"{b+0.5:.2f}", "-i", path]); pi = n; n += 1
    fc.append(f"[{pi}:v]format=rgba,fade=t=in:st={a:.3f}:d={fade}:alpha=1,fade=t=out:st={b-fade:.3f}:d={fade}:alpha=1[{tag}p]")
    fc.append(f"[{last}][{tag}p]overlay={x}:{y}:enable='between(t,{a:.3f},{b:.3f})'[{tag}]")
    last = tag
png_overlay(f"{B}/hook_title.png", 0.0, HOOK + 0.0, 0, 0, "ht", fade=0.12)
for i, (p, a, b) in enumerate(badges): png_overlay(p, a, b, 0, 120, f"bg{i}")
png_overlay(f"{B}/spec.png", SPEC[0], SPEC[1], 90, 1330, "sp")
png_overlay(f"{B}/end.png", END[0], END[1] + 0.05, 0, 1300, "ec")
fc.append(f"[{last}]subtitles={B}/caps.ass:fontsdir={FD}[vout]")
fc.append("[0:a]loudnorm=I=-14:TP=-1.2:LRA=9,aresample=48000[aout]")
out = f"{S}/preview.mp4" if PREVIEW else f"{S}/final.mp4"
cmd = ["ffmpeg", "-y", "-v", "error"] + inp + ["-filter_complex", ";".join(fc), "-map", "[vout]", "-map", "[aout]",
       "-t", f"{MAIN_END:.3f}", "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-profile:v", "high",
       "-pix_fmt", "yuv420p", "-r", str(FPS), "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out]
run(cmd)
print("shots", [(round(a,1), z, fx) for a, b, z, fx, fy in K])
print("hook", round(HOOK, 2), "total", round(MAIN_END, 2), "segments", len(K), "chunks", len(chunks))
print("windows", [(os.path.basename(p), round(a, 2), round(b, 2)) for p, a, b in windows])
print("badges", [(round(a, 2)) for _, a, _ in badges], "spec", SPEC, "end", END)
