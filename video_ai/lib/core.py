"""Sổ trạng thái dùng chung: dự án, phụ thuộc công đoạn, cổng duyệt, giao việc."""
import contextlib, hashlib, json, os, re, subprocess, sys, time, unicodedata
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROJECTS = Path(os.environ.get("VAM_PROJECTS", ROOT / "projects"))
MEMORY = Path(os.environ.get("VAM_MEMORY", ROOT / "memory"))
PRIVATE = MEMORY / "rieng"
RES = ROOT / "resources"
W, H = 1080, 1920
MAX_ROUNDS = 3

# agent: ai chịu trách nhiệm; deps: công đoạn trước; extra: file kế hoạch riêng của agent
STAGES = {
    "ingest":     dict(agent="manager",          deps=[], extra=[], out=["temp/sources.json"]),
    "transcribe": dict(agent="video-phien-am",   deps=["ingest"], extra=[], out=["temp/transcript.json", "temp/silence_report.json"]),
    "footage":    dict(agent="video-footage",    deps=["ingest"], extra=["temp/footage_notes.json"], out=["temp/footage.json"]),
    "script":     dict(agent="video-kich-ban",   deps=["transcribe", "footage"], extra=["temp/edl.json"], out=["temp/script_final.txt"]),
    "cut":        dict(agent="video-dung-phim",  deps=["script"], extra=[], out=["temp/step3_cut.mp4", "temp/cut_map.json"]),
    "audio":      dict(agent="video-am-thanh",   deps=["cut"], extra=["temp/audio_plan.json"], out=["temp/step4_audio.mp4", "temp/audio_report.json"]),
    "graphics":   dict(agent="video-do-hoa",     deps=["audio"], extra=["temp/graphics_plan.json"], out=["temp/step5_sub.mp4", "temp/subtitle.ass", "temp/graphics_report.json"]),
    "qc":         dict(agent="video-kiem-dinh",  deps=["graphics"], extra=[], out=["temp/qc_report.json"]),
    "publish":    dict(agent="video-xuat-ban",   deps=["qc"], extra=["output/caption.txt", "output/kaizen_log.md"], out=["output/publish.json"]),
}
GATES = {"script": "cut", "final": "publish"}  # cổng -> công đoạn bị khóa


class VamError(Exception):
    pass


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read(p, default=None):
    p = Path(p)
    if not p.exists():
        return default
    try:
        return json.loads(p.read_text("utf-8"))
    except json.JSONDecodeError as e:
        raise VamError(f"{p.name} không phải JSON hợp lệ: {e}")


def write(p, data):
    p = Path(p); p.parent.mkdir(parents=True, exist_ok=True)
    t = p.with_name(p.name + ".tmp")
    t.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    os.replace(t, p)


def append(p, rec):
    p = Path(p); p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def lines(p):
    p = Path(p)
    return [json.loads(l) for l in p.read_text("utf-8").splitlines() if l.strip()] if p.exists() else []


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def norm(s):
    """Chuẩn hóa từ để so khớp: NFC, chữ thường, bỏ dấu câu, GIỮ dấu tiếng Việt."""
    return re.sub(r"[^\w%]+", "", unicodedata.normalize("NFC", s).lower())


def numbers(s):
    return {re.sub(r"\D", "", x) for x in re.findall(r"\d[\d.,]*", s)}


class Project:
    def __init__(self, slug):
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,60}", slug):
            raise VamError("Tên dự án chỉ gồm a-z, 0-9 và dấu gạch ngang.")
        self.slug, self.dir = slug, PROJECTS / slug

    def p(self, rel):
        return self.dir / rel

    @property
    def state(self):
        s = read(self.p("project.json"))
        if s is None:
            raise VamError(f"Chưa có dự án '{self.slug}'. Tạo: vam.py init {self.slug} --brief ...")
        return s

    @contextlib.contextmanager
    def edit(self):
        """Khóa sổ khi ghi vì các agent có thể chạy song song."""
        lock, t0 = self.p("project.lock"), time.time()
        while True:
            try:
                os.close(os.open(lock, os.O_CREAT | os.O_EXCL)); break
            except FileExistsError:
                if time.time() - t0 > 15:
                    raise VamError(f"Sổ dự án đang bị khóa: {lock}. Nếu không còn lệnh nào chạy thì xóa file này.")
                time.sleep(0.05)
        try:
            s = self.state
            yield s
            write(self.p("project.json"), s)
        finally:
            lock.unlink()

    def log(self, kind, **kw):
        append(self.p("logs/events.jsonl"), dict(at=now(), kind=kind, **kw))

    def digest(self, rels):
        h = hashlib.sha256()
        for r in rels:
            f = self.p(r)
            h.update(f"{r}:{sha(f) if f.exists() else '-'}\n".encode())
        return h.hexdigest()

    def in_hash(self, st):
        d = STAGES[st]
        rels = [o for x in d["deps"] for o in STAGES[x]["out"]] + d["extra"]
        if st == "graphics":
            rels.append("temp/cut_map.json")
        if st == "cut":
            rels.append("temp/edl.json")
        s = self.state
        # brief đổi thì kịch bản phải xem lại; phong cách đổi thì chỉ làm lại đồ họa
        salt = {"script": json.dumps([s["brief"], s["facts"]], ensure_ascii=False), "graphics": s["style"],
                "cut": str(s["fps"]), "ingest": json.dumps(sorted((f.name, f.stat().st_size)
                                                      for f in self.p("input").iterdir() if f.is_file()))}.get(st, "")
        return hashlib.sha256((self.digest(rels) + salt).encode()).hexdigest()

    def status(self, st, _memo=None):
        """missing | stale | failed | done. Lỗi thời lan xuống các công đoạn sau."""
        memo = {} if _memo is None else _memo
        if st in memo:
            return memo[st]
        r = self.state["stages"].get(st)
        if not r:
            v = "missing"
        elif r["status"] == "failed":
            v = "failed" if r.get("in") == self.in_hash(st) else "stale"
        elif any(self.status(d, memo) != "done" for d in STAGES[st]["deps"]) or r["in"] != self.in_hash(st) \
                or r["out"] != self.digest(STAGES[st]["out"]):
            v = "stale"
        else:
            v = "done"
        memo[st] = v
        return v

    def gate_hash(self, gate):
        if gate == "script":
            from .edl import content_key
            return content_key(self)
        f = self.state.get("final")
        return self.digest([f["file"]]) if f else None

    def approved(self, gate):
        a = self.state["approvals"].get(gate)
        return bool(a and a["hash"] == self.gate_hash(gate))

    def require(self, st):
        """Chặn chạy nhảy bước, chạy khi chưa duyệt, hoặc quá số vòng sửa."""
        for d in STAGES[st]["deps"]:
            v = self.status(d)
            if v != "done":
                raise VamError(f"Chưa thể chạy '{st}': công đoạn '{d}' đang '{v}'.")
        for g, locked in GATES.items():
            if locked == st and not self.approved(g):
                raise VamError(f"Chưa thể chạy '{st}': cổng duyệt '{g}' chưa được đạo diễn duyệt (hoặc nội dung đã đổi sau khi duyệt).")
        if st in ("cut", "audio", "graphics", "qc") and self.state["qc_rounds"] >= MAX_ROUNDS:
            raise VamError(f"Đã sửa {MAX_ROUNDS} vòng mà chưa đạt QC. Dừng lại, báo cáo đạo diễn; chỉ chạy tiếp sau `vam.py unblock`.")

    def finish(self, st, **info):
        miss = [o for o in STAGES[st]["out"] if not self.p(o).exists() or self.p(o).stat().st_size == 0]
        if miss:
            raise VamError(f"'{st}' chưa có sản phẩm thật: thiếu {', '.join(miss)}")
        rec = dict(status="done", at=now(), out=self.digest(STAGES[st]["out"]), info=info)
        rec["in"] = self.in_hash(st)
        with self.edit() as s:
            s["stages"][st] = rec
        self.log("done", stage=st, **info)
        print(f"[{STAGES[st]['agent']}] → Xong → {', '.join(STAGES[st]['out'])}")

    def fail(self, st, err):
        with self.edit() as s:
            s["stages"][st] = {"status": "failed", "at": now(), "error": err[-1500:], "in": self.in_hash(st)}
        self.log("failed", stage=st, error=err[-4000:])


def run(cmd, cwd=None, log=None):
    """Chạy lệnh, ghi log nguyên văn; lỗi thì đưa ra thông báo thật."""
    cmd = [str(c) for c in cmd]
    t = time.time()
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
    if log:
        append(log, dict(at=now(), sec=round(time.time() - t, 1), rc=r.returncode, cmd=cmd, err=r.stderr[-1500:]))
    if r.returncode:
        raise VamError(f"Lệnh lỗi (mã {r.returncode}): {' '.join(cmd)[:900]}\n{r.stderr[-1500:]}")
    return r


def styles():
    s = read(MEMORY / "styles.json", {})
    s.update(read(PRIVATE / "styles.json", {}))
    return s


def glossary():
    g = read(MEMORY / "glossary.json", {"terms": []})["terms"]
    return g + read(PRIVATE / "glossary.json", {"terms": []})["terms"]
