"""Kiểm thử nhanh (~20s), không cần Whisper: python video_ai/tests/test_core.py"""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
PY = HERE / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
if PY.exists() and Path(sys.prefix).resolve() != (HERE / ".venv").resolve():
    sys.exit(subprocess.run([str(PY), __file__, *sys.argv[1:]]).returncode)
TMP = tempfile.TemporaryDirectory()
os.environ["VAM_PROJECTS"], os.environ["VAM_MEMORY"] = TMP.name + "/p", str(HERE / "memory")
sys.path.insert(0, str(HERE))
from lib import core, edl, media, graphics
from lib.core import Project, VamError, write, read


def vam(*a):
    return subprocess.run([sys.executable, str(HERE / "vam.py"), *map(str, a)], capture_output=True, text=True, encoding="utf-8")


def ff(*a):
    subprocess.run(["ffmpeg", "-y", "-v", "error", *map(str, a)], check=True)


class T(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = Path(TMP.name) / "raw"; raw.mkdir()
        # đỏ 25fps có tiếng; xanh dương 60fps không tiếng
        ff("-f", "lavfi", "-i", "color=red:s=1280x720:r=25:d=6", "-f", "lavfi", "-i", "sine=f=300:d=6", "-shortest", raw / "a.mp4")
        ff("-f", "lavfi", "-i", "color=blue:s=720x1280:r=60:d=3", raw / "b.mp4")
        assert vam("init", "t", "--brief", "thử 3 điều", "--input", raw).returncode == 0
        assert vam("ingest", "t").returncode == 0
        cls.pr = pr = Project("t")
        w = lambda i, t, a, b: dict(id=f"S1:{i:04d}", source="S1", text=t, start=a, end=b, p=0.9)
        write(pr.p("temp/transcript.json"), dict(words=[w(0, "kiểm", 0.5, 0.8), w(1, "tra", 0.8, 1.2), w(2, "pháp", 2.0, 2.4), w(3, "lí", 2.4, 2.8), w(4, "nhé", 4.0, 4.5)]))
        write(pr.p("temp/silence_report.json"), {}); pr.finish("transcribe")
        write(pr.p("temp/footage.json"), {"clips": []}); pr.finish("footage")

    def plan(self, **k):
        d = dict(segments=[dict(id="A", source="S1", **{"in": 0.4, "out": 1.4}, reason="x"),
                           dict(id="B", source="S1", **{"in": 1.9, "out": 3.0}, zoom=1.08, reason="x", transition="flash", broll=[dict(source="S2", **{"in": 0.2, "out": 0.5}, at=0.4)]) ],
                 titles=[dict(kind="hook", segment="A", duration=0.9, text="Kiểm tra", accent="3 điều")], asr_fixes={"S1:0003": "lý"})
        d.update(k); write(self.pr.p("temp/edl.json"), d); return d

    def test_edl_chan_loi(self):
        seg = lambda **k: [dict(dict(id="A", source="S1", reason="x", **{"in": 0.4, "out": 1.4}), **k)]
        for bad, msg in ((dict(segments=seg(out=1.0)), "cắt giữa từ"), (dict(segments=seg(out=99)), "vượt độ dài"), (dict(segments=seg(zoom=1.5)), "zoom"),
                         (dict(segments=seg(push=True)), "push"), (dict(segments=seg(broll=[dict(source="S2", **{"in": 0, "out": 0.9})])), "nháy hình"), (dict(segments=seg(transition="xoay")), "transition"),
                         (dict(titles=[dict(kind="hook", segment="A", text="Chỉ 2,5 tỷ")]), "số không có"), (dict(titles=[dict(kind="hook", segment="A", duration=0.3, text="a")]), "tối thiểu")):
            err, _ = edl.validate(self.pr, self.plan(**bad))
            self.assertTrue(any(msg in e for e in err), (msg, err))
        d = self.plan(); d["segments"].reverse()
        d["titles"][0]["segment"] = "B"
        self.assertTrue(any("ĐẢO THỨ TỰ" in w for w in edl.validate(self.pr, d)[1]))

    def test_quy_trinh_va_cong_duyet(self):
        pr = self.pr
        self.plan(); self.assertEqual(vam("script", "t").returncode, 0)
        self.assertIn("pháp lý", pr.p("temp/script_final.txt").read_text("utf-8"))
        r = vam("cut", "t"); self.assertNotEqual(r.returncode, 0); self.assertIn("chưa được đạo diễn duyệt", r.stderr)
        self.assertEqual(vam("approve", "t", "script", "--quote", "duyệt").returncode, 0)
        r = vam("cut", "t"); self.assertEqual(r.returncode, 0, r.stderr)
        # b-roll đúng TỪNG KHUNG: đoạn B bắt đầu khung 30, b-roll từ khung 42 tới 50
        f = pr.p("temp/step3_cut.mp4")
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(f), "-vf", "scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
        blue = [i for i in range(len(raw) // 3) if raw[3 * i + 2] > raw[3 * i]]
        self.assertEqual(len(raw) // 3, 63); self.assertEqual(blue, list(range(42, 51)))
        self.assertEqual(pr.status("cut"), "done")
        # chuyển cảnh không được đổi định dạng màu giữa chừng
        fr = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "frame=pix_fmt", "-of", "csv=p=0", str(f)], capture_output=True, text=True).stdout.split()
        self.assertEqual({x.strip(",") for x in fr}, {"yuv420p"})
        # chỉnh kỹ thuật giữ duyệt; đổi nội dung mất duyệt
        d = self.plan(); d["segments"][1]["zoom"] = 1.05; write(pr.p("temp/edl.json"), d)
        self.assertTrue(pr.approved("script")); self.assertEqual(pr.status("cut"), "stale")
        d["titles"][0]["text"] = "Chữ khác"; write(pr.p("temp/edl.json"), d)
        self.assertFalse(pr.approved("script"))

    def test_hdr_dung_do_sang(self):
        """Xám 50% và trắng SDR mã hóa HLG chuẩn BT.2100 phải về đúng mức sau khi chuyển SDR."""
        import numpy as np
        def hlg(v):
            e = (203 * v ** 2.4 / 1000) ** (1 / 1.2)
            return (3 * e) ** .5 if e <= 1 / 12 else .17883277 * np.log(12 * e - .28466892) + .55991073
        Y = np.repeat(np.array([round(64 + 876 * hlg(v)) for v in (0.5, 0.75, 1.0, 0.2)], "<u2"), 540)[None].repeat(1920, 0)
        yuv = Path(TMP.name) / "h.yuv"; yuv.write_bytes(Y.tobytes() + np.full((960, 1080 * 2), 512, "<u2").tobytes())
        vf = "setparams=color_primaries=bt2020:color_trc=arib-std-b67:colorspace=bt2020nc:range=tv," + media.picture(dict(hdr=True), dict(fit="blur"), 1, 30, (.5, .5)).split(",fps=")[0]
        r = subprocess.run(["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "yuv420p10le", "-s", "2160x1920", "-i", str(yuv), "-vf", vf, "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True)
        o = np.frombuffer(r.stdout, np.uint8).reshape(1920, 2160)[960, 270::540]
        for got, want, tol in zip(o, (128, 191, 255, 51), (4, 4, 20, 4)):
            self.assertAlmostEqual(int(got), want, delta=tol)

    def test_cau_bia(self):
        ws = [dict(id=str(i), text=t, start=i, end=i + 1) for i, t in enumerate("Hãy subscribe cho kênh Ghiền Mì Gõ nhé".split())]
        self.assertEqual(len(media.ghosts(ws)), 2)
        self.assertEqual(media.ghosts(ws[:1] + ws[7:]), [])

    def test_snap(self):
        sil = [dict(start=3.6, end=5.2)]
        r = media.snap([("hộ", 3.3, 3.5, 1), ("Nhiều", 4.9, 5.4, 1)], sil)
        self.assertEqual((r[0][2], r[1][1]), (3.6, 5.16))

    def test_phu_de(self):
        st = core.styles()["cong-nghe"]; f = graphics.font(st, 62)
        t = "Thứ ba là chi phí hàng tháng sau khi nhận nhà".split()
        ws = [dict(id=str(i), seg="A", text=x, start=i * .2, end=i * .2 + .2) for i, x in enumerate(t)]
        c = [" ".join(w["text"] for w in x) for x in graphics.chunks(ws, f, 6, [["hàng", "tháng"], ["chi", "phí"], ["nhận", "nhà"]])]
        self.assertEqual(" ".join(c), " ".join(t))
        self.assertTrue(all(any(k in x for x in c) for k in ("chi phí", "hàng tháng", "nhận nhà")), c)
        for mw in (4, 5, 6):  # giảm số từ mỗi dòng cũng không được xé thuật ngữ
            x = "Nếu chưa hiểu rõ hợp đồng thì đừng vội ký pháp lý".split()
            c = [" ".join(w["text"] for w in y) for y in graphics.chunks([dict(id=str(i), seg="A", text=t, start=i * .2, end=i * .2 + .2) for i, t in enumerate(x)], f, mw, [["hợp", "đồng"], ["pháp", "lý"]])]
            self.assertTrue(all(any(k in y for y in c) for k in ("hợp đồng", "pháp lý")), c)
        self.assertFalse(any(l.endswith("bình") for l in graphics.wrap("Để lại bình luận nhé".split(), graphics.font(st, 92), 700, [["bình", "luận"]])))
        self.assertNotIn("lý?", graphics.wrap("Quên mất pháp lý?".split(), graphics.font(st, 92), 880))

    def test_so_vong_qc(self):
        with self.pr.edit() as s: s["qc_rounds"] = 3
        try:
            with self.assertRaises(VamError): self.pr.require("audio" if self.pr.status("cut") == "done" else "cut")
        finally:
            with self.pr.edit() as s: s["qc_rounds"] = 0


if __name__ == "__main__":
    unittest.main(verbosity=1)
