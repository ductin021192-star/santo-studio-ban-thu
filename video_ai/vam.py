#!/usr/bin/env python3
"""VIDEO AI MANAGER – bộ lệnh chung cho Agent tổng và các AI chuyên môn. Xem: vam.py -h"""
import argparse, os, shutil, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
_py = HERE / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
if _py.exists() and Path(sys.prefix).resolve() != (HERE / ".venv").resolve():
    sys.exit(subprocess.run([str(_py), __file__, *sys.argv[1:]]).returncode)
os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")
sys.path.insert(0, str(HERE))
for s in (sys.stdout, sys.stderr):
    s.reconfigure(encoding="utf-8")
from lib.core import *


def cmd_check(a):
    ok = True
    def line(n, good, info="", need=True):
        nonlocal ok
        ok &= good or not need
        print(f"{'OK  ' if good else 'THIẾU' if need else 'không'} {n} {info}")
    for t in ("ffmpeg", "ffprobe"):
        line(t, bool(shutil.which(t)))
    if shutil.which("ffmpeg"):
        fl = run(["ffmpeg", "-hide_banner", "-filters"]).stdout
        miss = [x for x in ("ass", "sidechaincompress", "alimiter", "afftdn", "zscale", "tonemap", "ebur128", "blackdetect", "freezedetect", "zoompan") if f" {x} " not in fl]
        line("bộ lọc ffmpeg", not miss, f"thiếu {miss}" if miss else "")
    import importlib.util as iu
    for m in ("faster_whisper", "cv2", "PIL", "fontTools", "numpy"):
        line(f"python:{m}", iu.find_spec(m) is not None, "" if iu.find_spec(m) else "→ python video_ai/setup.py")
    name = os.environ.get("VAM_WHISPER_MODEL", "large-v3")
    try:
        from faster_whisper import download_model
        download_model(name, local_files_only=True); line(f"model whisper {name}", True)
    except Exception:
        line(f"model whisper {name}", False, "→ python video_ai/setup.py")
    for n, s in styles().items():
        line(f"font {n}", (RES / "fonts" / s["font_file"]).exists())
    print(f"Ổ đĩa trống: {shutil.disk_usage(ROOT).free / 1e9:.0f} GB")
    if not ok:
        raise VamError("Môi trường chưa đủ.")


def cmd_init(a):
    pr = Project(a.project)
    if pr.p("project.json").exists():
        raise VamError("Dự án đã tồn tại.")
    if a.style not in styles():
        raise VamError(f"Phong cách chưa có. Chọn: {', '.join(styles())}")
    for d in ("input", "assets", "temp", "output", "logs"):
        pr.p(d).mkdir(parents=True, exist_ok=True)
    write(pr.p("project.json"), dict(slug=a.project, created=now(), brief=a.brief, facts=a.fact or [], style=a.style, fps=a.fps,
                                     stages={}, approvals={}, notes=[], decisions=[], qc_rounds=0, qc_failed_videos=[]))
    for f in a.input or []:
        src = Path(f).expanduser()
        if not src.exists():
            raise VamError(f"Không thấy {src}")
        for x in ([src] if src.is_file() else sorted(p for p in src.iterdir() if p.is_file())):
            shutil.copy2(x, pr.p("input"))
    print(f"Đã tạo {pr.dir}. Bỏ footage vào input/, nhạc/SFX/logo vào assets/.")


def nxt(pr):
    for st in STAGES:
        for g, locked in GATES.items():
            if locked == st and not pr.approved(g):
                return f"CHỜ ĐẠO DIỄN duyệt cổng '{g}'" + (" (đọc temp/script_final.txt)" if g == "script" else f" (xem {pr.state.get('final', {}).get('file')})")
        v = pr.status(st)
        if v != "done":
            if st in ("cut", "audio", "graphics", "qc") and pr.state["qc_rounds"] >= MAX_ROUNDS:
                return f"DỪNG: đã {MAX_ROUNDS} vòng QC không đạt. Báo cáo đạo diễn."
            if st == "transcribe" and pr.status("footage") != "done":
                return "GIAO SONG SONG: transcribe → video-phien-am, footage → video-footage"
            return f"GIAO: {st} → {STAGES[st]['agent']} (đang '{v}')"
    return "HOÀN TẤT"


def cmd_status(a):
    if not a.project:
        for d in sorted(PROJECTS.glob("*/project.json")):
            print(f"{d.parent.name}: {nxt(Project(d.parent.name))}")
        return
    pr = Project(a.project); s = pr.state
    print(f"{pr.slug} | phong cách {s['style']} | vòng QC lỗi {s['qc_rounds']}/{MAX_ROUNDS}")
    for st in STAGES:
        r = s["stages"].get(st, {})
        print(f"  {st:10} {pr.status(st):8} {STAGES[st]['agent']:16} {r.get('error', '')[:140] or r.get('info', '')}")
    for g in GATES:
        print(f"  cổng {g}: {'ĐÃ DUYỆT' if pr.approved(g) else 'chưa duyệt'}")
    print("BƯỚC TIẾP:", nxt(pr))


def cmd_brief(a):
    """Toàn bộ bối cảnh chung mà một agent cần trước khi làm."""
    pr, st = Project(a.project), a.stage; s = pr.state
    print(f"DỰ ÁN {pr.slug} | thư mục {pr.dir}\nCÔNG ĐOẠN {st} ({pr.status(st)}) – {STAGES[st]['agent']}\nBRIEF: {s['brief']}")
    print("DỮ KIỆN ĐÃ XÁC NHẬN:", "; ".join(s["facts"]) or "(không có – không được tự thêm giá, pháp lý, chính sách, lợi nhuận)")
    print("PHONG CÁCH:", s["style"], "–", styles()[s["style"]]["mo_ta"], f"| fps {s['fps']}")
    for d in s["decisions"]:
        print(f"ĐẠO DIỄN [{d['kind']} {d['gate']}]: \"{d['quote']}\"")
    if (r := s["stages"].get(st, {})).get("error"):
        print("LỖI LẦN TRƯỚC:", r["error"])
    for n in s["notes"]:
        if n["to"] in (st, "all"):
            print(f"GHI CHÚ từ {n['frm']}: {n['text']}")
    for l in lines(PRIVATE / "lessons.jsonl"):
        if l["stage"] in (st, "all"):
            print("BÀI HỌC:", l["text"])
    if st == "audio":
        for k, v in ((read(pr.p("temp/silence_report.json")) or {}).get("noise") or {}).items():
            print(f"ĐỘ ỒN {k}: lời cao hơn nền {v['snr_db']} dB")
    if st == "publish":
        for e in lines(pr.p("logs/events.jsonl")):
            if e["kind"] == "qc_fail":
                print(f"QC TỪNG LỖI vòng {e['round']}:", "; ".join(f"{x}: {w}" for x, w in e["items"]))
        for c in (read(pr.p("temp/qc_report.json")) or {"checks": []})["checks"]:
            if c["ket_qua"] == "CANH_BAO":
                print(f"QC CẢNH BÁO: {c['muc']}: {c['chi_tiet']}")
    print("ĐẦU VÀO:", ", ".join(o for d in STAGES[st]["deps"] for o in STAGES[d]["out"]) or "input/")
    if STAGES[st]["extra"]:
        print("FILE BẠN VIẾT:", ", ".join(STAGES[st]["extra"]))
    print("FILE CÔNG CỤ TẠO:", ", ".join(STAGES[st]["out"]))
    if (ass := sorted(str(p.relative_to(pr.p("assets"))) for p in pr.p("assets").rglob("*") if p.is_file())):
        print("ASSETS:", ", ".join(ass))


def cmd_note(a):
    if a.to != "all" and a.to not in STAGES:
        raise VamError(f"--to phải là: all, {', '.join(STAGES)}")
    pr = Project(a.project)
    with pr.edit() as s:
        s["notes"].append(dict(at=now(), frm=a.frm, to=a.to, text=a.text))
    print("Đã chuyển.")


def decide(a, kind):
    pr = Project(a.project)
    st = {"script": "script", "final": "qc"}[a.gate]
    if kind == "duyet" and (pr.status(st) != "done" or (a.gate == "final" and not pr.state.get("final"))):
        raise VamError(f"Chưa có gì để duyệt: '{st}' đang '{pr.status(st)}'.")
    h = pr.gate_hash(a.gate)
    with pr.edit() as s:
        s["decisions"].append(dict(at=now(), kind=kind, gate=a.gate, quote=a.quote))
        if kind == "duyet":
            s["approvals"][a.gate] = dict(hash=h, at=now(), quote=a.quote)
            if a.gate == "script":
                s["qc_rounds"], s["qc_failed_videos"] = 0, []
        else:
            s["approvals"].pop(a.gate, None)
            if a.gate == "final":
                s["qc_rounds"], s["qc_failed_videos"] = 0, []
    pr.log(kind, gate=a.gate, quote=a.quote)
    print(f"Đã ghi '{kind}' cổng {a.gate}. BƯỚC TIẾP: {nxt(pr)}")


def cmd_set(a):
    pr = Project(a.project)
    if a.style and a.style not in styles():
        raise VamError(f"Phong cách chưa có. Chọn: {', '.join(styles())}")
    with pr.edit() as s:
        if a.style: s["style"] = a.style
        if a.brief: s["brief"] = a.brief
        s["facts"] += a.fact or []
    print("Đã cập nhật.", nxt(pr))


def cmd_unblock(a):
    pr = Project(a.project)
    with pr.edit() as s:
        s["qc_rounds"], s["qc_failed_videos"] = 0, []
        s["decisions"].append(dict(at=now(), kind="mo_khoa", gate="qc", quote=a.quote))
    print("Đã mở khóa thêm", MAX_ROUNDS, "vòng.")


def cmd_learn(a):
    append(PRIVATE / "lessons.jsonl", dict(at=now(), stage=a.stage, text=a.text, project=a.project))
    print("Đã lưu vào bộ nhớ chung.")


def cmd_run(a):
    from lib import media, graphics, qc, edl
    pr, st = Project(a.project), a.cmd
    def script(pr):
        pr.require("script")
        sec, warn = edl.build_script(pr)
        pr.finish("script", seconds=round(sec, 1), warnings=len(warn))
        for w in warn: print("CẢNH BÁO:", w)
    fn = {"ingest": media.ingest, "transcribe": media.transcribe, "footage": media.footage, "script": script, "cut": media.cut,
          "audio": media.audio, "graphics": graphics.render, "qc": qc.check, "publish": qc.publish}[st]
    try:
        if st in ("transcribe", "footage"): pr.require(st)
        fn(pr)
    except Exception as e:
        pr.log("error", stage=st, error=str(e)[-4000:])
        if pr.status(st) != "done" and st != "qc" and not str(e).startswith("Chưa thể"):
            pr.fail(st, str(e))
        print(f"[{STAGES[st]['agent']}] → Lỗi → {', '.join(STAGES[st]['out'])}", file=sys.stderr)
        raise


def cmd_frames(a):
    from lib.media import grab, sheet
    pr = Project(a.project); f = pr.p(a.file)
    if not f.is_file():
        raise VamError(f"Không thấy {a.file}")
    dst = pr.p("temp/xem.jpg"); dst.unlink(missing_ok=True)
    if not sheet([(f"{t:.2f}s", grab(f, t)) for t in a.at], dst, min(4, len(a.at)), 400):
        raise VamError("Không trích được khung nào ở các mốc này.")
    print("Mở bằng Read:", dst)


def cmd_verdict(a):
    from lib import qc
    items = []
    for i in a.issue or []:
        st, _, w = i.partition(":")
        if not w.strip(): raise VamError("--issue phải có dạng công_đoạn:mô_tả")
        items.append((st.strip(), w.strip()))
    qc.verdict(Project(a.project), a.result == "pass", a.seen, items)


def main():
    p = argparse.ArgumentParser(description=__doc__); sub = p.add_subparsers(dest="cmd", required=True)
    def c(n, f, h, proj=True):
        q = sub.add_parser(n, help=h); q.set_defaults(f=f)
        if proj: q.add_argument("project")
        return q
    c("check", cmd_check, "kiểm tra công cụ", False)
    q = c("init", cmd_init, "tạo dự án"); q.add_argument("--brief", required=True); q.add_argument("--style", default="gon-sang")
    q.add_argument("--fact", action="append", help="dữ kiện đạo diễn đã xác nhận"); q.add_argument("--fps", type=int, default=30, choices=(24, 25, 30, 60)); q.add_argument("--input", action="append")
    q = sub.add_parser("status", help="tiến độ và bước tiếp"); q.add_argument("project", nargs="?"); q.set_defaults(f=cmd_status)
    q = c("brief", cmd_brief, "bối cảnh cho một agent"); q.add_argument("stage", choices=STAGES)
    q = c("note", cmd_note, "agent nhắn agent"); q.add_argument("--frm", required=True); q.add_argument("--to", required=True); q.add_argument("text")
    for n, k in (("approve", "duyet"), ("reject", "yeu_cau_sua")):
        q = c(n, lambda a, k=k: decide(a, k), "CHỈ Agent tổng, CHỈ khi đạo diễn đã nói"); q.add_argument("gate", choices=GATES); q.add_argument("--quote", required=True, help="nguyên văn lời đạo diễn")
    q = c("set", cmd_set, "đổi brief/phong cách/dữ kiện"); q.add_argument("--style"); q.add_argument("--brief"); q.add_argument("--fact", action="append")
    q = c("unblock", cmd_unblock, "mở khóa sau 3 vòng QC, theo lời đạo diễn"); q.add_argument("--quote", required=True)
    q = c("learn", cmd_learn, "lưu bài học dùng cho mọi dự án"); q.add_argument("stage", choices=[*STAGES, "all"]); q.add_argument("text")
    for st in STAGES:
        c(st, cmd_run, f"chạy công đoạn {st}")
    q = c("frames", cmd_frames, "trích khung hình ra temp/xem.jpg để xem"); q.add_argument("file", help="ví dụ temp/step5_sub.mp4"); q.add_argument("--at", type=float, nargs="+", required=True)
    q = c("verdict", cmd_verdict, "phán quyết của AI Kiểm định"); q.add_argument("result", choices=("pass", "fail")); q.add_argument("--seen"); q.add_argument("--issue", action="append")
    a = p.parse_args()
    try:
        a.f(a)
    except VamError as e:
        sys.exit(f"LỖI: {e}")


if __name__ == "__main__":
    main()
