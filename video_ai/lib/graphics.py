"""AI Đồ họa: phụ đề ASS bám timeline sau dựng, tiêu đề động, tránh khuôn mặt và vùng nút bấm."""
import math, shutil
from .core import *
from . import edl as E
from .media import faces, grab

# vùng an toàn chung cho TikTok/Reels/Shorts trên khung 1080x1920 (ước lượng thận trọng, giao diện app có thể đổi)
SAFE = dict(left=70, right=950, top=210, bottom=1520)
CAP_W = 860


def rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def bgr(h):
    return "&H00" + h[5:7] + h[3:5] + h[1:3]


def font(st, size):
    from PIL import ImageFont
    return ImageFont.truetype(str(RES / "fonts" / st["font_file"]), size)


def glue(words, terms):
    """Ghép từ ghép/cụm nghĩa thành một khối để không bị tách dòng."""
    out, i = [], 0
    t = [norm(w) for w in words]
    while i < len(words):
        n = max([len(k) for k in terms if len(k) > 1 and t[i:i + len(k)] == k and not any(re.search(r"[.!?,;:]$", w) for w in words[i:i + len(k) - 1])] or [1])
        out.append(" ".join(words[i:i + n])); i += n
    return out


def wrap(words, f, width, terms=()):
    """Ít dòng nhất có thể, và cân độ dài các dòng để không có chữ mồ côi."""
    words = glue(words, terms)

    def greedy(lim):
        out = [[]]
        for w in words:
            if out[-1] and f.getlength(" ".join(out[-1] + [w])) > lim:
                out.append([])
            out[-1].append(w)
        return [" ".join(l) for l in out if l]
    best = greedy(width)
    for k in range(95, 45, -5):
        t = greedy(width * k / 100)
        if len(t) > len(best) or any(f.getlength(l) > width * k / 100 for l in t):
            break
        best = t
    return best


def title_png(st, t, dst, terms=()):
    """Tiêu đề: dòng trắng, dòng nhấn chuyển màu, dòng phụ. Trả chiều cao khối chữ."""
    from PIL import Image, ImageDraw, ImageFilter
    big = {"hook": 1.0, "cta": 0.86, "point": 0.74}[t["kind"]]
    width, size = SAFE["right"] - SAFE["left"], round(st["title_size"] * big)
    parts = [(k, unicodedata.normalize("NFC", t[k])) for k in ("text", "accent", "sub") if t.get(k)]
    while True:  # tự thu nhỏ để không tràn và không quá 5 dòng
        fs = {"text": font(st, size), "accent": font(st, size), "sub": font(st, round(st["sub_size"] * size / st["title_size"] / big ** 0.4))}
        ls = [(k, l) for k, s in parts for l in wrap(s.split(), fs[k], width, terms)]
        if (len(ls) <= 5 and all(fs[k].getlength(l) <= width for k, l in ls)) or size < 40:
            break
        size -= 4
    lh = {k: round(f.size * 1.24) for k, f in fs.items()}
    th = sum(lh[k] for k, _ in ls)
    pad = 60
    im = Image.new("RGBA", (W, th + 2 * pad), (0, 0, 0, 0))
    # nền tối tan dần để chữ đọc được trên mọi cảnh
    m = Image.new("L", im.size, 255)
    e = round(im.height * 0.18)
    m.paste(Image.linear_gradient("L").resize((W, e)), (0, 0)); m.paste(Image.linear_gradient("L").resize((W, e)).transpose(1), (0, im.height - e))
    im.paste(Image.new("RGBA", im.size, rgb(st["panel"]) + (255,)), (0, 0), m.point(lambda v: round(v * st["panel_alpha"])))
    y = pad
    for k, l in ls:
        f = fs[k]
        sh = Image.new("RGBA", im.size, (0, 0, 0, 0)); ImageDraw.Draw(sh).text((SAFE["left"] + 3, y + 5), l, font=f, fill=(0, 0, 0, 190))
        im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(6)))
        if k == "accent":
            x0, y0, x1, y1 = f.getbbox(l)
            g = Image.linear_gradient("L").rotate(90).resize((max(1, round(x1)), lh[k] + 20))
            grad = Image.composite(Image.new("RGB", g.size, rgb(st["accent_to"])), Image.new("RGB", g.size, rgb(st["accent_from"])), g)
            mk = Image.new("L", g.size, 0); ImageDraw.Draw(mk).text((0, 0), l, font=f, fill=255)
            im.paste(grad, (SAFE["left"], y), mk)
        else:
            ImageDraw.Draw(im).text((SAFE["left"], y), l, font=f, fill=st["title_color"] if k == "text" else st["sub_color"])
        y += lh[k]
    im.save(dst)
    return im.height, max(fs[k].getlength(l) for k, l in ls)


def chunks(words, f, max_words, terms=()):
    """Gom từ thành phụ đề: ngắt ở đoạn, dấu câu, khoảng nghỉ; câu dài chia đều và không tách cụm nghĩa."""
    phrases, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        nx = words[i + 1] if i + 1 < len(words) else None
        if nx is None or nx["seg"] != w["seg"] or nx["start"] - w["end"] > 0.35 or re.search(r"[.!?…,;:]$", w["text"]):
            phrases.append(cur); cur = []
    out = []
    for p in phrases:
        n, t = len(p), [norm(w["text"]) for w in p]
        glued = {i + j for k in terms for i in range(n) if k and t[i:i + len(k)] == k for j in range(1, len(k))}
        ideal = n / math.ceil(n / max_words)
        best = [0] + [math.inf] * n; back = [0] * (n + 1)
        for j in range(1, n + 1):
            for i in range(max(0, j - max_words), j):
                if j - i > 1 and len(wrap([w["text"] for w in p[i:j]], f, CAP_W, terms)) > 2:
                    continue
                c = best[i] + (j - i - ideal) ** 2 + (1000 if i in glued else 0) + (8 if j - i == 1 and n > 1 else 0)
                if c < best[j]:
                    best[j], back[j] = c, i
        j, parts = n, []
        while j:
            parts.append(p[back[j]:j]); j = back[j]
        out += parts[::-1]
    return out


def ts(t):
    c = round(t * 100)
    return f"{c // 360000}:{c // 6000 % 60:02d}:{c // 100 % 60:02d}.{c % 100:02d}"


def face_track(f, T, step=0.5):
    r, t = [], step / 2
    while t < T:
        im = grab(f, t)
        if im is not None:
            r += [dict(t=round(t, 2), box=[round(x * W), round(y * H), round((x + w) * W), round((y + h) * H)]) for x, y, w, h in faces(im)]
        t += step
    return r


def overlap(box, a, b, track):
    """Tỷ lệ diện tích mặt bị che nặng nhất trong khoảng thời gian."""
    m = 0
    for q in track:
        if a - 0.25 <= q["t"] <= b + 0.25:
            x0, y0, x1, y1 = q["box"]
            iw, ih = min(x1, box[2]) - max(x0, box[0]), min(y1, box[3]) - max(y0, box[1])
            if iw > 0 and ih > 0:
                m = max(m, iw * ih / max(1, (x1 - x0) * (y1 - y0)))
    return m


def render(pr):
    pr.require("graphics")
    pl = read(pr.p("temp/graphics_plan.json"))
    if pl is None:
        raise VamError("Thiếu temp/graphics_plan.json (AI Đồ họa phải quyết định trước).")
    ed, st0, m = read(pr.p("temp/edl.json")), pr.state, read(pr.p("temp/cut_map.json"))
    sty = {**styles()[st0["style"]], **pl.get("style_override", {})}
    T, seg = m["total_frames"] / m["fps"], {s["id"]: s for s in m["segments"]}
    src = pr.p("temp/step4_audio.mp4")
    track = face_track(src, T)
    split = lambda ks: [[norm(x) for x in k.split()] for k in ks]
    keys = split(ed.get("keywords", []))
    terms = keys + split(glossary())
    # --- tiêu đề ---
    gdir = pr.p("temp/titles"); shutil.rmtree(gdir, ignore_errors=True); gdir.mkdir()
    titles = []
    for i, t in enumerate(ed.get("titles", [])):
        a = seg[t["segment"]]["start"] + t.get("at", 0)
        b = min(T, a + t.get("duration", 3.0))
        if b - a < 0.8:
            raise VamError(f"Tiêu đề \"{t['text']}\" chỉ hiện {b - a:.1f}s, không kịp đọc")
        h, _ = title_png(sty, t, gdir / f"{i}.png", terms)
        ys = [t["y"]] if "y" in t else range(SAFE["top"] - 60, max(SAFE["top"] - 59, 700 - h), 40)
        y = min(ys, key=lambda y: (round(overlap((SAFE["left"], y + 60, SAFE["right"], y + h - 60), a, b, track), 2), y))
        titles.append(dict(kind=t["kind"], text=E.title_text(t), start=round(a, 3), end=round(b, 3), box=[SAFE["left"], y + 60, SAFE["right"], y + h - 60], y=y))
    for a, b in zip(sorted(titles, key=lambda t: t["start"]), sorted(titles, key=lambda t: t["start"])[1:]):
        if b["start"] < a["end"]:
            raise VamError(f"Hai tiêu đề chồng thời gian: \"{a['text']}\" và \"{b['text']}\"")
    # --- phụ đề ---
    f = font(sty, sty["caption_size"])
    ws = m["words"] if pl.get("captions", True) else []
    for w in ws:
        w["text"] = unicodedata.normalize("NFC", w["text"]).replace("{", "(").replace("}", ")").replace("\\", "/")
    ch = chunks(ws, f, pl.get("max_words", 6), terms)
    ns, hot = [norm(w["text"]) for w in ws], set()
    for k in keys:
        for i in range(len(ns)):
            if k and ns[i:i + len(k)] == k:
                hot |= {ws[j]["id"] + ws[j]["seg"] for j in range(i, i + len(k))}
    caps = []
    for i, c in enumerate(ch):
        a, b = c[0]["start"], c[-1]["end"]
        lim = ch[i + 1][0]["start"] if i + 1 < len(ch) else T
        cut = seg[c[-1]["seg"]]["end"] - 0.6 / m["fps"]  # tắt trước điểm cắt để không dính sang cảnh sau
        b = max(min(max(b + 0.12, a + 0.5), lim, cut), a + 0.1)
        ls = wrap([w["text"].upper() if sty["caption_upper"] else w["text"] for w in c], f, CAP_W, terms)
        caps.append(dict(start=a, end=b, lines=ls, words=c, w=max(f.getlength(l) for l in ls), h=round(len(ls) * sty["caption_size"] * 1.35)))
    box = lambda c, y: (W / 2 - c["w"] / 2, y - c["h"] / 2, W / 2 + c["w"] / 2, y + c["h"] / 2)
    ys = [pl["caption_y"]] if pl.get("caption_y") else [1360, 1420, 1300, 1240, 1180]
    cy = min(ys, key=lambda y: round(sum(overlap(box(c, y), c["start"], c["end"], track) for c in caps), 2))
    from fontTools.ttLib import TTFont
    tt = TTFont(RES / "fonts" / sty["font_file"])
    scale = (tt["OS/2"].usWinAscent + tt["OS/2"].usWinDescent) / tt["head"].unitsPerEm  # libass tính cỡ chữ theo chiều cao win
    cmap = set(tt.getBestCmap())
    allt = "".join(t["text"] for t in titles) + "".join(w["text"] for w in ws)
    bad = sorted({x for x in unicodedata.normalize("NFC", allt) if not x.isspace() and ord(x) not in cmap})
    if bad:
        raise VamError(f"Font {sty['font_name']} thiếu ký tự: {' '.join(bad)}")
    fam = sty["font_name"]
    o = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 2", "ScaledBorderAndShadow: yes", "YCbCr Matrix: TV.709", "", "[V4+ Styles]",
         "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
         f"Style: Cap,{fam},{sty['caption_size'] * scale:.1f},{bgr(sty['caption_color'])},&H000000FF,&H00100C08,&H78000000,0,0,0,0,100,100,0,0,1,6,2,5,0,0,0,1", "",
         "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    for c in caps:
        it, rows = iter(c["words"]), []
        for l in c["lines"]:
            r = []
            n, acc = len(l.split()), 0
            while acc < n:
                w = next(it); acc += len(w["text"].split())
                x = w["text"].upper() if sty["caption_upper"] else w["text"]
                r.append(f"{{\\1c{bgr(sty['keyword_color'])}&}}{x}{{\\1c{bgr(sty['caption_color'])}&}}" if w["id"] + w["seg"] in hot else x)
            rows.append(" ".join(r))
        o.append(f"Dialogue: 0,{ts(c['start'])},{ts(c['end'])},Cap,,0,0,0,,{{\\pos({W // 2},{cy})}}" + "\\N".join(rows))
    pr.p("temp/subtitle.ass").write_text("\n".join(o) + "\n", "utf-8")
    # --- render ---
    fd = pr.p("temp/fonts"); fd.mkdir(exist_ok=True); shutil.copy(RES / "fonts" / sty["font_file"], fd)
    ins, fc, last = ["-i", "step4_audio.mp4"], [], "0:v"
    for i, t in enumerate(titles, 1):
        d = t["end"] - t["start"]
        ins += ["-loop", "1", "-framerate", m["fps"], "-t", f"{d:.3f}", "-i", f"titles/{i - 1}.png"]
        lead = t["start"] < 0.05  # tiêu đề mở đầu phải rõ ngay khung đầu tiên (cũng là ảnh xem trước)
        fin = "" if lead else "fade=t=in:d=0.22:alpha=1,"
        dy = 0 if lead else 36
        fc.append(f"[{i}:v]format=rgba,{fin}fade=t=out:st={d - 0.22:.3f}:d=0.22:alpha=1,setpts=PTS+{t['start']:.4f}/TB[t{i}]")
        fc.append(f"[{last}][t{i}]overlay=x=0:y='{t['y']}+{dy}*pow(max(0,1-(t-{t['start']:.4f})/0.3),2)':eof_action=pass[o{i}]"); last = f"o{i}"
    fc.append(f"[{last}]ass=subtitle.ass:fontsdir=fonts,format=yuv420p[v]")
    r = run(["ffmpeg", "-y", "-hide_banner", *ins, "-filter_complex", ";".join(fc), "-map", "[v]", "-map", "0:a", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
             "-maxrate", "16M", "-bufsize", "24M", "-profile:v", "high", "-g", m["fps"] * 2, "-frames:v", m["total_frames"], "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
             "-c:a", "copy", "-movflags", "+faststart", "step5_sub.mp4"], cwd=pr.p("temp"), log=pr.p("logs/commands.jsonl"))
    want = sty["font_file"].rsplit(".", 1)[0]
    used = re.findall(r"fontselect: \(.*?\) -> ([^,\s]+)", r.stderr)
    if caps and (not used or any(u != want for u in used)):
        raise VamError(f"Phụ đề không dùng đúng font: cần {want}, libass chọn {used}")
    rep = dict(caption_y=cy, titles=[{**t, "face_overlap": round(overlap(t["box"], t["start"], t["end"], track), 3)} for t in titles],
               captions=[dict(start=c["start"], end=round(c["end"], 3), text=" ".join(c["lines"]), box=[round(v) for v in box(c, cy)], face_overlap=round(overlap(box(c, cy), c["start"], c["end"], track), 3)) for c in caps],
               face_samples=len(track), font=used)
    write(pr.p("temp/graphics_report.json"), rep)
    pr.finish("graphics", captions=len(caps), titles=len(titles), caption_y=cy)
