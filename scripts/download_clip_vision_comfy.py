# -*- coding: utf-8 -*-
"""下载 ComfyUI 标准格式的 clip_vision_h.safetensors (HF transformers 格式)

源: Comfy-Org/Wan_2.1_ComfyUI_repackaged (modelScope 国内源, ~30MB/s)
目的: 替换 Kijai open-clip 格式(ComfyUI CLIPVisionLoader 不认)
目标: F:/ComfyUI/models/clip_vision/clip_vision_h.safetensors
      旧文件备份为 clip_vision_h_kijai_openclip.safetensors.bak
"""
import os
import shutil
import time
import urllib.request

URL = ("https://modelscope.cn/models/Comfy-Org/Wan_2.1_ComfyUI_repackaged/"
       "resolve/master/split_files/clip_vision/clip_vision_h.safetensors")
TARGET = r"F:/ComfyUI/models/clip_vision/clip_vision_h.safetensors"
BAK = r"F:/ComfyUI/models/clip_vision/clip_vision_h_kijai_openclip.safetensors.bak"
PART = TARGET + ".part"
CHUNK = 4 * 1024 * 1024  # 4MB/块


def total_size() -> int:
    # modelScope CDN 对 HEAD 不返回 Content-Length, 用 Range GET 解析 Content-Range
    req = urllib.request.Request(URL, headers={"Range": "bytes=0-0"})
    resp = urllib.request.urlopen(req, timeout=30)
    cr = resp.headers.get("Content-Range", "")
    resp.read()
    return int(cr.split("/")[-1])


def main() -> None:
    # 备份旧文件(只备份一次, 已存在则跳过)
    if os.path.exists(TARGET) and not os.path.exists(BAK):
        print("备份旧文件 ->", BAK)
        shutil.move(TARGET, BAK)

    size = total_size()
    print("文件大小:", size / 1e9, "GB")

    # 断点续传
    pos = os.path.getsize(PART) if os.path.exists(PART) else 0
    if pos >= size:
        print("part 已完整, 直接改名")
        os.replace(PART, TARGET)
        return
    if pos > 0:
        print("续传, 从", pos, "开始")

    t0 = time.time()
    mode = "ab" if pos > 0 else "wb"
    with open(PART, mode) as f:
        while pos < size:
            req = urllib.request.Request(URL, headers={"Range": f"bytes={pos}-"})
            data = b""
            try:
                resp = urllib.request.urlopen(req, timeout=60)
                while True:
                    b = resp.read(CHUNK)
                    if not b:
                        break
                    data += b
            except Exception as e:
                print("中断:", e, "本轮拉了", len(data) / 1e6, "MB, 3s 后重试")
                time.sleep(3)
                if not data:
                    continue
            f.write(data)
            pos += len(data)
            el = time.time() - t0
            spd = len(data) / el / 1e6 if el > 0 else 0
            print(f"  {pos / 1e9:.3f}/{size / 1e9:.3f} GB "
                  f"({pos * 100 // size}%)  {spd:.1f}MB/s  "
                  f"ETA {(size - pos) / 1e6 / max(spd, 0.1):.0f}s", flush=True)

    os.replace(PART, TARGET)
    got = os.path.getsize(TARGET)
    print("完成:", got, "bytes", "OK" if got == size else "!! 大小不符")


if __name__ == "__main__":
    main()
