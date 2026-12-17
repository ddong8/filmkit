#!/usr/bin/env python3
"""《苏东坡黄州打工日记 · 第1集：房梁上的一百五十文》Colab MiniMax-H3 BF16 剧情版全自动制片脚本。

10 镜（8 镜原生标准普通话独白 + 2 镜纯现场拟音电影细节镜）· 成片约 46~48 秒
768x1344 MiniMax-H3 BF16 24 步 · 单主角 ref2va(max) 锁脸 + 第1镜自动提取单一声纹锚点锁声
本机 Apple M4 FaceFusion 真人锁脸 + Gemini ASR 听审与人声波形毫秒字幕对齐 + 30fps 自然胶片剧情版（不超分）

模式：
  preflight  : 0-GPU 全链路预检（校验母版、10 张首帧、ffmpeg/libass、k3s-nas 连通与 worker AST）
  stage      : 同步角色定妆、双场景空景板与 10 镜首帧到 k3s-nas 线上演播台（0 GPU）
  render_h3  : 申请/接管 Colab G4/A100/H100 跑 10 镜 768P BF16 ref2va 原生音画，并在 finally 强制释放停表
  facelock   : 本机 FaceFusion (hyperswap_1b_256 + gpen_bfr_512) 锁住 8 个人脸镜并出 BEFORE/AFTER 对比质检图
  master_h3  : ASR 听审 + 人声波形毫秒字幕对齐 + 30fps 自然胶片剧情版合片，同步线上演播台
  master_raw : 不经锁脸直接压制原始 H3 剧情版（对照用）
  all        : preflight -> stage -> render_h3 -> facelock -> master_h3 全链路跑通
"""
from __future__ import annotations

import ast
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import colab_session
from filmkit import video as vid
from filmkit.pipeline import audio_sync, face_lock
from filmkit.pipeline.verify import verify as verify_film
from filmkit.serve import compute
from filmkit.serve.colab_release import release_colab
from scripts import render_golden_anniversary_ep01_to_05 as base_mod

SERIES_SLUG = "su_dongpo_huangzhou"
SERIES_NAME = "苏东坡黄州打工日记"
EP_SLUG = "ep01"
EP_TITLE = "第1集：房梁上的一百五十文（剧情版）"
SESSION_FILE = Path("/tmp/colab_su_dongpo_session.json")
META_FILE = ROOT / "films" / SERIES_SLUG / "studio_meta.json"
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity/brain/2a81adfe-b579-4cf9-a5a1-406a47937476")
LOCAL_SERIES_DIR = ROOT / "films" / SERIES_SLUG
POD_WORK = f"/data/filmkit/films/_batch_{SERIES_SLUG}"
GEMINI_KEY_FILE = Path.home() / ".secrets" / "gemini_api_key"

VOICE_SU_SHI = (
    "warm, grounded, gently weathered 44-year-old Chinese male scholar voice speaking in clear, natural standard Mainland Mandarin Chinese "
    "with accurate four tones, calm crisp enunciation, zero foreign accent, zero slurred dialect, subtle dry self-deprecating warmth and unhurried conversational cadence"
)

STYLE_SONG_DOC = (
    "Authentic 35mm Chinese historical feature film live-action realism (ARRI Alexa Mini LF, 50mm Cooke lens), "
    "Northern Song Dynasty (1080 AD) humble Huangzhou setting, natural practical daylight and warm oil-lamp/hearth firelight, "
    "real middle-aged skin pores and fine laugh wrinkles, authentic rough hemp fabric texture, zero beauty filter, zero AI gloss, subtle organic handheld breathing"
)

SCENE_LINGAO_ROOM = (
    "Inside Su Shi's humble Northern Song rented wooden room at Lingao Pavilion in Huangzhou: "
    "aged matte lime-plaster wall, dark smoke-stained cedar roof beams with twenty straw-tied bundles of aged bronze copper coins hanging in a row, "
    "slender bamboo forked pole and thick vertical hollowed bamboo coin tube in the corner, worn cedar desk with stone inkstone and rough hemp-paper ledger beside a vertical wooden lattice window overlooking the misty Yangtze River"
)

SCENE_HEARTH_KITCHEN = (
    "Inside a humble Northern Song sheltered earthen-hearth kitchen under the eaves of Lingao Pavilion in Huangzhou: "
    "grey clay wood-burning stove with arched firebox mouth, seasoned matte-black flat-bottomed Song cast-iron pan (tiedang) with rough cedar wood lid, "
    "scarred wooden chopping block, coarse clay salt jar, pale celadon rice-wine pitcher, scallions and ginger, cool misty autumn Yangtze River visible beyond the open eaves"
)

SCENE_MARKET_STALL = (
    "Misty early-morning Northern Song cobblestone street butcher stall in Huangzhou: "
    "damp dark scarred wooden meat counter with oxidized copper coins and raw skin-on marbled pork belly tied with coarse straw twine, "
    "butcher wearing coarse linen apron seen only as weathered hands across the counter with no second face in frame"
)

CHARACTERS_SPEC = [
    {
        "name": "苏轼",
        "role": "主角 · 44 岁贬谪黄州的北宋文豪",
        "look": (
            "44岁北宋中年文人苏轼，圆润方正而带风霜书卷气的汉族面相，宽额朗眉，眼里藏着温和豁达的自嘲笑意，"
            "真实暖黄肤质带细微毛孔与眼角笑纹，面颊清爽仅留极淡自然胡茬；"
            "头戴黑色粗麻纱宋代软顶高帽东坡巾，身穿洗旧石青色粗麻右衽交领直裰配素白内领边与粗麻绳腰带"
        ),
        "voice": "zh-CN-YunyangNeural",
        "asset": "char_su_shi.jpg",
        "slug": "su_shi",
    },
]

SCENES_SPEC = [
    {
        "key": "lingao_room",
        "name": "临皋亭简陋租屋",
        "description": SCENE_LINGAO_ROOM,
        "asset": "scene_lingao_room.jpg",
    },
    {
        "key": "hearth_kitchen",
        "name": "临皋亭檐下土灶",
        "description": SCENE_HEARTH_KITCHEN,
        "asset": "scene_hearth_kitchen.jpg",
    },
]


def _h3_spoken(scene_desc: str, action: str, tone: str, line: str, sound: str) -> str:
    return (
        "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
        f"integrated_multimodal_description: [Shot 1] {STYLE_SONG_DOC}. {scene_desc}. {action} "
        "Keep the exact 44-year-old facial identity, clean-shaven weathered face, matte black Song Dongpo cap, faded slate-indigo coarse hemp robe, and Song-era architecture strictly locked to the first frame throughout; "
        "natural restrained human micro-movements and gentle organic camera breathing; never morph props into modern objects and never cut away to an empty frame. "
        f"Starting promptly around 0.35 seconds and completing EVERY single Chinese character cleanly before the clip ends, speaking in a {VOICE_SU_SHI}, {tone}, (S1) says: <d>[Chinese] {line} </d>\n"
        f"overall_soundscape: {sound}\n"
        "non_diegetic_music: None. Pure authentic historical on-location live sound only, zero background music."
    )


def _h3_silent(scene_desc: str, action: str, sound: str) -> str:
    return (
        "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
        f"integrated_multimodal_description: [Shot 1] {STYLE_SONG_DOC}. {scene_desc}. {action} "
        "Keep all Song-era props, clothing, textures, lighting, and environment strictly locked to the first frame; "
        "tactile realistic physical motion, subtle handheld film breathing, completely silent with NO speech, NO dialogue, and NO narration; never cut away to an empty frame.\n"
        f"overall_soundscape: {sound}\n"
        "non_diegetic_music: None. Pure authentic historical on-location ambient foley sound only, zero background music."
    )


SHOTS: list[dict] = [
    {
        "idx": 1, "scene_key": "lingao_room", "cast": ["苏轼"], "ref_cast": ["苏轼"], "speaker": "苏轼",
        "length": 111, "seed": 68001, "shot_scale": "medium", "camera_angle": "low_angle", "motion": "zoom_in_handheld",
        "line": "停薪贬到黄州，每天只敢花一百五。",
        "acting": "房梁下举竹画叉稳稳挑下一串铜钱，眼角藏着一点自嘲苦笑",
        "prompt": _h3_spoken(
            SCENE_LINGAO_ROOM,
            "Slightly low-angle live-action medium shot inside the dim misty-morning Lingao Pavilion room: Su Shi stands beneath the smoke-stained cedar roof beam holding the slender bamboo forked pole (huacha) in both hands, smoothly unhooking one straw-tied bundle of oxidized bronze copper coins from the row hanging overhead, lowering it gently as he glances toward camera with wry self-deprecating warmth.",
            "with wry, unhurried self-deprecating humor and calm acceptance",
            "停薪贬到黄州，每天只敢花一百五。",
            "Crisp metallic clink of ancient copper coins sliding off the wooden beam onto the bamboo fork, soft coarse hemp sleeve rustle, faint misty river breeze outside the lattice window.",
        ),
    },
    {
        "idx": 2, "scene_key": "lingao_room", "cast": ["苏轼"], "ref_cast": ["苏轼"], "speaker": "苏轼",
        "length": 111, "seed": 68002, "shot_scale": "medium_close", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "月初挂上房梁，早晨用叉挑下一串。",
        "acting": "坐回旧杉木案前，将铜钱搁在麻纸账册旁，慢条斯理拆开草绳活结",
        "prompt": _h3_spoken(
            SCENE_LINGAO_ROOM,
            "Intimate eye-level medium close-up at the worn cedar writing desk in cool misty morning side-light from the vertical lattice window: Su Shi sits calmly resting the freshly picked bundle of copper coins beside the open rough hemp-paper ledger, his weathered fingers loosening the straw twine knot naturally as he speaks with relaxed everyday candor.",
            "calm, matter-of-fact, slightly amused like chatting with an old friend",
            "月初挂上房梁，早晨用叉挑下一串。",
            "Soft wooden thud and metallic clatter of copper coins resting onto the old cedar desk, gentle dry rustle of straw twine and hemp paper.",
        ),
    },
    {
        "idx": 3, "scene_key": "lingao_room", "cast": ["苏轼"], "ref_cast": ["苏轼"], "speaker": "苏轼",
        "length": 111, "seed": 68003, "shot_scale": "close_up", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "省下几文存竹筒，万一有老友来呢。",
        "acting": "捻起几枚铜钱轻轻投入墙角大毛竹筒，听着清脆回声眼角泛起温柔盼头",
        "prompt": _h3_spoken(
            SCENE_LINGAO_ROOM,
            "Tight intimate close-up in the corner of the humble room: Su Shi leans slightly over the thick vertical hollowed old bamboo coin tube, gently dropping five aged bronze copper coins one by one into the bamboo opening, pausing a fraction of a second to hear the hollow clink with quiet tender hospitality lighting his eyes as he speaks.",
            "warm, tender, with quiet pride and fond longing for an old friend's visit",
            "省下几文存竹筒，万一有老友来呢。",
            "Clear resonant hollow clink-clank of copper coins dropping down inside a thick dry bamboo tube, gentle soft exhale, quiet wooden room acoustics.",
        ),
    },
    {
        "idx": 4, "scene_key": "", "cast": [], "ref_cast": [], "speaker": "",
        "length": 95, "seed": 68004, "shot_scale": "close_up", "camera_angle": "high_angle", "motion": "zoom_in_handheld",
        "line": "",
        "acting": "晨雾早市肉案前，铜钱落板叮当响，粗草绳拎起一块肥瘦相间的带皮五花肉",
        "prompt": _h3_silent(
            SCENE_MARKET_STALL,
            "Grounded tactile close-up at the misty morning Song market butcher counter (hands and forearms only, no faces): weathered fingers in a faded slate-indigo coarse hemp sleeve set several oxidized copper coins crisply onto the damp scarred wooden counter, while the butcher's rough hand slides over a glistening marbled slab of fresh skin-on pork belly tied with coarse straw twine and Su Shi's hand lifts it firmly by the twine loop.",
            "Crisp clink of copper coins placed on damp hardwood counter, taut straw twine tightening around fresh pork belly, very faint distant morning village footsteps and cool autumn breeze.",
        ),
    },
    {
        "idx": 5, "scene_key": "hearth_kitchen", "cast": ["苏轼"], "ref_cast": ["苏轼"], "speaker": "苏轼",
        "length": 107, "seed": 68005, "shot_scale": "medium_close", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "黄州猪肉贱如土，偏偏没人会炖。",
        "acting": "挽起宽袖站在檐下土灶木案边，端详刚买回的五花肉，眉眼透着发现宝藏的得意",
        "prompt": _h3_spoken(
            SCENE_HEARTH_KITCHEN,
            "Natural medium close-up inside the humble eaves kitchen in cool riverside autumn daylight: Su Shi with his slate-indigo coarse hemp wide sleeves neatly tied back at the wrists stands beside the wooden chopping block, gently turning the fresh marbled skin-on pork belly beside fresh scallions and ginger, smiling with bright mischievous scholar's delight as he speaks.",
            "lightly amused, appreciative, with playful pride of a connoisseur",
            "黄州猪肉贱如土，偏偏没人会炖。",
            "Soft damp slap of pork belly settled onto the scarred wood chopping block, light hemp sleeve movement, gentle riverside autumn breeze outside.",
        ),
    },
    {
        "idx": 6, "scene_key": "hearth_kitchen", "cast": ["苏轼"], "ref_cast": ["苏轼"], "speaker": "苏轼",
        "length": 111, "seed": 68006, "shot_scale": "close_up", "camera_angle": "high_angle", "motion": "zoom_in_handheld",
        "line": "铁铛洗净少放水，切两段葱泼黄酒。",
        "acting": "伏身土灶黑铁铛旁，利落码好肉块葱姜，提粗青瓷壶缓倾一注琥珀黄酒",
        "prompt": _h3_spoken(
            SCENE_HEARTH_KITCHEN,
            "High-angle intimate close-up over the clean seasoned matte-black flat-bottomed Song cast-iron pan (tiedang) on the grey clay stove: Su Shi leans naturally in upper frame wearing his black Dongpo cap and tied-back slate-indigo hemp sleeves, smoothly tilting the pale celadon stoneware pitcher to pour a steady glistening amber stream of rice wine over neatly arranged raw pork belly squares, bruised ginger, and cut green scallions in shallow water as he speaks calmly.",
            "steady, practical, savoring every culinary step with calm precision",
            "铁铛洗净少放水，切两段葱泼黄酒。",
            "Gentle clear pouring splash of rice wine into shallow water in a heavy iron pan, faint ceramic clink, quiet rustic kitchen ambience.",
        ),
    },
    {
        "idx": 7, "scene_key": "hearth_kitchen", "cast": ["苏轼"], "ref_cast": ["苏轼"], "speaker": "苏轼",
        "length": 111, "seed": 68007, "shot_scale": "close_up", "camera_angle": "low_angle", "motion": "zoom_in_handheld",
        "line": "把火压成暗炭烟，千万急不得催它。",
        "acting": "蹲在灰泥灶口前拿树枝压散明火，暖橘炭光照亮带细纹侧脸，神情格外笃定耐心",
        "prompt": _h3_spoken(
            SCENE_HEARTH_KITCHEN,
            "Low-angle atmospheric close-up crouching beside the arched firebox mouth of the grey clay stove: warm glowing orange charcoal firelight illuminates Su Shi's weathered cheekbones and eye wrinkles against cool riverside shadows. Using a charred wooden twig carefully in his right hand, he presses down bright flames into calm glowing dark-red embers sending up a delicate wisp of thin woodsmoke, speaking softly with deep patience.",
            "unhurried, deeply patient, gentle philosophical calm",
            "把火压成暗炭烟，千万急不得催它。",
            "Soft crackle and muffled hiss of wood embers gently pressed down with a twig, low warm firebox rumble, steady calm breath.",
        ),
    },
    {
        "idx": 8, "scene_key": "hearth_kitchen", "cast": [], "ref_cast": [], "speaker": "",
        "length": 95, "seed": 68008, "shot_scale": "extreme_close", "camera_angle": "high_angle", "motion": "zoom_in_handheld",
        "line": "",
        "acting": "暮色渐起，缓缓掀开厚重粗木盖，温热白汽散开，琥珀红亮的五花肉在浓汁里微沸颤动",
        "prompt": _h3_silent(
            SCENE_HEARTH_KITCHEN,
            "Extreme tactile culinary macro close-up at cool blue dusk inside the humble clay-hearth kitchen (hand and iron pan only, no face): a weathered hand emerging from a tied-back faded slate-indigo coarse hemp sleeve slowly lifts the heavy rough-hewn cedar wooden pot lid off the matte-black flat-bottomed cast-iron pan; luminous white steam billows gently upward and dissipates to reveal glistening deep-amber caramelized squares of tender braised skin-on pork belly gently trembling in rich slowly bubbling dark sauce.",
            "Soft wooden friction of heavy pot lid lifted, rich gentle simmering bubble of thick braised pork glaze, warm hiss of rising steam, soft evening river breeze.",
        ),
    },
    {
        "idx": 9, "scene_key": "lingao_room", "cast": ["苏轼"], "ref_cast": ["苏轼"], "speaker": "苏轼",
        "length": 107, "seed": 68009, "shot_scale": "medium_close", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "等火候足了，日子自然就香了。",
        "acting": "清油灯暖光下夹起琥珀红肉盖上热糙米饭，慢尝一口，紧绷一天的眉眼彻底舒展微笑",
        "prompt": _h3_spoken(
            SCENE_LINGAO_ROOM,
            "Warm intimate evening medium close-up at the worn cedar desk inside Lingao Pavilion lit softly by the flickering clay oil lamp against cool indigo dusk at the window: holding the humble pale-grey celadon bowl of steaming coarse rice in his left hand, Su Shi uses bamboo chopsticks to place a glistening amber piece of tender braised pork atop the rice, lifts a small bite to taste and lets a genuine relaxed smile crinkle around his eyes before speaking softly.",
            "deeply comforted, serene, warm genuine inner peace",
            "等火候足了，日子自然就香了。",
            "Soft clink of bamboo chopsticks against celadon rice bowl, faint gentle evening breeze outside the wooden lattice window, quiet warm room ambience.",
        ),
    },
    {
        "idx": 10, "scene_key": "lingao_room", "cast": ["苏轼"], "ref_cast": ["苏轼"], "speaker": "苏轼",
        "length": 115, "seed": 68010, "shot_scale": "medium", "camera_angle": "eye_level", "motion": "zoom_out",
        "line": "俸禄见底又如何，今晚这碗值千金。",
        "acting": "饭后推开半扇直棂木窗望向暮色长江，夜风轻拂石青衣袖与帽带，回眸从容一笑",
        "prompt": _h3_spoken(
            SCENE_LINGAO_ROOM,
            "Poetic cinematic medium shot inside Lingao Pavilion at blue-hour twilight with the small clay oil lamp glowing warmly behind on the cedar desk beneath the hanging ceiling coin strings: Su Shi stands by the open Song wooden lattice casement as cool night wind gently stirs his faded slate-indigo coarse hemp sleeves and Dongpo cap ribbons, gazing briefly out toward the vast misty dark-blue Yangtze River then turning calmly toward camera with luminous, unshakeable serenity as he speaks.",
            "broad-minded, luminous, quietly triumphant and completely at peace",
            "俸禄见底又如何，今晚这碗值千金。",
            "Soft creak of open wooden window latch, distant vast gentle roar of night wind over the Yangtze River, soft flutter of coarse hemp fabric, quiet tranquil night air.",
        ),
    },
]

# 仅对含主角清晰人脸的 8 个镜头做真人锁脸（s04 纯手部买肉、s08 纯揭盖美食跳过）
FACELOCK_SHOT_IDS = [1, 2, 3, 5, 6, 7, 9, 10]


def preflight() -> None:
    print("=== [PREFLIGHT] Su Dongpo Huangzhou Ep01 (0-GPU check) ===", flush=True)
    assets_dir = LOCAL_SERIES_DIR / "assets"
    kf_dir = LOCAL_SERIES_DIR / EP_SLUG / "keyframes"
    for ch in CHARACTERS_SPEC:
        p = assets_dir / ch["asset"]
        assert p.is_file() and p.stat().st_size > 20_000, f"missing char asset: {p}"
    for sc in SCENES_SPEC:
        p = assets_dir / sc["asset"]
        assert p.is_file() and p.stat().st_size > 20_000, f"missing scene plate: {p}"
    for s in SHOTS:
        p = kf_dir / f"shot_{s['idx']:02d}.jpg"
        assert p.is_file() and p.stat().st_size > 20_000, f"missing keyframe: {p}"
    ff = vid.find_ffmpeg(None)
    assert vid.has_subtitles_filter(ff), f"ffmpeg missing libass: {ff}"
    kube, pod = base_mod._kube_pod()
    manifest = build_manifest()
    ast.parse(_pod_worker_code("https://dry-run.trycloudflare.com", json.dumps(manifest, ensure_ascii=False)))
    ast.parse(compute._build_launch_code("dry_tok", with_indextts=False, dual_worker=False))
    ast.parse(compute._build_setup_code(["h3_bf16", "h3_ref2va_bf16"], use_gdrive_cache=False, with_indextts=False, enable_h3_safe_sage=False))
    print(f"  [OK] 1 char + 2 empty scenes + 10 keyframes + ffmpeg(libass) + pod={pod} + worker/colab AST OK", flush=True)


def stage_to_pod() -> dict:
    kube, pod = base_mod._kube_pod()
    assets_dir = LOCAL_SERIES_DIR / "assets"
    kf_dir = LOCAL_SERIES_DIR / EP_SLUG / "keyframes"
    pod_ep = f"/data/filmkit/films/{SERIES_SLUG}_{EP_SLUG}"
    pod_assets = f"/data/filmkit/assets/{SERIES_SLUG}"
    pod_voices = f"{POD_WORK}/voice_anchors"

    subprocess.run(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--",
         "mkdir", "-p", f"{pod_ep}/keyframes", f"{pod_ep}/clips_h3", f"{pod_ep}/clips_facelock",
         f"{pod_assets}/characters", f"{pod_assets}/scenes", pod_voices],
        check=True,
    )
    for ch in CHARACTERS_SPEC:
        subprocess.run(
            ["kubectl", "--kubeconfig", kube, "-n", "memento", "cp",
             str(assets_dir / ch["asset"]), f"memento/{pod}:{pod_assets}/characters/{ch['asset']}"],
            check=True,
        )
    for sc in SCENES_SPEC:
        subprocess.run(
            ["kubectl", "--kubeconfig", kube, "-n", "memento", "cp",
             str(assets_dir / sc["asset"]), f"memento/{pod}:{pod_assets}/scenes/{sc['asset']}"],
            check=True,
        )
    for s in SHOTS:
        subprocess.run(
            ["kubectl", "--kubeconfig", kube, "-n", "memento", "cp",
             str(kf_dir / f"shot_{s['idx']:02d}.jpg"), f"memento/{pod}:{pod_ep}/keyframes/shot_{s['idx']:02d}.jpg"],
            check=True,
        )

    story_text = (
        "北宋元丰三年，44岁的苏东坡被贬黄州，官俸断绝。他把每月四千五百文分成三十串挂在临皋亭屋梁上，"
        "每天清晨用竹画叉挑下一串限额开销，省下几文存进墙角大毛竹筒留待老友来访。"
        "早市花十文买回带皮五花肉，在檐下土灶洗净黑铁铛、少放水、加姜葱泼黄酒，用树枝压住明火只留暗红炭烟慢煨。"
        "暮色降临掀盖满屋肉香，油灯下一块红亮东坡肉配热糙米饭，推窗望向暮色长江，俸禄见底却自有千金从容。"
    )
    payload = {
        "series_slug": SERIES_SLUG,
        "series_name": SERIES_NAME,
        "ep_slug": EP_SLUG,
        "ep_title": EP_TITLE,
        "style": STYLE_SONG_DOC,
        "story_text": story_text,
        "characters": CHARACTERS_SPEC,
        "scenes": SCENES_SPEC,
        "shots": [
            {
                "idx": s["idx"],
                "scene_key": s["scene_key"],
                "cast": s["cast"],
                "speaker": s["speaker"],
                "length": s["length"],
                "seed": s["seed"],
                "duration": round(s["length"] / 24.0, 2),
                "shot_scale": s["shot_scale"],
                "camera_angle": s["camera_angle"],
                "motion": s["motion"],
                "dialogue": f"{s['speaker']}：{s['line']}" if (s["speaker"] and s["line"]) else "",
                "subtitle": s["line"],
                "acting": s["acting"],
                "prompt": s["prompt"],
            }
            for s in SHOTS
        ],
    }

    sync_py = f"""
import json, sys
from pathlib import Path
sys.path.insert(0, '/app')
from filmkit.serve.studio_store import StudioStore

data = json.loads({json.dumps(json.dumps(payload, ensure_ascii=False))})
s = StudioStore(Path('/data/filmkit/.filmkit_serve/studio.db'))
proj = next((p for p in s.list_projects() if p['slug'] == data['series_slug']), None)
if not proj:
    proj = s.create_project(data['series_name'], slug=data['series_slug'], style=data['style'], aspect='vertical', default_engine='h3', preset='costume_drama')
else:
    s.update_project(proj['id'], name=data['series_name'], style=data['style'], preset='costume_drama')

existing_chars = {{c['name']: c for c in s.list_characters(proj['id'])}}
for ch in data['characters']:
    ref_rel = f"assets/{{data['series_slug']}}/characters/{{ch['asset']}}"
    if ch['name'] not in existing_chars:
        created = s.create_character(proj['id'], ch['name'], role=ch['role'], look=ch['look'], voice=ch['voice'])
        s.update_character(created['id'], reference_path=ref_rel)
    else:
        s.update_character(existing_chars[ch['name']]['id'], role=ch['role'], look=ch['look'], voice=ch['voice'], reference_path=ref_rel)

existing_scenes = {{sc['name']: sc for sc in s.list_scenes(proj['id'])}}
scene_key_to_id = {{}}
for sc in data['scenes']:
    ref_rel = f"assets/{{data['series_slug']}}/scenes/{{sc['asset']}}"
    if sc['name'] not in existing_scenes:
        created = s.create_scene(proj['id'], sc['name'], description=sc['description'], reference_path=ref_rel)
        scene_key_to_id[sc['key']] = created['id']
    else:
        s.update_scene(existing_scenes[sc['name']]['id'], description=sc['description'], reference_path=ref_rel)
        scene_key_to_id[sc['key']] = existing_scenes[sc['name']]['id']

eps = s.list_episodes(proj['id'])
ep = next((e for e in eps if e['slug'] == data['ep_slug']), None)
if not ep:
    ep = s.create_episode(proj['id'], title=data['ep_title'], slug=data['ep_slug'], aspect='vertical', engine='h3', story_text=data['story_text'], subtitle_preset='cinema_sub', export_profile='clean_film')
else:
    s.update_episode(ep['id'], title=data['ep_title'], story_text=data['story_text'], export_profile='clean_film', subtitle_preset='cinema_sub')

shots = s.replace_episode_shots(ep['id'], [
    {{
        'shot_type': 'comfy',
        'duration': sh['duration'],
        'motion': sh['motion'],
        'cast': sh['cast'],
        'dialogue': sh['dialogue'],
        'subtitle': sh['subtitle'],
        'prompt': sh['prompt'],
        'shot_scale': sh['shot_scale'],
        'camera_angle': sh['camera_angle'],
        'acting': sh['acting'],
        'scene_id': scene_key_to_id.get(sh['scene_key'], ''),
        'lip_sync': bool(sh['dialogue']),
    }}
    for sh in data['shots']
])
for sh_row, sh_meta in zip(shots, data['shots']):
    kf_rel = f"films/{{data['series_slug']}}_{{data['ep_slug']}}/keyframes/shot_{{sh_meta['idx']:02d}}.jpg"
    if (Path('/data/filmkit') / kf_rel).is_file():
        s.add_shot_candidate(sh_row['id'], path=kf_rel, kind='image', source='gemini_song_v1')
s.close()
print('STAGE_META:' + json.dumps({{'project_id': proj['id'], 'episode_id': ep['id'], 'shot_count': len(shots), 'scene_count': len(scene_key_to_id)}}, ensure_ascii=False))
"""
    res = subprocess.run(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", sync_py],
        capture_output=True, text=True, check=True,
    )
    meta = {}
    for ln in res.stdout.splitlines():
        if ln.startswith("STAGE_META:"):
            meta = json.loads(ln[len("STAGE_META:"):])
    META_FILE.parent.mkdir(parents=True, exist_ok=True)
    META_FILE.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"STAGED_TO_POD: {meta}", flush=True)
    return meta


def build_manifest() -> dict:
    return {
        "series_slug": SERIES_SLUG,
        "shots": [
            {
                "idx": s["idx"],
                "cast": s.get("ref_cast", s["cast"]),
                "speaker": s["speaker"],
                "length": s["length"],
                "seed": s["seed"],
                "prompt": s["prompt"],
                "line": s["line"],
            }
            for s in SHOTS
        ],
    }


def _pod_worker_code(comfy_url: str, manifest_json: str) -> str:
    return f"""#!/usr/bin/env python3
import json, os, shutil, sys, time
from pathlib import Path
sys.path.insert(0, '/app')
from filmkit import graphs, video as vid
from filmkit.comfy import ComfyClient

COMFY_URL = {comfy_url!r}.rstrip('/')
MANIFEST = json.loads({manifest_json!r})
WORK = Path({POD_WORK!r})
WORK.mkdir(parents=True, exist_ok=True)
LOG_FILE = WORK / "runner.log"
QC_FILE = WORK / "qc_scores.json"
ANCHOR_DIR = WORK / "voice_anchors"
ANCHOR_DIR.mkdir(parents=True, exist_ok=True)
EP_DIR = Path(f"/data/filmkit/films/{SERIES_SLUG}_{EP_SLUG}")
CLIPS_DIR = EP_DIR / "clips_h3"
CLIPS_DIR.mkdir(parents=True, exist_ok=True)

def log(msg):
    line = f"[{{time.strftime('%H:%M:%S')}}] {{msg}}"
    print(line, flush=True)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(line + "\\n")

def upload_unique(client, src_path: Path, remote_name: str) -> str:
    stage = Path("/tmp/sdp_unique_uploads")
    stage.mkdir(parents=True, exist_ok=True)
    dst = stage / remote_name
    if not dst.exists() or dst.stat().st_size != src_path.stat().st_size:
        dst.write_bytes(src_path.read_bytes())
    for attempt in range(3):
        try:
            res = client.upload(dst)
            return res["name"] if isinstance(res, dict) else str(res)
        except Exception:
            if attempt == 2:
                raise
            time.sleep(3)
    raise RuntimeError(f"upload failed: {{remote_name}}")

def main():
    t_all = time.time()
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    client = None
    models_fl = None
    models_ref = None
    for attempt in range(45):
        try:
            c = ComfyClient(COMFY_URL, timeout=180)
            c.system_stats()
            models_fl, _ = graphs.resolve_all(
                c, {{"engine": "h3", "diffusion": "pruned_bf16", "encoder": "int8"}}, with_upscale=False
            )
            ref2va_unet = graphs.resolve_ref2va_model(c, wanted="ref2va_bf16")
            if ref2va_unet and c.has_node("MiniMaxH3ReferenceToVideo") and c.has_node("MiniMaxH3AddGuide"):
                models_ref, _ = graphs.resolve_all(
                    c, {{"engine": "h3", "use_ref2va": True, "diffusion": ref2va_unet, "encoder": "int8"}}, with_upscale=False
                )
            client = c
            log(f"READY {{COMFY_URL}} | fl2va={{models_fl['diffusion']}} | enc={{models_fl['encoder']}} | ref2va={{models_ref['diffusion'] if models_ref else None}} | sage={{c.has_node('LiaowuMiniMaxH3SafeSageAttentionPatch')}}")
            break
        except Exception as e:
            log(f"WAIT_TUNNEL ({{attempt+1}}/45): {{e}}")
            time.sleep(3)
    if client is None:
        raise RuntimeError("ComfyUI tunnel unreachable")

    speaker_anchors = {{}}
    uploaded_anchors = {{}}
    for wav in ANCHOR_DIR.glob("*.wav"):
        if wav.stat().st_size > 16_000:
            speaker_anchors[wav.stem] = wav
            log(f"[VOICE ANCHOR] preloaded '{{wav.stem}}' ({{wav.stat().st_size//1024}}KB WAV)")

    qc_scores = json.loads(QC_FILE.read_text(encoding="utf-8")) if QC_FILE.is_file() else {{}}

    def _maybe_save_anchor(speaker, raw_mp4):
        if not speaker or speaker in speaker_anchors:
            return
        dst = ANCHOR_DIR / f"{{speaker}}.wav"
        ok = vid.extract_voice_anchor(ff, raw_mp4, dst, duration=4.0, ffprobe=fp)
        if ok and dst.is_file() and dst.stat().st_size > 16_000:
            speaker_anchors[speaker] = dst
            log(f"[VOICE ANCHOR] locked '{{speaker}}' -> {{dst.stat().st_size//1024}}KB WAV")

    def _get_anchor_name(speaker):
        if not speaker:
            return None
        wav = speaker_anchors.get(speaker)
        if not wav or not wav.is_file():
            return None
        if speaker in uploaded_anchors:
            return uploaded_anchors[speaker]
        nm = upload_unique(client, wav, f"sdp_voice_{{abs(hash(speaker))%100000}}.wav")
        uploaded_anchors[speaker] = nm
        return nm

    use_sage = client.has_node("LiaowuMiniMaxH3SafeSageAttentionPatch")
    CHAR_ASSETS_DIR = Path(f"/data/filmkit/assets/{SERIES_SLUG}/characters")
    CHAR_FILES = {{"苏轼": CHAR_ASSETS_DIR / "char_su_shi.jpg"}}
    uploaded_chars = {{}}
    def _get_char_refs(cast_list):
        names, labels = [], []
        for nm in (cast_list or []):
            p = CHAR_FILES.get(nm)
            if p and p.is_file():
                if nm not in uploaded_chars:
                    uploaded_chars[nm] = upload_unique(client, p, f"sdp_char_{{p.stem}}.jpg")
                names.append(uploaded_chars[nm])
                labels.append(nm)
        return names, labels

    total = len(MANIFEST["shots"])
    done_n = 0
    for s in MANIFEST["shots"]:
        idx = s["idx"]
        raw_mp4 = CLIPS_DIR / f"shot_{{idx:02d}}_h3_768p_bf16.mp4"
        if raw_mp4.is_file() and raw_mp4.stat().st_size > 200_000 and vid.mp4_valid(raw_mp4, ff, fp):
            _maybe_save_anchor(s["speaker"], raw_mp4)
            done_n += 1
            log(f"[s{{idx:02d}}] CACHED ({{raw_mp4.stat().st_size/1024/1024:.2f}} MB) [{{done_n}}/{{total}}]")
            continue

        kf_path = EP_DIR / "keyframes" / f"shot_{{idx:02d}}.jpg"
        kf_name = upload_unique(client, kf_path, f"sdp_kf_{{idx:02d}}.jpg")
        au_name = _get_anchor_name(s["speaker"])
        char_ref_names, char_ref_labels = _get_char_refs(s.get("cast"))
        base_prompt = s["prompt"]
        cfg_h3 = {{
            "width": 768,
            "height": 1344,
            "fps": 24,
            "steps": 24,
            "sampler": "res_multistep",
            "scheduler": "simple",
            "ref_image_size": "max",
            "h3_safe_sage_attention": use_sage,
        }}

        def _render_candidate(cur_prompt: str, cur_seed: int, dst_file: Path) -> str:
            last_err = None
            for retry in range(3):
                try:
                    sd = cur_seed + retry * 1000
                    if models_ref and (au_name or char_ref_names):
                        p_use = cur_prompt
                        if char_ref_names:
                            p_use = p_use.replace(
                                "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\\n\\n",
                                "",
                            )
                            id_clauses = [
                                f"<Picture {{i}}> is the exact real-life facial identity, bone structure, age, clean-shaven weathered cheeks, black Song Dongpo cap, and faded slate-indigo coarse hemp robe of {{lbl}}; strictly preserve the exact face of <Picture {{i}}> across every frame without morphing."
                                for i, lbl in enumerate(char_ref_labels, 1)
                            ]
                            if au_name and "<Audio 1>" not in p_use:
                                id_clauses.append("The calm standard Mandarin voice timbre of <Audio 1> is strictly matched for (S1).")
                            p_use = " ".join(id_clauses) + "\\n\\n" + p_use
                        elif au_name and "<Audio 1>" not in p_use:
                            p_use = p_use.replace(
                                "<Picture 1> (from [Shot 1]) is fully referenced.",
                                "<Picture 1> (from [Shot 1]) is fully referenced. The calm standard Mandarin voice timbre of <Audio 1> is strictly matched for (S1).",
                            )
                        g = graphs.h3_reference_graph(
                            cfg_h3, models_ref, p_use, sd, s["length"], char_ref_names,
                            f"sdp_s{{idx:02d}}_ref", ref_audio_names=([au_name] if au_name else None), first_frame=kf_name,
                        )
                        mtag = "comfy_h3_ref2va"
                    else:
                        g = graphs.h3_graph(
                            cfg_h3, models_fl, cur_prompt, sd, s["length"],
                            f"sdp_s{{idx:02d}}_fl", first_frame=kf_name,
                        )
                        mtag = "comfy_h3"
                    pid = client.submit(g)
                    log(f"[s{{idx:02d}}] SUBMITTED ({{mtag}}, refs={{char_ref_labels}}, audio={{bool(au_name)}}, {{s['length']}}f) pid={{pid}}")
                    entry = client.wait(pid, timeout=1800)
                    outs = client.outputs(entry, kinds=("videos", "gifs", "images"))
                    if not outs:
                        raise RuntimeError("no video output")
                    client.download(outs[0], dst_file)
                    if not vid.mp4_valid(dst_file, ff, fp):
                        raise RuntimeError("invalid mp4")
                    return mtag
                except Exception as e:
                    last_err = e
                    msg = str(e)
                    if cfg_h3.get("h3_safe_sage_attention") and any(k in msg for k in ("SafeSageAttention", "per_channel_fp8", "KJNodes")):
                        cfg_h3["h3_safe_sage_attention"] = False
                        log(f"[s{{idx:02d}}] SafeSage fallback to False")
                    log(f"[s{{idx:02d}}] RETRY {{retry+1}} ERR: {{e}}")
                    try:
                        client.free()
                    except Exception:
                        pass
                    time.sleep(4)
            raise RuntimeError(f"shot {{idx:02d}} failed: {{last_err}}")

        t0 = time.time()
        mtag = _render_candidate(base_prompt, int(s["seed"]), raw_mp4)
        qc_scores[str(idx)] = f"{{mtag}}:bf16_768p_24s"
        QC_FILE.write_text(json.dumps(qc_scores, ensure_ascii=False, indent=2), encoding="utf-8")
        _maybe_save_anchor(s["speaker"], raw_mp4)
        done_n += 1
        log(f"[s{{idx:02d}}] DONE {{raw_mp4.stat().st_size/1024/1024:.2f}} MB in {{time.time()-t0:.1f}}s src={{qc_scores[str(idx)]}} [{{done_n}}/{{total}}]")

    log(f"=== SU_DONGPO_HUANGZHOU 10/10 BF16 768P DONE in {{(time.time()-t_all)/60:.1f}} min ===")
    (WORK / "DONE.marker").write_text(json.dumps({{"ok": True, "elapsed_min": round((time.time()-t_all)/60, 2)}}), encoding="utf-8")
    (WORK / "ERROR.marker").unlink(missing_ok=True)

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        log(f"FATAL: {{exc}}")
        (WORK / "ERROR.marker").write_text(str(exc), encoding="utf-8")
        raise
"""


def _clean_pod_work(kube: str, pod: str) -> None:
    kill_old_py = (
        "import os, pathlib, signal\n"
        f"work = pathlib.Path({POD_WORK!r})\n"
        "work.mkdir(parents=True, exist_ok=True)\n"
        "me = os.getpid()\n"
        "target = str(work / 'worker.py').encode()\n"
        "for p in pathlib.Path('/proc').iterdir():\n"
        "    if not p.name.isdigit():\n"
        "        continue\n"
        "    pid = int(p.name)\n"
        "    if pid == me:\n"
        "        continue\n"
        "    try:\n"
        "        parts = (p / 'cmdline').read_bytes().split(b'\\x00')\n"
        "        if b'-c' not in parts and any(target in x for x in parts):\n"
        "            os.kill(pid, signal.SIGTERM)\n"
        "    except Exception:\n"
        "        pass\n"
        "for fn in ('DONE.marker', 'ERROR.marker', 'runner.log', 'worker_stderr.log', 'worker.pid'):\n"
        "    (work / fn).unlink(missing_ok=True)\n"
        "print('CLEAN_POD_OK')\n"
    )
    subprocess.run(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", kill_old_py],
        check=True,
    )


def _wait_pod_worker(kube: str, pod: str, timeout_sec: float = 14400.0) -> None:
    printed = 0
    exited_strikes = 0
    deadline = time.time() + timeout_sec
    poll_py = (
        "import os, pathlib\n"
        f"work = pathlib.Path({POD_WORK!r})\n"
        "log_f = work / 'runner.log'\n"
        "if log_f.is_file():\n"
        "    print(log_f.read_text(encoding='utf-8', errors='ignore'), end='')\n"
        "print('\\n___MARKER___')\n"
        "pid_f = work / 'worker.pid'\n"
        "alive = False\n"
        "if pid_f.is_file():\n"
        "    try:\n"
        "        pid = int(pid_f.read_text().strip())\n"
        "        os.kill(pid, 0)\n"
        "        alive = (b'worker.py' in pathlib.Path(f'/proc/{pid}/cmdline').read_bytes())\n"
        "    except Exception:\n"
        "        alive = False\n"
        "if (work / 'DONE.marker').is_file():\n"
        "    print('DONE')\n"
        "elif (work / 'ERROR.marker').is_file():\n"
        "    print('ERROR')\n"
        "    print((work / 'ERROR.marker').read_text(encoding='utf-8', errors='ignore'))\n"
        "elif alive:\n"
        "    print('RUNNING')\n"
        "else:\n"
        "    print('EXITED')\n"
        "    err_f = work / 'worker_stderr.log'\n"
        "    if err_f.is_file():\n"
        "        print(err_f.read_text(encoding='utf-8', errors='ignore')[-1200:])\n"
    )
    while time.time() < deadline:
        try:
            res = subprocess.run(
                ["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", poll_py],
                capture_output=True, text=True, timeout=30,
            )
            if res.returncode == 0:
                parts = res.stdout.split("\n___MARKER___\n", 1)
                log_lines = [ln for ln in parts[0].splitlines() if ln.strip()]
                if len(log_lines) > printed:
                    for ln in log_lines[printed:]:
                        print(ln, flush=True)
                    printed = len(log_lines)
                status_block = (parts[1] if len(parts) > 1 else "").strip()
                first_line = status_block.splitlines()[0].strip() if status_block else ""
                if first_line == "DONE":
                    return
                if first_line == "ERROR":
                    raise RuntimeError(f"Pod worker failed: {status_block}")
                if first_line == "RUNNING":
                    exited_strikes = 0
                elif first_line == "EXITED":
                    exited_strikes += 1
                    if exited_strikes >= 2:
                        raise RuntimeError(f"Pod worker exited unexpectedly:\n{status_block}")
        except RuntimeError:
            raise
        except Exception as exc:
            print(f"[poll-retry] {exc}", flush=True)
        time.sleep(15.0)
    raise RuntimeError(f"Pod worker timed out after {timeout_sec:.0f}s")


def run_on_comfy_url(comfy_url: str) -> None:
    kube, pod = base_mod._kube_pod()
    _clean_pod_work(kube, pod)
    manifest = build_manifest()
    worker_src = _pod_worker_code(comfy_url, json.dumps(manifest, ensure_ascii=False))
    local_worker = LOCAL_SERIES_DIR / "_pod_worker.py"
    local_worker.parent.mkdir(parents=True, exist_ok=True)
    local_worker.write_text(worker_src, encoding="utf-8")
    subprocess.run(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(local_worker), f"memento/{pod}:{POD_WORK}/worker.py"],
        check=True,
    )
    print(f"=== Launching 10-shot Su Dongpo Huangzhou H3 BF16 768P worker on {comfy_url} ===", flush=True)
    subprocess.run(
        [
            "kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--",
            "sh", "-c",
            f"nohup python3 -u {POD_WORK}/worker.py >{POD_WORK}/worker_stderr.log 2>&1 < /dev/null & echo $! > {POD_WORK}/worker.pid; sleep 1",
        ],
        check=True,
    )
    _wait_pod_worker(kube, pod, timeout_sec=14400.0)


def render_h3_bf16_768p() -> None:
    env_comfy = (os.environ.get("FILMKIT_COMFY_URL") or "").strip().rstrip("/")
    if env_comfy:
        run_on_comfy_url(env_comfy)
        return

    cli_session = ""
    cli_endpoint = ""
    control_url = ""
    control_token = ""
    need_release = False
    try:
        sess = colab_session.open_gpu_session(
            log=lambda m: print(m, flush=True),
            gpu_order=os.environ.get("FILMKIT_COLAB_GPUS") or "G4,A100,H100",
            session=os.environ.get("FILMKIT_COLAB_SESSION") or "filmkit-dongpo",
        )
        try:
            cli_session = sess.cli_session_name
            env_code = base_mod._build_env_check_code()
            env = sess.wait_for_gpu(env_code, min_vram_gb=65.0)
            need_release = True
            cli_endpoint = sess.cli_endpoint
            extra_torch_fix = (
                "import subprocess\nsubprocess.run('pip install -q --upgrade torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu128', shell=True, check=True)\n"
                if not env.get("cuda_ok") else ""
            )
            bundles = ["h3_bf16", "h3_ref2va_bf16"]
            setup_code = compute._build_setup_code(
                bundles,
                use_gdrive_cache=False,
                with_indextts=False,
                enable_h3_safe_sage=False,
            )
            sess.run_cell(1, extra_torch_fix + setup_code, "FILMKIT_SETUP:", 1800.0, detach=True)
            control_token = secrets.token_urlsafe(24)
            ready = None
            for launch_try in range(3):
                try:
                    ready = sess.run_cell(
                        2,
                        compute._build_launch_code(control_token, with_indextts=False, dual_worker=False),
                        "FILMKIT_READY:",
                        360.0,
                    )
                    break
                except Exception as exc:
                    print(f"[colab] LAUNCH_RETRY ({launch_try+1}/3): {exc}", flush=True)
                    if launch_try == 2:
                        raise
                    time.sleep(5.0)
            assert ready is not None
            control_url = str(ready.get("control_url") or "")
            ready["control_token"] = control_token
            ready["cli_session"] = cli_session
            ready["cli_endpoint"] = cli_endpoint
            SESSION_FILE.write_text(json.dumps(ready, ensure_ascii=False, indent=2), encoding="utf-8")
            comfy_url = str(ready["comfy_url"]).rstrip("/")
        finally:
            sess.close()
        with colab_session.keepalive(cli_session, log=lambda m: print(m, flush=True)):
            run_on_comfy_url(comfy_url)
    finally:
        if need_release:
            release_colab(
                control_url, control_token,
                cli_session=cli_session, cli_endpoint=cli_endpoint,
                log=lambda m: print(m, flush=True),
            )


def pull_clips_from_pod() -> Path:
    kube, pod = base_mod._kube_pod()
    local_clips = LOCAL_SERIES_DIR / EP_SLUG / "clips_768p_bf16"
    local_clips.mkdir(parents=True, exist_ok=True)
    pod_ep = f"/data/filmkit/films/{SERIES_SLUG}_{EP_SLUG}"
    for s in SHOTS:
        idx = s["idx"]
        dst = local_clips / f"shot_{idx:02d}_h3_768p_bf16.mp4"
        if not (dst.is_file() and dst.stat().st_size > 200_000):
            subprocess.run(
                ["kubectl", "--kubeconfig", kube, "-n", "memento", "cp",
                 f"memento/{pod}:{pod_ep}/clips_h3/shot_{idx:02d}_h3_768p_bf16.mp4", str(dst)],
                check=True,
            )
    return local_clips


def build_qc_contact_sheet(clips_dir: Path, out_jpg: Path, ff: str, fp: str) -> None:
    tmp = clips_dir / "_qc_frames"
    tmp.mkdir(parents=True, exist_ok=True)
    row_imgs: list[Path] = []
    for s in SHOTS:
        idx = s["idx"]
        clip = clips_dir / f"shot_{idx:02d}_h3_768p_bf16.mp4"
        dur = max(1.0, float(vid.probe_duration(clip, ff, fp) or 4.0))
        tri = []
        for tag, ts in (("s", 0.2), ("m", dur * 0.5), ("e", max(0.3, dur - 0.25))):
            img = tmp / f"s{idx:02d}_{tag}.jpg"
            vid.run([ff, "-y", "-v", "error", "-ss", f"{ts:.2f}", "-i", str(clip), "-frames:v", "1", "-vf", "scale=240:-2", "-q:v", "3", str(img)])
            tri.append(img)
        row = tmp / f"row_{idx:02d}.jpg"
        vid.run([ff, "-y", "-v", "error", "-i", str(tri[0]), "-i", str(tri[1]), "-i", str(tri[2]), "-filter_complex", "hstack=inputs=3", "-q:v", "3", str(row)])
        row_imgs.append(row)
    left = tmp / "col_left.jpg"
    right = tmp / "col_right.jpg"
    vid.run([ff, "-y", "-v", "error", *[x for p in row_imgs[:5] for x in ("-i", str(p))], "-filter_complex", "vstack=inputs=5", "-q:v", "3", str(left)])
    vid.run([ff, "-y", "-v", "error", *[x for p in row_imgs[5:] for x in ("-i", str(p))], "-filter_complex", "vstack=inputs=5", "-q:v", "3", str(right)])
    vid.run([ff, "-y", "-v", "error", "-i", str(left), "-i", str(right), "-filter_complex", "hstack=inputs=2", "-q:v", "3", str(out_jpg)])


def build_face_forensics_sheet(clips_dir: Path, out_jpg: Path, shot_ids: list[int], ff: str, fp: str) -> None:
    tmp = clips_dir / "_face_forensics"
    tmp.mkdir(parents=True, exist_ok=True)
    rows: list[Path] = []
    for idx in shot_ids:
        clip = clips_dir / f"shot_{idx:02d}_h3_768p_bf16.mp4"
        dur = max(1.0, float(vid.probe_duration(clip, ff, fp) or 4.0))
        frames = []
        for k, frac in enumerate((0.08, 0.28, 0.50, 0.72, 0.90)):
            img = tmp / f"s{idx:02d}_f{k}.jpg"
            vid.run([
                ff, "-y", "-v", "error", "-ss", f"{dur * frac:.2f}", "-i", str(clip),
                "-frames:v", "1", "-vf", "crop=iw:ih*0.58:0:ih*0.06,scale=320:-2", "-q:v", "2", str(img),
            ])
            frames.append(img)
        row = tmp / f"row_s{idx:02d}.jpg"
        vid.run([ff, "-y", "-v", "error", *[x for p in frames for x in ("-i", str(p))], "-filter_complex", "hstack=inputs=5", "-q:v", "2", str(row)])
        rows.append(row)
    vid.run([ff, "-y", "-v", "error", *[x for p in rows for x in ("-i", str(p))], "-filter_complex", f"vstack=inputs={len(rows)}", "-q:v", "2", str(out_jpg)])


def facelock_all() -> Path:
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    raw_dir = pull_clips_from_pod()
    lock_dir = LOCAL_SERIES_DIR / EP_SLUG / "clips_768p_facelock"
    lock_dir.mkdir(parents=True, exist_ok=True)
    char_src = str((LOCAL_SERIES_DIR / "assets" / "char_su_shi.jpg").resolve())

    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    before_sheet = ARTIFACT_DIR / f"{SERIES_SLUG}_face_forensics_BEFORE.jpg"
    build_face_forensics_sheet(raw_dir, before_sheet, FACELOCK_SHOT_IDS, ff, fp)
    print(f"FACE_BEFORE_READY: {before_sheet}", flush=True)

    t_all = time.time()
    for s in SHOTS:
        idx = s["idx"]
        src = raw_dir / f"shot_{idx:02d}_h3_768p_bf16.mp4"
        dst = lock_dir / f"shot_{idx:02d}_h3_768p_bf16.mp4"
        if dst.is_file() and dst.stat().st_size > 200_000 and vid.mp4_valid(dst, ff, fp):
            print(f"[s{idx:02d}] FACELOCK_CACHED ({dst.stat().st_size/1024/1024:.2f} MB)", flush=True)
            continue
        if idx not in FACELOCK_SHOT_IDS:
            shutil.copy2(src, dst)
            print(f"[s{idx:02d}] DETAIL_COPY ({dst.stat().st_size/1024/1024:.2f} MB)", flush=True)
            continue
        t0 = time.time()
        targets = [{"source": Path(char_src), "label": "苏轼", "mode": "one", "order": "large-small", "gender": "male"}]
        out_p, meta = face_lock.lock_video_faces(
            src, dst,
            targets=targets,
            settings={
                "face_lock_model": "hyperswap_1b_256",
                "face_lock_enhancer": "gpen_bfr_512",
                "face_lock_enhancer_blend": 60,
                "face_lock_threads": 8,
            },
            fail_open=True,
            log=lambda m, i=idx: print(f"[s{i:02d}] {m}", flush=True),
        )
        print(f"[s{idx:02d}] LOCK_DONE in {time.time()-t0:.1f}s -> {out_p.stat().st_size/1024/1024:.2f} MB meta={meta}", flush=True)

    print(f"=== SU_DONGPO ALL 10 CLIPS FACE-LOCKED in {(time.time()-t_all)/60:.1f} min ===", flush=True)
    qc10 = ARTIFACT_DIR / f"{SERIES_SLUG}_10clips_facelock_qc.jpg"
    build_qc_contact_sheet(lock_dir, qc10, ff, fp)
    after_sheet = ARTIFACT_DIR / f"{SERIES_SLUG}_face_forensics_AFTER.jpg"
    build_face_forensics_sheet(lock_dir, after_sheet, FACELOCK_SHOT_IDS, ff, fp)
    print(f"QC10_FACELOCK_READY: {qc10}", flush=True)
    print(f"FACE_AFTER_READY: {after_sheet}", flush=True)
    return lock_dir


def master_h3_30fps(use_facelock: bool = True) -> Path:
    kube, pod = base_mod._kube_pod()
    meta = json.loads(META_FILE.read_text(encoding="utf-8"))
    ep_id = meta["episode_id"]

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    assert vid.has_subtitles_filter(ff), f"ffmpeg missing libass: {ff}"
    w_out, h_out = 768, 1344
    gem_key = GEMINI_KEY_FILE.read_text(encoding="utf-8").strip() if GEMINI_KEY_FILE.is_file() else ""

    local_ep = LOCAL_SERIES_DIR / EP_SLUG
    local_clips = local_ep / ("clips_768p_facelock" if use_facelock else "clips_768p_bf16")
    if not use_facelock:
        pull_clips_from_pod()
    pod_ep = f"/data/filmkit/films/{SERIES_SLUG}_{EP_SLUG}"

    work = local_ep / ("_work_30fps_bf16_facelock" if use_facelock else "_work_30fps_bf16")
    work.mkdir(parents=True, exist_ok=True)
    segments, durations, sub_entries = [], [], []
    asr_report: list[dict] = []
    cur_t = 0.0
    for s in SHOTS:
        idx = s["idx"]
        src = local_clips / f"shot_{idx:02d}_h3_768p_bf16.mp4"
        assert src.is_file() and src.stat().st_size > 200_000, f"missing clip: {src}"
        norm_path = work / f"norm_{idx:02d}.mp4"
        vid.normalize_clip(ff, src, norm_path, w_out, h_out, 30, crf=16, preset="medium", threads=6)
        trim_path = work / f"seg_{idx:02d}.mp4"
        if s["line"]:
            _, dur, did_trim = vid.trim_clip_dead_air(
                ff, norm_path, trim_path, ffprobe=fp,
                lead_max=0.28, tail_keep=0.42, min_dur=3.0, crf=16, preset="medium", threads=6,
            )
            if not did_trim:
                shutil.copy2(norm_path, trim_path)
                dur = vid.probe_duration(trim_path, ff, fp)
        else:
            shutil.copy2(norm_path, trim_path)
            dur = vid.probe_duration(trim_path, ff, fp)

        segments.append(trim_path.name)
        durations.append(dur)
        if s["line"]:
            asr_res = None
            if gem_key:
                try:
                    asr_res = audio_sync.asr_audit_clip(ff, trim_path, s["line"], api_key=gem_key)
                    asr_report.append({"shot": idx, **asr_res})
                    print(
                        f"  [ASR s{idx:02d}] ratio={asr_res.get('match_ratio')} complete={asr_res.get('complete')} "
                        f"accent={asr_res.get('accent_issues')} spoken={asr_res.get('spoken_text')}",
                        flush=True,
                    )
                except Exception as exc:
                    print(f"  [ASR s{idx:02d}] skipped: {exc}", flush=True)
            aligned = audio_sync.align_clauses_to_audio(
                ff, trim_path, dur,
                expected_line=s["line"],
                asr_result=asr_res,
                offset=cur_t,
            )
            if aligned:
                sub_entries.extend(aligned)
            else:
                st0, en0, _ = audio_sync.detect_speech_window(ff, trim_path, dur)
                sub_entries.append((round(cur_t + st0, 3), round(cur_t + en0, 3), s["line"]))
        cur_t += dur

    if asr_report:
        (local_ep / "asr_audit.json").write_text(json.dumps(asr_report, ensure_ascii=False, indent=2), encoding="utf-8")

    total = sum(durations)
    tag = "facelock" if use_facelock else "nosr"
    ass_name = f"{SERIES_SLUG}_30fps_{tag}.ass"
    vid.write_ass(
        work / ass_name, sub_entries, width=w_out, height=h_out, preset="cinema_sub",
        title_banner="", split_sentences=False, highlight_keywords=(),
        strip_speaker=True,
    )
    vid.concat_video(ff, work, segments, "_cat.mp4")
    native_audio = vid.concat_audio(ff, work, segments, durations, "_cat_audio.m4a", fp, room_tone=True)
    out_name = f"{SERIES_SLUG}_ep01_h3_bf16_768p_30fps_{tag}.mp4"
    out_mp4 = vid.finalize(
        ff, work, "_cat.mp4", out_name,
        subtitle_filter=vid.build_ass_filter(ass_name),
        native_audio=native_audio, native_volume=1.0,
        fade_out=1.2, video_fade_out=1.0, total=total,
        crf=16, preset="medium", threads=6,
        loudnorm=True, target_lufs=-15.0, film_finish="natural",
        output_fps=30, strip_metadata=True,
    )
    ok, errs, warns = verify_film(out_mp4, ff, fp)
    print(f"VERIFY: ok={ok} errors={errs} warnings={warns}", flush=True)
    assert ok, f"Verify failed: {errs}"

    final_local = LOCAL_SERIES_DIR / out_name
    shutil.copy2(out_mp4, final_local)
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(out_mp4, ARTIFACT_DIR / out_name)
    print(f"MASTER_DONE: {final_local} ({total:.2f}s, {final_local.stat().st_size/1024/1024:.2f} MB)", flush=True)

    # 同步单镜与剧情版成片至 k3s-nas 线上演播台
    pod_clip_subdir = "clips_facelock" if use_facelock else "clips_h3"
    if use_facelock:
        subprocess.run(
            ["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--",
             "mkdir", "-p", f"{pod_ep}/clips_facelock"],
            check=True,
        )
        for s in SHOTS:
            idx = s["idx"]
            subprocess.run(
                ["kubectl", "--kubeconfig", kube, "-n", "memento", "cp",
                 str(local_clips / f"shot_{idx:02d}_h3_768p_bf16.mp4"),
                 f"memento/{pod}:{pod_ep}/clips_facelock/shot_{idx:02d}_h3_768p_bf16.mp4"],
                check=True,
            )
    subprocess.run(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "cp",
         str(final_local), f"memento/{pod}:{pod_ep}/{SERIES_SLUG}_{EP_SLUG}_final.mp4"],
        check=True,
    )
    src_tag = "comfy_h3_ref2va:bf16_768p_24s+fl" if use_facelock else "comfy_h3_ref2va:bf16_768p_24s"
    sync_py = f"""
import sys
from pathlib import Path
sys.path.insert(0, '/app')
from filmkit.serve.studio_store import StudioStore
from filmkit.serve.stream_copy import transcode_stream_copy

s = StudioStore(Path('/data/filmkit/.filmkit_serve/studio.db'))
for sh in s.list_shots('{ep_id}'):
    idx = sh['sort_order']
    s.add_shot_candidate(sh['id'], path=f'films/{SERIES_SLUG}_{EP_SLUG}/{pod_clip_subdir}/shot_{{idx:02d}}_h3_768p_bf16.mp4', kind='clip', source='{src_tag}')
s.close()
dst = transcode_stream_copy(Path('{pod_ep}/{SERIES_SLUG}_{EP_SLUG}_final.mp4'))
print('STUDIO_SYNCED_DONGPO: 10 | STREAM720:', dst, f'{{dst.stat().st_size/1024/1024:.2f}} MB')
"""
    subprocess.run(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", sync_py],
        check=True,
    )
    return final_local


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "preflight"
    if mode == "preflight":
        preflight()
    elif mode == "stage":
        preflight()
        stage_to_pod()
    elif mode == "render_h3":
        preflight()
        render_h3_bf16_768p()
    elif mode == "facelock":
        facelock_all()
    elif mode == "master_h3":
        master_h3_30fps(use_facelock=True)
    elif mode == "master_raw":
        master_h3_30fps(use_facelock=False)
    elif mode == "all":
        preflight()
        stage_to_pod()
        render_h3_bf16_768p()
        facelock_all()
        master_h3_30fps(use_facelock=True)
    else:
        raise SystemExit(f"Unknown mode: {mode}")


if __name__ == "__main__":
    main()
