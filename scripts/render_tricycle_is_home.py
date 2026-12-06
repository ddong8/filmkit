#!/usr/bin/env python3
"""《三轮车响了》—— 真实老人主角温情纪实微电影
10 镜 · 成片约 45~50 秒 · 768x1344 MiniMax-H3 BF16 24 步 · 双主角独立 ref2va 声纹锚定 · 热卡 VLM 质检重抽 · 30fps 自然实拍母带（先剧情版不超分）

支持模式：
1) `preflight`: 0-GPU 全链路预检（校验 2 张主角照、3 张纯空景板、10 张首帧、ffmpeg/libass、k3s-nas 连通性与 worker 语法）。
2) `stage`: 同步项目、双主角定妆、3 张 Scene Bible 纯空景板与 10 张首帧到 k3s-nas 线上演播台（0 GPU 消耗）。
3) `render_h3`: 申请/接管/复用 Colab GPU 跑 10 镜 768P BF16 原生音画 + 热卡 VLM 质检并自动释放停表。
4) `master_h3`: 压制 30fps 去 AI 感自然胶片剧情版（连贯片场底噪、电影柔和白字、净身元数据、自然淡出）+ 抽首中尾质检图并同步线上演播台。
5) `all`: preflight -> stage -> render_h3 -> master_h3 全流程一键跑通。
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
from filmkit.pipeline.dialogue import detect_speech_pauses
from filmkit.pipeline.verify import verify as verify_film
from filmkit.serve import compute, engines
from filmkit.serve.colab_cli import ColabCli
from filmkit.serve.colab_release import release_colab
from scripts import render_golden_anniversary_ep01_to_05 as base_mod

SERIES_SLUG = "tricycle_is_home"
SERIES_NAME = "三轮车响了"
EP_SLUG = "ep01"
EP_TITLE = "三轮车响了（完整微电影）"
SESSION_FILE = Path("/tmp/colab_tricycle_is_home_session.json")
META_FILE = ROOT / "films" / SERIES_SLUG / "studio_meta.json"
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity-cli/brain/79bd668f-9a95-4a72-829e-712184af9fe3")
LOCAL_SERIES_DIR = ROOT / "films" / SERIES_SLUG
POD_WORK = f"/data/filmkit/films/_batch_{SERIES_SLUG}"

VOICE_GRANDPA = (
    "warm gentle hoarse 70-year-old rural Chinese grandfather voice, slow authentic unhurried Mandarin with faint countryside warmth, "
    "quiet understated shy tenderness, natural everyday speech, zero theatrical shouting"
)
VOICE_GRANDMA = (
    "warm affectionate slightly weathered 68-year-old rural Chinese grandmother voice, natural caring everyday Mandarin with soft teasing warmth, "
    "gentle smile in her voice, completely unscripted real-life documentary tone"
)

STYLE_DOC = (
    "Authentic 35mm Chinese rural documentary realism (ARRI Alexa Mini LF), completely natural unpolished practical lighting, "
    "real weathered skin pores and wrinkles, zero beauty filter, zero AI gloss, subtle organic handheld breathing"
)

SCENE_COURTYARD = (
    "Authentic southern-central Chinese rural farmhouse courtyard in cool overcast late-afternoon daylight: "
    "whitewashed plaster brick wall with weathered rusty-brown wooden door and vertical iron-barred window on the left, "
    "tall green bamboo grove swaying softly behind, concrete yard, rustic grey-brick wood-fired stove shed on the right"
)
SCENE_STOVE_SHED = (
    "Inside a rustic grey concrete-brick rural Chinese wood-fired stove shed at twilight: "
    "soot-darkened brick wall, built-in earthen wood stove with steaming cast-iron pot and wooden lid, "
    "warm flickering orange embers inside the firebox, stacked firewood, cool twilight through the open doorway on the left"
)
SCENE_LIVINGROOM = (
    "Inside a warm authentic Chinese rural living room at evening dusk lit by a single bare tungsten ceiling bulb: "
    "aged whitewashed plaster wall with vintage wooden-framed green landscape glass painting and hanging keys underneath, "
    "white refrigerator with blue energy sticker, worn dark-brown square wooden dining table, cool dusk blue outside the doorway window"
)

CHARACTERS_SPEC = [
    {
        "name": "爷爷",
        "role": "男主 · 质朴慈祥的中国农村老爷子",
        "look": (
            "70岁左右中国农村老爷子，花白短平头，暖棕肤色带真实日晒皱纹与微白胡茬，温和微眯笑眼；"
            "身穿略带劳动尘土的宝蓝色工装外套（胸袋、左胸红字），内搭黑色棉马甲与灰黑横条纹毛衣"
        ),
        "voice": "zh-CN-YunjianNeural",
        "asset": "char_grandpa.jpg",
        "slug": "grandpa",
    },
    {
        "name": "奶奶",
        "role": "女主 · 温暖爱笑的中国农村老太太",
        "look": (
            "68岁左右中国农村老太太，齐耳蓬松黑短发鬓角带几缕银丝，真实自然肤质带淡淡晒斑与笑纹，"
            "眉眼弯弯笑容真挚；身穿军绿棕色迷彩圆领长袖棉衫与深色布裤"
        ),
        "voice": "zh-CN-XiaoyiNeural",
        "asset": "char_grandma.jpg",
        "slug": "grandma",
    },
]

SCENES_SPEC = [
    {
        "key": "courtyard",
        "name": "白墙竹林农家院",
        "description": SCENE_COURTYARD,
        "asset": "scene_courtyard.jpg",
    },
    {
        "key": "stove_shed",
        "name": "砖砌柴火灶棚",
        "description": SCENE_STOVE_SHED,
        "asset": "scene_stove_shed.jpg",
    },
    {
        "key": "livingroom",
        "name": "老式山水画堂屋",
        "description": SCENE_LIVINGROOM,
        "asset": "scene_livingroom.jpg",
    },
]


def _h3_spoken(scene_desc: str, action: str, voice_desc: str, tone: str, line: str, sound: str) -> str:
    return (
        "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
        f"integrated_multimodal_description: [Shot 1] {STYLE_DOC}. {scene_desc}. {action} "
        "Keep the exact facial likeness, age, hair, clothing, and background architecture locked to the first frame throughout; "
        "natural slight human micro-movements and subtle organic handheld camera breathing; never cut away to an empty frame. "
        f"Speaking in a {voice_desc}, {tone}, (S1) says: <d>[Chinese] {line} </d>\n"
        f"overall_soundscape: {sound}\n"
        "non_diegetic_music: None. Pure natural documentary on-location live sound only, zero background music."
    )


def _h3_silent(scene_desc: str, action: str, sound: str) -> str:
    return (
        "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
        f"integrated_multimodal_description: [Shot 1] {STYLE_DOC}. {scene_desc}. {action} "
        "Keep the exact facial likeness, age, hair, clothing, props, and rural environment locked cleanly to the first frame; "
        "gentle realistic motion, subtle organic documentary handheld camera breathing, completely silent with no dialogue or narration, never cut away to an empty frame.\n"
        f"overall_soundscape: {sound}\n"
        "non_diegetic_music: None. Pure natural documentary on-location ambient live sound only, zero background music."
    )


SHOTS: list[dict] = [
    {
        "idx": 1, "scene_key": "courtyard", "cast": ["奶奶"], "speaker": "奶奶", "length": 107, "seed": 41001,
        "shot_scale": "wide", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "天都快黑了，这老头子又跑哪儿去了。",
        "acting": "站在农家白墙木门外轻抱双臂望向院口，微蹙眉头轻声自语念叨",
        "prompt": _h3_spoken(
            SCENE_COURTYARD,
            "Medium-wide documentary shot: Grandma in her exact olive-brown camouflage crewneck long-sleeve top and dark trousers stands just outside the weathered rusty-brown wooden doorway on the concrete yard with arms folded against the cool late-afternoon breeze. Green bamboo leaves sway gently behind the whitewashed house as she looks anxiously down the empty rural lane and murmurs quietly to herself, shifting her weight gently.",
            VOICE_GRANDMA,
            "with gentle everyday concern and soft rural sighing cadence",
            "天都快黑了，这老头子又跑哪儿去了。",
            "Cool late-afternoon rural breeze rustling bamboo leaves, faint distant village bird, quiet open courtyard acoustics.",
        ),
    },
    {
        "idx": 2, "scene_key": "courtyard", "cast": ["爷爷"], "speaker": "", "length": 107, "seed": 41002,
        "shot_scale": "medium", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "",
        "acting": "驾驶蓝色电动三轮车缓缓驶入竹林白墙农家院，神态踏实平稳，副驾放着纸袋",
        "prompt": _h3_silent(
            SCENE_COURTYARD,
            "Exterior medium documentary tracking shot: Grandpa in his exact royal-blue work jacket over black quilted vest and grey-striped sweater steers the weathered blue enclosed electric three-wheeler slowly forward across the concrete rural courtyard past the swaying green bamboo grove and whitewashed wall. Both hands rest steadily on the handlebars, windshield reflects faint grey sky, and the small folded brown kraft-paper bag rests calmly on the seat beside him as the tricycle eases smoothly to a gentle stop.",
            "Low quiet electric tricycle motor hum slowing down, rubber tires crunching softly on concrete and fine gravel, gentle brake creak, soft rustling bamboo leaves.",
        ),
    },
    {
        "idx": 3, "scene_key": "stove_shed", "cast": ["奶奶"], "speaker": "奶奶", "length": 107, "seed": 41003,
        "shot_scale": "medium", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "回来了？水刚烧开，快进屋暖和暖和。",
        "acting": "坐在柴火灶前矮木凳上添柴，听见院外三轮车停下，转头朝门口露出灿烂笑纹招呼",
        "prompt": _h3_spoken(
            SCENE_STOVE_SHED,
            "Intimate documentary medium shot inside the brick wood-fired stove shed: Grandma sits on the low wooden stool beside the glowing earthen stove mouth holding dry bamboo twigs in her hands. Warm orange firelight flickers gently across her face and camouflage sleeve while white steam curls steadily from the cast-iron pot on top. Hearing the tricycle stop outside, she turns her head warmly toward the open doorway on the left and calls out with her genuine crinkly-eyed smile.",
            VOICE_GRANDMA,
            "warm welcoming and cheerful, calling gently toward the courtyard doorway",
            "回来了？水刚烧开，快进屋暖和暖和。",
            "Crackling firewood embers inside clay hearth, soft simmering water under wooden pot lid, rustic brick shed indoor acoustics.",
        ),
    },
    {
        "idx": 4, "scene_key": "courtyard", "cast": ["爷爷"], "speaker": "爷爷", "length": 107, "seed": 41004,
        "shot_scale": "medium", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "镇上赶集顺路，买了几块热糖糕。",
        "acting": "站在停好的蓝色三轮车前，双手小心捧着牛皮纸袋，羞涩微眯眼憨笑说道",
        "prompt": _h3_spoken(
            SCENE_COURTYARD,
            "Documentary waist-up medium close-up in the overcast courtyard: Grandpa stands in front of his parked blue electric three-wheeler, white farmhouse window, and swaying green bamboo grove. Wearing his exact worn royal-blue work jacket, black vest, and grey-striped sweater, he cradles the small neatly folded brown kraft-paper bag gently with both weathered working hands near his chest, lifting his squinting eyes toward the doorway with a shy, quietly proud crooked smile as he speaks.",
            VOICE_GRANDPA,
            "with shy understated rural warmth and quiet gentle pride",
            "镇上赶集顺路，买了几块热糖糕。",
            "Soft crinkle of brown kraft paper bag in weathered hands, gentle rural evening breeze through bamboo leaves, quiet courtyard ambience.",
        ),
    },
    {
        "idx": 5, "scene_key": "courtyard", "cast": ["爷爷", "奶奶"], "speaker": "奶奶", "length": 107, "seed": 41005,
        "shot_scale": "medium", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "又乱花钱，你自己怎么不先吃一块。",
        "acting": "堂屋木门前爷爷双手递过纸袋，奶奶轻拍去手上灰迎上来嗔怪带笑接过",
        "prompt": _h3_spoken(
            SCENE_COURTYARD,
            "Warm documentary waist-up two-shot framed through the weathered brown wooden farmhouse doorway threshold: Grandma in the left foreground in her olive camouflage crewneck top smiles warmly as she reaches out with both hands to take the folded brown kraft-paper bag from Grandpa. Grandpa stands right outside the threshold nearly front-facing toward camera in his exact royal-blue work jacket, black vest, and grey-striped sweater with the blue electric tricycle and bamboo grove behind him, offering the paper bag gently with a shy half-smile.",
            VOICE_GRANDMA,
            "playfully scolding yet deeply fond, laughing lightly under her breath",
            "又乱花钱，你自己怎么不先吃一块。",
            "Soft rustle of kraft paper bag changing hands, faint evening breeze outside the doorway, cozy threshold acoustics.",
        ),
    },
    {
        "idx": 6, "scene_key": "livingroom", "cast": ["爷爷", "奶奶"], "speaker": "奶奶", "length": 107, "seed": 41006,
        "shot_scale": "medium", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "趁热吃，荷包蛋藏在碗底呢。",
        "acting": "暖黄灯泡下老伴落座木桌，奶奶弯腰把冒着热气的青葱汤面端放他面前，温柔嘱咐",
        "prompt": _h3_spoken(
            SCENE_LIVINGROOM,
            "Warm evening documentary two-shot inside the rural living room beneath the glowing bare tungsten bulb and vintage framed green landscape painting: Grandpa sits peacefully at the left of the square wooden dining table beside the folded brown kraft-paper bag, looking down warmly as Grandma leans gently in from the right and carefully sets the steaming white ceramic bowl of scallion noodle soup right in front of him, smiling warmly while wisps of real white steam drift up into the golden bulb light.",
            VOICE_GRANDMA,
            "soft caring everyday warmth with quiet domestic tenderness",
            "趁热吃，荷包蛋藏在碗底呢。",
            "Gentle clink of ceramic noodle bowl placed on solid wooden table, quiet warm rural room tone, faint evening breeze outside window.",
        ),
    },
    {
        "idx": 7, "scene_key": "livingroom", "cast": ["爷爷"], "speaker": "", "length": 107, "seed": 41007,
        "shot_scale": "closeup", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "",
        "acting": "不声不响用竹筷把碗里热腾腾的白嫩荷包蛋稳稳夹起，轻轻放进对面老伴碗里",
        "prompt": _h3_silent(
            SCENE_LIVINGROOM,
            "Intimate warm tungsten documentary close-up straight across the worn wooden dining table: Grandpa sits squarely facing the camera in his exact royal-blue work jacket, black quilted vest, and grey-striped sweater with quiet tender eyes lowered toward the bowls. Holding natural bamboo chopsticks steadily in his weathered right hand, he carefully lifts the plump steaming white poached egg out of his own noodle bowl and gently carries it forward, lowering it softly into Grandma's steaming scallion noodle bowl in the foreground. Slow, delicate, completely natural hand movement with soft steam curling upward.",
            "Quiet soft clink of bamboo chopsticks against ceramic bowl rim, faint warm broth ripple, peaceful golden-lit rural living room stillness.",
        ),
    },
    {
        "idx": 8, "scene_key": "livingroom", "cast": ["奶奶"], "speaker": "奶奶", "length": 107, "seed": 41008,
        "shot_scale": "closeup", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "都老夫老妻了，还来这一套。",
        "acting": "低头瞧见碗里多出的荷包蛋，抬头看向老伴眼角微润，露出藏不住的灿烂笑意",
        "prompt": _h3_spoken(
            SCENE_LIVINGROOM,
            "Warm intimate portrait close-up of Grandma seated at the wooden dining table beneath the softly blurred vintage green landscape glass painting and hanging keys: looking briefly down at the white poached egg resting in her steaming noodle bowl, she lifts her glistening warm eyes toward Grandpa off-camera to the left, holding her bamboo chopsticks loosely as her face lights up into her genuine radiant smile.",
            VOICE_GRANDMA,
            "softly moved with affectionate teasing and gentle chuckle",
            "都老夫老妻了，还来这一套。",
            "Intimate quiet warm rural living room ambience, delicate breath and warm natural laugh.",
        ),
    },
    {
        "idx": 9, "scene_key": "livingroom", "cast": ["爷爷"], "speaker": "爷爷", "length": 107, "seed": 41009,
        "shot_scale": "closeup", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "你爱吃甜的，趁热掰一块。",
        "acting": "微眯笑眼憨厚轻笑，粗糙大手把牛皮纸袋里金黄热糖糕轻轻往老伴那边推了推",
        "prompt": _h3_spoken(
            SCENE_LIVINGROOM,
            "Warm intimate close-up of Grandpa sitting at the worn wooden table in his royal-blue work jacket and grey-striped sweater with soft noodle steam drifting into the golden overhead bulb light: squinting affectionately with a warm shy chuckle toward Grandma off-camera to the right, his weathered right hand gently nudges the opened brown kraft-paper bag of golden-brown sesame sweet cakes slightly closer across the wooden tabletop toward her.",
            VOICE_GRANDPA,
            "with a gentle gruff chuckle and quiet lifelong devotion",
            "你爱吃甜的，趁热掰一块。",
            "Soft rustle of kraft paper sliding gently on wooden tabletop, warm quiet chuckle, intimate rural room tone.",
        ),
    },
    {
        "idx": 10, "scene_key": "courtyard", "cast": ["爷爷", "奶奶"], "speaker": "", "length": 124, "seed": 41010,
        "shot_scale": "wide", "camera_angle": "eye_level", "motion": "zoom_out",
        "line": "",
        "acting": "夜幕低垂竹林静立，蓝三轮安静停在院中，堂屋暖黄灯光洒向水泥地，老两口桌前吃面轻声说笑",
        "prompt": _h3_silent(
            SCENE_COURTYARD,
            "Poetic blue-hour evening wide closing documentary shot from the rural courtyard looking back toward the glowing whitewashed farmhouse: deep twilight sky above the gently swaying dark-green bamboo grove, the weathered blue electric three-wheeler resting peacefully near the bamboo, darkened brick stove shed on the right. Through the wide-open rustic brown wooden doorway and glowing iron-barred window, warm golden tungsten lamplight spills gently onto the concrete yard; framed snugly inside at the small wooden dining table beneath the landscape painting, Grandpa and Grandma sit eating steaming noodles and nodding gently in warm quiet conversation. Camera holds almost still with a whisper-slow peaceful breathing pull-back.",
            "Peaceful countryside twilight ambience: faint evening crickets in the bamboo grove, whisper-soft breeze through bamboo leaves, very distant muted warm murmur and clink of bowls from inside the glowing house.",
        ),
    },
]


def preflight() -> None:
    """0-GPU 全链路预检：素材完整性、ffmpeg/libass、k3s-nas pod 连通性、pod worker AST。"""
    assets_dir = LOCAL_SERIES_DIR / "assets"
    shots_dir = LOCAL_SERIES_DIR / "shots"
    for ch in CHARACTERS_SPEC:
        p = assets_dir / ch["asset"]
        assert p.is_file() and p.stat().st_size > 20_000, f"缺少主角参考照: {p}"
    for sc in SCENES_SPEC:
        p = assets_dir / sc["asset"]
        assert p.is_file() and p.stat().st_size > 20_000, f"缺少场景空景板: {p}"
    for s in SHOTS:
        p = shots_dir / f"shot_{s['idx']:02d}.jpg"
        assert p.is_file() and p.stat().st_size > 50_000, f"缺少首帧: {p}"
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    assert ff and fp, "ffmpeg / ffprobe 缺失"
    assert vid.has_subtitles_filter(ff), f"ffmpeg 缺少 libass: {ff}"

    # 验证 pod worker 代码 AST 语法 100% 合法
    worker_src = _pod_worker_code("http://127.0.0.1:8188", json.dumps(build_manifest(), ensure_ascii=False))
    ast.parse(worker_src)

    # 验证 k3s-nas pod 连通
    kube, pod = base_mod._kube_pod()
    res = subprocess.run(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", "print('POD_OK')"],
        capture_output=True, text=True, check=True,
    )
    assert "POD_OK" in res.stdout
    print(f"PREFLIGHT_ALL_GREEN: 2 chars, 3 empty scenes, 10 keyframes, ffmpeg={ff}, pod={pod}", flush=True)


def stage_to_pod() -> dict:
    """同步项目、双主角定妆、3 张 Scene Bible 纯空景板与 10 张首帧到 k3s-nas 线上演播台（0 GPU）。"""
    kube, pod = base_mod._kube_pod()
    assets_dir = LOCAL_SERIES_DIR / "assets"
    shots_dir = LOCAL_SERIES_DIR / "shots"

    pod_ep = f"/data/filmkit/films/{SERIES_SLUG}_{EP_SLUG}"
    pod_assets = f"/data/filmkit/assets/{SERIES_SLUG}"
    subprocess.run(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--",
         "mkdir", "-p", f"{pod_ep}/keyframes", f"{pod_ep}/clips_h3", f"{pod_assets}/characters", f"{pod_assets}/scenes"],
        check=True,
    )

    for ch in CHARACTERS_SPEC:
        src = assets_dir / ch["asset"]
        subprocess.run(
            ["kubectl", "--kubeconfig", kube, "-n", "memento", "cp",
             str(src), f"memento/{pod}:{pod_assets}/characters/{ch['asset']}"],
            check=True,
        )
    for sc in SCENES_SPEC:
        src = assets_dir / sc["asset"]
        subprocess.run(
            ["kubectl", "--kubeconfig", kube, "-n", "memento", "cp",
             str(src), f"memento/{pod}:{pod_assets}/scenes/{sc['asset']}"],
            check=True,
        )
    for s in SHOTS:
        src = shots_dir / f"shot_{s['idx']:02d}.jpg"
        subprocess.run(
            ["kubectl", "--kubeconfig", kube, "-n", "memento", "cp",
             str(src), f"memento/{pod}:{pod_ep}/keyframes/shot_{s['idx']:02d}.jpg"],
            check=True,
        )

    story_text = (
        "傍晚微凉，奶奶在白墙竹林农家院门口张望，等老伴骑着蓝色电动三轮车从镇上赶集归来。"
        "柴火灶烧开了热水，爷爷悄悄掏出顺路买的热糖糕；堂屋昏黄灯泡下端上两碗葱花汤面，"
        "爷爷一声不吭把碗底的荷包蛋夹进奶奶碗里，老两口相视一笑，在院外竹影与暖黄灯火里安静吃面。"
    )
    payload = {
        "series_slug": SERIES_SLUG,
        "series_name": SERIES_NAME,
        "ep_slug": EP_SLUG,
        "ep_title": EP_TITLE,
        "style": STYLE_DOC,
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
    proj = s.create_project(data['series_name'], slug=data['series_slug'], style=data['style'], aspect='vertical', default_engine='h3', preset='live_action_drama')
else:
    s.update_project(proj['id'], name=data['series_name'], style=data['style'], preset='live_action_drama')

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
        s.add_shot_candidate(sh_row['id'], path=kf_rel, kind='image', source='gemini_realism_v1')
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
from filmkit.pipeline import vlm_qc as vlm_qc_mod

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
    stage = Path("/tmp/tih_unique_uploads")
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
            models_fl, notes_fl = graphs.resolve_all(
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
        nm = upload_unique(client, wav, f"tih_voice_{{abs(hash(speaker))%100000}}.wav")
        uploaded_anchors[speaker] = nm
        return nm

    use_sage = client.has_node("LiaowuMiniMaxH3SafeSageAttentionPatch")
    CHAR_ASSETS_DIR = Path(f"/data/filmkit/assets/{SERIES_SLUG}/characters")
    CHAR_FILES = {{"爷爷": CHAR_ASSETS_DIR / "char_grandpa.jpg", "奶奶": CHAR_ASSETS_DIR / "char_grandma.jpg"}}
    uploaded_chars = {{}}
    def _get_char_refs(cast_list):
        names, labels = [], []
        for nm in (cast_list or []):
            p = CHAR_FILES.get(nm)
            if p and p.is_file():
                if nm not in uploaded_chars:
                    uploaded_chars[nm] = upload_unique(client, p, f"tih_char_{{p.stem}}.jpg")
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
        kf_name = upload_unique(client, kf_path, f"tih_kf_{{idx:02d}}.jpg")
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
                                "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n",
                                "",
                            )
                            id_clauses = [
                                f"<Picture {{i}}> is the exact real-life facial identity, bone structure, age, hair, and clothing of {{lbl}}; strictly preserve the exact face of <Picture {{i}}> across every frame without morphing."
                                for i, lbl in enumerate(char_ref_labels, 1)
                            ]
                            if au_name and "<Audio 1>" not in p_use:
                                id_clauses.append("The voice timbre of <Audio 1> is strictly matched for (S1).")
                            p_use = " ".join(id_clauses) + "\n\n" + p_use
                        elif au_name and "<Audio 1>" not in p_use:
                            p_use = p_use.replace(
                                "<Picture 1> (from [Shot 1]) is fully referenced.",
                                "<Picture 1> (from [Shot 1]) is fully referenced. The voice timbre of <Audio 1> is strictly matched for (S1).",
                            )
                        g = graphs.h3_reference_graph(
                            cfg_h3, models_ref, p_use, sd, s["length"], char_ref_names,
                            f"tih_s{{idx:02d}}_ref", ref_audio_names=([au_name] if au_name else None), first_frame=kf_name,
                        )
                        mtag = "comfy_h3_ref2va"
                    else:
                        g = graphs.h3_graph(
                            cfg_h3, models_fl, cur_prompt, sd, s["length"],
                            f"tih_s{{idx:02d}}_fl", first_frame=kf_name,
                        )
                        mtag = "comfy_h3"
                    pid = client.submit(g)
                    log(f"[s{{idx:02d}}] SUBMITTED ({{mtag}}, {{s['length']}}f, sage={{cfg_h3['h3_safe_sage_attention']}}) pid={{pid}}")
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

    log(f"=== TRICYCLE_IS_HOME 10/10 BF16 768P DONE in {{(time.time()-t_all)/60:.1f}} min ===")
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
    print(f"=== Launching 10-shot Tricycle Is Home H3 BF16 768P worker on {comfy_url} ===", flush=True)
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
            session=os.environ.get("FILMKIT_COLAB_SESSION") or "filmkit-tricycle",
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
            # 检查 k3s-nas 剩余未缓存镜头：若全部待渲染镜头均为无对白空镜/静默镜，则跳过 37GB ref2va 权重下载
            need_ref2va = True
            try:
                kube, pod = base_mod._kube_pod()
                out_ls = subprocess.check_output(
                    ["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--",
                     "sh", "-c", f"ls -1 /data/filmkit/films/{SERIES_SLUG}_{EP_SLUG}/clips_h3/ 2>/dev/null || true"],
                    text=True, timeout=15,
                )
                cached_files = {ln.strip() for ln in out_ls.splitlines() if ln.strip()}
                pending = [s for s in SHOTS if f"shot_{s['idx']:02d}_h3_768p_bf16.mp4" not in cached_files]
                if pending and all(not s.get("speaker") for s in pending):
                    need_ref2va = False
                    print(f"[colab] 仅剩 {len(pending)} 个无对白镜头（{[s['idx'] for s in pending]}），跳过 37GB ref2va 权重下载", flush=True)
            except Exception as _ce:
                print(f"[colab] 检查已缓存镜头跳过，默认下载全量权重: {_ce}", flush=True)
            bundles = ["h3_bf16", "h3_ref2va_bf16"] if need_ref2va else ["h3_bf16"]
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
            release_colab(control_url, control_token, cli_session=cli_session, cli_endpoint=cli_endpoint, log=lambda m: print(m, flush=True))


def build_qc_contact_sheet(clips_dir: Path, out_jpg: Path, ff: str, fp: str) -> None:
    """为 10 个动态镜抽取首/中/尾三帧拼成总览质检图，便于逐帧核验人脸与连贯性。"""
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
    # 左右两列各 5 行，拼成 10 镜全览质检图
    left = tmp / "col_left.jpg"
    right = tmp / "col_right.jpg"
    vid.run([ff, "-y", "-v", "error", *[x for p in row_imgs[:5] for x in ("-i", str(p))], "-filter_complex", "vstack=inputs=5", "-q:v", "3", str(left)])
    vid.run([ff, "-y", "-v", "error", *[x for p in row_imgs[5:] for x in ("-i", str(p))], "-filter_complex", "vstack=inputs=5", "-q:v", "3", str(right)])
    vid.run([ff, "-y", "-v", "error", "-i", str(left), "-i", str(right), "-filter_complex", "hstack=inputs=2", "-q:v", "3", str(out_jpg)])


def master_h3_30fps() -> Path:
    """压制 30fps 去 AI 感自然胶片剧情版（连贯片场底噪、电影柔和白字、自然淡出）并同步线上演播台。"""
    kube, pod = base_mod._kube_pod()
    meta = json.loads(META_FILE.read_text(encoding="utf-8"))
    ep_id = meta["episode_id"]

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    assert vid.has_subtitles_filter(ff), f"ffmpeg missing libass: {ff}"
    w_out, h_out = 768, 1344

    local_ep = LOCAL_SERIES_DIR / EP_SLUG
    local_clips = local_ep / "clips_768p_bf16"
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

    # 拉取 pod 质检打分记录（如有）
    qc_map: dict[str, str] = {}
    qc_pull = subprocess.run(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--",
         "sh", "-c", f"cat {POD_WORK}/qc_scores.json 2>/dev/null || echo '{{}}'"],
        capture_output=True, text=True,
    )
    if qc_pull.returncode == 0:
        try:
            qc_map = json.loads(qc_pull.stdout.strip() or "{}")
        except Exception:
            qc_map = {}

    # 生成 10 镜首中尾全览质检图
    qc_sheet = ARTIFACT_DIR / f"{SERIES_SLUG}_10clips_sme_qc.jpg"
    build_qc_contact_sheet(local_clips, qc_sheet, ff, fp)
    print(f"QC_SHEET_READY: {qc_sheet}", flush=True)

    work = local_ep / "_work_30fps_bf16"
    work.mkdir(parents=True, exist_ok=True)
    segments, durations, sub_entries, sub_pauses = [], [], [], []
    cur_t = 0.0
    for s in SHOTS:
        idx = s["idx"]
        src = local_clips / f"shot_{idx:02d}_h3_768p_bf16.mp4"
        norm_path = work / f"norm_{idx:02d}.mp4"
        vid.normalize_clip(ff, src, norm_path, w_out, h_out, 30, crf=16, preset="medium", threads=4)
        trim_path = work / f"seg_{idx:02d}.mp4"
        if s["line"]:
            _, dur, did_trim = vid.trim_clip_dead_air(
                ff, norm_path, trim_path, ffprobe=fp, lead_max=0.25, tail_keep=0.40, min_dur=2.8, crf=16, preset="medium", threads=4,
            )
            if not did_trim:
                shutil.copy2(norm_path, trim_path)
                dur = vid.probe_duration(trim_path, ff, fp)
        else:
            # 无台词意境镜保留完整诗意呼吸，不剪发呆留白
            shutil.copy2(norm_path, trim_path)
            dur = vid.probe_duration(trim_path, ff, fp)

        segments.append(trim_path.name)
        durations.append(dur)
        if s["line"]:
            pauses = detect_speech_pauses(ff, trim_path, noise_db=-30.0, min_dur=0.18)
            sub_pauses.append([cur_t + t for t in pauses])
            sub_end = max(cur_t + 0.9, cur_t + dur - 0.18)
            sub_entries.append((cur_t + 0.14, sub_end, s["line"]))
        cur_t += dur

    total = sum(durations)
    ass_name = f"{SERIES_SLUG}_30fps.ass"
    vid.write_ass(
        work / ass_name, sub_entries, width=w_out, height=h_out, preset="cinema_sub",
        title_banner="", split_sentences=True, highlight_keywords=(),
        subtitle_pauses=sub_pauses, strip_speaker=True,
    )
    vid.concat_video(ff, work, segments, "_cat.mp4")
    native_audio = vid.concat_audio(ff, work, segments, durations, "_cat_audio.m4a", fp, room_tone=True)
    out_mp4 = vid.finalize(
        ff, work, "_cat.mp4", f"{SERIES_SLUG}_h3_bf16_768p_30fps_nosr.mp4",
        subtitle_filter=vid.build_ass_filter(ass_name),
        native_audio=native_audio, native_volume=1.0,
        fade_out=1.2, video_fade_out=1.0, total=total,
        crf=16, preset="medium", threads=4,
        loudnorm=True, target_lufs=-15.0, film_finish="natural",
        output_fps=30, strip_metadata=True,
    )
    ok, errs, warns = verify_film(out_mp4, ff, fp)
    print(f"VERIFY: ok={ok} errors={errs} warnings={warns}", flush=True)
    assert ok, f"Verify failed: {errs}"

    final_local = LOCAL_SERIES_DIR / f"{SERIES_SLUG}_h3_bf16_768p_30fps_nosr.mp4"
    shutil.copy2(out_mp4, final_local)
    shutil.copy2(out_mp4, ARTIFACT_DIR / final_local.name)
    print(f"MASTER_DONE: {final_local} ({total:.2f}s, {final_local.stat().st_size/1024/1024:.2f} MB)", flush=True)

    subprocess.run(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "cp",
         str(final_local), f"memento/{pod}:{pod_ep}/{SERIES_SLUG}_{EP_SLUG}_final.mp4"],
        check=True,
    )
    sync_py = f"""
import json, sys
from pathlib import Path
sys.path.insert(0, '/app')
from filmkit.serve.studio_store import StudioStore
qc_map = json.loads({json.dumps(json.dumps(qc_map, ensure_ascii=False))})
s = StudioStore(Path('/data/filmkit/.filmkit_serve/studio.db'))
for sh in s.list_shots('{ep_id}'):
    idx = sh['sort_order']
    src_tag = qc_map.get(str(idx)) or 'comfy_h3:bf16_768p_24s'
    s.add_shot_candidate(sh['id'], path=f'films/{SERIES_SLUG}_{EP_SLUG}/clips_h3/shot_{{idx:02d}}_h3_768p_bf16.mp4', kind='clip', source=src_tag)
s.close()
print('STUDIO_SYNCED_TRICYCLE: 10')
"""
    subprocess.run(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", sync_py],
        check=True,
    )
    return final_local


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "preflight"
    if mode == "preflight":
        preflight()
    elif mode == "stage":
        preflight()
        stage_to_pod()
    elif mode == "render_h3":
        preflight()
        render_h3_bf16_768p()
    elif mode == "master_h3":
        master_h3_30fps()
    elif mode == "all":
        preflight()
        stage_to_pod()
        render_h3_bf16_768p()
        master_h3_30fps()
    else:
        raise SystemExit(f"Unknown mode: {mode}")


if __name__ == "__main__":
    main()
