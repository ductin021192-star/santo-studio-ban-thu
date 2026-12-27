"""Tạo footage THỬ (giọng tổng hợp, hình vẽ) có lỗi cố ý. Dùng: make_footage.py <giọng piper .onnx> <thư mục ra>"""
import subprocess, sys, wave
from pathlib import Path
from piper import PiperVoice

voice, out = PiperVoice.load(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
# câu có vấp, lặp ý, lan man và khoảng chết
P = [("Xin chào mọi người, hôm nay mình chia sẻ một chút về việc mua căn hộ.", 1.6),
     ("Nhiều người mua nhà chỉ nhìn giá bán mà quên mất pháp lý.", 1.2),
     ("Trước khi đặt cọc, trước khi đặt cọc, bạn cần kiểm tra ba thứ.", 0.7),
     ("Thứ nhất là pháp lý của dự án.", 0.6), ("Thứ hai là năng lực của chủ đầu tư.", 0.6),
     ("Thứ ba là chi phí hàng tháng sau khi nhận nhà.", 1.8),
     ("À, hôm qua mình đi ăn phở cũng khá ngon.", 1.0),
     ("Nếu chưa hiểu rõ hợp đồng thì đừng vội ký.", 0.8),
     ("Bạn đang vướng ở bước nào, hãy để lại bình luận nhé.", 1.0)]
f = out / "_v.wav"
with wave.open(str(f), "wb") as w:
    first = True
    for t, gap in P:
        for c in voice.synthesize(t):
            if first:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(c.sample_rate); first = False
            w.writeframes(c.audio_int16_bytes)
        w.writeframes(b"\0\0" * int(w.getframerate() * gap))
with wave.open(str(f)) as w:
    D = f"{w.getnframes() / w.getframerate():.2f}"  # nguồn lavfi vô hạn nên phải đặt thời lượng
R = lambda *a: subprocess.run(["ffmpeg", "-y", "-v", "error", *a], check=True)
# A-roll ngang 4K 25fps + tiếng ồn hồng; b-roll dọc bị xoay bằng metadata, 60fps, không tiếng; ảnh
R("-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=25", "-i", f, "-f", "lavfi", "-i", "anoisesrc=c=pink:a=0.012:r=48000", "-filter_complex",
  "[0:v]hue=s=0.35,drawbox=x=860:y=0:w=200:h=1080:c=white@0.25:t=fill[v];[1:a]aresample=48000,volume=0.5[a];[a][2:a]amix=duration=first:normalize=0[o]",
  "-map", "[v]", "-map", "[o]", "-t", D, "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", out / "a_noi_chuyen.mp4")
R("-f", "lavfi", "-i", "mandelbrot=s=1920x1080:r=60", "-t", "8", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", out / "_b.mp4")
R("-display_rotation", "90", "-i", out / "_b.mp4", "-c", "copy", out / "b_canh.mov")
R("-f", "lavfi", "-i", "gradients=s=2400x1600:c0=0x16324f:c1=0xd9a05b:duration=1:r=1", "-frames:v", "1", out / "c_anh.jpg")
f.unlink(); (out / "_b.mp4").unlink()
