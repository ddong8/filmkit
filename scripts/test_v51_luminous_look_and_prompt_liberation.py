"""FilmKit v5.1 清透白皙人像审美档位（portrait_look + luminous_porcelain Pro-Mist 柔光母带）与全局限制词解绑回归测试。"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine
from filmkit import lorebook as lb
from filmkit import video as vid
from filmkit.pipeline import film_lut
from filmkit.serve import engines
from filmkit.serve.engine_adapters import gemini_omni, volc_ark
from filmkit.serve.studio_schemas import SettingsPatchReq
from filmkit.serve.studio_store import DEFAULT_SETTINGS, StudioStore


def test_portrait_look_auto_resolution_and_prompt_liberation() -> None:
    # 1) auto 自动匹配：现代默认 luminous_fair，边塞粗粝风格保留 gritty_cinema，古装默认 natural_balanced，动漫不注真人肤质词
    assert cine.resolve_portrait_look("auto", preset="urban_romance") == "luminous_fair"
    assert cine.resolve_portrait_look("auto", preset="live_action_drama") == "luminous_fair"
    assert cine.resolve_portrait_look("auto", preset="chinese_viral_skit") == "luminous_fair"
    assert cine.resolve_portrait_look("auto", preset="costume_drama") == "natural_balanced"
    assert cine.resolve_portrait_look("auto", style_base="gritty Western Han frontier realism, dry matte bronze skin") == "gritty_cinema"
    assert cine.resolve_portrait_look("auto", preset="guofeng_xuanhuan_epic") == ""

    # 2) H3 多镜/单镜提示词：现代剧不再硬塞 dry matte / real pores / zero beauty filter
    modern_scene = {
        "refs": ["lead"],
        "cast_names": {"lead": "林晚"},
        "location": "sunlit modern cafe by the window",
        "beats": [{"at": 0.0, "speaker": "lead", "camera": "50mm closeup", "action": "smiles gently", "line": "早安。", "tone": "warm"}],
    }
    p_mod = cine.build_multishot_scene_prompt(modern_scene, style_base="Warm sunlit contemporary urban drama")
    assert "translucent luminous" in p_mod.lower()
    assert "dry matte skin with real pores" not in p_mod.lower()
    assert "no plastic smoothing" not in p_mod.lower()

    # 边塞写实脚本自动保留 gritty_cinema 质感，不影响《悬泉置》等硬核古装片
    gritty_scene = dict(modern_scene)
    p_gritty = cine.build_multishot_scene_prompt(gritty_scene, style_base="gritty Western Han frontier realism, dry matte bronze skin")
    assert "authentic lived-in cinema skin texture" in p_gritty.lower()

    # 3) 商业视频适配器（Volc Ark Seedance / Gemini Omni）不再用 dry matte + fine wrinkles + zero beauty filter 毁掉商业通透感
    p_ark = volc_ark.build_volc_ark_prompt(
        "Girl smiling in sunlit coffee shop", engines._split_dialogue_speaker, preset="urban_romance", dialogue="林晚：这杯拿铁真香。"
    )
    assert "translucent luminous skin" in p_ark.lower()
    assert "dry matte" not in p_ark.lower() and "zero beauty filter" not in p_ark.lower()

    p_omni = gemini_omni.build_gemini_omni_prompt(
        "Girl smiling in sunlit coffee shop", engines._split_dialogue_speaker, preset="urban_romance", dialogue="林晚：这杯拿铁真香。"
    )
    assert "translucent luminous skin" in p_omni.lower()
    assert "fine wrinkles" not in p_omni.lower() and "dry matte" not in p_omni.lower()


def test_enforce_storyboard_limits_excessive_to_camera_stare() -> None:
    shots = [
        {"idx": i, "speaker": "lead", "shot_scale": "medium", "camera_angle": "eye_level", "eyeline": "to_camera", "duration": 4.0, "line": f"第{i}句"}
        for i in range(1, 7)
    ]
    fixed = cine.enforce_storyboard_diversity(shots)
    # 防止全剧所有说话镜全变成死盯镜头，to_camera 自动限制在 <=25% 预算内
    to_cam_cnt = sum(1 for s in fixed if s.get("eyeline") == "to_camera")
    assert to_cam_cnt <= 2, f"Expected excessive to_camera shots rebalanced to natural eyelines, got {to_cam_cnt}: {fixed}"


def test_lorebook_export_dynamic_genre_mastering_and_bgm() -> None:
    mock_wr = {
        "episode_title": "咖啡馆偶遇",
        "logline": "现代都市偶遇",
        "director_spec": {
            "h3_scenes": [
                {
                    "idx": 1,
                    "length": 243,
                    "location": "Sunlit Shanghai coffee shop",
                    "cast": ["林晚"],
                    "beats": [{"at": 0.0, "speaker": "林晚", "camera": "50mm closeup", "action": "smiles", "line": "好久不见。"}],
                }
            ]
        },
    }
    code_mod, _ = lb.export_h3_production_script(
        mock_wr, project_slug="urban_demo", project_name="都市情缘", episode_num=1, genre="现代都市情感剧"
    )
    assert "FILM_FINISH = 'luminous_porcelain'" in code_mod
    assert "PORTRAIT_LOOK = 'luminous_fair'" in code_mod
    assert "warm acoustic piano" in code_mod and "pipa" not in code_mod

    code_hist, _ = lb.export_h3_production_script(
        mock_wr, project_slug="hist_demo", project_name="边塞奇案", episode_num=1, genre="古装历史悬疑剧"
    )
    assert "pipa, muted frame drums" in code_hist
    assert "PORTRAIT_LOOK = 'natural_balanced'" in code_hist


def test_luminous_porcelain_promist_ffmpeg_real_render_and_brightening() -> None:
    ff = vid.find_ffmpeg(None)
    fp = vid.build_film_mastering_filter("luminous_porcelain")
    assert fp and "curves=" in fp and "noise=" not in fp and "vignette=" not in fp

    chains = film_lut.build_luminous_porcelain_chains("[0:v]", "[v_out]", glow_opacity=0.11)
    assert any("blend=all_mode=screen" in c for c in chains) and any("gblur=sigma=" in c for c in chains)

    with tempfile.TemporaryDirectory(prefix="fk_v51_porcelain_") as td:
        wd = Path(td)
        src = wd / "skin_mid.mp4"
        out_porc = wd / "out_porc.mp4"
        out_2383 = wd / "out_2383.mp4"
        # 生成偏暗黄中等肤色测试视频 (RGB #B89378 -> 模拟暗哑人像皮肤)
        vid.run([
            ff, "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=0xB89378:s=256x256:d=0.6:r=24",
            "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=0.6",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src),
        ])
        vid.finalize(ff, wd, src.name, out_porc.name, film_finish=False, film_mastering="luminous_porcelain", total=0.6, strip_metadata=True)
        vid.finalize(ff, wd, src.name, out_2383.name, film_finish=False, film_mastering="natural_2383", total=0.6, strip_metadata=True)
        assert out_porc.is_file() and vid.mp4_valid(out_porc, ff)
        assert out_2383.is_file() and vid.mp4_valid(out_2383, ff)

        def _mean_rgb(mp4: Path) -> tuple[float, float, float]:
            raw = subprocess.check_output(
                [ff, "-v", "error", "-i", str(mp4), "-vframes", "1", "-vf", "scale=16:16", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
                timeout=15,
            )
            n = len(raw) // 3
            return (
                sum(raw[0::3]) / n,
                sum(raw[1::3]) / n,
                sum(raw[2::3]) / n,
            )

        r0, g0, b0 = _mean_rgb(src)
        rp, gp, bp = _mean_rgb(out_porc)
        rk, gk, bk = _mean_rgb(out_2383)
        luma_0 = 0.2126 * r0 + 0.7152 * g0 + 0.0722 * b0
        luma_p = 0.2126 * rp + 0.7152 * gp + 0.0722 * bp
        luma_k = 0.2126 * rk + 0.7152 * gk + 0.0722 * bk
        # 验证 luminous_porcelain 显著提亮肤色通透度，且比 natural_2383 明亮清净得多
        assert luma_p > luma_0 + 8.0, f"Expected luminous_porcelain brighter than raw: {luma_p:.1f} vs {luma_0:.1f}"
        assert luma_p > luma_k + 8.0, f"Expected luminous_porcelain brighter than 2383: {luma_p:.1f} vs {luma_k:.1f}"
        # 蓝通道提亮比例大于绿通道，实证去黄提白
        assert (bp - b0) > 5.0


def test_studio_settings_portrait_look_persistence() -> None:
    assert DEFAULT_SETTINGS["portrait_look"] == "auto"
    patch = SettingsPatchReq(portrait_look="luminous_fair", film_mastering="luminous_porcelain")
    assert patch.portrait_look == "luminous_fair"
    with tempfile.TemporaryDirectory() as td:
        store = StudioStore(Path(td) / "studio.db")
        assert store.get_settings()["portrait_look"] == "auto"
        store.update_settings({"portrait_look": "luminous_fair", "film_mastering": "luminous_porcelain"})
        s1 = store.get_settings()
        assert s1["portrait_look"] == "luminous_fair"
        assert s1["film_mastering"] == "luminous_porcelain"


if __name__ == "__main__":
    test_portrait_look_auto_resolution_and_prompt_liberation()
    test_enforce_storyboard_limits_excessive_to_camera_stare()
    test_lorebook_export_dynamic_genre_mastering_and_bgm()
    test_luminous_porcelain_promist_ffmpeg_real_render_and_brightening()
    test_studio_settings_portrait_look_persistence()
    print("ALL v5.1 LUMINOUS LOOK & PROMPT LIBERATION TESTS PASSED")
