#!/usr/bin/env python3
"""v3.8.0 Google 全栈最新模型动态发现路由 + 自然微表演与防镜内硬切回归测试。"""
from __future__ import annotations

import io
import json
import sys
import tempfile
import threading
import time
import urllib.request
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine
from filmkit import google_models as gm
from filmkit.pipeline import vlm_qc
from filmkit.serve.server import FilmServer


LIVE_SAMPLE_2026_12 = [
    "gemini-2.5-flash",
    "gemini-2.5-pro",
    "gemini-2.5-flash-image",
    "gemini-2.5-flash-preview-tts",
    "gemini-3-pro-image",
    "gemini-3.1-flash-image",
    "gemini-3.1-flash-tts-preview",
    "gemini-3.5-flash",
    "gemini-3.8-flash",
    "gemini-3.8-flash-tts",
    "gemini-3.8-flash-lite-tts",
    "gemini-4-argon",
    "gemini-4-carbon",
    "gemini-4-helium",
    "gemini-4-hydrogen",
    "gemini-4-neon",
    "gemini-flash-latest",
    "gemini-nano-banana-2.1",
    "gemini-nano-banana-3",
    "gemini-omni-1.1-flash",
    "gemini-omni-1.2-flash",
    "gemini-transcribe-1",
    "lyria-3-clip-preview",
    "lyria-3-pro-preview",
    "lyria-3.5",
    "lyria-4",
    "nano-banana-pro-preview",
]


def test_dynamic_google_stack_ranking_and_future_upgrade() -> None:
    stack = gm.active_google_stack_summary("", available=LIVE_SAMPLE_2026_12)
    assert stack["script"] == "gemini-4-carbon", stack
    assert stack["breakdown"] == "gemini-4-neon", stack
    assert stack["vlm_qc"] == "gemini-4-helium", stack
    assert stack["asr"] == "gemini-3.8-flash", stack
    assert stack["image"] == "gemini-nano-banana-3", stack
    assert stack["lyria"] == "lyria-4", stack
    assert stack["tts"] == "gemini-3.8-flash-tts", stack
    assert stack["omni"] == "gemini-omni-1.2-flash", stack

    # 用户手动指定显式模型时永远优先尊重
    assert gm.pick_best_model("script", "", explicit="gemini-4-neon", available=LIVE_SAMPLE_2026_12) == "gemini-4-neon"
    assert gm.pick_best_model("lyria", "", explicit="lyria-3.5", available=LIVE_SAMPLE_2026_12) == "lyria-3.5"

    # 未来官方发新一代模型（无需改硬编码）自动升至首位
    future = LIVE_SAMPLE_2026_12 + [
        "gemini-5-carbon",
        "gemini-nano-banana-4",
        "lyria-5",
        "gemini-4.2-flash-tts",
        "gemini-omni-2.0-flash",
    ]
    f_stack = gm.active_google_stack_summary("", available=future)
    assert f_stack["script"] == "gemini-5-carbon", f_stack
    assert f_stack["image"] == "gemini-nano-banana-4", f_stack
    assert f_stack["lyria"] == "lyria-5", f_stack
    assert f_stack["tts"] == "gemini-4.2-flash-tts", f_stack
    assert f_stack["omni"] == "gemini-omni-2.0-flash", f_stack
    print("[PASS] 1) Google 全栈最新模型动态分级与未来代次自动升级校验通过")


def test_gemini4_thought_extraction_and_tts_wav_compat() -> None:
    resp = {
        "candidates": [{
            "content": {
                "parts": [
                    {"thought": True, "text": "内部推理过程：不应该被当成JSON"},
                    {"text": '{"ok": true, "score": 9.2}'},
                ]
            }
        }]
    }
    extracted = gm.extract_gemini_text(resp)
    parsed = json.loads(extracted)
    assert parsed["ok"] is True and parsed["score"] == 9.2

    with tempfile.TemporaryDirectory(prefix="filmkit_tts_wav_") as td:
        td_p = Path(td)
        # 情况 A：Gemini 3.8 TTS 直接返回带 RIFF 头的完整 WAV
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(24000)
            wf.writeframes(b"\x01\x00" * 2400)
        wav_bytes = buf.getvalue()
        out_a = td_p / "a.wav"
        gm.write_gemini_tts_audio_bytes(wav_bytes, out_a, mime_type="audio/wav")
        with wave.open(str(out_a), "rb") as rf:
            assert rf.getnframes() == 2400 and rf.getframerate() == 24000

        # 情况 B：旧版返回裸 PCM
        out_b = td_p / "b.wav"
        gm.write_gemini_tts_audio_bytes(b"\x02\x00" * 1200, out_b, mime_type="audio/L16;rate=24000")
        with wave.open(str(out_b), "rb") as rf:
            assert rf.getnframes() == 1200 and rf.getframerate() == 24000
    print("[PASS] 2) Gemini 4 thought 思考块过滤与 3.8 TTS RIFF/PCM 双格式兼容校验通过")


def test_natural_acting_and_prop_guard_and_studio_endpoint() -> None:
    # 文戏刚体道具绝不能注入 muzzle flash / firelight sparks，且自动清洗 unblinking
    prompt_drama = cine.build_cinema_h3_prompt(
        {
            "idx": 2,
            "shot_scale": "closeup",
            "prop_refs": ["prop_celadon_vase"],
            "action": "Master Shen fixes an unblinking gaze without blinking at the vase.",
            "line": "这瓶子是假的。",
        },
        style_base="Natural Chinese cinema",
    )
    assert "muzzle flash" not in prompt_drama.lower()
    assert "firelight sparks" not in prompt_drama.lower()
    assert "zero unprompted fire" in prompt_drama.lower()
    assert "without blinking" not in prompt_drama.lower()
    assert "unblinking gaze" not in prompt_drama.lower()
    assert "natural prestige-cinema live-action acting" in prompt_drama.lower()
    assert "zero exaggerated theatrical mugging" not in prompt_drama.lower()

    # 明确 weapon_action=True 的枪战镜头仍保留武器后坐力与枪口焰物理
    prompt_weapon = cine.build_cinema_h3_prompt(
        {"idx": 5, "shot_scale": "medium", "weapon_action": True, "action": "Sniper fires rifle.", "line": "开火！"},
        style_base="Epic siege cinema",
    )
    assert "muzzle flash" in prompt_weapon.lower()

    # VLM QC 系统提示词已覆盖镜内硬切跳景别与 AI 过度夸张假表情拦截
    assert "mid-shot jump cut" in vlm_qc._QC_SYSTEM_PROMPT
    assert "inverted-V furrowed brows" in vlm_qc._QC_SYSTEM_PROMPT

    # Studio API /api/studio/google-models 端到端冒烟
    with tempfile.TemporaryDirectory(prefix="filmkit_v380_srv_") as td:
        root = Path(td)
        srv = FilmServer(root, port=0, workers=0, auth_password="")
        srv.start()
        t = threading.Thread(target=srv.run_forever, daemon=True)
        t.start()
        for _ in range(50):
            if srv.port:
                break
            time.sleep(0.05)
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{srv.port}/api/studio/google-models?live=0", timeout=10) as r:
                assert r.status == 200
                data = json.loads(r.read().decode("utf-8"))
            st = data.get("stack") or {}
            assert st.get("script") == "gemini-4-carbon" and st.get("lyria") == "lyria-4"
            assert st.get("image") == "gemini-nano-banana-3" and st.get("vlm_qc") == "gemini-4-helium"
        finally:
            srv.stop()
    print("[PASS] 3) 自然微表演与防硬切守卫、文戏道具去火星修复及 /api/studio/google-models 全通")


def test_single_dialogue_subtitle_only_default() -> None:
    """验证默认仅保留单一对白字幕，关闭剧情解说贴片（overlay）与大结局/本集完结字幕（outro）。"""
    from filmkit import production as prod

    spec = prod.FilmSpec(
        slug="single_sub_test",
        title="单字幕校验",
        ref_files={},
        h3_prompt=lambda _s: "",
        shots=[
            {
                "idx": 1,
                "id": "s01",
                "speaker": "shen",
                "line": "敦煌封泥干得快。",
                "overlay": "这段剧情解说不应出现",
                "outro": "第一集完 · 大结局",
                "action": "medium close-up",
            }
        ],
    )
    studio_shots = prod._build_studio_shots_payload(spec)
    assert len(studio_shots) == 1
    assert studio_shots[0]["overlay_text"] == "", "Studio 分镜载荷默认不得写入剧情解说 overlay_text"
    assert studio_shots[0]["subtitle"] == "敦煌封泥干得快。"

    prod_src = (ROOT / "filmkit" / "production.py").read_text(encoding="utf-8")
    assert 'FILMKIT_ENABLE_OVERLAY_OUTRO' in prod_src
    assert 'skip_prop_refs = bool(ff_local and not s.get("include_prop_refs_with_ff"))' in prod_src
    assemble_src = (ROOT / "filmkit" / "pipeline" / "assemble.py").read_text(encoding="utf-8")
    assert 'show_extra_overlays = bool(cfg.get("show_overlays", False))' in assemble_src
    qc_src = (ROOT / "filmkit" / "serve" / "routes_qc_storage.py").read_text(encoding="utf-8")
    assert 'show_extra_overlays = bool(ep.get("show_overlays", False))' in qc_src
    print("[PASS] 4) 默认仅保留单一对白字幕（禁用剧情解说 overlay 与大结局 outro）校验通过")


if __name__ == "__main__":
    test_dynamic_google_stack_ranking_and_future_upgrade()
    test_gemini4_thought_extraction_and_tts_wav_compat()
    test_natural_acting_and_prop_guard_and_studio_endpoint()
    test_single_dialogue_subtitle_only_default()
    print("=== ALL v3.8.0 GOOGLE STACK & NATURAL ACTING TESTS PASSED ===")
