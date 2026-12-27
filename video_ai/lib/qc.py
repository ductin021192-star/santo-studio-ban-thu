"""AI Kiểm định (đo máy + phán quyết của agent) và AI Xuất bản."""
import difflib, shutil
from .core import *
from . import edl as E
from .media import probe, loud, asr, grab, sheet, silences, snap
from .graphics import SAFE


def check(pr):
    pr.require("qc")
    f, m, ed = pr.p("temp/step5_sub.mp4"), read(pr.p("temp/cut_map.json")), read(pr.p("temp/edl.json"))
    T, fps, res = m["total_frames"] / m["fps"], m["fps"], []

    def add(name, ok, detail, stage=None, warn=False):
        res.append(dict(muc=name, ket_qua="DAT" if ok else "CANH_BAO" if warn else "LOI", chi_tiet=detail, trach_nhiem=None if ok else stage))

    d, v, a = probe(f)
    add("Khung 9:16, 1080x1920", (v["width"], v["height"]) == (W, H) and v.get("sample_aspect_ratio", "1:1") in ("1:1", "0:1"), f"{v['width']}x{v['height']}", "cut")
    add("Định dạng", v["codec_name"] == "h264" and v["pix_fmt"] == "yuv420p" and a and a["codec_name"] == "aac", f"{v['codec_name']} {v['pix_fmt']} {a and a['codec_name']}", "graphics")
    add("Đủ số khung hình", int(v["nb_frames"]) == m["total_frames"], f"{v['nb_frames']}/{m['total_frames']}", "graphics")
    da = float(a["duration"]) if a else 0
    add("Độ dài tiếng khớp hình", abs(da - T) < 0.06, f"tiếng {da:.3f}s, hình {T:.3f}s", "audio")
    e = run(["ffmpeg", "-hide_banner", "-i", f, "-an", "-vf", "scale=360:-2,blackdetect=d=0.2:pix_th=0.06,freezedetect=n=-60dB:d=1.5", "-f", "null", "-"]).stderr
    bl = re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", e)
    add("Không có khung đen", not bl, f"{bl or 'không'}", "cut")
    fz = re.findall(r"freeze_start: ([\d.]+)", e)
    add("Không đứng hình", not fz, f"đứng hình tại {fz}" if fz else "không", "cut", warn=True)
    ar = read(pr.p("temp/audio_report.json"))
    if ar["silent"]:
        add("Âm lượng", False, "video không có tiếng", "audio", warn=True)
    else:
        l = loud(f)
        add("Âm lượng -14 LUFS (±1)", abs(l["i"] + 14) <= 1, f"{l['i']} LUFS", "audio")
        add("True Peak ≤ -1 dBTP", l["tp"] <= -1, f"{l['tp']} dBTP", "audio")
        if ar.get("ducking_db") is not None:
            add("Nhạc tự giảm khi có lời", ar["ducking_db"] >= 3, f"giảm {ar['ducking_db']} dB", "audio")
    # nghe lại bản cuối và đối chiếu với lời đã duyệt
    exp = m["words"]
    if exp:
        got = snap(asr(f, ", ".join(glossary()) or None), silences(f))
        A, B = [norm(w["raw"]) for w in exp], [norm(w[0]) for w in got]
        ops = difflib.SequenceMatcher(None, A, B, autojunk=False).get_opcodes()
        wrong = sum(max(i2 - i1, j2 - j1) for op, i1, i2, j1, j2 in ops if op != "equal")
        lost = {i for op, i1, i2, j1, j2 in ops if op == "delete" for i in range(i1, i2)}
        repl = {i for op, i1, i2, j1, j2 in ops if op == "replace" for i in range(i1, i2)}
        dt = sorted(got[j1 + k][1] - exp[i1 + k]["start"] for op, i1, i2, j1, j2 in ops if op == "equal" for k in range(i2 - i1))
        add("Lời thoại bản cuối khớp kịch bản", wrong / len(A) <= 0.15, f"lệch {wrong}/{len(A)} từ khi nghe lại bằng máy", "audio")
        edge = [i for i, w in enumerate(exp) if i == 0 or i == len(exp) - 1 or exp[i - 1]["seg"] != w["seg"] or exp[i + 1]["seg"] != w["seg"]]
        cutoff = [f"\"{exp[i]['raw']}\" ({exp[i]['seg']}, {exp[i]['start']}s)" for i in edge if i in lost]
        soft = [f"\"{exp[i]['raw']}\" ({exp[i]['seg']}, {exp[i]['start']}s)" for i in edge if i in repl]
        add("Không mất từ đầu/cuối câu", not cutoff, f"mất: {cutoff}" if cutoff else "đủ", "script")
        if soft:
            add("Từ ở mép đoạn nghe chưa chắc", False, f"{soft}", "script", warn=True)
        if dt:
            md = dt[len(dt) // 2]
            add("Tiếng khớp phụ đề/timeline", abs(md) <= 0.12, f"lệch trung vị {md * 1000:+.0f} ms trên {len(dt)} từ", "audio")
    g = read(pr.p("temp/graphics_report.json"))
    out = [c["text"] for c in g["captions"] + g["titles"] if c["box"][0] < SAFE["left"] - 1 or c["box"][2] > 1080 - SAFE["left"] + 1 or c["box"][1] < SAFE["top"] - 20 or c["box"][3] > SAFE["bottom"]]
    add("Chữ trong vùng an toàn TikTok/Reels", not out, f"ra ngoài: {out}" if out else "đạt", "graphics")
    cov = [f"{c['text']} ({c['face_overlap']:.0%})" for c in g["captions"] + g["titles"] if c["face_overlap"] > 0.12]
    add("Chữ không che mặt", not cov, f"che: {cov[:6]}" if cov else f"đạt ({g['face_samples']} mẫu khuôn mặt)" if g["face_samples"] else "không dò thấy khuôn mặt nào, cần nhìn bảng hình", "graphics")
    fast = [c["text"] for c in g["captions"] if c["end"] - c["start"] < 0.28]
    add("Phụ đề đủ thời gian đọc", not fast, f"quá nhanh: {fast}" if fast else "đạt", "graphics", warn=True)
    srcs = read(pr.p("temp/sources.json"))["sources"]
    ch = [s["file"] for s in srcs if not pr.p(s["file"]).exists() or sha(pr.p(s["file"])) != s["sha256"]]
    add("File gốc nguyên vẹn", not ch, f"đã đổi: {ch}" if ch else f"{len(srcs)} file", "ingest")
    _, warn = E.validate(pr, ed)
    fx = [f"{w['raw']} → {w['text']} ({w['start']:.1f}s)" for w in exp if w["raw"] != w["text"]]
    if fx:
        add("Từ đã sửa so với máy nghe", False, f"cần người nghe xác nhận: {', '.join(fx)}", "transcribe", warn=True)
    slow = [w for w in warn if "khó đọc kịp" in w]
    if slow:
        add("Tiêu đề đủ thời gian đọc", False, "; ".join(slow), "script", warn=True)
    rv = [w for w in warn if "ĐẢO" in w]
    if rv:
        add("Đảo thứ tự lời nói", False, "; ".join(rv), "script", warn=True)
    # bảng hình cho agent xem: 3 giây đầu, hai bên mỗi điểm cắt, rải đều, khung cuối
    ts = {0.1, 0.5, 1.2, 2.2, max(0, T - 0.15)} | {T * k / 9 for k in range(1, 9)}
    for s in m["segments"][1:]:
        ts |= {s["start"] - 0.05, s["start"] + 0.08}
    for g0, s in zip(ed["segments"], m["segments"]):
        for b in g0.get("broll", []):
            x = s["start"] + b.get("at", 0); y = x + b["out"] - b["in"]
            ts |= {x + 0.05, y - 0.05, y + 0.05}
    ts = sorted(t for t in ts if 0 <= t < T)[:48]
    shutil.rmtree(pr.p("temp/qc"), ignore_errors=True); pr.p("temp/qc").mkdir()
    sheets = []
    for i in range(0, len(ts), 8):
        p = f"temp/qc/{i // 8 + 1}.jpg"
        sheet([(f"{t:.2f}s", grab(f, t)) for t in ts[i:i + 8]], pr.p(p), 4, 300); sheets.append(p)
    h, bad = sha(f), [r for r in res if r["ket_qua"] == "LOI"]
    write(pr.p("temp/qc_auto.json"), dict(video=h, at=now(), checks=res, sheets=sheets))
    for r in res:
        print(f"{r['ket_qua']:9} {r['muc']}: {r['chi_tiet']}" + (f"  → {r['trach_nhiem']}" if r["trach_nhiem"] else ""))
    print("Bảng hình phải xem:", ", ".join(sheets))
    if bad:
        failed(pr, h, [(r["trach_nhiem"], f"{r['muc']}: {r['chi_tiet']}") for r in bad])
    else:
        print("Đo máy: ĐẠT. AI Kiểm định xem bảng hình rồi ra phán quyết bằng `vam.py verdict`.")


ORDER = list(STAGES)


def failed(pr, h, items):
    for st, why in items:
        if st not in STAGES:
            raise VamError(f"Không có công đoạn '{st}'. Chọn: {', '.join(STAGES)}")
    with pr.edit() as s:
        if h not in s["qc_failed_videos"]:
            s["qc_failed_videos"].append(h); s["qc_rounds"] += 1
        rounds = s["qc_rounds"]
        for st, why in items:
            s["notes"].append(dict(at=now(), frm="qc", to=st, text=f"QC vòng {rounds}: {why}"))
        # công đoạn sớm nhất mang lỗi phải làm lại, các bước sau tự thành 'stale'
        first = min((st for st, _ in items), key=ORDER.index)
        r = s["stages"].get(first)
        if r:
            r.update(status="failed", error="; ".join(w for st, w in items if st == first))
        s["stages"].pop("qc", None)
    pr.log("qc_fail", round=rounds, items=items)
    print(f"[QC] → Lỗi (vòng {rounds}/{MAX_ROUNDS}) → giao lại: " + "; ".join(f"{st} [{STAGES[st]['agent']}]: {w}" for st, w in items))


def verdict(pr, ok, seen, items):
    a, f = read(pr.p("temp/qc_auto.json")), pr.p("temp/step5_sub.mp4")
    if not a or a["video"] != sha(f):
        raise VamError("Chưa đo máy trên đúng bản video này. Chạy `vam.py qc` trước.")
    if not ok:
        if not items:
            raise VamError("Phán quyết lỗi phải kèm --issue công_đoạn:mô_tả")
        failed(pr, a["video"], items); return
    if any(c["ket_qua"] == "LOI" for c in a["checks"]):
        raise VamError("Đo máy còn LỖI nên không thể cho đạt.")
    if len(seen or "") < 40:
        raise VamError("Phải mô tả cụ thể đã thấy gì trong bảng hình (--seen, tối thiểu 40 ký tự).")
    pr.require("qc")
    write(pr.p("temp/qc_report.json"), {**a, "ket_luan": "DAT", "quan_sat": seen, "chua_do_duoc": ["méo tiếng, nhịp cảm xúc và độ hợp của nhạc: cần người nghe"]})
    pr.finish("qc", rounds=pr.state["qc_rounds"])
    n = 1
    while pr.p(f"output/final_v{n}.mp4").exists():
        n += 1
    dst = f"output/final_v{n}.mp4"
    shutil.copy2(f, pr.p(dst))
    with pr.edit() as s:
        s["final"] = dict(file=dst, version=n, source=a["video"], at=now())
    pr.log("final", file=dst)
    print(f"[QC] → Đạt → {dst}. Chờ đạo diễn xem và duyệt.")


def publish(pr):
    pr.require("publish")
    s, fin = pr.state, pr.state["final"]
    if sha(pr.p(fin["file"])) != sha(pr.p("temp/step5_sub.mp4")):
        raise VamError("Bản final không còn khớp bản dựng mới nhất. Chạy lại QC.")
    cap, kz = pr.p("output/caption.txt"), pr.p("output/kaizen_log.md")
    for p in (cap, kz):
        if not p.exists():
            raise VamError(f"Thiếu {p.name} (AI Xuất bản phải viết trước).")
    c = cap.read_text("utf-8")
    if len(re.findall(r"(?m)^PHƯƠNG ÁN \d", c)) != 3:
        raise VamError("caption.txt phải có đúng 3 mục bắt đầu bằng 'PHƯƠNG ÁN 1/2/3'")
    if not re.search(r"#\w", c):
        raise VamError("caption.txt chưa có hashtag")
    ed = read(pr.p("temp/edl.json"))
    body = re.sub(r"(?m)^PHƯƠNG ÁN \d", "", c)
    known = numbers(" ".join(w["text"] for w in read(pr.p("temp/cut_map.json"))["words"]) + " " + s["brief"] + " " + " ".join(s["facts"]) + " " + " ".join(E.title_text(t) for t in ed.get("titles", [])))
    odd = numbers(re.sub(r"#\w+", "", body)) - known
    if odd:
        raise VamError(f"Caption có số không có trong video/brief/facts: {', '.join(sorted(odd))}")
    if len(re.findall(r"(?m)^- ", kz.read_text("utf-8"))) < 2:
        raise VamError("kaizen_log.md cần ít nhất 2 điểm cải thiện (dòng bắt đầu bằng '- ')")
    n, src, T = fin["version"], pr.p(fin["file"]), read(pr.p("temp/cut_map.json"))
    lite, cov = f"output/final_v{n}_zalo_720.mp4", f"output/cover_v{n}.jpg"
    log = pr.p("logs/commands.jsonl")
    run(["ffmpeg", "-y", "-v", "error", "-i", src, "-vf", "scale=720:1280:flags=lanczos", "-c:v", "libx264", "-preset", "medium", "-crf", "23", "-maxrate", "3M", "-bufsize", "6M",
         "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", pr.p(lite)], log=log)
    run(["ffmpeg", "-y", "-v", "error", "-ss", min(1.2, T["total_frames"] / T["fps"] / 2), "-i", src, "-frames:v", "1", "-q:v", "2", pr.p(cov)], log=log)
    files = {"tiktok, reels, shorts": fin["file"], "zalo (nhẹ)": lite, "ảnh bìa": cov, "caption": "output/caption.txt"}
    write(pr.p("output/publish.json"), dict(at=now(), files=files, note="Chưa đăng lên nền tảng nào; đăng thủ công."))
    ar = read(pr.p("temp/audio_report.json"))
    append(PRIVATE / "history.jsonl", dict(at=now(), project=pr.slug, version=n, seconds=round(T["total_frames"] / T["fps"], 1), segments=len(T["segments"]), words=len(T["words"]),
           qc_rounds=len([e for e in lines(pr.p("logs/events.jsonl")) if e["kind"] == "qc_fail"]), lufs=(ar["final"] or {}).get("i"), style=s["style"], hook=next((E.title_text(t) for t in ed.get("titles", []) if t["kind"] == "hook"), None)))
    pr.finish("publish", version=n)
    for k, v in files.items():
        print(f"  {k}: {pr.p(v)}")
