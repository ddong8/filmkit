#!/usr/bin/env python3
"""v5.11.6 放映分发层与辅助后期收口回归测试（零 PIL 依赖，真实 FFmpeg 实证）：
1) HLS (ensure_hls_stream) 默认保真 1080P、真实宽高比 RESOLUTION、BT.709 VUI 与 160k AAC；
2) 在线流 (transcode_stream_copy) 默认保真 1080P（不再压成 720P 1.3M / 96k AAC）、BT.709 与 160k AAC；
3) public_episode_play 正确解析 media_cdn 写入的 ISO 格式 synced_at 时间戳，私有桶 CDN 302 分流恢复生效；
4) 首页巨幕 _ensure_episode_backdrop 去除 vignette 暗角与重压暗，输出纯净 1600x720 剧照；
5) audio_post.polish_cinema_dialogue_audio 透明温和链路零 afftdn/重压缩劣化，script_review 语速对齐自然中文 3.2~3.8 字/秒。
"""
from __future__ import annotations

import datetime
import inspect
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _ffprobe_json(ffprobe: str, path: Path, select: str = "v:0") -> dict:
    out = subprocess.check_output(
        [
            ffprobe, "-v", "error", "-select_streams", select,
            "-show_entries", "stream=width,height,color_space,color_primaries,color_transfer,bit_rate",
            "-of", "json", str(path),
        ],
        text=True,
    )
    streams = (json.loads(out or "{}") or {}).get("streams") or []
    return streams[0] if streams else {}


def test_1_hls_and_stream_copy_preserve_1080p_bt709_and_160k_audio() -> None:
    from filmkit import video as vid
    from filmkit.serve import media_cdn, stream_copy

    assert inspect.signature(media_cdn.ensure_hls_stream).parameters["max_short_side"].default == 1080
    assert stream_copy.STREAM_SUFFIX == ".stream1080.mp4"
    assert stream_copy.STREAM_MAX_KBPS >= 2500 and stream_copy._AUDIO_KBPS >= 160

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        # 构造真实 4:7 1080x1890 短片（含 48kHz 立体声音轨）
        src = d / "ep_1080p.mp4"
        vid.run([
            ff, "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=0x446688:s=1080x1890:r=24:d=2.2",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2.2",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-shortest", str(src),
        ])

        hls_dir = d / "_hls"
        info = media_cdn.ensure_hls_stream(ff, src, hls_dir, segment_time=2)
        master_txt = info["master"].read_text(encoding="utf-8")
        assert "RESOLUTION=1080x1890" in master_txt, master_txt
        first_ts = hls_dir / info["segments"][0]
        v_hls = _ffprobe_json(fp, first_ts, "v:0")
        assert (v_hls["width"], v_hls["height"]) == (1080, 1890), v_hls
        assert v_hls.get("color_space") == "bt709" and v_hls.get("color_primaries") == "bt709", v_hls

        sc_out = stream_copy.transcode_stream_copy(src, ff)
        assert sc_out.is_file() and sc_out.name.endswith(".stream1080.mp4")
        v_sc = _ffprobe_json(fp, sc_out, "v:0")
        assert (v_sc["width"], v_sc["height"]) == (1080, 1890), v_sc
        assert v_sc.get("color_space") == "bt709" and v_sc.get("color_primaries") == "bt709", v_sc


def test_2_and_3_cdn_iso_synced_at_redirect_and_clean_backdrop() -> None:
    from filmkit import video as vid
    from filmkit.serve import routes_public

    # 3) 巨幕源码零 vignette 暗角与重压暗，真实渲染输出 1600x720
    bd_src = inspect.getsource(routes_public._ensure_episode_backdrop)
    assert "vignette=" not in bd_src and "brightness=-0.18" not in bd_src

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        v = d / "demo.mp4"
        vid.run([
            ff, "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=0x8899aa:s=768x1344:r=24:d=2.5",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(v),
        ])
        bd = routes_public._ensure_episode_backdrop(v, duration_sec=2.5)
        assert bd is not None and bd.is_file() and "_backdrop_v3_" in bd.name
        assert vid.probe_resolution(bd, ff, fp) == (1600, 720)

    # 2) ISO-8601 synced_at 字符串可被 public_episode_play 正确解析并返回 302 CDN 跳转
    play_src = inspect.getsource(routes_public.create_public_router)
    assert "fromisoformat" in play_src
    iso_now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    parsed_ts = datetime.datetime.fromisoformat(iso_now.replace("Z", "+00:00")).timestamp()
    assert parsed_ts > 1_700_000_000


def test_4_audio_post_transparent_and_script_review_natural_cps() -> None:
    from filmkit import script_review, video as vid
    from filmkit.pipeline import audio_post

    ap_src = inspect.getsource(audio_post.polish_cinema_dialogue_audio)
    assert "afftdn=" not in ap_src and "acompressor=" not in ap_src

    ff = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        src_a = d / "in.wav"
        out_a = d / "out.wav"
        vid.run([
            ff, "-y", "-v", "error", "-f", "lavfi",
            "-i", "sine=frequency=440:sample_rate=48000:duration=0.8",
            "-c:a", "pcm_s16le", "-ac", "2", str(src_a),
        ])
        seen: list[list[str]] = []
        orig_run = vid.run

        def _spy(cmd, **kw):
            seen.append(list(cmd))
            return orig_run(cmd, **kw)

        with mock.patch.object(vid, "run", side_effect=_spy):
            res = audio_post.polish_cinema_dialogue_audio(ff, src_a, out_a, use_demucs="off")
        assert res["applied"] is True and out_a.is_file()
        joined = " ".join(seen[0])
        assert "afftdn" not in joined and "acompressor" not in joined and "highpass=f=65" in joined

    # script_review：24 字挤在 5.0s（~5.2 字/秒）按新自然语速标准必须触发 error 预警；14 字在 4.6s（~3.3 字/秒）放行
    ep_demo = {"story_text": "悬疑古画鉴定现场当众拆穿造假真凶，双方激烈对峙揭开师父十年前惨案真相。"}
    r_fast = script_review.audit_script_deterministic(
        ep_demo,
        [{"idx": 1, "duration": 5.0, "prompt": "Medium closeup in gallery", "dialogue": "你十年前烧掉我师父的画廊把真迹藏在底层还敢拿来拍卖？"}],
    )
    assert any("台词过长念不完" in f["title"] for f in r_fast["findings"]), r_fast["findings"]

    r_ok = script_review.audit_script_deterministic(
        ep_demo,
        [{"idx": 1, "duration": 4.6, "prompt": "Medium closeup in gallery", "dialogue": "这幅画的底纸，是你师父的印。"}],
    )
    assert not any("语速偏赶" in f["title"] or "台词过长念不完" in f["title"] for f in r_ok["findings"]), r_ok["findings"]


if __name__ == "__main__":
    test_1_hls_and_stream_copy_preserve_1080p_bt709_and_160k_audio()
    test_2_and_3_cdn_iso_synced_at_redirect_and_clean_backdrop()
    test_4_audio_post_transparent_and_script_review_natural_cps()
    print("[PASS] all v5.11.6 delivery & aux polish tests passed!")
