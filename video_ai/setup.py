"""Cài môi trường: python video_ai/setup.py [--no-model]"""
import os, shutil, subprocess, sys, venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
V = ROOT / ".venv"
PY = V / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
for t in ("ffmpeg", "ffprobe"):
    if not shutil.which(t):
        sys.exit(f"THIẾU {t}: cài FFmpeg và thêm vào PATH rồi chạy lại.")
if not PY.exists():
    venv.create(V, with_pip=True)
subprocess.run([PY, "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r", ROOT / "requirements.txt"], check=True)
if "--no-model" not in sys.argv:
    m = os.environ.get("VAM_WHISPER_MODEL", "large-v3")
    subprocess.run([PY, "-c", f"from faster_whisper import download_model; download_model({m!r})"], check=True)
print("Đã cài xong. Kiểm tra: python video_ai/vam.py check")
