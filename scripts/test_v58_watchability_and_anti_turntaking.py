#!/usr/bin/env python3
"""v5.8.0 叙事观赏性、反轮流报幕、防道具幻觉、跨剧 LoRA 严格隔离与单镜聚焦导出回归测试。"""
from __future__ import annotations

import ast
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine
from filmkit import lorebook
from filmkit import production as prod
from filmkit import writers_room as wr
from filmkit.pipeline import h3_lora_trainer as hlt


def test_cross_project_lora_strict_isolation() -> None:
    assert hlt.is_same_project_lora_prefix("xqz", "xuanquan_zhi") is True
    assert hlt.is_same_project_lora_prefix("xqz", "day30_deed_reversal") is False
    assert hlt.is_same_project_lora_prefix("xqz", "shanzhai") is False

    class _FakeClient:
        def object_info(self, _node: str):
            return {
                "LoraLoaderModelOnly": {
                    "input": {"required": {"lora_name": [["xqz_shen_h3_r16.safetensors"]]}}
                }
            }

    with tempfile.TemporaryDirectory(prefix="filmkit_v58_lora_") as td:
        ld = Path(td)
        (ld / "xqz_shen_h3_r16.safetensors").write_bytes(b"0" * 64)

        # 古装剧《悬泉置》仍正常自动挂载 xqz_shen
        spec_xqz = prod.FilmSpec(
            slug="xuanquan_zhi_ep27",
            title="悬泉置",
            project_slug="xuanquan_zhi",
            shots=[],
            ref_files={},
            h3_prompt=lambda *_a, **_k: "",
            lora_dir=ld,
        )
        cfg_xqz, pr_xqz = prod._apply_auto_character_loras(spec_xqz, _FakeClient(), ["shen"], {}, "Han courtyard")
        assert [x["name"] for x in (cfg_xqz.get("loras") or [])] == ["xqz_shen_h3_r16.safetensors"]
        assert "xqz_shen" in pr_xqz

        # 现代都市剧《离婚冷静期》（同样有角色 key='shen' 沈知意）严禁误挂古装男主 xqz_shen LoRA！
        spec_deed = prod.FilmSpec(
            slug="day30_deed_reversal_ep04",
            title="离婚冷静期续集",
            project_slug="day30_deed_reversal",
            shots=[],
            ref_files={},
            h3_prompt=lambda *_a, **_k: "",
            lora_dir=ld,
        )
        cfg_deed, pr_deed = prod._apply_auto_character_loras(spec_deed, _FakeClient(), ["shen", "lu"], {}, "Modern Shanghai office")
        assert not cfg_deed.get("loras"), f"跨项目严禁误挂 LoRA: {cfg_deed}"
        assert "xqz_shen" not in pr_deed, pr_deed


def test_audit_narrative_watchability_catches_all_four_defects() -> None:
    # 坏剧本：一人一句轮流报幕 + 平均 <9.5 字电报谜语 + 领夹执法记录仪幻觉 + 末场天降「陈董」
    flawed_draft = {
        "scenes": [
            {
                "scene_idx": 1,
                "beats": [
                    {"speaker": "林薇薇", "physical_tell": "晃手包", "line": "合同，签了！"},
                    {"speaker": "陆景川", "physical_tell": "拍桌", "line": "房本拿来！"},
                    {"speaker": "沈知意", "physical_tell": "按亮西装领夹执法记录仪", "line": "章你盖的？"},
                ],
            },
            {
                "scene_idx": 2,
                "beats": [
                    {"speaker": "周衡", "physical_tell": "递纸", "line": "废章，诈骗！"},
                    {"speaker": "林薇薇", "physical_tell": "后退", "line": "包还给你！"},
                    {"speaker": "沈知意", "physical_tell": "举手机", "line": "陈董，换我谈？"},
                ],
            },
        ]
    }
    issues = wr.audit_narrative_watchability(
        flawed_draft,
        characters=[{"name": "沈知意"}, {"name": "陆景川"}, {"name": "林薇薇"}, {"name": "周衡"}],
        story_ledger={},
    )
    msg_blob = " | ".join(it["issue"] for it in issues)
    assert "一人一句轮流报幕" in msg_blob, msg_blob
    assert "电报谜语" in msg_blob, msg_blob
    assert "执法记录仪" in msg_blob, msg_blob
    assert "陈董" in msg_blob, msg_blob

    # 好剧本：筹码清晰完整句（16~23 字）+ 主角连续两拍剥皮反杀 + 真实公证书道具 + 零天降陌生人
    strong_draft = {
        "scenes": [
            {
                "scene_idx": 1,
                "beats": [
                    {"speaker": "陆景川", "physical_tell": "把专利协议拍在签约台上", "line": "宏泰两千万马上到账，把两千八百万江景房交出来！"},
                    {"speaker": "林薇薇", "physical_tell": "挽紧陆景川胳膊炫耀新包", "line": "景川刚刷公司卡给我买了八十万的包，你拿什么争？"},
                ],
            },
            {
                "scene_idx": 2,
                "beats": [
                    {"speaker": "沈知意", "physical_tell": "翻开钢印公证书推到桌心", "line": "这枚旧公章十四个月前就公证作废了，盖废章叫合同诈骗。"},
                    {"speaker": "沈知意", "physical_tell": "再亮出债务收购批文", "line": "另外宏泰背后的收购方是我，你公司债权我一块钱收了。"},
                    {"speaker": "", "physical_tell": "陆景川瘫坐椅中脸色惨白一言不发", "line": ""},
                    {"speaker": "林薇薇", "physical_tell": "一把甩回手包夺门而逃", "line": "假章是你自己盖的，这包还你，别拖我下水坐牢！"},
                ],
            },
        ]
    }
    clean_issues = wr.audit_narrative_watchability(
        strong_draft,
        characters=[{"name": "沈知意"}, {"name": "陆景川"}, {"name": "林薇薇"}, {"name": "周衡"}],
        story_ledger={},
    )
    assert clean_issues == [], f"高观赏性完整叙事剧本不应误报: {clean_issues}"


def test_clean_micro_acting_and_two_shot_prompt() -> None:
    dirty = (
        "Baseline: poised stillness. Gaze shift: glances down at her discreet lapel evidence camera "
        "and handheld walkie-talkie. Physiological reaction: calm steady breath."
    )
    cleaned = cine.clean_micro_acting_and_gadgets(dirty)
    assert "Baseline:" not in cleaned
    assert "Gaze shift:" not in cleaned
    assert "Physiological reaction:" not in cleaned
    assert "lapel evidence camera" not in cleaned.lower()
    assert "handheld walkie-talkie" in cleaned.lower()
    assert "tailored blazer lapel" in cleaned

    prompt = cine.build_multishot_scene_prompt({
        "refs": ["lin", "lu"],
        "cast_names": {"lin": "Lin Weiwei", "lu": "Lu Jingchuan"},
        "cast_desc": {"lin": "27yo woman in pink tweed", "lu": "34yo man in navy suit"},
        "voices": {"lin": "bright female voice", "lu": "arrogant male voice"},
        "location": "Sunlit Shanghai glass signing hall",
        "length": 158,
        "beats": [{
            "at": 0.0,
            "scale": "two_shot",
            "eyeline": "to_camera",
            "speaker": "lin",
            "focus": "lin",
            "camera": "35mm locked-off tripod vertical two-shot",
            "action": "{lin} links her arm through {lu}'s sleeve while tapping her handbag.",
            "micro_acting": dirty,
            "line": "景川刚刷公司卡给我买了八十万的新包，知意姐羡慕吗？",
            "tone": "smug, sugary-sarcastic, flaunting and dismissive with way too many extra words " * 3,
        }],
    })
    assert "Two-character same-frame staging" in prompt
    assert "Natural dual-character frontal clarity within the 35mm two-shot" in prompt
    assert "without cropping to a solo close-up" in prompt
    assert "Baseline:" not in prompt
    assert "handheld walkie-talkie" in prompt.lower()


def test_focused_shots_export_granularity() -> None:
    code, _ = lorebook.export_h3_production_script(
        {
            "episode_title": "废章绝杀",
            "overall_score": 93,
            "director_spec": {
                "style": "Bright sunlit Shanghai modern drama",
                "h3_scenes": [{
                    "idx": 1,
                    "length": 345,
                    "location": "Sunlit glass signing lounge",
                    "cast": ["沈知意", "陆景川", "林薇薇"],
                    "beats": [
                        {
                            "at": 0.0,
                            "speaker": "林薇薇",
                            "focus": "林薇薇",
                            "scale": "two_shot",
                            "camera": "35mm two-shot",
                            "action": "林薇薇挽着陆景川的胳膊炫耀手包",
                            "line": "景川刚刷公司卡给我买了八十万的包，你拿什么争？",
                        },
                        {
                            "at": 5.0,
                            "speaker": "沈知意",
                            "focus": "沈知意",
                            "scale": "closeup",
                            "camera": "85mm closeup",
                            "action": "沈知意端茶轻抿从容抬眼",
                            "line": "这枚旧公章十四个月前就公证作废了，盖废章叫合同诈骗。",
                        },
                        {
                            "at": 11.0,
                            "speaker": "",
                            "focus": "陆景川",
                            "scale": "closeup",
                            "camera": "85mm closeup",
                            "action": "陆景川脸色骤白瘫坐椅中",
                            "line": "",
                        },
                    ],
                }],
            },
        },
        project_slug="day30_deed_reversal",
        project_name="离婚冷静期最后一天",
        episode_num=4,
        characters=[
            {"name": "沈知意", "ref_key": "shen"},
            {"name": "陆景川", "ref_key": "lu"},
            {"name": "林薇薇", "ref_key": "lin"},
        ],
        shot_granularity="focused_shots",
    )
    tree = ast.parse(code)
    raw_shots = None
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            tgt = node.targets[0] if isinstance(node, ast.Assign) else node.target
            if getattr(tgt, "id", "") == "_RAW_SHOTS":
                raw_shots = ast.literal_eval(node.value)
    assert raw_shots and len(raw_shots) == 3, raw_shots
    # 第 1 镜双人同框只传 lin + lu（绝不塞入未入画的 shen 稀释锁脸）
    assert raw_shots[0]["refs"] == ["lin", "lu"], raw_shots[0]
    # 不能把完整对白强行压进 158/175 帧，按 2.4 字/秒保留首尾气口，对齐 17k+5。
    for shot in raw_shots[:2]:
        n = cine.count_spoken_cn_chars(shot["beats"][0]["line"])
        assert n / 2.4 + 0.65 <= shot["length"] / 24 < n / 2.4 + 1.9
        assert (shot["length"] - 5) % 17 == 0
    # 第 2 镜女主单人反杀特写只传 shen 1 人，长句需要更长的发声时间。
    assert raw_shots[1]["refs"] == ["shen"], raw_shots[1]
    assert raw_shots[1]["length"] > raw_shots[0]["length"]
    # 第 3 镜无声破防反应镜只传 lu 1 人，长度 124f (5.17s = 17*7+5)
    assert raw_shots[2]["refs"] == ["lu"], raw_shots[2]
    assert raw_shots[2]["length"] == 124
    assert "xqz_shen" not in code


def test_sfx_metaphor_false_positives_and_single_beat_trim_flag() -> None:
    from filmkit import sfx as sfx_mod

    # 比喻词（shattering composure / 踏碎焦灰 / 如惊雷）严禁误触发碎玻璃或打雷音效；真实摔瓷杯与拍桌正常触发
    fake_shots = [
        {
            "idx": 1,
            "emotion": "tension",
            "sound": "Desert wind and horses",
            "beats": [
                {"at": 0.0, "action": "Iron hooves shatter the frost and charred ash, shattering his composure like a thunderclap", "line": "铁蹄踏碎焦灰，此话如晴天霹雳！"},
            ],
        },
        {
            "idx": 2,
            "emotion": "confrontation",
            "sound": "Room tone",
            "beats": [
                {"at": 0.0, "action": "He smashes a porcelain teacup onto the stone floor", "line": "摔杯为号！"},
                {"at": 4.0, "action": "She slaps a stamped contract onto the marble table", "line": "看清楚！"},
            ],
        },
    ]
    cues = sfx_mod.infer_beat_impact_sfx_timeline(fake_shots, [0.0, 10.0], [10.0, 10.0], ending_style="gentle_fade")
    types_by_shot1 = [c["type"] for c in cues if c["time_sec"] < 9.5]
    types_by_shot2 = [c["type"] for c in cues if c["time_sec"] >= 9.5]
    assert "glass_shatter" not in types_by_shot1 and "thunder_crack" not in types_by_shot1, cues
    assert "glass_shatter" in types_by_shot2 and "desk_slam" in types_by_shot2, cues

    # 单拍聚焦有声镜应默认 no_trim=False（允许裁去说完话后的发呆死寂），单拍无声反应镜与多拍整场镜保持 no_trim=True
    s_spoken = prod.normalize_scene_shot({"idx": 1, "length": 158, "beats": [{"at": 0.0, "speaker": "shen", "scale": "two_shot", "line": "看清楚这份公证书。"}]})
    s_silent = prod.normalize_scene_shot({"idx": 2, "length": 124, "beats": [{"at": 0.0, "focus": "lu", "scale": "closeup", "line": ""}]})
    s_multi = prod.normalize_scene_shot({"idx": 3, "length": 345, "beats": [{"at": 0.0, "speaker": "shen", "line": "第一句"}, {"at": 5.0, "speaker": "lu", "line": "第二句"}]})
    assert s_spoken["no_trim"] is False and s_spoken["shot_scale"] == "two_shot", s_spoken
    assert s_silent["no_trim"] is True, s_silent
    assert s_multi["no_trim"] is True, s_multi


def test_silent_gap_subtitle_alignment_no_hang() -> None:
    from filmkit import video as vid
    from filmkit.pipeline import audio_sync

    ff = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory(prefix="filmkit_v58_sub_") as td:
        wav_p = Path(td) / "two_bursts_with_4s_silence.wav"
        # 构造两段人声频段能量（0.5~3.0s 与 7.5~10.0s），中间留出 4.5s 完全无声反应拍空窗
        vid.run([
            ff, "-y", "-v", "error", "-f", "lavfi",
            "-i", "aevalsrc='if(between(t,0.5,3.0)+between(t,7.5,10.0), 0.35*sin(2*PI*420*t)+0.2*sin(2*PI*840*t), 0)':d=11.0:s=16000",
            "-c:a", "pcm_s16le", str(wav_p),
        ])
        aligned = audio_sync.align_clauses_to_audio(
            ff,
            wav_p,
            11.0,
            expected_line="新印上月换了。你敢污蔑军功？",
            asr_result={
                "spoken_text": "新印上月换了。你敢污蔑军功？",
                "segments": [
                    {"start": 0.5, "end": 3.0, "text": "新印上月换了。"},
                    {"start": 7.5, "end": 10.0, "text": "你敢污蔑军功？"},
                ],
            },
        )
        assert len(aligned) == 2, aligned
        # 第一句必须在 ~3.2s 前收起，严禁悬停到 5.25s 污染中间的无声反应镜；第二句必须在 ~7.3s 后才出现
        assert aligned[0][1] <= 3.35, f"第一句字幕悬停在无声反应镜上: {aligned}"
        assert aligned[1][0] >= 7.25, f"第二句字幕提前抢出在无声反应镜上: {aligned}"


if __name__ == "__main__":
    test_cross_project_lora_strict_isolation()
    test_audit_narrative_watchability_catches_all_four_defects()
    test_clean_micro_acting_and_two_shot_prompt()
    test_focused_shots_export_granularity()
    test_sfx_metaphor_false_positives_and_single_beat_trim_flag()
    test_silent_gap_subtitle_alignment_no_hang()
    print("[PASS] v5.8.0/v5.8.2 watchability, anti-turntaking, subtitle & mastering fixes passed!")
