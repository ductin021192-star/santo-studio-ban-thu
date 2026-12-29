"""Công cụ thật cho các agent: nhập footage, phiên âm, phân tích hình, dựng, âm thanh."""
import math, shutil
from concurrent.futures import ThreadPoolExecutor
from .core import *
from . import edl as E

VID = {".mp4", ".mov", ".mkv", ".m4v", ".avi", ".webm", ".mts"}
IMG = {".jpg", ".jpeg", ".png", ".webp"}
FILLERS = {"ờ", "ừ", "ừm", "ờm", "ơ", "à", "ậm", "ừa", "um", "uh"}
SILENCE = 0.4
# câu Whisper hay bịa ở đoạn khó nghe (học từ phụ đề YouTube), không phải lời người nói
GHOST = ("subscribe cho kênh", "ghiền mì gõ", "không bỏ lỡ những video hấp dẫn", "cảm ơn các bạn đã theo dõi và hẹn gặp lại", "la la school")


def probe(f):
    r = run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", f])
    d = json.loads(r.stdout)
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in d["streams"] if s["codec_type"] == "audio"), None)
    return d, v, a


def ingest(pr):
    out, bad = [], []
    old = {s["file"]: s["id"] for s in (read(pr.p("temp/sources.json")) or {"sources": []})["sources"]}
    files = sorted(f for f in pr.p("input").iterdir() if f.is_file() and not f.name.startswith("."))
    k = max([int(i[1:]) for i in old.values()] or [0])
    for f in files:
        ext = f.suffix.lower()
        if ext not in VID | IMG:
            bad.append(f"{f.name}: định dạng chưa hỗ trợ"); continue
        try:
            d, v, a = probe(f)
        except VamError as e:
            bad.append(f"{f.name}: không đọc được ({str(e)[-160:].strip()})"); continue
        if not v:
            bad.append(f"{f.name}: không có hình"); continue
        rot = next((abs(int(x["rotation"])) for x in v.get("side_data_list", []) if "rotation" in x), 0)
        w, h = (v["height"], v["width"]) if rot % 180 == 90 else (v["width"], v["height"])
        name = f"input/{f.name}"
        if name not in old:
            k += 1; old[name] = f"S{k}"
        n, m = (map(int, v.get("avg_frame_rate", "0/1").split("/")))
        s = dict(id=old[name], file=name, kind="image" if ext in IMG else "video", width=w, height=h, sha256=sha(f), size=f.stat().st_size)
        if s["kind"] == "video":
            s.update(duration=round(float(v.get("duration") or d["format"]["duration"]), 3), fps=round(n / m, 3) if m else 0,
                     has_audio=bool(a), hdr=v.get("color_transfer") in ("arib-std-b67", "smpte2084"))
        out.append(s)
    if not out:
        raise VamError("input/ chưa có video nào đọc được." + ("\n- " + "\n- ".join(bad) if bad else ""))
    write(pr.p("temp/sources.json"), dict(sources=out, skipped=bad))
    for b in bad:
        print("BỎ QUA:", b)
    for s in out:
        print(f"{s['id']} {s['file']} {s['width']}x{s['height']} {s.get('duration', '-')}s fps={s.get('fps')} tiếng={s.get('has_audio')} HDR={s.get('hdr')}")
    pr.finish("ingest", files=len(out), skipped=len(bad))


# ---------- AI PHIÊN ÂM ----------
def asr(path, hot=None):
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise VamError("Chưa cài faster-whisper. Chạy: python video_ai/setup.py")
    global _M
    if "_M" not in globals():
        _M = WhisperModel(os.environ.get("VAM_WHISPER_MODEL", "large-v3"), device="auto" if os.environ.get("VAM_GPU") else "cpu",
                          compute_type="auto" if os.environ.get("VAM_GPU") else "int8")
    seg, _ = _M.transcribe(str(path), language=os.environ.get("VAM_LANG", "vi"), word_timestamps=True, vad_filter=True,
                           condition_on_previous_text=False, hotwords=hot, beam_size=5)
    return [(w.word.strip(), round(float(w.start), 3), round(float(w.end), 3), round(float(w.probability), 3))
            for s in seg for w in (s.words or []) if w.word.strip()]


def silences(f, minimum=SILENCE):
    vol = re.search(r"mean_volume: (-?[\d.]+)", run(["ffmpeg", "-hide_banner", "-i", f, "-vn", "-af", "volumedetect", "-f", "null", "-"]).stderr)
    if not vol:
        return []
    thr = max(-50, min(-28, float(vol[1]) - 14))  # ngưỡng theo mức nền của từng clip
    e = run(["ffmpeg", "-hide_banner", "-i", f, "-vn", "-af", f"silencedetect=noise={thr}dB:d={minimum}", "-f", "null", "-"]).stderr
    a = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", e)]
    b = [float(x) for x in re.findall(r"silence_end: (-?[\d.]+)", e)]
    return [dict(start=round(max(0, x), 3), end=round(y, 3), duration=round(y - max(0, x), 3)) for x, y in zip(a, b)]


def snap(ws, sil, keep=0.04):
    """Whisper hay kéo mép từ vào khoảng lặng; ép mép từ về đúng chỗ có tiếng."""
    out = []
    for t, a, b, p in ws:
        for s in sil:
            x, y = s["start"] + keep, s["end"] - keep
            if x < a < y < b: a = y
            elif a < x < b < y: b = x
            elif a < x and y < b:  # khoảng lặng nằm gọn trong từ: giữ phía có nhiều tiếng hơn
                a, b = (y, b) if b - y > x - a else (a, x)
        for s in sil:  # đuôi từ kéo dài tới lúc thật sự im
            if b < s["start"] <= b + 0.3 and not any(b <= w[1] < s["start"] for w in ws):
                b = s["start"]
        out.append((t, round(a, 3), round(max(b, a + 0.05), 3), p))
    return out


def ghosts(ws):
    n, out = [norm(w["text"]) for w in ws], []
    for g in GHOST:
        k = [norm(x) for x in g.split()]
        out += [dict(type="nghi_cau_bia", ids=[w["id"] for w in ws[i:i + len(k)]], text=g, at=ws[i]["start"]) for i in range(len(n)) if n[i:i + len(k)] == k]
    return out


def transcribe(pr):
    src = read(pr.p("temp/sources.json"))["sources"]
    words, flags, sil, noise = [], [], {}, {}
    hot = ", ".join(glossary()) or None
    for s in src:
        if not s.get("has_audio"):
            continue
        sil[s["id"]] = silences(pr.p(s["file"]))
        ws = [dict(id=f"{s['id']}:{i:04d}", source=s["id"], text=t, start=a, end=b, p=p) for i, (t, a, b, p) in enumerate(snap(asr(pr.p(s["file"]), hot), sil[s["id"]]))]
        words += ws
        q = [(x["start"] + 0.12, x["end"] - 0.12) for x in sil[s["id"]] if x["duration"] > 0.5]
        a, b = rms(pr.p(s["file"]), [(w["start"], w["end"]) for w in ws]), rms(pr.p(s["file"]), q)
        if a is not None and b is not None:  # khoảng lặng càng gần mức lời thì clip càng ồn
            noise[s["id"]] = dict(speech_db=a, noise_db=b, snr_db=round(a - b, 1))
        n = [norm(w["text"]) for w in ws]
        flags += ghosts(ws)
        for i, w in enumerate(ws):
            if n[i] in FILLERS:
                flags.append(dict(type="tu_dem", id=w["id"], text=w["text"], at=w["start"]))
            if w["p"] < 0.5:
                flags.append(dict(type="nghi_asr_sai", id=w["id"], text=w["text"], at=w["start"], p=w["p"]))
            if i and w["start"] - ws[i - 1]["end"] > SILENCE:
                flags.append(dict(type="ngat_giua_tu", id=w["id"], at=ws[i - 1]["end"], duration=round(w["start"] - ws[i - 1]["end"], 3)))
            for L in (4, 3, 2, 1):  # lặp cụm liền nhau: nói vấp HOẶC từ láy, agent phải nghe ngữ cảnh
                if i + 2 * L <= len(n) and n[i:i + L] == n[i + L:i + 2 * L]:
                    flags.append(dict(type="lap_lien_tiep", ids=[x["id"] for x in ws[i:i + 2 * L]], text=" ".join(x["text"] for x in ws[i:i + 2 * L]), at=w["start"])); break
    write(pr.p("temp/transcript.json"), dict(model=os.environ.get("VAM_WHISPER_MODEL", "large-v3"), words=words))
    write(pr.p("temp/silence_report.json"), dict(threshold_s=SILENCE, silences=sil, noise=noise, flags=flags))
    pr.finish("transcribe", words=len(words), silences=sum(map(len, sil.values())), flags=len(flags))
    for g in [f for f in flags if f["type"] == "nghi_cau_bia"]:
        print(f"CẢNH BÁO: máy có thể bịa lời quanh giây {g['at']:.0f} (\"{g['text']}\"); phải nhận diện lại riêng đoạn đó.")
    if not words:
        print("LƯU Ý: không nghe thấy lời thoại nào.")


# ---------- AI PHÂN TÍCH FOOTAGE ----------
_det = None


def faces(img):
    """[(x,y,w,h)] theo tỷ lệ 0..1. YuNet, ngưỡng 0.7."""
    import cv2
    global _det
    h, w = img.shape[:2]
    k = 640 / max(h, w)
    im = cv2.resize(img, (max(32, round(w * k)), max(32, round(h * k))))
    if _det is None:
        _det = cv2.FaceDetectorYN.create(str(RES / "face_detection_yunet_2023mar.onnx"), "", (320, 320), 0.7)
    _det.setInputSize((im.shape[1], im.shape[0]))
    _, f = _det.detect(im)
    return [] if f is None else [tuple(float(v) for v in (r[0] / im.shape[1], r[1] / im.shape[0], r[2] / im.shape[1], r[3] / im.shape[0])) for r in f]


def grab(f, t=None):
    """Lấy 1 khung bằng ffmpeg để tôn trọng góc xoay của clip."""
    import cv2, numpy as np
    c = ["ffmpeg", "-v", "error", *(["-ss", f"{max(0, t):.3f}"] if t is not None else []), "-i", str(f), "-frames:v", "1", "-f", "image2pipe", "-c:v", "bmp", "-"]
    b = subprocess.run(c, capture_output=True, stdin=subprocess.DEVNULL).stdout
    return cv2.imdecode(np.frombuffer(b, np.uint8), 1) if b else None


def sheet(items, dst, cols=4, tw=270):
    """Bảng khung hình có nhãn để agent NHÌN được footage."""
    import cv2, numpy as np
    cells = []
    for label, im in items:
        if im is None:
            continue
        th = round(tw * 16 / 9) if im.shape[0] > im.shape[1] else round(tw * 9 / 16)
        im = cv2.resize(im, (tw, th))
        im = cv2.copyMakeBorder(im, 24, 4, 2, 2, cv2.BORDER_CONSTANT, value=(30, 30, 30))
        cv2.putText(im, label, (6, 17), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (90, 255, 170), 1, cv2.LINE_AA)
        cells.append(im)
    if not cells:
        return None
    mh = max(c.shape[0] for c in cells)
    cells = [cv2.copyMakeBorder(c, 0, mh - c.shape[0], 0, 0, cv2.BORDER_CONSTANT) for c in cells]
    while len(cells) % cols:
        cells.append(np.zeros_like(cells[0]))
    cv2.imencode(".jpg", np.vstack([np.hstack(cells[i:i + cols]) for i in range(0, len(cells), cols)]), [1, 85])[1].tofile(str(dst))
    return dst


def analyse(pr, s):
    import cv2
    f = pr.p(s["file"])
    if s["kind"] == "image":
        ts = [None]
        cuts = []
    else:
        d = s["duration"]
        step = max(1.0, d / 24)
        ts = [round(min(d - 0.1, step * (i + 0.5)), 2) for i in range(max(1, int(d / step)))]
        e = run(["ffmpeg", "-hide_banner", "-i", f, "-an", "-vf", "scale=320:-2,select='gt(scene,0.35)',showinfo", "-f", "null", "-"]).stderr
        cuts = [round(float(x), 2) for x in re.findall(r"pts_time:([\d.]+)", e)]
    fr, items = [], []
    for t in ts:
        im = grab(f, t)
        if im is None:
            continue
        g = cv2.cvtColor(cv2.resize(im, (480, round(480 * im.shape[0] / im.shape[1]))), cv2.COLOR_BGR2GRAY)
        fc = faces(im)
        fr.append(dict(t=t, sharp=round(float(cv2.Laplacian(g, cv2.CV_64F).var()), 1), bright=round(float(g.mean()), 1), faces=[[round(v, 3) for v in b] for b in fc]))
        items.append((f"{s['id']} {'anh' if t is None else f'{t}s'}", im))
    sh = []
    for i in range(0, len(items), 12):
        p = f"temp/sheets/{s['id']}_{i // 12 + 1}.jpg"
        sheet(items[i:i + 12], pr.p(p)); sh.append(p)
    xs = [b[0] + b[2] / 2 for r in fr for b in r["faces"]]
    warn = []
    if fr:
        b = sum(r["bright"] for r in fr) / len(fr)
        if b < 45: warn.append("tối")
        if b > 215: warn.append("cháy sáng")
        if sorted(r["sharp"] for r in fr)[len(fr) // 2] < 25: warn.append("có thể mờ/out nét")
    if min(s["height"] * 9 / 16, s["width"]) < 600: warn.append("độ phân giải thấp khi cắt dọc")
    return dict(id=s["id"], frames=fr, scene_cuts=cuts, sheets=sh, face_center_x=round(sorted(xs)[len(xs) // 2], 3) if xs else None, warnings=warn)


def footage(pr):
    src = read(pr.p("temp/sources.json"))["sources"]
    pr.p("temp/sheets").mkdir(exist_ok=True)
    cache = read(pr.p("temp/footage_measured.json"), {})
    for s in src:
        if s["sha256"] not in cache or cache[s["sha256"]]["id"] != s["id"]:
            cache[s["sha256"]] = analyse(pr, s)
    write(pr.p("temp/footage_measured.json"), cache)
    m = [cache[s["sha256"]] for s in src]
    notes = read(pr.p("temp/footage_notes.json"))
    if not notes:
        print("Đã đo xong. AI Phân tích footage phải XEM các bảng khung hình sau rồi viết temp/footage_notes.json:")
        for x in m:
            print(f"  {x['id']}: {', '.join(x['sheets'])} | cảnh báo: {', '.join(x['warnings']) or 'không'} | cắt cảnh: {x['scene_cuts'][:12]}")
        return
    miss = [s["id"] for s in src if s["id"] not in notes or not notes[s["id"]].get("mo_ta")]
    if miss:
        raise VamError(f"footage_notes.json chưa mô tả: {', '.join(miss)}")
    write(pr.p("temp/footage.json"), dict(clips=[{**x, **notes[x["id"]]} for x in m]))
    pr.finish("footage", clips=len(m))


# ---------- AI DỰNG PHIM ----------
def auto_focus(pr, s, o):
    """Tâm crop theo khuôn mặt; khuôn mặt không vừa khung dọc thì báo để đổi sang fit=blur."""
    ts = [None] if s["kind"] == "image" else [o["in"] + (o["out"] - o["in"]) * k for k in (0.1, 0.3, 0.5, 0.7, 0.9)]
    bx = [b for t in ts if (im := grab(pr.p(s["file"]), t)) is not None for b in faces(im)]
    if not bx:
        return 0.5, 0.5, None
    x0, x1 = min(b[0] for b in bx), max(b[0] + b[2] for b in bx)
    cx = sorted(b[0] + b[2] / 2 for b in bx)[len(bx) // 2]
    cy = sorted(b[1] + b[3] / 2 for b in bx)[len(bx) // 2]
    cw = min(1.0, s["height"] * 9 / 16 / s["width"]) / o.get("zoom", 1.0)
    if x1 - x0 > cw:
        return (x0 + x1) / 2, cy, "khuôn mặt trải rộng hơn khung dọc"
    # dịch khung vừa đủ để mọi khuôn mặt nằm trọn bên trong
    return min(max(cx, x1 - cw / 2), x0 + cw / 2), cy, None


def picture(s, o, n, fps, focus):
    """Chuỗi filter: HDR→SDR, fps cố định, cắt 9:16, zoom."""
    z, fx, fy = o.get("zoom", 1.0), *focus
    pre = f"fps={fps},setpts=N/{fps}/TB"
    if s.get("hdr"):  # 203 nit = trắng SDR (BT.2408); mobius giữ nguyên da và tường, chỉ nén vùng chói
        pre = "zscale=t=linear:npl=203,format=gbrpf32le,zscale=p=bt709,tonemap=mobius:param=0.7:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p," + pre
    end = "setsar=1,format=yuv420p"
    if o.get("fit") == "blur":
        return (f"{pre},split[a][b];[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},gblur=sigma=28,eq=brightness=-0.08[bg];"
                f"[b]scale={W}:{H}:force_original_aspect_ratio=decrease:flags=lanczos[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,{end}")
    push = o.get("push") and z > 1
    zz = 1 if push else z
    cw, ch = f"min(iw,ih*9/16)/{zz}", f"min(ih,iw*16/9)/{zz}"
    c = f"crop=w='{cw}':h='{ch}':x='clip({fx:.4f}*iw-ow/2,0,iw-ow)':y='clip({fy:.4f}*ih-oh/2,0,ih-oh)'"
    if push:  # đẩy máy chậm, tính trên khung gấp đôi để không rung
        return f"{pre},{c},scale={W * 2}:{H * 2}:flags=lanczos,zoompan=z='1+{z - 1:.4f}*on/{n}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=1:s={W}x{H}:fps={fps},{end}"
    return f"{pre},{c},scale={W}:{H}:flags=lanczos,{end}"


def src_args(pr, s, o, extra=0.0):
    f = pr.p(s["file"])
    d = o["out"] - o["in"] + extra
    if s["kind"] == "image":
        return ["-loop", "1", "-t", f"{d:.3f}", "-i", f]
    return ["-ss", f"{o['in']:.3f}", "-t", f"{d:.3f}", "-i", f]


def cut(pr):
    pr.require("cut")
    ed, st = read(pr.p("temp/edl.json")), pr.state
    err, _ = E.validate(pr, ed)
    if err:
        raise VamError("EDL lỗi:\n- " + "\n- ".join(err))
    fps, src = st["fps"], {s["id"]: s for s in read(pr.p("temp/sources.json"))["sources"]}
    changed = [s["file"] for s in src.values() if not pr.p(s["file"]).exists() or pr.p(s["file"]).stat().st_size != s["size"]]
    if changed:
        raise VamError(f"File gốc đã đổi hoặc mất: {changed}")
    lay, total = E.layout(ed, fps)
    log, part = pr.p("logs/commands.jsonl"), pr.p("temp/segments")
    shutil.rmtree(part, ignore_errors=True); part.mkdir()
    notes, focus = [], {}
    for g in ed["segments"]:
        for j, o in enumerate([g] + g.get("broll", [])):
            s = src[o["source"]]
            if "focus_x" in o:
                fx, fy, w = o["focus_x"], o.get("focus_y", 0.5), None
            else:
                fx, fy, w = auto_focus(pr, s, o)
            if w and "fit" not in o:
                o["fit"] = "blur"; notes.append(f"{g['id']}: {w}, tự chuyển sang fit=blur để không cắt mất mặt")
            focus[g["id"], j] = (fx, fy)
            if o.get("fit") != "blur" and min(s["width"], s["height"] * 9 / 16) / o.get("zoom", 1) < 540:
                notes.append(f"{g['id']}: nguồn {s['id']} phân giải thấp, hình sẽ mềm")

    def one(i):
        g, l = ed["segments"][i], lay[i]
        s, n = src[g["source"]], l["frames"]
        args, fc = src_args(pr, s, g, 0.3), [f"[0:v]{picture(s, g, n, fps, focus[g['id'], 0])}[v0]"]
        last = "v0"
        for j, b in enumerate(g.get("broll", []), 1):
            args += src_args(pr, src[b["source"]], b, 0.1)
            k0 = round(b.get("at", 0) * fps); k1 = k0 + round((b["out"] - b["in"]) * fps)
            fc.append(f"[{j}:v]{picture(src[b['source']], b, k1 - k0, fps, focus[g['id'], j])},setpts=PTS+{k0}/{fps}/TB[b{j}]")
            fc.append(f"[{last}][b{j}]overlay=eof_action=pass:enable='between(t,{(k0 - 0.5) / fps:.5f},{(k1 - 0.5) / fps:.5f})'[v{j}]"); last = f"v{j}"
        tr = {"flash": ",fade=t=in:s=0:n=4:color=white", "dip": ",fade=t=in:s=0:n=4"}.get(g.get("transition"), "")
        fc.append(f"[{last}]tpad=stop=-1:stop_mode=clone,trim=end_frame={n}{tr},format=yuv420p[v]")
        ns = round(n * 48000 / fps); d = n / fps
        k = len(g.get("broll", [])) + 1
        if s.get("has_audio") and not g.get("mute"):
            fc.append(f"[0:a:0]aresample=48000:async=1:first_pts=0,aformat=sample_fmts=fltp:channel_layouts=stereo,apad,atrim=end_sample={ns},afade=t=in:d=0.008,afade=t=out:st={d - 0.008:.4f}:d=0.008[a]")
        else:
            args += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
            fc.append(f"[{k}:a]atrim=end_sample={ns}[a]")
        o = part / f"{i:03d}.mov"
        run(["ffmpeg", "-y", "-v", "error", *args, "-filter_complex", ";".join(fc), "-map", "[v]", "-map", "[a]", "-r", fps, "-frames:v", n,
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "15", "-video_track_timescale", "90000", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
             "-c:a", "pcm_s16le", o], log=log)
        return o

    with ThreadPoolExecutor(2) as ex:
        list(ex.map(one, range(len(lay))))
    (part / "list.txt").write_text("".join(f"file '{i:03d}.mov'\n" for i in range(len(lay))))
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-i", "list.txt", "-c:v", "copy", "-c:a", "aac", "-b:a", "320k", "-movflags", "+faststart", "../step3_cut.mp4"], cwd=part, log=log)
    # bản tiếng không nén để AI Âm thanh không phải xử lý trên file đã nén
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-i", "list.txt", "-vn", "-c:a", "pcm_s16le", "../step3_voice.wav"], cwd=part, log=log)
    write(pr.p("temp/cut_map.json"), dict(fps=fps, total_frames=total, segments=lay, words=E.timeline_words(ed, E.words_of(pr), fps), notes=notes))
    shutil.rmtree(part)
    for x in notes:
        print("LƯU Ý:", x)
    pr.finish("cut", seconds=round(total / fps, 2), segments=len(lay))


# ---------- AI ÂM THANH ----------
def loud(f, pre=""):
    e = run(["ffmpeg", "-hide_banner", "-nostats", "-i", f, "-vn", "-af", f"{pre}ebur128=peak=true:framelog=quiet", "-f", "null", "-"]).stderr
    t = e[e.rfind("Summary:"):]
    g = lambda k: float(m[1]) if (m := re.search(k + r":\s+(-?[\d.]+|-inf)", t)) else float("-inf")
    return dict(i=g("I"), tp=g("Peak"), lra=g("LRA"))


def rms(f, spans):
    if not spans:
        return None
    j = []
    for a, b in spans:
        if j and a - j[-1][1] < 0.3: j[-1][1] = b
        elif b > a: j.append([a, b])
    if not j:
        return None
    spans = j[:200]
    sel = "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b in spans)
    m = re.search(r"mean_volume: (-?[\d.]+)", run(["ffmpeg", "-hide_banner", "-i", f, "-af", f"aselect='{sel}',volumedetect", "-f", "null", "-"]).stderr)
    return float(m[1]) if m else None


def audio(pr):
    pr.require("audio")
    pl = read(pr.p("temp/audio_plan.json"))
    if pl is None:
        raise VamError("Thiếu temp/audio_plan.json (AI Âm thanh phải quyết định trước, kể cả khi không dùng nhạc).")
    m = read(pr.p("temp/cut_map.json"))
    T, log, tmp = m["total_frames"] / m["fps"], pr.p("logs/commands.jsonl"), pr.p("temp")

    def asset(o, what):
        f = pr.p("assets") / o["file"]
        if not f.is_file():
            raise VamError(f"Thiếu tài nguyên {what}: assets/{o['file']}")
        if not o.get("license"):
            raise VamError(f"{what} '{o['file']}' chưa ghi nguồn/quyền sử dụng (license)")
        return f

    v = tmp / "step3_voice.wav"
    voice, spoken = loud(v), bool(m["words"])
    nr = float(pl.get("denoise_db", 10))
    if not 0 <= nr <= 20:
        raise VamError("denoise_db phải từ 0 đến 20 (cao hơn sẽ méo giọng)")
    chain = "highpass=f=80," if spoken else ""
    if nr and spoken:
        chain += f"afftdn=nr={nr}:nf=-45:tn=1,"
    if spoken:
        chain += "acompressor=threshold=0.1:ratio=2.5:attack=12:release=180:makeup=1,"
    clean = tmp / "voice_clean.wav"
    run(["ffmpeg", "-y", "-v", "error", "-i", v, "-af", chain + "aresample=48000", "-ar", "48000", clean], log=log)
    lv = loud(clean)["i"]
    gain = -16 - lv if lv > -60 else 0
    ins, fc, mix, rep = ["-i", clean], [f"[0:a]volume={gain:.2f}dB,asplit=2[vo][key]"], ["[vo]"], {}
    mu = pl.get("music")
    if mu:
        f = asset(mu, "nhạc nền"); ml = loud(f)["i"]
        if ml < -60:
            raise VamError("File nhạc nền không có tiếng")
        fade = min(1.5, T / 4)
        ins += ["-stream_loop", "-1", "-i", f]
        fc.append(f"[1:a]aresample=48000,aformat=channel_layouts=stereo,atrim=end={T:.4f},volume={float(mu.get('lufs', -24)) - ml:.2f}dB,afade=t=in:d=0.4,afade=t=out:st={T - fade:.3f}:d={fade:.3f},asplit=2[mraw][mpre]")
        fc.append("[mraw][key]sidechaincompress=threshold=0.03:ratio=4:attack=25:release=450,asplit=2[mu][mdbg]")
        mix.append("[mu]")
    else:
        fc.append("[key]anullsink")
    for i, x in enumerate(pl.get("sfx", [])):
        f = asset(x, "SFX"); k = len([a for a in ins if a == "-i"])
        if not 0 <= x["at"] < T:
            raise VamError(f"SFX {x['file']}: mốc {x['at']}s nằm ngoài video")
        ins += ["-i", f]
        fc.append(f"[{k}:a]aresample=48000,aformat=channel_layouts=stereo,volume={x.get('gain_db', -12)}dB,adelay={round(x['at'] * 1000)}:all=1[s{i}]")
        mix.append(f"[s{i}]")
    fc.append(f"{''.join(mix)}amix=inputs={len(mix)}:duration=longest:normalize=0,apad,atrim=end={T:.4f}[o]" if len(mix) > 1 else f"[vo]apad,atrim=end={T:.4f}[o]")
    raw = tmp / "mix_raw.wav"
    cmd = ["ffmpeg", "-y", "-v", "error", *ins, "-filter_complex", ";".join(fc), "-map", "[o]", "-ar", "48000", "-c:a", "pcm_f32le", raw]
    if mu:
        cmd += ["-map", "[mdbg]", "-ar", "48000", tmp / "music_ducked.wav", "-map", "[mpre]", "-ar", "48000", tmp / "music_before.wav"]
    run(cmd, log=log)
    if mu:  # đo ducking thật, không chỉ khai báo
        sp = []
        for w in m["words"]:
            if sp and w["start"] - sp[-1][1] < 0.5: sp[-1][1] = w["end"]
            else: sp.append([w["start"], w["end"]])
        if sp:
            x, y = rms(tmp / "music_before.wav", sp), rms(tmp / "music_ducked.wav", sp)
            rep["music_rms_before_master_db"], rep["ducking_db"] = y, round(x - y, 1)
    # nâng tới -14 LUFS, chặn đỉnh ở 192 kHz, đo lại trên file AAC thật
    out, g = pr.p("temp/step4_audio.mp4"), -14 - loud(raw)["i"]
    silent = not math.isfinite(g) or g > 45
    lim = 0.80
    for _ in range(5):
        af = "anull" if silent else f"volume={g:.2f}dB,aresample=192000,alimiter=limit={lim}:attack=4:release=60:level=false:latency=true,aresample=48000"
        run(["ffmpeg", "-y", "-v", "error", "-i", tmp / "step3_cut.mp4", "-i", raw, "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-af", af, "-t", f"{T:.4f}",
             "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-movflags", "+faststart", out], log=log)
        r = loud(out)
        if silent or (abs(r["i"] + 14) <= 0.4 and r["tp"] <= -1.0):
            break
        g += -14 - r["i"]
        if r["tp"] > -1.0: lim *= 0.93
    rep.update(voice_in=voice, final=None if silent else r, silent=silent, music=mu, sfx=pl.get("sfx", []), denoise_db=nr if spoken else 0)
    write(pr.p("temp/audio_report.json"), rep)
    raw.unlink()
    pr.finish("audio", lufs=None if silent else r["i"], true_peak=None if silent else r["tp"], music=bool(mu))
    if silent:
        print("LƯU Ý: video hoàn toàn không có tiếng.")
