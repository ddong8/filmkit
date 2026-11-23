"""多角色镜头说话人空间掩码生成器 (InfiniteTalk-Multi 精准隔离说话人):

解决多人同框镜头下 InfiniteTalk-Single 默认把单条人声驱动到画面里所有人脸上
（「一人说话，全场跟着同口型张嘴」）的问题。

核心机制 (对齐 ComfyUI-WanVideoWrapper/multitalk/multitalk.py 源码):
1) 利用 Gemini Vision 检测首帧中所有可见人物 (head + upper body) 并识别当前台词说话人。
2) 若画面仅 1 人：保持 InfiniteTalk-Single 高速直出，不增加额外开销。
3) 若画面 >= 2 人且识别出说话人与其他静默人物：
   - 精确对齐 ImageResizeKJv2(keep_proportion="crop", crop_position="center") 的居中裁切坐标，
     零额外依赖生成 3 张二进制掩码 PNG：[speaker_mask, others_mask, bg_mask]。
   - 生成与对白等长的 16kHz 纯静音 WAV 作为 audio_2（纯零音频在 loudness_norm 中
     触发 abs(-inf)>100 原样返回零，不引入噪声底）。
   - 由 ComfyUI 将 [speaker, others, bg] 叠成 [3, H, W] 的 ref_target_masks 喂给
     InfiniteTalk-Multi，实现「只有说话人张嘴，其他人自然闭嘴听讲」。
"""
from __future__ import annotations

import base64
import json
import mimetypes
import re
import struct
import wave
import zlib
from pathlib import Path
from typing import Any


def read_image_size(path: Path) -> tuple[int, int]:
    """零依赖读取 PNG / JPEG / WebP 图像宽高 (width, height)。"""
    raw = Path(path).read_bytes()
    # PNG: signature (8) + IHDR len (4) + 'IHDR' (4) + width (4) + height (4)
    if len(raw) >= 24 and raw[:8] == b"\x89PNG\r\n\x1a\n" and raw[12:16] == b"IHDR":
        return struct.unpack(">II", raw[16:24])
    # JPEG: scan SOF0/SOF1/SOF2 markers
    if len(raw) >= 4 and raw[:2] == b"\xff\xd8":
        i = 2
        n = len(raw)
        while i + 4 < n:
            if raw[i] != 0xFF:
                i += 1
                continue
            while i < n and raw[i] == 0xFF:
                i += 1
            if i >= n:
                break
            marker = raw[i]
            i += 1
            if marker in (0xD8, 0xD9, 0x01) or 0xD0 <= marker <= 0xD7:
                continue
            if i + 2 > n:
                break
            seg_len = struct.unpack(">H", raw[i : i + 2])[0]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                if i + 7 <= n:
                    h, w = struct.unpack(">HH", raw[i + 3 : i + 7])
                    return w, h
                break
            i += max(2, seg_len)
    # WebP VP8X / VP8 / VP8L
    if len(raw) >= 30 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        chunk = raw[12:16]
        if chunk == b"VP8X":
            w = 1 + int.from_bytes(raw[24:27], "little")
            h = 1 + int.from_bytes(raw[27:30], "little")
            return w, h
        if chunk == b"VP8 " and len(raw) >= 30:
            w, h = struct.unpack("<HH", raw[26:30])
            return w & 0x3FFF, h & 0x3FFF
        if chunk == b"VP8L" and len(raw) >= 25:
            bits = struct.unpack("<I", raw[21:25])[0]
            return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    raise ValueError(f"无法解析图像尺寸: {path}")


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def write_binary_mask_png(width: int, height: int, grid: bytearray, out_path: Path) -> Path:
    """将 0/255 灰度缓冲 (len == width*height) 编码为标准 8-bit 灰度 PNG（ComfyUI LoadImage 自动扩为 RGB）。"""
    if len(grid) != width * height:
        raise ValueError(f"mask buffer size mismatch: {len(grid)} != {width}*{height}")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    raw_rows = bytearray()
    row_bytes = memoryview(grid)
    for y in range(height):
        raw_rows.append(0)  # PNG filter type 0 (None)
        start = y * width
        raw_rows.extend(row_bytes[start : start + width])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)  # 8-bit grayscale
    idat = zlib.compress(bytes(raw_rows), level=6)
    png = b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")
    out_path.write_bytes(png)
    return out_path


def _paint_rect(grid: bytearray, width: int, height: int, rect: tuple[int, int, int, int], val: int) -> None:
    x0, y0, x1, y1 = rect
    x0 = max(0, min(width, int(x0)))
    x1 = max(0, min(width, int(x1)))
    y0 = max(0, min(height, int(y0)))
    y1 = max(0, min(height, int(y1)))
    if x1 <= x0 or y1 <= y0:
        return
    span = bytes([val]) * (x1 - x0)
    for y in range(y0, y1):
        off = y * width + x0
        grid[off : off + (x1 - x0)] = span


def map_box_to_center_crop(
    box_2d: list[float] | tuple[float, float, float, float],
    orig_w: int,
    orig_h: int,
    target_w: int,
    target_h: int,
    *,
    pad_ratio: float = 0.06,
) -> tuple[int, int, int, int] | None:
    """将原图 0..1000 归一化框 [ymin, xmin, ymax, xmax] 精确映射到 center-crop + resize 后的目标像素坐标。

    与 ComfyUI ImageResizeKJv2(keep_proportion="crop", crop_position="center") 数学完全一致。
    """
    ymin, xmin, ymax, xmax = [float(v) for v in box_2d]
    # 转为原图像素
    ox0 = (xmin / 1000.0) * orig_w
    oy0 = (ymin / 1000.0) * orig_h
    ox1 = (xmax / 1000.0) * orig_w
    oy1 = (ymax / 1000.0) * orig_h
    if ox1 <= ox0 or oy1 <= oy0:
        return None

    # 计算原图上的 center-crop 窗口
    target_ratio = target_w / float(target_h)
    orig_ratio = orig_w / float(orig_h)
    if orig_ratio > target_ratio:
        crop_h = float(orig_h)
        crop_w = crop_h * target_ratio
    else:
        crop_w = float(orig_w)
        crop_h = crop_w / target_ratio
    crop_x0 = (orig_w - crop_w) / 2.0
    crop_y0 = (orig_h - crop_h) / 2.0

    # 映射到目标分辨率
    sx = target_w / crop_w
    sy = target_h / crop_h
    tx0 = (ox0 - crop_x0) * sx
    ty0 = (oy0 - crop_y0) * sy
    tx1 = (ox1 - crop_x0) * sx
    ty1 = (oy1 - crop_y0) * sy

    # 适度向外留边，避免角色说话微幅转头时移出音频注意力桶
    bw = tx1 - tx0
    bh = ty1 - ty0
    tx0 -= bw * pad_ratio
    tx1 += bw * pad_ratio
    ty0 -= bh * pad_ratio
    ty1 += bh * pad_ratio

    x0 = max(0, min(target_w, int(round(tx0))))
    y0 = max(0, min(target_h, int(round(ty0))))
    x1 = max(0, min(target_w, int(round(tx1))))
    y1 = max(0, min(target_h, int(round(ty1))))
    if (x1 - x0) < 8 or (y1 - y0) < 8:
        return None
    return (x0, y0, x1, y1)


def generate_silence_wav(duration_sec: float, out_path: Path, sample_rate: int = 16000) -> Path:
    """生成纯零静音 16kHz 16-bit 单声道 WAV，供 InfiniteTalk-Multi audio_2 静音非说话人。"""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    n_samples = max(sample_rate, int(round(max(0.5, float(duration_sec)) * sample_rate)))
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * n_samples)
    return out_path


def _parse_json_response(text: str) -> dict[str, Any]:
    raw = (text or "").strip()
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", raw, re.S)
    if m:
        raw = m.group(1)
    else:
        s, e = raw.find("{"), raw.rfind("}")
        if s >= 0 and e > s:
            raw = raw[s : e + 1]
    return json.loads(raw)


def detect_persons_and_speaker(
    image_path: Path,
    speaker_name: str = "",
    speaker_look: str = "",
    *,
    api_key: str | None = None,
    timeout: int = 45,
) -> dict[str, Any]:
    """调用 Gemini Vision 识别画面内全部人物的 2D 框，并锁定正在说话的那一位。"""
    from scripts import gen_storyboard as gs

    image_path = Path(image_path)
    if not image_path.is_file():
        return {"person_count": 0, "multi_person": False, "persons": [], "speaker_boxes": [], "other_boxes": []}

    try:
        key = api_key or gs._api_key()
    except gs.MissingApiKey:
        return {"person_count": 0, "multi_person": False, "persons": [], "speaker_boxes": [], "other_boxes": []}

    mime = mimetypes.guess_type(str(image_path))[0] or "image/png"
    b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
    speaker_hint = speaker_name.strip() or "the primary foreground speaking character"
    look_hint = f" (appearance/role: {speaker_look.strip()})" if (speaker_look or "").strip() else ""

    prompt = (
        "Detect EVERY visible human person in this cinematic frame (cover each person's full head, face, neck, and upper torso). "
        f"The character currently speaking the dialogue is: {speaker_hint}{look_hint}. "
        "Return ONLY a strict JSON object with no markdown fences:\n"
        '{"persons": [{"box_2d": [ymin, xmin, ymax, xmax], "is_speaker": true/false, "label": "short role/position"}]}\n'
        "Rules:\n"
        "1. box_2d must be integers in [0, 1000] normalized coordinates [ymin, xmin, ymax, xmax].\n"
        "2. Mark is_speaker=true for AT MOST ONE person (the active speaker). Mark is_speaker=false for every other visible person/guard/bystander.\n"
        "3. Include background guards/attendants if their faces/heads are visible so they will NOT accidentally move their lips.\n"
        "4. If only one person is visible in the frame, return just that 1 entry with is_speaker=true."
    )

    payload = {
        "contents": [{
            "parts": [
                {"inlineData": {"mimeType": mime, "data": b64}},
                {"text": prompt},
            ],
        }],
        "generationConfig": {
            "temperature": 0.0,
            "responseMimeType": "application/json",
            "responseSchema": {
                "type": "OBJECT",
                "properties": {
                    "persons": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "properties": {
                                "box_2d": {"type": "ARRAY", "items": {"type": "INTEGER"}},
                                "is_speaker": {"type": "BOOLEAN"},
                                "label": {"type": "STRING"},
                            },
                            "required": ["box_2d", "is_speaker", "label"],
                        },
                    }
                },
                "required": ["persons"],
            },
        },
    }

    # 动态查询可用 Flash/文本视觉模型（绝不硬编码已下线旧模型名，通过 GEMINI_API_BASE 路由）
    models_to_try: list[str] = []
    try:
        ranked = gs.rank_gemini_models(key)
        flash_models = [m for m in ranked if "flash" in m.lower()][:4]
        models_to_try = flash_models or ranked[:4]
    except Exception:
        models_to_try = []

    data = None
    last_err = None
    for model in models_to_try:
        url = f"{gs.API_ROOT}/models/{model}:generateContent"
        for attempt in range(2):
            try:
                data = gs._request_json(url, key, payload=payload, timeout=timeout)
                break
            except Exception as e:
                last_err = e
                code = getattr(e, "status_code", None)
                if code in (429, 500, 503) and attempt == 0:
                    import time
                    time.sleep(1.5)
                    continue
                break
        if data:
            break
    if not data:
        return {
            "person_count": 0, "multi_person": False, "persons": [],
            "speaker_boxes": [], "other_boxes": [], "error": str(last_err or ""),
        }

    text = ""
    for cand in data.get("candidates") or []:
        for p in (cand.get("content") or {}).get("parts") or []:
            if p.get("text"):
                text += p["text"]
    try:
        parsed = _parse_json_response(text)
    except Exception as e:
        return {
            "person_count": 0, "multi_person": False, "persons": [],
            "speaker_boxes": [], "other_boxes": [], "error": f"JSON parse failed: {e}",
        }

    raw_persons = parsed.get("persons") or []
    persons: list[dict[str, Any]] = []
    for item in raw_persons:
        if not isinstance(item, dict):
            continue
        box = item.get("box_2d")
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        try:
            b = [max(0, min(1000, int(round(float(v))))) for v in box]
        except Exception:
            continue
        if b[2] <= b[0] or b[3] <= b[1]:
            continue
        persons.append({
            "box_2d": b,
            "is_speaker": bool(item.get("is_speaker")),
            "label": str(item.get("label") or "").strip(),
        })

    # 确保如果多人但模型忘了标 is_speaker，默认面积最大者为说话人；若标了多个，仅保留面积最大者为说话人
    speakers = [p for p in persons if p["is_speaker"]]
    if len(persons) >= 2:
        if len(speakers) == 0:
            biggest = max(persons, key=lambda p: (p["box_2d"][2] - p["box_2d"][0]) * (p["box_2d"][3] - p["box_2d"][1]))
            biggest["is_speaker"] = True
        elif len(speakers) > 1:
            biggest = max(speakers, key=lambda p: (p["box_2d"][2] - p["box_2d"][0]) * (p["box_2d"][3] - p["box_2d"][1]))
            for p in speakers:
                p["is_speaker"] = (p is biggest)

    speaker_boxes = [p["box_2d"] for p in persons if p["is_speaker"]]
    other_boxes = [p["box_2d"] for p in persons if not p["is_speaker"]]
    return {
        "person_count": len(persons),
        "multi_person": len(speaker_boxes) >= 1 and len(other_boxes) >= 1,
        "persons": persons,
        "speaker_boxes": speaker_boxes,
        "other_boxes": other_boxes,
    }


def build_speaker_mask_files(
    image_path: Path,
    speaker_boxes: list[list[float]],
    other_boxes: list[list[float]],
    target_w: int,
    target_h: int,
    out_dir: Path,
    prefix: str,
    *,
    pad_ratio: float = 0.06,
) -> dict[str, Path] | None:
    """根据原图框生成对齐目标分辨率的 3 张非重叠空间掩码 (speaker / others / bg)。"""
    orig_w, orig_h = read_image_size(image_path)
    sp_rects = [
        r for b in speaker_boxes
        if (r := map_box_to_center_crop(b, orig_w, orig_h, target_w, target_h, pad_ratio=pad_ratio)) is not None
    ]
    ot_rects = [
        r for b in other_boxes
        if (r := map_box_to_center_crop(b, orig_w, orig_h, target_w, target_h, pad_ratio=pad_ratio)) is not None
    ]
    if not sp_rects or not ot_rects:
        return None

    total = target_w * target_h
    sp_grid = bytearray(total)
    ot_grid = bytearray(total)
    for r in ot_rects:
        _paint_rect(ot_grid, target_w, target_h, r, 255)
    for r in sp_rects:
        _paint_rect(sp_grid, target_w, target_h, r, 255)
        # 说话人区域优先，避免重叠区导致说话人口型被静音掩码抢占
        _paint_rect(ot_grid, target_w, target_h, r, 0)

    # 校验剔除重叠后非说话人掩码仍有效
    if not any(ot_grid):
        return None

    bg_grid = bytearray(total)
    for i in range(total):
        if sp_grid[i] == 0 and ot_grid[i] == 0:
            bg_grid[i] = 255

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sp_path = write_binary_mask_png(target_w, target_h, sp_grid, out_dir / f"{prefix}_mask_speaker.png")
    ot_path = write_binary_mask_png(target_w, target_h, ot_grid, out_dir / f"{prefix}_mask_others.png")
    bg_path = write_binary_mask_png(target_w, target_h, bg_grid, out_dir / f"{prefix}_mask_bg.png")
    return {
        "speaker_mask": sp_path,
        "others_mask": ot_path,
        "bg_mask": bg_path,
    }


def prepare_multi_speaker_assets(
    image_path: Path,
    audio_duration_sec: float,
    target_w: int,
    target_h: int,
    work_dir: Path,
    prefix: str,
    *,
    speaker_name: str = "",
    speaker_look: str = "",
    manual_speaker_box: list[float] | None = None,
    manual_other_boxes: list[list[float]] | None = None,
    api_key: str | None = None,
) -> dict[str, Any] | None:
    """自动检测是否多人同框；若多人，输出可直接上传 ComfyUI 的 3 掩码 PNG + 等长纯静音 WAV。"""
    if manual_speaker_box and manual_other_boxes:
        detection = {
            "person_count": 1 + len(manual_other_boxes),
            "multi_person": True,
            "persons": [
                {"box_2d": manual_speaker_box, "is_speaker": True, "label": speaker_name or "speaker"},
                *[{"box_2d": b, "is_speaker": False, "label": f"other_{i+1}"} for i, b in enumerate(manual_other_boxes)],
            ],
            "speaker_boxes": [manual_speaker_box],
            "other_boxes": list(manual_other_boxes),
        }
    else:
        detection = detect_persons_and_speaker(
            image_path, speaker_name=speaker_name, speaker_look=speaker_look, api_key=api_key,
        )

    if not detection.get("multi_person"):
        return None

    masks = build_speaker_mask_files(
        image_path,
        detection["speaker_boxes"],
        detection["other_boxes"],
        target_w,
        target_h,
        work_dir,
        prefix,
    )
    if not masks:
        return None

    silence_wav = generate_silence_wav(audio_duration_sec + 0.5, Path(work_dir) / f"{prefix}_silence.wav")
    return {
        **masks,
        "silence_wav": silence_wav,
        "detection": detection,
    }
