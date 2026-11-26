#!/usr/bin/env python3
"""《满月红梅夜，少年将军一箭退万军》
30-40 秒国风玄幻高燃微剧场（8 镜 · 成片约 34 秒 · 768x1344 MiniMax-H3 BF16 高精原生画质 · 24 步 · 单主角 ref2va 声纹锁死 · 30fps 母带）

流程：
1) `stage`: 在线上 k3s-nas 演播台创建 `guofeng_xuanhuan_epic` 项目、主角谢珩与 8 镜并上传 8 张首帧（0 GPU 消耗）。
2) `render_h3`: 拉起/复用 Colab 大显存 GPU（A100/G4/H100，加载 h3_bf16 + h3_ref2va_bf16，单路防 OOM），跑完 8 镜 768P BF16 并立即释放停表。
3) `master_h3`: 压制 30fps 国风玄幻高燃 768P 剧情版（无暗角轻细颗粒 + 连贯夜风底噪 + 国风金描边花字 + 结尾 1.2s 定格「少年将军 · 谢珩 · 完」+ 净身元数据）并同步线上演播台。
"""
from __future__ import annotations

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

SERIES_SLUG = "xieheng_moonlit_arrow"
SERIES_NAME = "满月红梅夜，少年将军一箭退万军"
EP_SLUG = "ep01"
SESSION_FILE = Path("/tmp/colab_xieheng_moonlit_session.json")
META_FILE = ROOT / "films" / SERIES_SLUG / "studio_meta.json"
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity-cli/brain/79bd668f-9a95-4a72-829e-712184af9fe3")
LOCAL_SERIES_DIR = ROOT / "films" / SERIES_SLUG
POD_WORK = f"/data/filmkit/films/_batch_{SERIES_SLUG}"

VOICE_XIEHENG = (
    "deep magnetic cool-toned 20-year-old Chinese young general male voice, "
    "crisp aristocratic Mandarin with restrained fierce command, subtle icy pride and heroic gravitas, zero cartoonish shrillness"
)

SCENE_XUANHUAN_TOWER = (
    "Ultra-detailed 2.5D/3D Chinese xuanhuan dark-fantasy donghua illustration and Unreal Engine 5 cinematic CGI film, "
    "set atop an ancient northern frontier Chinese watchtower fortress under a huge luminous full moon and rolling indigo storm clouds: "
    "glowing warm amber lanterns on tiered upturned pagoda eaves behind, fluttering dark-indigo battle banners embroidered with golden stags, "
    "drifting crimson plum blossom petals, light winter snow embers, and dramatic silver moonlight rim-lighting"
)

EPIC_GUOFENG_MUSIC = (
    "Epic restrained Chinese xuanhuan orchestral score with deep distant war drums, crisp cold guzheng notes, "
    "and sweeping dark heroic strings woven cleanly beneath the sharp Mandarin dialogue and realistic wind/bow foley."
)

CHARACTERS_SPEC = [
    {
        "name": "谢珩",
        "role": "男主 · 20岁镇北少年将军",
        "look": (
            "20岁极美冷峻的 3D 国风玄幻少年将军：俊朗锋利的东方美型五官，剑眉入鬓，微泛暗赤金芒的冷冽凤眼；"
            "高束如墨飘逸长马尾，戴鎏金嵌红宝石镂空发冠，额系暗红织金纹抹额，两条长红丝带随夜风猎猎翻飞；"
            "身穿玄黑织金云鹿暗纹重甲战袍、雕金红宝石肩甲与雕花玄铁护腕、朱红流苏玉饰腰带，手持雕金嵌红宝石玄铁长弓"
        ),
        "voice": "zh-CN-YunyangNeural",
        "asset": "char_xie_heng.jpg",
        "slug": "xie_heng",
    },
]


def _h3_spoken_prompt(action: str, tone: str, line: str, sound: str) -> str:
    return (
        "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
        f"integrated_multimodal_description: [Shot 1] {SCENE_XUANHUAN_TOWER}. {action} "
        f"Silky ink-black hair strands, crimson silk ribbons, brocade sleeves, and drifting red plum blossom petals move fluidly in the cold night wind. "
        f"Speaking in a {VOICE_XIEHENG}, {tone}, (S1) says: <d>[Chinese] {line} </d>\n"
        f"overall_soundscape: {sound}\n"
        f"non_diegetic_music: {EPIC_GUOFENG_MUSIC}"
    )


def _h3_action_prompt(action: str, sound: str, music: str) -> str:
    return (
        "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
        f"integrated_multimodal_description: [Shot 1] {SCENE_XUANHUAN_TOWER}. {action} "
        f"Zero spoken dialogue; pure dramatic cinematic motion, glowing golden energy particles, swirling crimson plum petals, and epic wind physics.\n"
        f"overall_soundscape: {sound}\n"
        f"non_diegetic_music: {music}"
    )


SHOTS: list[dict] = [
    {
        "idx": 1, "cast": ["谢珩"], "speaker": "谢珩", "length": 107, "seed": 28101,
        "shot_scale": "closeup", "camera_angle": "low_angle", "motion": "zoom_in",
        "line": "三万铁骑兵临城下，就凭你们，也配踏过这镇北关？",
        "acting": "骤然回眸，冷冽孤傲，气场压迫感拉满",
        "prompt": _h3_spoken_prompt(
            "Dramatic medium close-up atop the moonlit fortress battlements: young general Xie Heng (20yo handsome 3D Chinese xuanhuan warrior with high black ponytail, gilded ruby crown, crimson-gold headband, fluttering red ribbons, obsidian-gold deer-embroidered armor robe) turns his head sharply toward camera against the giant full moon and glowing Chinese pagoda tower behind, his dark crimson-tinted phoenix eyes narrowing with cold regal scorn as wind sweeps his hair and red plum petals across frame.",
            "with icy aristocratic contempt and calm commanding power",
            "三万铁骑兵临城下，就凭你们，也配踏过这镇北关？",
            "Howling northern night wind across ancient stone battlements, crisp snapping of war banners, faint metallic armor clink, clear resonant Mandarin.",
        ),
    },
    {
        "idx": 2, "cast": ["谢珩"], "speaker": "谢珩", "length": 90, "seed": 28102,
        "shot_scale": "medium", "camera_angle": "low_angle", "motion": "zoom_in",
        "line": "今夜月圆，正好替你们选块埋骨地。",
        "acting": "缓缓抬起雕金长弓，语气清冷肃杀",
        "prompt": _h3_spoken_prompt(
            "Heroic low-angle medium shot on the wind-swept Chinese fortress wall: warm amber lantern glow flickers on Xie Heng's obsidian-gold brocade battle cloak and sculpted golden shoulder armor as his cloak billows dramatically in the wind; with unhurried lethal grace, he raises his ornate gilded-and-ruby longbow steadily forward while crimson plum blossom petals drift across the moonlight.",
            "with chilling calm and poised battlefield authority",
            "今夜月圆，正好替你们选块埋骨地。",
            "Heavy silk battle cloak snapping in gusting wind, metallic creak of gilded longbow lifted into position, distant crackling fortress brazier fire.",
        ),
    },
    {
        "idx": 3, "cast": ["谢珩"], "speaker": "谢珩", "length": 90, "seed": 28103,
        "shot_scale": "extreme_closeup", "camera_angle": "eye_level", "motion": "zoom_in",
        "line": "这一箭，敬当年埋骨北境的三千忠魂。",
        "acting": "画外低沉肃穆，手指稳稳搭箭上弦",
        "prompt": _h3_spoken_prompt(
            "Hyper-detailed cinematic macro close-up of Xie Heng's slender steady hands wearing intricately sculpted gilded obsidian bracers: his fingers smoothly nock a finely carved gilded red-fletched arrow onto the taut luminous golden bowstring as tiny glowing sparks and two crimson plum petals drift past the polished metallic bow grip.",
            "off-camera in a hushed solemn vow full of quiet deadly resolve",
            "这一箭，敬当年埋骨北境的三千忠魂。",
            "Crisp metallic click of arrow nock locking onto taut bowstring, faint resonant hum of energy, soft cold winter breeze.",
        ),
    },
    {
        "idx": 4, "cast": ["谢珩"], "speaker": "谢珩", "length": 107, "seed": 28104,
        "shot_scale": "medium", "camera_angle": "eye_level", "motion": "zoom_in",
        "line": "十息之内，退兵三十里，饶尔等全尸。",
        "acting": "招牌满弓眼神杀，霸气绝伦、字字千钧",
        "prompt": _h3_spoken_prompt(
            "Iconic three-quarter hero close-up of Xie Heng at full bow draw atop the moonlit fortress: holding the massive carved gold-and-ruby bow fully drawn toward foreground right, his long high ponytail and crimson ribbons stream wildly behind him, golden deer embroidery shimmers across his billowing dark cloak, the gilded arrowhead ignites with a concentrated brilliant golden starburst gleam as he locks his razor-sharp gaze straight down the arrow shaft.",
            "with thunderous restrained authority, every word sharp as cold steel",
            "十息之内，退兵三十里，饶尔等全尸。",
            "Deep creaking tension of fully drawn war bow, crackling golden shimmer at the arrowhead, rushing mountain night gale and flapping silk ribbons.",
        ),
    },
    {
        "idx": 5, "cast": ["谢珩"], "speaker": "谢珩", "length": 90, "seed": 28105,
        "shot_scale": "extreme_closeup", "camera_angle": "eye_level", "motion": "zoom_in",
        "line": "不退？那便——别走了。",
        "acting": "极近眉眼微眯，嘴角冷峭轻笑，杀意拉满",
        "prompt": _h3_spoken_prompt(
            "Ultra-tight dramatic facial close-up of Xie Heng's razor-sharp handsome eyes and crimson-gold embroidered forehead band behind the taut bowstring: a single crimson plum petal drifts slowly past his cheek, his glowing crimson-gold pupils contract sharply, and the corner of his lips curves into a chilling fearless smirk just before release.",
            "in a lethal velvet whisper shifting into cold decisive finality",
            "不退？那便——别走了。",
            "Sudden hush of wind before impact, faint tight hum of stretched bowstring, crystal-clear intimate Mandarin whisper.",
        ),
    },
    {
        "idx": 6, "cast": ["谢珩"], "speaker": "", "length": 90, "seed": 28106,
        "shot_scale": "extreme_closeup", "camera_angle": "eye_level", "motion": "zoom_in",
        "line": "",
        "acting": "指尖骤松，弓弦震颤迸射炽烈金红流光，震散满屏红梅",
        "prompt": _h3_action_prompt(
            "High-speed cinematic macro slow-motion shot of Xie Heng's gilded-bracer fingertips snapping cleanly open to release the taut bowstring: the vibrating string erupts in a shockwave of blazing golden sparks and crimson spirit light, propelling the gilded arrow forward out of frame while the violent air blast scatters suspended crimson plum blossom petals radially across the dark moonlit sky.",
            "Explosive resonant bowstring twang, sharp metallic sonic crack, fierce whoosh of displaced air scattering petals, thunderous single Chinese war drum impact.",
            "Sudden explosive crescendo of Chinese taiko war drum slam and sharp sweeping guzheng glissando.",
        ),
    },
    {
        "idx": 7, "cast": [], "speaker": "", "length": 90, "seed": 28107,
        "shot_scale": "wide", "camera_angle": "low_angle", "motion": "pan_right",
        "line": "",
        "acting": "流光羽箭如惊鸿撕裂满月墨云，照亮巍峨镇北孤城",
        "prompt": _h3_action_prompt(
            "Breathtaking sweeping low-angle wide fantasy shot looking up across the ancient glowing Chinese fortress pagoda towers, fluttering stag war banners, and colossal luminous full moon: a blazing gilded-and-crimson arrow streaks diagonally across the midnight storm clouds trailing a dazzling ribbon of golden firelight and spiraling crimson plum petals, illuminating the entire dark cloud canopy in radiant gold.",
            "Piercing dragon-like supersonic arrow shriek slicing across the night sky, roaring gust of wind through palace eaves, echoing thunder.",
            "Climax of epic Chinese xuanhuan orchestra: rapid heroic guzheng arpeggios, booming war drums, and soaring strings.",
        ),
    },
    {
        "idx": 8, "cast": ["谢珩"], "speaker": "谢珩", "length": 107, "seed": 28108,
        "shot_scale": "closeup", "camera_angle": "low_angle", "motion": "zoom_out",
        "line": "传令——镇北关，寸土未失。",
        "acting": "缓缓收弓，满月红梅映侧颜，冷冽俊颜露出一丝少年骄傲笑意",
        "prompt": _h3_spoken_prompt(
            "Serene iconic hero finale medium close-up atop the moonlit watchtower framed by blossoming crimson plum branches in soft foreground: the storm wind softens into gentle drifting petals and silver moonlight; Xie Heng slowly lowers his ornate gilded longbow to his side, glossy ink-black hair and crimson silk ribbons drifting gently past his sculpted jawline as a faint proud fearless half-smile graces his lips.",
            "with calm triumphant youthful pride and resonant epic finality",
            "传令——镇北关，寸土未失。",
            "Soft subsiding night breeze through plum blossoms, quiet distant lantern flicker, heroic clear Mandarin decree.",
        ),
    },
]


def stage_to_pod(allow_missing_kf: bool = False) -> dict:
    """将 8 镜国风玄幻项目、谢珩定妆与 8 张首帧同步到 k3s-nas 线上演播台（0 GPU 消耗）。"""
    kube, pod = base_mod._kube_pod()
    LOCAL_SERIES_DIR.mkdir(parents=True, exist_ok=True)
    ep_dir = LOCAL_SERIES_DIR / EP_SLUG
    kf_dir = ep_dir / "keyframes"
    kf_dir.mkdir(parents=True, exist_ok=True)

    missing = [s["idx"] for s in SHOTS if not (kf_dir / f"shot_{s['idx']:02d}.jpg").is_file()]
    if missing and not allow_missing_kf:
        raise RuntimeError(f"缺少首帧图片: {missing}，请先运行 gen_xieheng_moonlit_assets.py")

    pod_ep = f"/data/filmkit/films/{SERIES_SLUG}_{EP_SLUG}"
    pod_assets = f"/data/filmkit/assets/{SERIES_SLUG}"
    subprocess.run(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--",
         "mkdir", "-p", f"{pod_ep}/keyframes", f"{pod_ep}/clips_h3", f"{pod_assets}/characters"],
        check=True,
    )

    for ch in CHARACTERS_SPEC:
        src = LOCAL_SERIES_DIR / "assets" / ch["asset"]
        if src.is_file():
            subprocess.run(
                ["kubectl", "--kubeconfig", kube, "-n", "memento", "cp",
                 str(src), f"memento/{pod}:{pod_assets}/characters/{ch['asset']}"],
                check=True,
            )
    for s in SHOTS:
        src = kf_dir / f"shot_{s['idx']:02d}.jpg"
        if src.is_file():
            subprocess.run(
                ["kubectl", "--kubeconfig", kube, "-n", "memento", "cp",
                 str(src), f"memento/{pod}:{pod_ep}/keyframes/shot_{s['idx']:02d}.jpg"],
                check=True,
            )

    story_text = (
        "满月红梅雪夜，三万铁骑兵临镇北孤城。二十岁少年将军谢珩立于箭楼之上，"
        "高束墨发红带翻飞，拉满玄铁雕金长弓，一箭流光撕裂满月云海震退敌军，寸土未失。"
    )
    payload = {
        "series_slug": SERIES_SLUG,
        "series_name": SERIES_NAME,
        "ep_slug": EP_SLUG,
        "style": engines.PROJECT_PRESETS["guofeng_xuanhuan_epic"]["style"],
        "story_text": story_text,
        "characters": CHARACTERS_SPEC,
        "shots": [
            {
                "idx": s["idx"],
                "cast": s["cast"],
                "speaker": s["speaker"],
                "length": s["length"],
                "seed": s["seed"],
                "duration": round(s["length"] / 24.0, 2),
                "shot_scale": s["shot_scale"],
                "camera_angle": s["camera_angle"],
                "motion": s["motion"],
                "dialogue": (f"{s['speaker']}：{s['line']}" if (s["speaker"] and s["line"]) else ""),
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
    proj = s.create_project(data['series_name'], slug=data['series_slug'], style=data['style'], aspect='vertical', default_engine='h3', preset='guofeng_xuanhuan_epic')
else:
    s.update_project(proj['id'], name=data['series_name'], style=data['style'], preset='guofeng_xuanhuan_epic')

existing_chars = {{c['name']: c for c in s.list_characters(proj['id'])}}
for ch in data['characters']:
    ref_rel = f"assets/{{data['series_slug']}}/characters/{{ch['asset']}}"
    if ch['name'] not in existing_chars:
        created = s.create_character(proj['id'], ch['name'], role=ch['role'], look=ch['look'], voice=ch['voice'])
        s.update_character(created['id'], reference_path=ref_rel)
    else:
        s.update_character(existing_chars[ch['name']]['id'], role=ch['role'], look=ch['look'], voice=ch['voice'], reference_path=ref_rel)

eps = s.list_episodes(proj['id'])
ep = next((e for e in eps if e['slug'] == data['ep_slug']), None)
if not ep:
    ep = s.create_episode(proj['id'], title=data['series_name'], slug=data['ep_slug'], aspect='vertical', engine='h3', story_text=data['story_text'], subtitle_preset='manga_gold', export_profile='viral_skit', title_banner='满月红梅 · 镇北孤城')
else:
    s.update_episode(ep['id'], title=data['series_name'], story_text=data['story_text'], export_profile='viral_skit', subtitle_preset='manga_gold', title_banner='满月红梅 · 镇北孤城', end_card='少年将军 · 谢珩 · 完')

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
        'lip_sync': bool(sh['dialogue']),
    }}
    for sh in data['shots']
])
for sh_row, sh_meta in zip(shots, data['shots']):
    kf_rel = f"films/{{data['series_slug']}}_{{data['ep_slug']}}/keyframes/shot_{{sh_meta['idx']:02d}}.jpg"
    if (Path('/data/filmkit') / kf_rel).is_file():
        s.add_shot_candidate(sh_row['id'], path=kf_rel, kind='image', source='gemini_guofeng_v1')
s.close()
print('STAGE_META:' + json.dumps({{'project_id': proj['id'], 'episode_id': ep['id'], 'shot_count': len(shots)}}, ensure_ascii=False))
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


def _pod_worker_code(comfy_url: str, manifest_json: str) -> str:
    return f"""#!/usr/bin/env python3
import json, os, sys, time
from pathlib import Path
sys.path.insert(0, '/app')
from filmkit import graphs, video as vid
from filmkit.comfy import ComfyClient

COMFY_URL = {comfy_url!r}.rstrip('/')
MANIFEST = json.loads({manifest_json!r})
WORK = Path({POD_WORK!r})
WORK.mkdir(parents=True, exist_ok=True)
LOG_FILE = WORK / "runner.log"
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
    stage = Path("/tmp/xh_unique_uploads")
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
            log(f"READY {{COMFY_URL}} | fl2va={{models_fl['diffusion']}} | enc={{models_fl['encoder']}} | ref2va={{models_ref['diffusion'] if models_ref else None}} | notes={{notes_fl}}")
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

    def _maybe_save_anchor(speaker, raw_mp4):
        if not speaker or speaker in speaker_anchors:
            return
        dst = ANCHOR_DIR / f"{{speaker}}.wav"
        ok = vid.extract_voice_anchor(ff, raw_mp4, dst, duration=4.2, ffprobe=fp)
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
        nm = upload_unique(client, wav, f"xh_voice_{{abs(hash(speaker))%100000}}.wav")
        uploaded_anchors[speaker] = nm
        return nm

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
        kf_name = upload_unique(client, kf_path, f"xh_kf_{{idx:02d}}.jpg")
        au_name = _get_anchor_name(s["speaker"])
        prompt_txt = s["prompt"]
        cfg_h3 = {{
            "width": 768,
            "height": 1344,
            "fps": 24,
            "steps": 24,
            "sampler": "res_multistep",
            "scheduler": "simple",
            "h3_safe_sage_attention": False,
        }}
        last_err = None
        for retry in range(3):
            try:
                seed = int(s["seed"]) + retry * 1000
                if au_name and models_ref:
                    p_use = prompt_txt
                    if "<Audio 1>" not in p_use:
                        p_use = p_use.replace(
                            "<Picture 1> (from [Shot 1]) is fully referenced.",
                            "<Picture 1> (from [Shot 1]) is fully referenced. The voice timbre of <Audio 1> is strictly matched for (S1).",
                        )
                    g = graphs.h3_reference_graph(
                        cfg_h3, models_ref, p_use, seed, s["length"], [],
                        f"xh_s{{idx:02d}}_ref", ref_audio_names=[au_name], first_frame=kf_name,
                    )
                    mtag = "ref2va_bf16_768p_24s"
                else:
                    g = graphs.h3_graph(
                        cfg_h3, models_fl, prompt_txt, seed, s["length"],
                        f"xh_s{{idx:02d}}_fl", first_frame=kf_name,
                    )
                    mtag = "fl2va_bf16_768p_24s"
                t0 = time.time()
                pid = client.submit(g)
                log(f"[s{{idx:02d}}] SUBMITTED ({{mtag}}, {{s['length']}}f) pid={{pid}}")
                entry = client.wait(pid, timeout=1800)
                outs = client.outputs(entry, kinds=("videos", "gifs", "images"))
                if not outs:
                    raise RuntimeError("no video output")
                client.download(outs[0], raw_mp4)
                if not vid.mp4_valid(raw_mp4, ff, fp):
                    raise RuntimeError("invalid mp4")
                _maybe_save_anchor(s["speaker"], raw_mp4)
                done_n += 1
                log(f"[s{{idx:02d}}] DONE {{raw_mp4.stat().st_size/1024/1024:.2f}} MB in {{time.time()-t0:.1f}}s [{{done_n}}/{{total}}]")
                last_err = None
                break
            except Exception as e:
                last_err = e
                log(f"[s{{idx:02d}}] RETRY {{retry+1}} ERR: {{e}}")
                try:
                    client.free()
                except Exception:
                    pass
                time.sleep(4)
        if last_err is not None:
            raise RuntimeError(f"shot {{idx:02d}} failed: {{last_err}}")

    log(f"=== XIEHENG_MOONLIT 8/8 BF16 768P DONE in {{(time.time()-t_all)/60:.1f}} min ===")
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
                        raise RuntimeError(f"Pod worker exited unexpectedly without DONE.marker:\n{status_block}")
        except RuntimeError:
            raise
        except Exception as exc:
            print(f"[poll-retry] {exc}", flush=True)
        time.sleep(15.0)
    raise RuntimeError(f"Pod worker timed out after {timeout_sec:.0f}s")


def build_manifest() -> dict:
    return {
        "series_slug": SERIES_SLUG,
        "shots": [
            {"idx": s["idx"], "speaker": s["speaker"], "length": s["length"], "seed": s["seed"], "prompt": s["prompt"]}
            for s in SHOTS
        ],
    }


def run_on_comfy_url(comfy_url: str) -> None:
    """在已就绪的 ComfyUI 隧道上直接启动 pod worker 跑完谢珩 8 镜（零重复下载、不自行停机）。"""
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
    print(f"=== Launching 8-shot Xie Heng H3 BF16 768P worker on {comfy_url} ===", flush=True)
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
    """拉起或复用 Colab 大显存 GPU（A100/G4/H100），跑完 8 镜 768P BF16 并自动释放停表。"""
    kube, pod = base_mod._kube_pod()
    _clean_pod_work(kube, pod)
    manifest = build_manifest()

    env_comfy = (os.environ.get("FILMKIT_COMFY_URL") or "").strip().rstrip("/")
    cli_session = ""
    cli_endpoint = ""
    control_url = ""
    control_token = ""
    need_release = False

    try:
        if env_comfy:
            comfy_url = env_comfy
            print(f"=== Using existing ComfyUI endpoint: {comfy_url} ===", flush=True)
        else:
            print("=== Requesting Colab high-VRAM GPU (A100/G4/H100) for 8-shot H3 BF16 + 768P ===", flush=True)
            sess = colab_session.open_gpu_session(
                log=lambda m: print(m, flush=True),
                gpu_order=os.environ.get("FILMKIT_COLAB_GPUS") or "A100,G4,H100",
                session=os.environ.get("FILMKIT_COLAB_SESSION") or "filmkit-xh",
            )
            try:
                cli_session = sess.cli_session_name
                env_banner = (
                    "# ==================================================================\n"
                    f"# 【FILMKIT 当前绑定 · {SERIES_NAME}】H3 BF16 + 768P 8 镜高燃国风渲染\n"
                    "# ==================================================================\n"
                )
                min_vram_gb = float(os.environ.get("FILMKIT_MIN_VRAM_GB", "65.0"))
                env_code = env_banner + base_mod._build_env_check_code()
                env = sess.wait_for_gpu(env_code, min_vram_gb=min_vram_gb)
                need_release = True
                cli_endpoint = sess.cli_endpoint

                extra_torch_fix = ""
                if not env.get("cuda_ok"):
                    extra_torch_fix = (
                        "import subprocess\n"
                        "subprocess.run('pip install -q --upgrade torch torchvision torchaudio "
                        "--index-url https://download.pytorch.org/whl/cu128', shell=True, check=True)\n"
                    )

                bundles = ["h3_bf16", "h3_ref2va_bf16"]
                setup_code = compute._build_setup_code(
                    bundles, use_gdrive_cache=False, with_indextts=False, enable_h3_safe_sage=False,
                )
                setup_info = None
                for attempt in range(3):
                    print(f"[colab] Setup ComfyUI + {bundles} (BF16 768P single-worker) [try {attempt+1}/3]...", flush=True)
                    try:
                        setup_info = sess.run_cell(1, extra_torch_fix + setup_code, "FILMKIT_SETUP:", 1800.0)
                        break
                    except Exception as exc:
                        print(f"[colab] SETUP_RETRY ({attempt+1}/3): {exc}", flush=True)
                        if attempt == 2:
                            raise
                        time.sleep(5.0)
                        env = sess.wait_for_gpu(env_code, min_vram_gb=min_vram_gb)
                        cli_endpoint = sess.cli_endpoint
                print(
                    f"[colab] SETUP DONE: models={len((setup_info or {}).get('models', []))}, "
                    f"elapsed={(setup_info or {}).get('elapsed_s')}s",
                    flush=True,
                )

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
                print(
                    f"=== Colab GPU READY: {ready.get('gpu')} ({ready.get('vram_total_gb')}GB) -> {comfy_url} ===",
                    flush=True,
                )
            finally:
                sess.close()

        worker_src = _pod_worker_code(comfy_url, json.dumps(manifest, ensure_ascii=False))
        local_worker = LOCAL_SERIES_DIR / "_pod_worker.py"
        local_worker.parent.mkdir(parents=True, exist_ok=True)
        local_worker.write_text(worker_src, encoding="utf-8")
        _clean_pod_work(kube, pod)
        subprocess.run(
            ["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(local_worker), f"memento/{pod}:{POD_WORK}/worker.py"],
            check=True,
        )
        print("=== Launching 8-shot H3 BF16 768P daemon worker inside k3s-nas pod ===", flush=True)
        subprocess.run(
            [
                "kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--",
                "sh", "-c",
                f"nohup python3 -u {POD_WORK}/worker.py >{POD_WORK}/worker_stderr.log 2>&1 < /dev/null & echo $! > {POD_WORK}/worker.pid; sleep 1",
            ],
            check=True,
        )
        _wait_pod_worker(kube, pod, timeout_sec=14400.0)
    finally:
        if need_release:
            print("=== Releasing Colab GPU and verifying billing stopped ===", flush=True)
            ok_rel = release_colab(
                control_url, control_token,
                cli_session=cli_session, cli_endpoint=cli_endpoint,
                log=lambda m: print(m, flush=True),
            )
            print(f"=== Colab release result: {ok_rel} ===", flush=True)
            try:
                cli = ColabCli(log=lambda m: print(m, flush=True))
                if cli.installed and cli.authorized():
                    ov = cli.account_overview()
                    print(f"=== Colab Account Verification: {json.dumps(ov, ensure_ascii=False)} ===", flush=True)
            except Exception as exc:
                print(f"[colab] account_overview check skipped: {exc}", flush=True)


def master_h3_30fps() -> Path:
    """压制 30-40 秒国风玄幻高燃 30fps 768P 样片并同步至线上演播台（净身元数据 + 结尾定格闭环）。"""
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
                ff, norm_path, trim_path, ffprobe=fp, lead_max=0.20, tail_keep=0.35, min_dur=2.4, crf=16, preset="medium", threads=4,
            )
            if not did_trim:
                shutil.copy2(norm_path, trim_path)
                dur = vid.probe_duration(trim_path, ff, fp)
        else:
            shutil.copy2(norm_path, trim_path)
            dur = vid.probe_duration(trim_path, ff, fp)

        # 末镜追加 1.2s 极美满月定格（不黑屏，承载收尾定格字样）
        if idx == SHOTS[-1]["idx"]:
            freeze_path = work / f"seg_{idx:02d}_freeze.mp4"
            vid.run([
                ff, "-y", "-v", "error", "-i", str(trim_path),
                "-vf", "tpad=stop_mode=clone:stop_duration=1.20",
                "-af", "apad=pad_dur=1.20",
                "-c:v", "libx264", "-crf", "16", "-preset", "medium", "-threads", "4", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
                "-movflags", "+faststart", str(freeze_path),
            ])
            shutil.move(str(freeze_path), str(trim_path))
            dur = vid.probe_duration(trim_path, ff, fp)

        segments.append(trim_path.name)
        durations.append(dur)
        if s["line"]:
            pauses = detect_speech_pauses(ff, trim_path, noise_db=-30.0, min_dur=0.18)
            sub_pauses.append([cur_t + t for t in pauses])
            sub_end = max(cur_t + 0.8, cur_t + dur - (1.25 if idx == SHOTS[-1]["idx"] else 0.14))
            sub_entries.append((cur_t + 0.12, sub_end, s["line"]))
        cur_t += dur

    total = sum(durations)
    ass_name = f"{SERIES_SLUG}_30fps.ass"
    epic_keywords = ("三万铁骑", "镇北关", "埋骨地", "三千忠魂", "退兵三十里", "别走了", "寸土未失")
    vid.write_ass(
        work / ass_name, sub_entries, width=w_out, height=h_out, preset="manga_gold",
        title_banner="", split_sentences=True, highlight_keywords=epic_keywords,
        subtitle_pauses=sub_pauses, strip_speaker=True,
        top_badge="满月红梅 · 镇北孤城", top_badge_dur=4.5,
        outro_badge=(max(0.0, total - 1.9), total - 0.08, "少年将军 · 谢珩 · 完"),
    )
    vid.concat_video(ff, work, segments, "_cat.mp4")
    native_audio = vid.concat_audio(ff, work, segments, durations, "_cat_audio.m4a", fp, room_tone=True)
    out_mp4 = vid.finalize(
        ff, work, "_cat.mp4", f"{SERIES_SLUG}_h3_bf16_768p_30fps_nosr.mp4",
        subtitle_filter=vid.build_ass_filter(ass_name),
        native_audio=native_audio, native_volume=1.0,
        fade_out=0.5, video_fade_out=0.0, total=total,
        crf=16, preset="medium", threads=4,
        loudnorm=True, target_lufs=-14.5, film_finish="natural",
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
import sys
from pathlib import Path
sys.path.insert(0, '/app')
from filmkit.serve.studio_store import StudioStore
s = StudioStore(Path('/data/filmkit/.filmkit_serve/studio.db'))
for sh in s.list_shots('{ep_id}'):
    idx = sh['sort_order']
    s.add_shot_candidate(sh['id'], path=f'films/{SERIES_SLUG}_{EP_SLUG}/clips_h3/shot_{{idx:02d}}_h3_768p_bf16.mp4', kind='clip', source='comfy_h3:bf16_768p_24s')
s.close()
print('STUDIO_SYNCED_XIEHENG: 8')
"""
    subprocess.run(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", sync_py],
        check=True,
    )
    return final_local


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "stage"
    if mode == "stage":
        stage_to_pod(allow_missing_kf=False)
    elif mode == "render_h3":
        render_h3_bf16_768p()
    elif mode == "master_h3":
        master_h3_30fps()
    elif mode == "all":
        stage_to_pod(allow_missing_kf=False)
        render_h3_bf16_768p()
        master_h3_30fps()
    else:
        raise SystemExit(f"Unknown mode: {mode}")


if __name__ == "__main__":
    main()
