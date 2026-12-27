"""EDL: kiểm tra quyết định dựng, ánh xạ lời thoại sang timeline mới, sinh kịch bản."""
import re
from .core import *

ZMAX = 1.1


def words_of(pr):
    t = read(pr.p("temp/transcript.json"), {"words": []})
    return t["words"]


def seg_words(words, seg):
    """Từ thuộc đoạn khi TÂM của từ nằm trong [in, out)."""
    if seg.get("mute"):
        return []
    return [w for w in words if w["source"] == seg["source"] and seg["in"] <= (w["start"] + w["end"]) / 2 < seg["out"]]


def fixed(edl, w):
    """Sửa lỗi NHẬN DIỆN theo id từ; giữ nguyên transcript gốc."""
    return edl.get("asr_fixes", {}).get(w["id"], w["text"])


def title_text(t):
    return " ".join(x for x in (t.get("text"), t.get("accent"), t.get("sub")) if x)


def validate(pr, edl):
    """Trả (lỗi, cảnh báo). Có lỗi thì không được chuyển bước."""
    err, warn = [], []
    src = {s["id"]: s for s in read(pr.p("temp/sources.json"))["sources"]}
    words = words_of(pr)
    ids = {w["id"] for w in words}
    segs = edl.get("segments") or []
    if not segs:
        return ["edl.json không có segments"], warn
    seen, prev = set(), None

    def span(o, name, still_ok=True):
        s = src.get(o.get("source"))
        if not s:
            err.append(f"{name}: source '{o.get('source')}' không có trong sources.json"); return None
        a, b = o.get("in"), o.get("out")
        if not all(isinstance(x, (int, float)) for x in (a, b)) or a < 0 or b - a < 0.2:
            err.append(f"{name}: in/out không hợp lệ ({a}→{b})"); return None
        if s["kind"] == "video" and b > s["duration"] + 0.04:
            err.append(f"{name}: out {b}s vượt độ dài clip {s['duration']}s"); return None
        z = o.get("zoom", 1.0)
        if not 1.0 <= z <= ZMAX:
            err.append(f"{name}: zoom {z} ngoài khoảng 1.0–{ZMAX}")
        if o.get("fit", "crop") not in ("crop", "blur"):
            err.append(f"{name}: fit phải là crop hoặc blur")
        if o.get("push") and z <= 1:
            err.append(f"{name}: push cần zoom lớn hơn 1.0 (tối đa {ZMAX})")
        if o.get("transition") not in (None, "flash", "dip"):
            err.append(f"{name}: transition phải là flash hoặc dip")
        return s

    for i, g in enumerate(segs):
        n = f"đoạn {g.get('id', i)}"
        if not g.get("id") or g["id"] in seen:
            err.append(f"{n}: thiếu id hoặc trùng id")
        seen.add(g.get("id"))
        if not g.get("reason"):
            warn.append(f"{n}: chưa ghi lý do chọn (reason)")
        s = span(g, n)
        if not s:
            prev = None; continue
        if not g.get("mute"):
            for w in words:
                if w["source"] != g["source"]:
                    continue
                for side in ("in", "out"):
                    if w["start"] + 0.04 < g[side] < w["end"] - 0.04:
                        err.append(f"{n}: điểm {side}={g[side]} cắt giữa từ \"{w['text']}\" ({w['start']}–{w['end']})")
        for j, b in enumerate(g.get("broll", [])):
            bn = f"{n} b-roll {j}"
            if span(b, bn):
                if b.get("at", 0) < 0 or b.get("at", 0) + b["out"] - b["in"] > g["out"] - g["in"] + 0.04:
                    err.append(f"{bn}: tràn ra ngoài đoạn chính")
                head, tail = b.get("at", 0), g["out"] - g["in"] - b.get("at", 0) - (b["out"] - b["in"])
                for r, side in ((head, "trước"), (tail, "sau")):
                    if 0.02 < r < 0.4:
                        err.append(f"{bn}: cảnh chính chỉ lộ {r:.2f}s {side} b-roll nên sẽ nháy hình; phủ kín hoặc chừa ít nhất 0.4s")
        if prev and prev["source"] == g["source"] and not prev.get("mute") and not g.get("mute"):
            if g["in"] < prev["in"]:
                warn.append(f"ĐẢO THỨ TỰ: {n} (gốc {g['in']}s) đặt sau đoạn {prev['id']} (gốc {prev['in']}s) – đạo diễn cần xác nhận không sai ngữ cảnh")
            covered = any(b.get("at", 0) <= 0.05 for b in g.get("broll", []))
            if abs(prev.get("zoom", 1) - g.get("zoom", 1)) < 0.03 and not covered:
                warn.append(f"{n}: jump-cut cùng cỡ cảnh với đoạn {prev['id']}; nên đổi zoom hoặc phủ b-roll")
        prev = g
    used = [w for g in segs if g.get("source") in src for w in seg_words(words, g)]
    said = " ".join(fixed(edl, w) for w in used)
    for k in edl.get("asr_fixes", {}):
        if k not in ids:
            err.append(f"asr_fixes: không có từ id '{k}'")
    # chữ trên hình không được mang con số lạ (giá, diện tích, lợi nhuận...)
    st = pr.state
    known = numbers(said) | numbers(st["brief"]) | numbers(" ".join(st["facts"]))
    for t in edl.get("titles", []):
        if t.get("kind") not in ("hook", "point", "cta"):
            err.append("titles.kind phải là hook, point hoặc cta")
        if t.get("segment") not in seen:
            err.append(f"titles: segment '{t.get('segment')}' không tồn tại")
        if not t.get("text"):
            err.append("titles: thiếu text")
        odd = numbers(title_text(t)) - known
        if odd:
            err.append(f"Chữ trên hình \"{title_text(t)}\" có số không có trong lời nói, brief hay facts: {', '.join(sorted(odd))}")
    if not err:
        at = {l["id"]: l["start"] for l in layout(edl, st["fps"])[0]}
        end = layout(edl, st["fps"])[1] / st["fps"]
        sp = sorted((at[t["segment"]] + t.get("at", 0), min(end, at[t["segment"]] + t.get("at", 0) + t.get("duration", 3.0)), title_text(t)) for t in edl.get("titles", []))
        err += [f"Tiêu đề \"{n}\" chỉ hiện {b - a:.1f}s, cần tối thiểu 0.8s" for a, b, n in sp if b - a < 0.8]
        err += [f"Hai tiêu đề chồng thời gian: \"{x[2]}\" và \"{y[2]}\"" for x, y in zip(sp, sp[1:]) if y[0] < x[1] - 0.001]
        warn += [f"Tiêu đề \"{n}\" có {len(n.split())} từ trong {b - a:.1f}s, khó đọc kịp" for a, b, n in sp if len(n.split()) / (b - a) > 5]
    if not any(t.get("kind") == "hook" for t in edl.get("titles", [])):
        warn.append("Chưa có tiêu đề hook")
    if words and not used:
        err.append("Không đoạn nào chứa lời thoại dù footage có lời")
    return err, warn


def layout(edl, fps):
    """Số khung chính xác từng đoạn → mốc thời gian sau dựng."""
    f, out = 0, []
    for g in edl["segments"]:
        n = round((g["out"] - g["in"]) * fps)
        out.append(dict(id=g["id"], start_frame=f, frames=n, start=f / fps, end=(f + n) / fps))
        f += n
    return out, f


def timeline_words(edl, words, fps):
    lay, _ = layout(edl, fps)
    res = []
    for g, l in zip(edl["segments"], lay):
        for w in seg_words(words, g):
            a = max(l["start"], l["start"] + w["start"] - g["in"])
            b = min(l["end"], l["start"] + w["end"] - g["in"])
            res.append(dict(id=w["id"], seg=g["id"], text=fixed(edl, w), raw=w["text"], start=round(a, 3), end=round(max(b, a + 0.03), 3)))
    return res


def build_script(pr):
    """script_final.txt sinh từ TỪ NGỮ THẬT trong transcript nên không thể chứa lời bịa."""
    edl = read(pr.p("temp/edl.json"))
    if edl is None:
        raise VamError("Thiếu temp/edl.json (AI Kịch bản phải viết file này trước).")
    err, warn = validate(pr, edl)
    if err:
        raise VamError("EDL chưa đạt:\n- " + "\n- ".join(err))
    words, st = words_of(pr), pr.state
    lay, total = layout(edl, st["fps"])
    o = [f"KỊCH BẢN DỰNG – {pr.slug}", f"Thời lượng: {total / st['fps']:.1f}s | Phong cách: {st['style']}", ""]
    for g, l in zip(edl["segments"], lay):
        o.append(f"[{l['start']:.1f}–{l['end']:.1f}s] {g.get('role', '').upper()} ({g['id']}, gốc {g['source']} {g['in']}–{g['out']}s, zoom {g.get('zoom', 1.0)}{' đẩy chậm' if g.get('push') else ''}{', chuyển cảnh ' + g['transition'] if g.get('transition') else ''})")
        t = " ".join(fixed(edl, w) for w in seg_words(words, g))
        o.append(f"  LỜI: {t}" if t else "  (không lời)")
        for t in edl.get("titles", []):
            if t["segment"] == g["id"]:
                o.append(f"  CHỮ TRÊN HÌNH [{t['kind']}]: {title_text(t)}")
        for b in g.get("broll", []):
            o.append(f"  B-ROLL: {b['source']} {b['in']}–{b['out']}s, phủ từ giây {b.get('at', 0)} của đoạn")
        if g.get("reason"):
            o.append(f"  Lý do: {g['reason']}")
        o.append("")
    raw = {w["id"]: w["text"] for w in words}
    if edl.get("asr_fixes"):
        o += ["SỬA LỖI NHẬN DIỆN (không đổi lời nói):"] + [f"  {raw[k]} → {v}" for k, v in edl["asr_fixes"].items()] + [""]
    if edl.get("dropped"):
        o += ["ĐÃ BỎ:"] + [f"  {d}" for d in edl["dropped"]] + [""]
    if warn:
        o += ["CẦN ĐẠO DIỄN LƯU Ý:"] + [f"  {w}" for w in warn]
    pr.p("temp/script_final.txt").write_text("\n".join(o) + "\n", "utf-8")
    return total / st["fps"], warn


def content_key(pr):
    """Dấu vân tay NỘI DUNG đã duyệt: lời, thứ tự, chữ trên hình, cảnh b-roll, phong cách.
    Chỉnh kỹ thuật (zoom, focus, nhích vài phần mười giây) không làm mất duyệt."""
    edl = read(pr.p("temp/edl.json"))
    if not edl:
        return None
    words, k = words_of(pr), []
    for g in edl["segments"]:
        ws = [w["id"] for w in seg_words(words, g)]
        k.append([g["source"], ws or [g["in"], g["out"]], [b["source"] for b in g.get("broll", [])]])
    k += [[[t["kind"], t["segment"], title_text(t)] for t in edl.get("titles", [])], sorted(edl.get("asr_fixes", {}).items()), pr.state["style"]]
    return hashlib.sha256(json.dumps(k, ensure_ascii=False).encode()).hexdigest()
