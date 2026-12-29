#!/usr/bin/env python3
"""Máy nghe: chấm giọng nói bằng claude-ears (chạy tại chỗ, không gửi file đi đâu).

  python3 video_ai/nghe.py <file> [<file 2> ...] [--json out.json] [--het] [--thu]

File đầu là bản gốc để so. --het: chấm mọi đoạn thay vì 24 đoạn mẫu. --thu: tự làm hỏng tiếng để xem điểm có phản ứng đúng không.
Cần claude-ears đã cài; đường dẫn đổi bằng biến CLAUDE_EARS_DIR. Xem README.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

EARS = Path(os.environ.get("CLAUDE_EARS_DIR", "/home/user/fahad-sajeem/claude-ears"))
PY = EARS / ".venv/bin/python"


def load(path, sr):
    import numpy as np
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "2", "-ar", str(sr), "-f", "f32le", "-"], capture_output=True)
    if r.returncode or not r.stdout:
        sys.exit(f"LỖI: không đọc được tiếng trong {path}: {r.stderr.decode()[:200]}")
    # tự lấy trung bình hai kênh: "-ac 1" với số thực làm tiếng to thêm 3 dB, báo méo oan
    return np.frombuffer(r.stdout, dtype=np.float32).reshape(-1, 2).mean(axis=1)


def to_level(x, regions, sr, db=-20.0):
    """Cùng độ lớn lời nói, để điểm không đổi chỉ vì bản to bản nhỏ."""
    import numpy as np
    s = np.concatenate([x[int(r["start"] * sr):int(r["end"] * sr)] for r in regions])
    return x * 10 ** (db / 20) / (np.sqrt(np.mean(s.astype("f8") ** 2)) + 1e-9)


def to_cpu(jit):
    """File UTMOS ghi cứng thiết bị cuda:0; đổi sang cpu trong bộ nhớ (cách OpenAI CLIP làm)."""
    import torch
    dev = torch.jit.trace(lambda: torch.ones([]).to(torch.device("cpu")), example_inputs=[])
    node = [n for n in dev.graph.findAllNodes("prim::Constant") if "Device" in repr(n)][-1]
    for m in jit.modules():
        try:
            graphs = [m.graph]
        except RuntimeError:  # module con không có forward
            graphs = []
        for g in graphs:
            for n in g.findAllNodes("prim::Constant"):
                if "value" in n.attributeNames() and n.kindOf("value") == "s" and n.s("value").startswith("cuda"):
                    n.copyAttributes(node)


def measure(x44, x16, regions, model, pieces, giong):
    import numpy as np
    from audio_ears import music, prosody, validate
    y = to_level(x16, regions, 16000).astype("f4")
    mos = [model.score(y[int(a * 16000):int(b * 16000)]) for a, b in pieces]
    f0 = np.asarray(prosody.track(y).f0, "f8") if giong else np.zeros(0)  # chậm, và lọc tiếng không đổi cao độ
    f0 = f0[np.isfinite(f0) & (f0 > 0)]
    st = 12 * np.log2(f0 / np.median(f0)) if len(f0) else None
    clicks = validate.clicks(x44, 44100)
    return dict(tu_nhien=round(float(np.average(mos, weights=[b - a for a, b in pieces])), 2),
                doan=[dict(start=a, end=b, mos=round(m, 2)) for (a, b), m in zip(pieces, mos)],
                loi_tren_nen_db=music.noise_level(x44, 44100, regions, [])["snr_db"],
                click=clicks, meo=len(validate.clipping(x44, 44100)), mat_tieng=validate.dropouts(x44, 44100, regions),
                tran_tan_hz=validate.bandwidth(x44, 44100, regions),
                cao_do_hz=round(float(np.median(f0))) if len(f0) else None,
                len_xuong_giong=round(float(np.percentile(st, 90) - np.percentile(st, 10)), 1) if len(f0) else None)


def main(argv):
    out = argv[argv.index("--json") + 1] if "--json" in argv else None
    files = [a for a in argv if not a.startswith("--") and a != out]
    if not files:
        sys.exit(__doc__)
    import numpy as np
    import torch
    torch.set_num_threads(max(1, (os.cpu_count() or 2) - 1))
    from audio_ears.naturalness import Utmos, chunks
    from audio_ears.vad import speech_regions
    data = {f: (load(f, 44100), load(f, 16000)) for f in files}
    base = data[files[0]]
    # đoạn lời lấy từ bản đầu và dùng chung, nếu không thì hai bản được chấm trên đoạn khác nhau
    regions = [dict(start=r.start, end=r.end) for r in speech_regions(to_level(base[1], [dict(start=0, end=len(base[1]) / 16000)], 16000).astype("f4"))]
    if not regions:
        sys.exit("LỖI: không thấy lời nói trong file đầu.")
    pieces = chunks(regions)
    if "--het" not in argv and len(pieces) > 24:  # lấy mẫu đều toàn bài cho nhanh; tiếng tách vẫn soát hết
        pieces = [pieces[int(i)] for i in np.linspace(0, len(pieces) - 1, 24)]
    if "--thu" in argv:
        n44, n16 = (np.random.default_rng(1).normal(0, 0.02, len(v)).astype("f4") for v in base)
        data["[thử] thêm ồn"] = (base[0] + n44, base[1] + n16)
        data["[thử] vỡ tiếng"] = tuple(np.clip(v * 8, -0.5, 0.5) for v in base)
    model = Utmos(log=lambda m: None)
    to_cpu(model.model)
    res = {k: measure(*v, regions, model, pieces, k == files[0]) for k, v in data.items()}
    print(f"{'file':34}{'tự nhiên/5':>11}{'lời>nền dB':>11}{'click':>6}{'méo':>5}{'mất tiếng':>10}{'cao độ':>8}{'lên xuống':>10}")
    for k, r in res.items():
        print(f"{Path(k).name[-32:]:34}{r['tu_nhien']:>11}{r['loi_tren_nen_db'] or '-':>11}{len(r['click']):>6}{r['meo']:>5}{len(r['mat_tieng']):>10}{r['cao_do_hz'] or '-':>8}{r['len_xuong_giong'] or '-':>10}")
    for k in files:
        print(f"{Path(k).name}: mốc nghi tách (dB so với giọng; phụ âm bật cũng có thể bị đếm) " + (", ".join(f"{c['start']:.2f}s {c['vs_voice_db']:+.0f}" for c in res[k]["click"]) or "không có"))
    first = res[files[0]]["doan"]
    for k in files[1:]:
        d = np.array([b["mos"] - a["mos"] for a, b in zip(first, res[k]["doan"])])
        se = d.std(ddof=1) / len(d) ** .5 if len(d) > 1 else float("nan")
        print(f"{Path(k).name}: điểm đổi {d.mean():+.2f} ± {1.96 * se:.2f} so với file đầu ({len(d)} đoạn, {int((d > 0).sum())} đoạn tăng)")
    for k in files:
        low = sorted(res[k]["doan"], key=lambda c: c["mos"])[:3]
        print(f"{Path(k).name}: đoạn thấp nhất " + ", ".join(f"{int(c['start'] // 60)}:{c['start'] % 60:04.1f} ({c['mos']})" for c in low))
    print("Mô hình học từ tiếng Anh: chỉ dùng để SO hai bản, không coi là điểm tuyệt đối cho giọng Việt.")
    if out:
        Path(out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    if not PY.exists():
        sys.exit(f"LỖI: chưa cài claude-ears ở {EARS}. Xem mục 'Máy nghe' trong video_ai/README.md.")
    if Path(sys.prefix).resolve() != (EARS / ".venv").resolve():
        os.environ["AUDIO_EARS_DEVICE"] = "cpu"
        sys.exit(subprocess.run([str(PY), __file__, *sys.argv[1:]]).returncode)
    main(sys.argv[1:])
