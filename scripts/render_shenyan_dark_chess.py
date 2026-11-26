#!/usr/bin/env python3
"""《满城风雪，世子执棋问罪：这局棋，你拿什么赢我？》
30-40 秒暗黑清冷 3D 国风权谋微剧场（8 镜 · 成片约 34 秒 · 768x1344 MiniMax-H3 BF16 24 步 · 单主角 ref2va 声纹锁死 · 30fps 母带）

支持模式：
1) `stage`: 同步项目、沈砚定妆与 8 张首帧到 k3s-nas 线上演播台（0 GPU 消耗）。
2) `render_h3`: 申请/复用 Colab GPU 跑 8 镜并释放停表（若设置 `FILMKIT_COMFY_URL` 则直接复用已有热机隧道、零重复下载且不主动停机，便于多片连跑后统一停表）。
3) `master_h3`: 压制 30fps 清冷暗黑 3D 国风母带（净身元数据 + 结尾定格闭环）并同步线上演播台。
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

SERIES_SLUG = "shenyan_dark_chess"
SERIES_NAME = "满城风雪，世子执棋问罪：这局棋，你拿什么赢我？"
EP_SLUG = "ep01"
SESSION_FILE = Path("/tmp/colab_shenyan_dark_chess_session.json")
META_FILE = ROOT / "films" / SERIES_SLUG / "studio_meta.json"
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity-cli/brain/79bd668f-9a95-4a72-829e-712184af9fe3")
LOCAL_SERIES_DIR = ROOT / "films" / SERIES_SLUG
POD_WORK = f"/data/filmkit/films/_batch_{SERIES_SLUG}"

VOICE_SHENYAN = (
    "deep magnetic velvety cool-toned 22-year-old Chinese aristocratic male voice, "
    "unhurried languid Mandarin with dangerous quiet amusement and icy noble dominance, intimate close-mic resonance, zero shouting"
)

SCENE_INK_STUDY = (
    "Semi-realistic 3D Chinese historical dark-aesthetic CGI donghua film (Unreal Engine 5 cinematic rendering), "
    "set inside a quiet austere classical Chinese nobleman study bathed in cool pale afternoon window light with drifting dust motes: "
    "a grand monochrome ink-wash mountain painting screen standing behind a carved dark rosewood official armchair, "
    "a dark wooden low tea-and-go table in foreground with an antique wooden Go board scattered with obsidian black and white jade stones, "
    "and a dark glazed Jian-ware porcelain teacup emitting faint wisps of steam"
)

COOL_GUQIN_MUSIC = (
    "Ultra-restrained cold atmospheric Chinese guqin solo notes and whisper-quiet dark cello drone "
    "with generous quiet room silence beneath the crystal-clear intimate Mandarin voice and crisp Go stone clicks."
)

CHARACTERS_SPEC = [
    {
        "name": "沈砚",
        "role": "男主 · 22岁暗黑清冷权谋世子",
        "look": (
            "22岁绝美清冷的半写实 3D 国风暗黑美型少年权臣：冷玉白净精致东方五官、狭长锋利凤眼配极淡红茶色眼尾、"
            "高挺鼻梁与微薄冷唇；光泽微湿的如墨长发自然半披散落肩头、额前几缕凌乱碎发轻垂眉梢；"
            "身穿重工暗银云纹暗花刺绣玄黑锦缎宽袍（领口雅致微敞露清冷锁骨线条、端庄高级不过度裸露），神态慵懒危险又深不可测"
        ),
        "voice": "zh-CN-YunxiNeural",
        "asset": "char_shen_yan.jpg",
        "slug": "shen_yan",
    },
]


def _h3_spoken_prompt(action: str, tone: str, line: str, sound: str) -> str:
    return (
        "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
        f"integrated_multimodal_description: [Shot 1] {SCENE_INK_STUDY}. {action} "
        f"Silky ink-black hair strands shift subtly with natural breathing and calm aristocratic poise, soft sunlight dust motes drifting across the ink-wash mountain screen behind. "
        f"Speaking in a {VOICE_SHENYAN}, {tone}, (S1) says: <d>[Chinese] {line} </d>\n"
        f"overall_soundscape: {sound}\n"
        f"non_diegetic_music: {COOL_GUQIN_MUSIC}"
    )


SHOTS: list[dict] = [
    {
        "idx": 1, "cast": ["沈砚"], "speaker": "沈砚", "length": 107, "seed": 29101,
        "shot_scale": "medium", "camera_angle": "eye_level", "motion": "zoom_in",
        "line": "听说，你连夜进宫，是替我备好断头酒了？",
        "acting": "慵懒斜倚紫檀圈椅，指尖轻转黑棋，抬眸直视镜头冷笑发问",
        "prompt": _h3_spoken_prompt(
            "Medium close-up centered on Shen Yan (22yo ethereal cold-jade 3D Chinese nobleman with glossy tousled long black hair, narrow crimson-tinted phoenix eyes, obsidian silk robes with subtle silver embroidery loosely draped at the collarbone) seated languidly in the carved dark rosewood official armchair before the monochrome ink-wash mountain screen: resting one arm along the wooden armrest while rolling a polished obsidian Go stone lazily between slender pale fingers, he lifts his heavy-lidded gaze directly into the camera with dangerous lazy amusement.",
            "with unhurried languid irony and chilling aristocratic poise",
            "听说，你连夜进宫，是替我备好断头酒了？",
            "Hushed classical Chinese wooden study acoustics, subtle soft click of stone against jade ring, intimate resonant Mandarin.",
        ),
    },
    {
        "idx": 2, "cast": ["沈砚"], "speaker": "沈砚", "length": 90, "seed": 29102,
        "shot_scale": "extreme_closeup", "camera_angle": "high_angle", "motion": "zoom_in",
        "line": "可惜，你漏算了一步。",
        "acting": "画外低沉冷声，冷白指尖稳稳将黑子啪一声落于棋盘天元",
        "prompt": _h3_spoken_prompt(
            "High-angle hyper-detailed macro close-up over the antique wooden Go board in cool slant window light: Shen Yan's pale slender fingers framed by dark obsidian silk cuff embroidered with fine silver cloud thread deliberately lower a glossy black Go stone and press it crisply down onto the central intersection, sealing off the surrounding white stones.",
            "off-camera in a velvety soft matter-of-fact tone laced with quiet menace",
            "可惜，你漏算了一步。",
            "Crisp decisive resonant clack of obsidian Go stone striking solid wooden Go board, subtle silk sleeve rustle, hushed study silence.",
        ),
    },
    {
        "idx": 3, "cast": ["沈砚"], "speaker": "沈砚", "length": 90, "seed": 29103,
        "shot_scale": "closeup", "camera_angle": "eye_level", "motion": "zoom_in",
        "line": "你藏在城西那三箱密信，昨晚已经送到我案头了。",
        "acting": "缓缓坐直身躯，侧颜冷光锋利，语气云淡风轻却步步诛心",
        "prompt": _h3_spoken_prompt(
            "Tight three-quarter close-up of Shen Yan shifting upright from the rosewood armchair: pale afternoon sunlight slices dramatically across his sculpted cheekbones, glossy loose black hair locks falling along his jaw, his dark crimson-cornered phoenix eyes gleaming with cool effortless dominance as he delivers the revelation calmly.",
            "with casual unbothered precision and icy quiet triumph",
            "你藏在城西那三箱密信，昨晚已经送到我案头了。",
            "Quiet creak of dark rosewood armchair, faint silk fabric shift, crisp intimate room acoustics.",
        ),
    },
    {
        "idx": 4, "cast": ["沈砚"], "speaker": "沈砚", "length": 90, "seed": 29104,
        "shot_scale": "extreme_closeup", "camera_angle": "eye_level", "motion": "zoom_in",
        "line": "怎么，手抖成这样，连茶都端不稳了？",
        "acting": "画外轻笑揶揄，修长指尖推过一盏冒着细微白雾的黑瓷热茶",
        "prompt": _h3_spoken_prompt(
            "Low tabletop macro close-up in cool window light: Shen Yan's pale slender fingers with silver-embroidered obsidian cuff glide a dark glazed Jian-ware porcelain teacup smoothly forward across the dark wooden Go table toward foreground camera, delicate pale wisps of steam curling gently upward from the amber tea surface.",
            "off-camera with a quiet soft mocking chuckle and intimate teasing cruelty",
            "怎么，手抖成这样，连茶都端不稳了？",
            "Soft smooth slide of stoneware teacup across polished wood table, quiet indoor stillness, warm low chuckle.",
        ),
    },
    {
        "idx": 5, "cast": ["沈砚"], "speaker": "沈砚", "length": 107, "seed": 29105,
        "shot_scale": "closeup", "camera_angle": "eye_level", "motion": "zoom_in",
        "line": "从你踏进这座书房起，满城禁军，听的便都是我的令。",
        "acting": "微微俯身逼近镜头，湿润黑发垂落眉梢，极强压迫感低沉宣判",
        "prompt": _h3_spoken_prompt(
            "Intimate overpowering first-person POV close-up: Shen Yan leans smoothly forward across the dark desk toward camera, glossy tousled ink-black hair strands brushing his brows and pale jawline, cool window light catching the faint crimson hue at the outer corners of his unwavering dark eyes as he lowers his voice to deliver an inescapable verdict.",
            "in a hushed dangerous low-pitched command heavy with absolute power",
            "从你踏进这座书房起，满城禁军，听的便都是我的令。",
            "Hushed intimate breath, faint rustle of heavy silk lapels leaning forward, dead-quiet classical study ambience.",
        ),
    },
    {
        "idx": 6, "cast": ["沈砚"], "speaker": "沈砚", "length": 90, "seed": 29106,
        "shot_scale": "medium", "camera_angle": "low_angle", "motion": "zoom_out",
        "line": "现在跪下认错，我还留你一条体面活路。",
        "acting": "重新缓缓靠回圈椅深处，居高临下气定神闲",
        "prompt": _h3_spoken_prompt(
            "Slightly low-angle composed medium shot of Shen Yan reclining gracefully back into the dark rosewood official armchair before the towering monochrome ink-wash mountain screen: voluminous obsidian silver-embroidered sleeves drape effortlessly over the carved armrests as sunlit dust motes float slowly behind his still aristocratic silhouette.",
            "with regal detached condescension and serene merciless calm",
            "现在跪下认错，我还留你一条体面活路。",
            "Soft sigh of settling silk robe against rosewood chair, vast quiet classical chamber resonance.",
        ),
    },
    {
        "idx": 7, "cast": ["沈砚"], "speaker": "沈砚", "length": 90, "seed": 29107,
        "shot_scale": "extreme_closeup", "camera_angle": "eye_level", "motion": "zoom_in",
        "line": "或者，你想亲眼看看，这局残棋怎么收官？",
        "acting": "极近特写微微偏头，冷冽眼底忽而化作一丝危险玩味的浅笑",
        "prompt": _h3_spoken_prompt(
            "Ultra-tight mesmerizing close-up framing Shen Yan's ethereal cold-jade face, sharp dark brows, crimson-tinted phoenix eyes, and glossy black stray hair locks: he tilts his head slightly as the icy stillness in his gaze melts into a slow dangerous playful half-smile directly at camera.",
            "with silky playful malice and seductive dark curiosity",
            "或者，你想亲眼看看，这局残棋怎么收官？",
            "Whisper-quiet study stillness, soft close-mic breathing, crystal-clear magnetic Mandarin.",
        ),
    },
    {
        "idx": 8, "cast": ["沈砚"], "speaker": "沈砚", "length": 107, "seed": 29108,
        "shot_scale": "medium", "camera_angle": "eye_level", "motion": "zoom_in",
        "line": "记住——这天下棋局，执黑者，才定生死。",
        "acting": "指尖轻抚黑棋，慵懒抬眸直视镜头，清冷孤傲一锤定音",
        "prompt": _h3_spoken_prompt(
            "Iconic cinematic finale medium close-up across the wooden Go board in front of the pale ink-wash mountain screen: Shen Yan rests his pale fingertips lightly atop a glossy black Go stone on the board while gazing straight into camera with languid sovereign finality, cool window light illuminating his tousled glossy black hair and dark silver-embroidered silk lapels.",
            "with slow resonant sovereign authority and unforgettable chilling elegance",
            "记住——这天下棋局，执黑者，才定生死。",
            "Delicate fingertip brushing smooth stone on wood, fading quiet guqin harmonic note, serene heavy silence.",
        ),
    },
]


def stage_to_pod(allow_missing_kf: bool = False) -> dict:
    """将 8 镜暗黑清冷 3D 国风项目、沈砚定妆与 8 张首帧同步到 k3s-nas 线上演播台（0 GPU 消耗）。"""
    kube, pod = base_mod._kube_pod()
    LOCAL_SERIES_DIR.mkdir(parents=True, exist_ok=True)
    ep_dir = LOCAL_SERIES_DIR / EP_SLUG
    kf_dir = ep_dir / "keyframes"
    kf_dir.mkdir(parents=True, exist_ok=True)

    missing = [s["idx"] for s in SHOTS if not (kf_dir / f"shot_{s['idx']:02d}.jpg").is_file()]
    if missing and not allow_missing_kf:
        raise RuntimeError(f"缺少首帧图片: {missing}，请先运行 gen_shenyan_dark_chess_assets.py")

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
        "水墨屏风前的冷调书房，22岁暗黑清冷权谋世子沈砚斜倚紫檀圈椅执黑棋落子，"
        "步步拆穿来客密谋，从容宣告满城禁军皆听其令，留下「这天下棋局，执黑者才定生死」的极致压迫感。"
    )
    payload = {
        "series_slug": SERIES_SLUG,
        "series_name": SERIES_NAME,
        "ep_slug": EP_SLUG,
        "style": engines.PROJECT_PRESETS["guofeng_3d_dark"]["style"],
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
                "dialogue": f"{s['speaker']}：{s['line']}",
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
    proj = s.create_project(data['series_name'], slug=data['series_slug'], style=data['style'], aspect='vertical', default_engine='h3', preset='guofeng_3d_dark')
else:
    s.update_project(proj['id'], name=data['series_name'], style=data['style'], preset='guofeng_3d_dark')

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
    ep = s.create_episode(proj['id'], title=data['series_name'], slug=data['ep_slug'], aspect='vertical', engine='h3', story_text=data['story_text'], subtitle_preset='cinema_sub', export_profile='viral_skit', title_banner='墨玉世子 · 执棋问罪')
else:
    s.update_episode(ep['id'], title=data['series_name'], story_text=data['story_text'], export_profile='viral_skit', subtitle_preset='cinema_sub', title_banner='墨玉世子 · 执棋问罪', end_card='墨玉世子 · 沈砚 · 完')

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
        'lip_sync': True,
    }}
    for sh in data['shots']
])
for sh_row, sh_meta in zip(shots, data['shots']):
    kf_rel = f"films/{{data['series_slug']}}_{{data['ep_slug']}}/keyframes/shot_{{sh_meta['idx']:02d}}.jpg"
    if (Path('/data/filmkit') / kf_rel).is_file():
        s.add_shot_candidate(sh_row['id'], path=kf_rel, kind='image', source='gemini_guofeng_3d_v1')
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
    stage = Path("/tmp/sy_unique_uploads")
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
        nm = upload_unique(client, wav, f"sy_voice_{{abs(hash(speaker))%100000}}.wav")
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
        kf_name = upload_unique(client, kf_path, f"sy_kf_{{idx:02d}}.jpg")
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
                        f"sy_s{{idx:02d}}_ref", ref_audio_names=[au_name], first_frame=kf_name,
                    )
                    mtag = "ref2va_bf16_768p_24s"
                else:
                    g = graphs.h3_graph(
                        cfg_h3, models_fl, prompt_txt, seed, s["length"],
                        f"sy_s{{idx:02d}}_fl", first_frame=kf_name,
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

    log(f"=== SHENYAN_DARK_CHESS 8/8 BF16 768P DONE in {{(time.time()-t_all)/60:.1f}} min ===")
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
    """在已就绪的 ComfyUI 隧道上直接启动 pod worker 跑完沈砚 8 镜（零重复下载、不自行停机）。"""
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
    print(f"=== Launching 8-shot Shen Yan H3 BF16 768P worker on {comfy_url} ===", flush=True)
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
    """独立拉起或复用已有隧道跑完 8 镜 768P BF16。"""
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
            session=os.environ.get("FILMKIT_COLAB_SESSION") or "filmkit-sy",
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
            setup_code = compute._build_setup_code(["h3_bf16", "h3_ref2va_bf16"], use_gdrive_cache=False, with_indextts=False, enable_h3_safe_sage=False)
            sess.run_cell(1, extra_torch_fix + setup_code, "FILMKIT_SETUP:", 1800.0)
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
        run_on_comfy_url(comfy_url)
    finally:
        if need_release:
            release_colab(control_url, control_token, cli_session=cli_session, cli_endpoint=cli_endpoint, log=lambda m: print(m, flush=True))


def master_h3_30fps() -> Path:
    """压制 30-40 秒清冷暗黑 3D 国风 30fps 768P 样片并同步至线上演播台（净身元数据 + 结尾定格闭环）。"""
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
        _, dur, did_trim = vid.trim_clip_dead_air(
            ff, norm_path, trim_path, ffprobe=fp, lead_max=0.20, tail_keep=0.35, min_dur=2.4, crf=16, preset="medium", threads=4,
        )
        if not did_trim:
            shutil.copy2(norm_path, trim_path)
            dur = vid.probe_duration(trim_path, ff, fp)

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
        pauses = detect_speech_pauses(ff, trim_path, noise_db=-30.0, min_dur=0.18)
        sub_pauses.append([cur_t + t for t in pauses])
        sub_end = max(cur_t + 0.8, cur_t + dur - (1.25 if idx == SHOTS[-1]["idx"] else 0.14))
        sub_entries.append((cur_t + 0.12, sub_end, s["line"]))
        cur_t += dur

    total = sum(durations)
    ass_name = f"{SERIES_SLUG}_30fps.ass"
    dark_keywords = ("断头酒", "漏算了一步", "三箱密信", "满城禁军", "体面活路", "执黑者", "定生死")
    vid.write_ass(
        work / ass_name, sub_entries, width=w_out, height=h_out, preset="cinema_sub",
        title_banner="", split_sentences=True, highlight_keywords=dark_keywords,
        subtitle_pauses=sub_pauses, strip_speaker=True,
        top_badge="墨玉世子 · 执棋问罪", top_badge_dur=4.5,
        outro_badge=(max(0.0, total - 1.9), total - 0.08, "墨玉世子 · 沈砚 · 完"),
    )
    vid.concat_video(ff, work, segments, "_cat.mp4")
    native_audio = vid.concat_audio(ff, work, segments, durations, "_cat_audio.m4a", fp, room_tone=True)
    out_mp4 = vid.finalize(
        ff, work, "_cat.mp4", f"{SERIES_SLUG}_h3_bf16_768p_30fps_nosr.mp4",
        subtitle_filter=vid.build_ass_filter(ass_name),
        native_audio=native_audio, native_volume=1.0,
        fade_out=0.5, video_fade_out=0.0, total=total,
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
import sys
from pathlib import Path
sys.path.insert(0, '/app')
from filmkit.serve.studio_store import StudioStore
s = StudioStore(Path('/data/filmkit/.filmkit_serve/studio.db'))
for sh in s.list_shots('{ep_id}'):
    idx = sh['sort_order']
    s.add_shot_candidate(sh['id'], path=f'films/{SERIES_SLUG}_{EP_SLUG}/clips_h3/shot_{{idx:02d}}_h3_768p_bf16.mp4', kind='clip', source='comfy_h3:bf16_768p_24s')
s.close()
print('STUDIO_SYNCED_SHENYAN: 8')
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
    else:
        raise SystemExit(f"Unknown mode: {mode}")


if __name__ == "__main__":
    main()
