#!/usr/bin/env python3
"""v4.9.2 离线回归测试：
1) 彻底杜绝 MMAudio v2 画面驱动神经拟音在有声对白镜中幻觉出日/韩/英/俄外语乱语；
2) 同剧多角色 ArcFace 生物特征区分度门禁（阻断双主角/正反派撞脸同模开拍）。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit.pipeline import audio_post, vlm_qc


def test_strip_vocal_foley_terms_and_normalize_prompt() -> None:
    raw = (
        "crisp tactical boots on stone, loud metallic clatter of iron abacus, "
        "distant morning market murmur, hushed tactical whisper, frantic yelp, rapid excited breathing"
    )
    cleaned = audio_post.normalize_foley_prompt(raw)
    low = cleaned.lower()
    for banned in ("murmur", "whisper", "yelp", "breathing", "hushed"):
        assert banned not in low, f"提示词仍残留人声触发词 {banned}: {cleaned}"
    assert "iron abacus" in low and "boots" in low
    assert "non-vocal" in low

    zh_cleaned = audio_post.normalize_foley_prompt("呼啸风沙、人群嘈杂、低语、马蹄急停、惊呼、木门吱呀")
    assert "horse hooves" in zh_cleaned and "wooden door" in zh_cleaned
    for banned_zh in ("人群嘈杂", "低语", "惊呼"):
        assert banned_zh not in zh_cleaned


def test_build_foley_graph_hardened_against_foreign_gibberish() -> None:
    g = audio_post.build_foley_graph("mmaudio", "clip.mp4", "iron abacus clatter on wood")
    inp = g["5"]["inputs"]
    assert inp["mask_away_clip"] is True, "MMAudio 必须默认启用 mask_away_clip 避免人脸口型诱发乱语"
    assert float(inp["cfg"]) >= 6.0, f"MMAudio cfg 需 >= 6.0 保证负向提示词生效，实得 {inp['cfg']}"
    neg = str(inp["negative_prompt"]).lower()
    for tok in ("speech", "human voice", "japanese", "korean", "gibberish", "babble", "whispering"):
        assert tok in neg, f"MMAudio negative_prompt 缺少禁词 {tok}: {neg}"

    g_hy = audio_post.build_foley_graph("hunyuan_foley", "clip.mp4", "iron abacus clatter on wood")
    assert "gibberish" in g_hy["3"]["inputs"]["negative_prompt"].lower()


def test_dialogue_shots_skip_neural_foley_by_default() -> None:
    old = os.environ.pop("FILMKIT_NEURAL_FOLEY_ON_DIALOGUE", None)
    try:
        spoken_single = {"idx": 1, "line": "天兵留步，交税三贯！"}
        spoken_beats = {
            "idx": 2,
            "beats": [
                {"at": 0.0, "action": "walks"},
                {"at": 3.0, "speaker": "lin", "line": "这不是军械，是农具。"},
            ],
        }
        silent_action = {"idx": 3, "action": "horse galloping across empty sand dunes", "sound": "horse hooves on sand"}
        silent_beats = {"idx": 4, "beats": [{"at": 0.0, "action": "wind blows sand"}, {"at": 4.0, "action": "spear falls"}]}

        assert audio_post.shot_has_spoken_dialogue(spoken_single) is True
        assert audio_post.shot_has_spoken_dialogue(spoken_beats) is True
        assert audio_post.shot_has_spoken_dialogue(silent_action) is False
        assert audio_post.shot_has_spoken_dialogue(silent_beats) is False

        assert audio_post.should_run_neural_foley_for_shot(spoken_single) is False
        assert audio_post.should_run_neural_foley_for_shot(spoken_beats) is False
        assert audio_post.should_run_neural_foley_for_shot(silent_action) is True
        assert audio_post.should_run_neural_foley_for_shot(silent_beats) is True
        assert audio_post.should_run_neural_foley_for_shot(spoken_beats, force_on_dialogue=True) is True
    finally:
        if old is not None:
            os.environ["FILMKIT_NEURAL_FOLEY_ON_DIALOGUE"] = old


def test_production_and_assemble_both_gate_neural_foley() -> None:
    prod_src = (
        (ROOT / "filmkit" / "production.py").read_text(encoding="utf-8")
        + "\n"
        + (ROOT / "filmkit" / "production_preflight.py").read_text(encoding="utf-8")
    )
    asm_src = (ROOT / "filmkit" / "pipeline" / "assemble.py").read_text(encoding="utf-8")
    assert "should_run_neural_foley_for_shot(" in prod_src
    assert "should_run_neural_foley_for_shot(" in asm_src
    assert "audit_cast_distinctiveness(" in prod_src
    assert "FILMKIT_FAST_TURBO" in prod_src and '"--fast"' in prod_src


def test_audit_cast_distinctiveness_blocks_twin_protagonists() -> None:
    refs = {
        "lin": Path("char_lin.jpg"),
        "lin_young": Path("char_lin_young.jpg"),
        "xie": Path("char_xie.jpg"),
        "zhao": Path("char_zhao.jpg"),
    }
    # 1) 严重撞脸：lin vs xie 余弦相似度 0.64 >= 0.55 -> 阻断；lin vs lin_young 属于同一 person_of 自动豁免
    emb_twin = {
        "lin": [1.0, 0.0, 0.0, 0.0],
        "lin_young": [0.95, 0.3122, 0.0, 0.0],
        "xie": [0.64, 0.7684, 0.0, 0.0],
        "zhao": [0.10, 0.0, 0.995, 0.0],
    }
    res_bad = vlm_qc.audit_cast_distinctiveness(
        refs, person_of={"lin_young": "lin"}, _embeddings=emb_twin,
    )
    assert res_bad["checked"] is True
    assert res_bad["passed"] is False
    assert any("lin vs xie" in c for c in res_bad["collisions"])
    assert all(not ({p["a"], p["b"]} == {"lin", "lin_young"}) for p in res_bad["pairs"])

    # 2) 高区分度阵容：所有不同角色余弦相似度 < 0.45 -> 全部放行
    emb_good = {
        "lin": [1.0, 0.0, 0.0, 0.0],
        "xie": [0.25, 0.9682, 0.0, 0.0],
        "zhao": [0.15, 0.10, 0.9836, 0.0],
    }
    res_ok = vlm_qc.audit_cast_distinctiveness(
        {"lin": Path("a.jpg"), "xie": Path("b.jpg"), "zhao": Path("c.jpg")},
        _embeddings=emb_good,
    )
    assert res_ok["checked"] is True
    assert res_ok["passed"] is True
    assert res_ok["collisions"] == [] and res_ok["warnings"] == []
    assert res_ok["max_sim"] <= 0.30


if __name__ == "__main__":
    test_strip_vocal_foley_terms_and_normalize_prompt()
    test_build_foley_graph_hardened_against_foreign_gibberish()
    test_dialogue_shots_skip_neural_foley_by_default()
    test_production_and_assemble_both_gate_neural_foley()
    test_audit_cast_distinctiveness_blocks_twin_protagonists()
    print("[ALL PASS] v4.9.2 神经拟音防外语乱语 + 同剧撞脸 ArcFace 硬门禁测试全通")
