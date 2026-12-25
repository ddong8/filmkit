#!/usr/bin/env python3
"""v14 自动化测试：原生有声视频人声区间检测、逐字覆盖率校验、字幕波形毫秒对齐与 Gemini Omni 普通话发声约束。
全程离线可运行（仅依赖 Python 标准库 + FFmpeg）。
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import video as vid
from filmkit.pipeline.audio_sync import (
    align_clauses_to_audio,
    char_coverage_ratio,
    detect_speech_window,
    detect_vocal_intervals,
)
from filmkit.serve.engines import build_gemini_omni_prompt


def _make_synthetic_two_clause_wav(ff: str, out_wav: Path) -> None:
    """合成一段 5.0s 测试音频：
    - 0.0~1.2s：静音（模拟翻相册/走步前奏，字幕绝不能在 0.14s 提前出现）
    - 1.2~2.5s：440Hz+880Hz 模拟第一句人声
    - 2.5~3.0s：0.5s 真实气口停顿
    - 3.0~4.3s：520Hz+1040Hz 模拟第二句人声
    - 4.3~5.0s：尾段静音
    """
    fc = (
        "aevalsrc=0:s=16000:d=1.2[s0];"
        "aevalsrc=0.45*sin(2*PI*440*t)+0.25*sin(2*PI*880*t):s=16000:d=1.3[v1];"
        "aevalsrc=0:s=16000:d=0.5[p1];"
        "aevalsrc=0.45*sin(2*PI*520*t)+0.25*sin(2*PI*1040*t):s=16000:d=1.3[v2];"
        "aevalsrc=0:s=16000:d=0.7[s1];"
        "[s0][v1][p1][v2][s1]concat=n=5:v=0:a=1[out]"
    )
    subprocess.run(
        [ff, "-y", "-v", "error", "-filter_complex", fc, "-map", "[out]", str(out_wav)],
        check=True,
    )


def test_char_coverage_ratio() -> None:
    assert char_coverage_ratio("全是孩子小时候，咱俩竟没张像样合影。", "全是孩子小时候，咱俩竟没张像样合影。") == 1.0
    # 截断后半句必须明显低于 0.85 门禁
    truncated = char_coverage_ratio("翻来翻去全是娃小时候", "翻来翻去全是娃小时候，咱俩竟连张像样的彩照都没有。")
    assert truncated < 0.55, f"truncated ratio should be low, got {truncated}"
    # 跳读中间整句也必须被拦截
    skipped = char_coverage_ratio("别在风口鼓捣了，进来喝口热的。", "别在风口鼓捣了，手都冻僵了吧，进来喝口热的。")
    assert skipped < 0.80, f"skipped clause ratio should be < 0.80, got {skipped}"
    # 仅末尾语气词差异（呢 vs 呐）仍高于门禁
    minor = char_coverage_ratio("咋拍出来老是糊的？这小方块咋这么难按呐。", "咋拍出来老是糊的？这小方块咋这么难按呢。")
    assert minor >= 0.90, f"minor tone particle should pass, got {minor}"
    print("[PASS] test_char_coverage_ratio")


def test_vocal_intervals_and_alignment() -> None:
    ff = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory() as td:
        wav = Path(td) / "two_clauses.wav"
        _make_synthetic_two_clause_wav(ff, wav)

        intervals, pauses = detect_vocal_intervals(ff, wav)
        assert len(intervals) == 2, f"expected 2 vocal intervals, got {intervals}"
        assert 1.10 <= intervals[0][0] <= 1.30, f"first onset mismatch: {intervals[0]}"
        assert 2.40 <= intervals[0][1] <= 2.60, f"first offset mismatch: {intervals[0]}"
        assert 2.90 <= intervals[1][0] <= 3.10, f"second onset mismatch: {intervals[1]}"
        assert 4.20 <= intervals[1][1] <= 4.40, f"second offset mismatch: {intervals[1]}"
        assert len(pauses) == 1 and 2.60 <= pauses[0] <= 2.90, f"pause midpoint mismatch: {pauses}"

        st, en, _ = detect_speech_window(ff, wav, 5.0)
        assert 1.05 <= st <= 1.25, f"speech window should skip 1.2s silent intro, got st={st}"
        assert 4.25 <= en <= 4.55, f"speech window should end near 4.44s, got en={en}"

        # 模拟 ASR 时间戳带 ±0.4s 偏移，验证混合对齐能精准吸附到真实波形起止与气口中点
        fake_asr = {
            "spoken_text": "全是孩子小时候，咱俩竟没张像样合影。",
            "segments": [
                {"start": 0.8, "end": 2.3, "text": "全是孩子小时候，"},
                {"start": 2.6, "end": 4.7, "text": "咱俩竟没张像样合影。"},
            ],
            "complete": True,
        }
        aligned = align_clauses_to_audio(
            ff, wav, 5.0,
            expected_line="全是孩子小时候，咱俩竟没张像样合影。",
            asr_result=fake_asr,
            offset=10.0,
        )
        assert len(aligned) == 2, f"expected 2 aligned clauses, got {aligned}"
        s1, e1, t1 = aligned[0]
        s2, e2, t2 = aligned[1]
        assert t1 == "全是孩子小时候，" and t2 == "咱俩竟没张像样合影。"
        assert 11.05 <= s1 <= 11.25, f"clause 1 start should snap near 11.14s, got {s1}"
        assert 12.60 <= e1 <= 12.90, f"clause 1 end should snap to pause ~12.75s, got {e1}"
        assert abs(s2 - e1) < 0.01, f"clauses should connect seamlessly without gap/overlap: {e1} vs {s2}"
        assert 14.25 <= e2 <= 14.55, f"clause 2 end should snap near 14.44s, got {e2}"
    print("[PASS] test_vocal_intervals_and_alignment")


def test_omni_prompt_mandarin_guard() -> None:
    p = build_gemini_omni_prompt(
        "Grandma flips old photo album at wooden table",
        dialogue="奶奶：全是孩子小时候，咱俩竟没张像样合影。",
        speaker_info={"name": "奶奶", "role": "主角"},
    )
    assert "standard Mainland Mandarin Chinese" in p
    assert "accurate four tones" in p
    assert "zero foreign accent" in p
    assert "no dropped or truncated words" in p
    assert "0.4 seconds" not in p
    assert "rural inflection" not in p
    print("[PASS] test_omni_prompt_mandarin_guard")


if __name__ == "__main__":
    test_char_coverage_ratio()
    test_vocal_intervals_and_alignment()
    test_omni_prompt_mandarin_guard()
    print("=== ALL v14 AUDIO & SUBTITLE SYNC TESTS PASSED ===")
