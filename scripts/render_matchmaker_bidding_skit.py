#!/usr/bin/env python3
"""《家宴七大姑轮番催婚，我掏出「相亲供应商招标书」现场给她们打分》
1-2 分钟中国化爆梗短视频（14 镜 · 成片约 70-85 秒 · 768x1344 H3 BF16 高精原生画质 · 24 步 · 纯现场人声 · Real-Camera 2.0 母带）

流程：
1) `stage`: 在线上 k3s-nas 演播台创建 `chinese_viral_skit` 项目、3 位中国本土角色与 14 镜并上传 14 张首帧（0 GPU 消耗）。
2) `render_h3`: 拉起 Colab 大显存 GPU（G4/A100/H100，加载 h3_bf16 + h3_ref2va_bf16，单路防 OOM），跑完 14 镜 768x1344 BF16 剧情版，跑完立即释放 GPU 并核实停表。
3) `master_h3`: 用 Real-Camera 2.0（去 AI 发呆留白 + 连续片场环境底噪 + 无暗角自然 35mm 细颗粒收口 + 纯净电影字幕）压制 768P 剧情版并同步至线上演播台。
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

SERIES_SLUG = "matchmaker_bidding"
SERIES_NAME = "家宴被二姑催婚，我掏出相亲供应商招标书现场打分"
EP_SLUG = "ep01"
SESSION_FILE = Path("/tmp/colab_matchmaker_bidding_session.json")
META_FILE = ROOT / "films" / SERIES_SLUG / "studio_meta.json"
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity-cli/brain/79bd668f-9a95-4a72-829e-712184af9fe3")
LOCAL_SERIES_DIR = ROOT / "films" / SERIES_SLUG
POD_WORK = f"/data/filmkit/films/_batch_{SERIES_SLUG}"

# 3 位真实中国本土家庭角色声线锚点（接地气日常普通话，零播音腔/译制腔）
VOICE_CHENYU = (
    "natural realistic everyday 28-year-old mainland Chinese male office worker voice, "
    "deadpan calm conversational Mandarin with subtle earnest comedic irony, zero theatrical or broadcast cadence"
)
VOICE_AUNT = (
    "natural realistic lively 53-year-old mainland Chinese middle-aged auntie voice, "
    "warm chatty expressive everyday Mandarin shifting from nosy enthusiasm to flustered indignance, zero broadcast cadence"
)
VOICE_MOM = (
    "natural realistic kind 55-year-old mainland Chinese mother voice, "
    "gentle grounded everyday Mandarin with dry deadpan humor and effortless family authority, zero theatrical cadence"
)

# 统一中国普通家庭餐厅场景锚点（真实烟火气，零豪宅/欧式/混血感）
SCENE_CN_DINING = (
    "Candid live-action mainland Chinese slice-of-life comedy shot on Sony FX6 35mm/50mm cinema prime lens, "
    "authentic ordinary mainland Han Chinese everyday faces with natural skin micro-texture, subtle pores, "
    "monolid or inner-double eyelids, soft brow ridge, moderate nose bridge, warm natural Chinese skin tone, "
    "zero mixed-race features, zero beauty-filter smoothing. "
    "Set inside a lived-in everyday mainland Chinese apartment dining room in natural afternoon window daylight: "
    "a dark-walnut dining table covered with a clear plastic protective mat, real home-cooked Chinese dishes "
    "(braised pork belly, stir-fried broccoli, tomato scrambled eggs, white ceramic bowls, bamboo chopsticks, "
    "plastic tissue box, stainless insulated flask, orange soda bottle), light beige tiled floor, wooden sideboard "
    "with electric rice cooker and Chinese wall calendar softly out of focus behind"
)

PURE_ONSET_MUSIC = (
    "None. Zero background music; capture pure live-set conversational Mandarin dialogue, "
    "subtle ceramic bowl and chopstick clinks, natural comedic breath pauses, and authentic Chinese dining room ambience only."
)

CHARACTERS_SPEC = [
    {
        "name": "陈宇",
        "role": "男主 · 28岁普通中国互联网项目经理",
        "look": (
            "28岁普通中国本土小伙长相，标准汉族普通人骨相（微内双/单眼皮、自然平缓眉骨、中等鼻梁、柔和下颌线），"
            "暖黄调自然皮肤带细微真实毛孔（零磨皮零网红脸），自然日常短黑发略带碎发，"
            "身穿洗得柔软的灰蓝色纯棉圆领卫衣，神情一本正经诚恳又带点冷幽默"
        ),
        "voice": "zh-CN-YunxiNeural",
        "asset": "char_chen_yu.jpg",
        "slug": "chen_yu",
    },
    {
        "name": "二姑",
        "role": "催婚主力 · 53岁热情爱操心的中国二姑（陈桂兰）",
        "look": (
            "53岁真实普通中国中年阿姨长相，圆润亲切的中国本土面孔（内双、自然微笑法令纹与轻微眼袋、真实暖黄肤质），"
            "深栗色微卷齐耳短发，耳垂戴一对小巧传统金耳钉，"
            "身穿酒红色针织开衫内搭浅底小碎花衬衫，神态热络鲜活、情绪外放"
        ),
        "voice": "zh-CN-XiaobeiNeural",
        "asset": "char_er_gu.jpg",
        "slug": "er_gu",
    },
    {
        "name": "亲妈",
        "role": "终极反转王 · 55岁实诚淡定的中国亲妈（李秀珍）",
        "look": (
            "55岁真实普通中国慈祥妈妈长相，标准中国本土中年女性面孔（自然内双、真实细纹与零滤镜素颜肤质），"
            "齐耳直黑发夹带几缕自然银丝，身穿米杏色针织马甲内搭浅灰纯棉长袖，"
            "腰间系着朴素的浅蓝色纯棉家居围裙（前面有大口袋），神情从容温和又自带冷幽默"
        ),
        "voice": "zh-CN-XiaoxiaoNeural",
        "asset": "char_mom.jpg",
        "slug": "mom",
    },
]


def _h3_prompt(action: str, voice: str, tone: str, line: str, sound: str, silent_others: str = "") -> str:
    other_clause = (
        f" Other on-screen characters ({silent_others}) remain strictly silent with lips naturally closed, reacting only through subtle gaze, posture, and realistic breathing."
        if silent_others else ""
    )
    return (
        "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
        f"integrated_multimodal_description: [Shot 1] {SCENE_CN_DINING}. {action} "
        f"The camera has subtle organic handheld documentary breathing. "
        f"Speaking in a {voice}, {tone}, (S1) says: <d>[Chinese] {line} </d>{other_clause}\n"
        f"overall_soundscape: {sound}\n"
        f"non_diegetic_music: {PURE_ONSET_MUSIC}"
    )


SHOTS: list[dict] = [
    {
        "idx": 1, "cast": ["二姑", "陈宇"], "speaker": "二姑", "length": 124, "seed": 26101,
        "shot_scale": "medium", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "小宇啊，你表弟二胎都会打酱油了，你打算单到退休呀？",
        "acting": "热络笑眯眯，带着长辈催婚的打趣语气",
        "prompt": _h3_prompt(
            "Medium over-the-shoulder shot across the Chinese family dining table: Aunt (53yo Chinese woman in burgundy cardigan) leans warmly forward picking up a piece of braised pork with bamboo chopsticks toward Chen Yu's white bowl with a teasing nosy grin.",
            VOICE_AUNT, "with warm teasing auntie energy and lively natural smile",
            "小宇啊，你表弟二胎都会打酱油了，你打算单到退休呀？",
            "Natural Chinese home dining room ambience, gentle chopstick clink against ceramic bowl, crisp conversational Mandarin.",
            silent_others="Chen Yu (S2)",
        ),
    },
    {
        "idx": 2, "cast": ["陈宇"], "speaker": "陈宇", "length": 124, "seed": 26102,
        "shot_scale": "ots", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "二姑，我今年真准备结婚，所以专门做了份招标。",
        "acting": "一本正经极其诚恳，像在开项目评审会",
        "prompt": _h3_prompt(
            "Over-the-shoulder shot past Aunt's blurred burgundy shoulder onto Chen Yu (28yo ordinary Chinese man in washed slate-blue cotton sweatshirt): he calmly sets down his chopsticks, reaches to his canvas tote bag, and places a neatly stapled stack of white A4 printed papers flat onto the plastic-covered dining table with complete deadpan sincerity.",
            VOICE_CHENYU, "with completely serious deadpan earnest business-meeting sincerity",
            "二姑，我今年真准备结婚，所以专门做了份招标。",
            "Soft wooden chopsticks resting on ceramic bowl, crisp rustle and thud of stapled A4 paper landing on dining table, realistic indoor acoustics.",
        ),
    },
    {
        "idx": 3, "cast": ["陈宇"], "speaker": "陈宇", "length": 90, "seed": 26103,
        "shot_scale": "extreme_closeup", "camera_angle": "high_angle", "motion": "zoom_in",
        "line": "先看资质，您是咱们家一号供应商。",
        "acting": "平淡严肃，甲方审查语气",
        "prompt": _h3_prompt(
            "High-angle candid close-up insert over the clear-plastic-covered dining table beside home-cooked dishes: Chen Yu's hand slides the stapled white A4 document titled 相亲供应商招标书 forward across the table and lays a red ballpoint pen neatly beside it.",
            VOICE_CHENYU, "off-camera in a calm matter-of-fact procurement-officer tone",
            "先看资质，您是咱们家一号供应商。",
            "Crisp paper sliding smoothly over clear plastic tablecloth, faint click of a plastic red pen, quiet home dining room tone.",
        ),
    },
    {
        "idx": 4, "cast": ["二姑"], "speaker": "二姑", "length": 124, "seed": 26104,
        "shot_scale": "closeup", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "啥招标书？我给你介绍的可是银行柜员，条件好着呢！",
        "acting": "又纳闷又好笑，随后自信炫耀",
        "prompt": _h3_prompt(
            "Candid close-up of Aunt (53yo Chinese woman in burgundy cardigan, short permed dark-brown hair, small gold studs): she squints down confusedly at the paper, chuckles incredulously, then looks up proudly waving one hand to brag about her match.",
            VOICE_AUNT, "shifting from baffled amused chuckle to proud enthusiastic boasting",
            "啥招标书？我给你介绍的可是银行柜员，条件好着呢！",
            "Natural indoor dining room acoustics, slight rustle of clothing and paper.",
        ),
    },
    {
        "idx": 5, "cast": ["陈宇"], "speaker": "陈宇", "length": 141, "seed": 26105,
        "shot_scale": "medium", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "二姑，去年您推了仨，一个坐下就卖保险，交付严重不达标。",
        "acting": "公事公办，手里拿红笔在纸上打叉",
        "prompt": _h3_prompt(
            "Candid medium close-up of Chen Yu (28yo ordinary Chinese man in slate-blue sweatshirt): keeping a completely straight face, he uncaps the red pen, firmly draws a quick mark on the A4 paper on the table, and looks up earnestly at Aunt off-camera.",
            VOICE_CHENYU, "with dry earnest project-manager disappointment and crisp phrasing",
            "二姑，去年您推了仨，一个坐下就卖保险，交付严重不达标。",
            "Sharp click of pen cap, scratch of ballpoint pen on paper, natural dining room tone.",
        ),
    },
    {
        "idx": 6, "cast": ["亲妈"], "speaker": "亲妈", "length": 124, "seed": 26106,
        "shot_scale": "closeup", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "哈哈，上次那个确实离谱，五分钟问我买不买年金险。",
        "acting": "憋不住笑，实诚拆台又带着家常随和",
        "prompt": _h3_prompt(
            "Candid close-up of Mom (55yo ordinary Chinese mother in oatmeal knitted vest and light-blue cotton apron, black bob hair with a few grey strands) seated beside them: she picks up a piece of broccoli, cannot hold back an amused laugh, and glances sidelong toward Aunt off-camera.",
            VOICE_MOM, "with a genuine amused chuckle and candid matter-of-fact homey tone",
            "哈哈，上次那个确实离谱，五分钟问我买不买年金险。",
            "Warm natural laughter, faint chopstick clink on ceramic dish, everyday Chinese apartment acoustics.",
        ),
    },
    {
        "idx": 7, "cast": ["二姑"], "speaker": "二姑", "length": 124, "seed": 26107,
        "shot_scale": "ots", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "那、那是意外！这次这姑娘绝对靠谱，照片就在我手机里！",
        "acting": "老脸一红急忙拍桌挽尊，举起手机证明",
        "prompt": _h3_prompt(
            "Over-the-shoulder candid shot onto Aunt (53yo Chinese woman in burgundy cardigan): visibly embarrassed and flustered, she lightly pats the table defensively, then eagerly grabs her smartphone from beside her bowl and holds it up toward Chen Yu.",
            VOICE_AUNT, "with flustered defensive stammer turning quickly into eager insistence",
            "那、那是意外！这次这姑娘绝对靠谱，照片就在我手机里！",
            "Light palm pat on clear plastic tablecloth, phone picked up from table, natural indoor acoustics.",
        ),
    },
    {
        "idx": 8, "cast": ["陈宇"], "speaker": "陈宇", "length": 141, "seed": 26108,
        "shot_scale": "closeup", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "行，按新合同走：相亲饭钱谁介绍谁垫付，没成退保证金。",
        "acting": "一脸诚恳念合同条款，语速稳而清脆",
        "prompt": _h3_prompt(
            "Tight candid medium close-up of Chen Yu (28yo Chinese man in slate-blue sweatshirt): totally unfazed, he neatly flips to page two of the stapled A4 document and taps the clause with the back of his red pen while looking steadily at Aunt off-camera.",
            VOICE_CHENYU, "with calm authoritative contract-reading clarity and zero smile",
            "行，按新合同走：相亲饭钱谁介绍谁垫付，没成退保证金。",
            "Crisp paper page flip, soft plastic pen tap on paper, natural Chinese home room acoustics.",
        ),
    },
    {
        "idx": 9, "cast": ["二姑"], "speaker": "二姑", "length": 107, "seed": 26109,
        "shot_scale": "closeup", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "啥玩意儿？我好心给你说媒，还得先交保证金？",
        "acting": "彻底懵住，筷子悬在半空声音拔高",
        "prompt": _h3_prompt(
            "Tight candid close-up of Aunt (53yo Chinese woman in burgundy cardigan): her chopsticks freeze mid-air above her bowl, eyes widening in genuine disbelief as she leans back slightly and blurts out in shock.",
            VOICE_AUNT, "in stunned high-pitched disbelief and comical exasperation",
            "啥玩意儿？我好心给你说媒，还得先交保证金？",
            "Sudden quiet dining room pause, crisp incredulous Chinese voice, authentic indoor acoustics.",
        ),
    },
    {
        "idx": 10, "cast": ["陈宇"], "speaker": "陈宇", "length": 141, "seed": 26110,
        "shot_scale": "ots", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "对，婚后吵架您还得负责二十四小时售后，不满意给您打差评。",
        "acting": "无比认真地点头，像跟供应商签 SLA",
        "prompt": _h3_prompt(
            "Over-the-shoulder shot past Aunt's blurred shoulder onto Chen Yu (28yo Chinese man in slate-blue sweatshirt): he nods solemnly with sincere polite eyes, pointing once with his red pen at the document as if finalizing a strict service-level agreement.",
            VOICE_CHENYU, "with utterly sincere deadpan seriousness and crisp natural phrasing",
            "对，婚后吵架您还得负责二十四小时售后，不满意给您打差评。",
            "Quiet home dining room ambience, faint rustle of sweatshirt sleeve, clear close Mandarin dialogue.",
        ),
    },
    {
        "idx": 11, "cast": ["二姑"], "speaker": "二姑", "length": 107, "seed": 26111,
        "shot_scale": "closeup", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "算了算了，这媒婆谁爱当谁当，我可赔不起！",
        "acting": "气得扣下手机连连摆手，彻底投降认输",
        "prompt": _h3_prompt(
            "Candid close-up of Aunt (53yo Chinese woman in burgundy cardigan): exasperated and defeated, she flips her smartphone face-down onto the dining table with a soft thump and waves both hands dismissively while leaning back in her chair.",
            VOICE_AUNT, "with exasperated laughing-angry surrender and brisk dismissal",
            "算了算了，这媒婆谁爱当谁当，我可赔不起！",
            "Distinct soft thump of smartphone placed face-down on plastic-covered table, chair creak, crisp indoor dialogue.",
        ),
    },
    {
        "idx": 12, "cast": ["陈宇"], "speaker": "陈宇", "length": 107, "seed": 26112,
        "shot_scale": "closeup", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "早这么痛快，不就清静了嘛。",
        "acting": "得意暗爽，嘴角微扬端起保温杯喝水",
        "prompt": _h3_prompt(
            "Candid close-up of Chen Yu (28yo Chinese man in slate-blue sweatshirt): a tiny triumphant smug smile finally sneaks onto his lips as he casually picks up his stainless-steel insulated flask, takes a satisfied sip, and begins gathering the A4 sheets.",
            VOICE_CHENYU, "with quiet smug relief and relaxed conversational delivery",
            "早这么痛快，不就清静了嘛。",
            "Faint metallic clink of stainless insulated flask, gentle water sip, quiet apartment room tone.",
        ),
    },
    {
        "idx": 13, "cast": ["亲妈", "陈宇"], "speaker": "亲妈", "length": 141, "seed": 26113,
        "shot_scale": "medium", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "两百块保证金妈交了，明天下午三点，对面楼王阿姨闺女。",
        "acting": "淡定从容霸气拍钱，不紧不慢一锤定音",
        "prompt": _h3_prompt(
            "Candid medium shot across the Chinese dining table: Mom (55yo Chinese mother in oatmeal knit vest and light-blue apron) calmly sets her ceramic soup spoon down, reaches smoothly into her apron pocket, pulls out two crisp red 100-yuan banknotes, and slaps them squarely down onto the white A4 document on the table with calm unstoppable composure.",
            VOICE_MOM, "with deadpan unhurried maternal authority and effortless comedic punch",
            "两百块保证金妈交了，明天下午三点，对面楼王阿姨闺女。",
            "Ceramic soup spoon clinking into bowl, crisp slap of paper banknotes hitting the A4 document on the table, sharp clear Mandarin.",
            silent_others="Chen Yu (S2)",
        ),
    },
    {
        "idx": 14, "cast": ["陈宇", "亲妈"], "speaker": "亲妈", "length": 124, "seed": 26114,
        "shot_scale": "closeup", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "售后我也包了，吵架我帮她不帮你！",
        "acting": "亲妈淡定补刀自带微微笑意，陈宇当场僵住差点呛水",
        "prompt": _h3_prompt(
            "Comedic tight two-shot close-up at the Chinese dining table: Chen Yu (28yo Chinese man in slate-blue sweatshirt) freezes mid-sip holding his stainless insulated flask near his mouth, eyes wide and stunned staring down at the two red banknotes on his paper as he nearly chokes on his water; beside him in frame, Mom (55yo Chinese mother in oatmeal vest and blue apron) calmly picks up her bowl with a serene sly half-smile delivering the final deadpan line.",
            VOICE_MOM, "with calm deadpan maternal finality and subtle mischievous amusement",
            "售后我也包了，吵架我帮她不帮你！",
            "Abrupt startled cough-choke from Chen Yu holding back water, calm crisp Mandarin punchline from Mom, realistic Chinese home dining room tone.",
            silent_others="Chen Yu (S2)",
        ),
    },
]


def stage_to_pod(allow_missing_kf: bool = False) -> dict:
    """将 14 镜中国化爆梗项目、角色定妆图与首帧同步到 k3s-nas 线上演播台（0 GPU 消耗）。"""
    kube, pod = base_mod._kube_pod()
    LOCAL_SERIES_DIR.mkdir(parents=True, exist_ok=True)
    ep_dir = LOCAL_SERIES_DIR / EP_SLUG
    kf_dir = ep_dir / "keyframes"
    kf_dir.mkdir(parents=True, exist_ok=True)

    missing = [s["idx"] for s in SHOTS if not (kf_dir / f"shot_{s['idx']:02d}.jpg").is_file()]
    if missing and not allow_missing_kf:
        raise RuntimeError(f"缺少首帧图片: {missing}，请先运行 gen_matchmaker_bidding_assets.py")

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
        "家宴上二姑夹红烧肉催婚，28岁上班族陈宇一本正经掏出《相亲供应商招标书》，"
        "用交付不达标、垫付餐费、交保证金和24小时婚后售后把二姑直接干投降；"
        "陈宇刚得意喝水以为清静了，亲妈反手拍出两百块现金交保证金，淡定补刀「售后我也包了，吵架我帮她不帮你」。"
    )
    payload = {
        "series_slug": SERIES_SLUG,
        "series_name": SERIES_NAME,
        "ep_slug": EP_SLUG,
        "style": engines.PROJECT_PRESETS["chinese_viral_skit"]["style"],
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
    proj = s.create_project(data['series_name'], slug=data['series_slug'], style=data['style'], aspect='vertical', default_engine='h3', preset='chinese_viral_skit')
else:
    s.update_project(proj['id'], name=data['series_name'], style=data['style'], preset='chinese_viral_skit')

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
    ep = s.create_episode(proj['id'], title=data['series_name'], slug=data['ep_slug'], aspect='vertical', engine='h3', story_text=data['story_text'], subtitle_preset='cinema_sub', export_profile='clean_film')
else:
    s.update_episode(ep['id'], title=data['series_name'], story_text=data['story_text'], export_profile='clean_film', subtitle_preset='cinema_sub')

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
        s.add_shot_candidate(sh_row['id'], path=kf_rel, kind='image', source='gemini_cn_v1')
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


def _pod_worker_code(comfy_url: str, manifest_json: str, with_upscale: bool = False) -> str:
    return f"""#!/usr/bin/env python3
import json, os, sys, time, urllib.request
from pathlib import Path
sys.path.insert(0, '/app')
from filmkit import graphs, video as vid
from filmkit.comfy import ComfyClient

COMFY_URL = {comfy_url!r}.rstrip('/')
MANIFEST = json.loads({manifest_json!r})
WITH_UPSCALE = {bool(with_upscale)!r}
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
    stage = Path("/tmp/mb_unique_uploads")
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
                c, {{"engine": "h3", "diffusion": "pruned_bf16", "encoder": "int8"}}, with_upscale=WITH_UPSCALE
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
        ok = vid.extract_voice_anchor(ff, raw_mp4, dst, duration=4.5, ffprobe=fp)
        if ok and dst.is_file() and dst.stat().st_size > 16_000:
            speaker_anchors[speaker] = dst
            log(f"[VOICE ANCHOR] locked '{{speaker}}' -> {{dst.stat().st_size//1024}}KB WAV")

    def _get_anchor_name(speaker):
        wav = speaker_anchors.get(speaker)
        if not wav or not wav.is_file():
            return None
        if speaker in uploaded_anchors:
            return uploaded_anchors[speaker]
        nm = upload_unique(client, wav, f"mb_voice_{{abs(hash(speaker))%100000}}.wav")
        uploaded_anchors[speaker] = nm
        return nm

    has_safe_sage = bool(client.has_node("LiaowuMiniMaxH3SafeSageAttentionPatch"))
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
        kf_name = upload_unique(client, kf_path, f"mb_kf_{{idx:02d}}.jpg")
        au_name = _get_anchor_name(s["speaker"])
        prompt_txt = s["prompt"]
        cfg_h3 = {{
            "width": 768,
            "height": 1344,
            "fps": 24,
            "steps": 24,
            "sampler": "res_multistep",
            "scheduler": "simple",
            "h3_safe_sage_attention": has_safe_sage,
        }}
        last_err = None
        for retry in range(3):
            try:
                seed = int(s["seed"]) + retry * 1000
                cur_cfg = dict(cfg_h3)
                if retry >= 1:
                    cur_cfg["h3_safe_sage_attention"] = False
                if au_name and models_ref:
                    p_use = prompt_txt
                    if "<Audio 1>" not in p_use:
                        p_use = p_use.replace(
                            "<Picture 1> (from [Shot 1]) is fully referenced.",
                            "<Picture 1> (from [Shot 1]) is fully referenced. The voice timbre of <Audio 1> is strictly matched for (S1).",
                        )
                    g = graphs.h3_reference_graph(
                        cur_cfg, models_ref, p_use, seed, s["length"], [],
                        f"mb_s{{idx:02d}}_ref", ref_audio_names=[au_name], first_frame=kf_name,
                    )
                    mtag = "ref2va_bf16_768p_24s"
                else:
                    g = graphs.h3_graph(
                        cur_cfg, models_fl, prompt_txt, seed, s["length"],
                        f"mb_s{{idx:02d}}_fl", first_frame=kf_name,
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

    log(f"=== MATCHMAKER_BIDDING 14/14 BF16 768P DONE in {{(time.time()-t_all)/60:.1f}} min ===")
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


def _wait_pod_worker(kube: str, pod: str, timeout_sec: float = 7200.0) -> None:
    """轮询 pod 后台守护 worker，实时打印新增日志直至 DONE.marker 或 ERROR.marker（不依赖 pgrep/pkill）。"""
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
            else:
                print(f"[poll-rc={res.returncode}] {res.stderr.strip()[:200]}", flush=True)
        except RuntimeError:
            raise
        except Exception as exc:
            print(f"[poll-retry] {exc}", flush=True)
        time.sleep(15.0)
    raise RuntimeError(f"Pod worker timed out after {timeout_sec:.0f}s")


def _clean_pod_work(kube: str, pod: str) -> None:
    """安全终止旧 worker.py（绝不误杀自身）并清理运行标记，且不依赖 pkill。"""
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


def render_h3_bf16_768p() -> None:
    """拉起 Colab G4/A100/H100（仅拉取 h3_bf16 + h3_ref2va_bf16，单路防 OOM），跑完 14 镜 768P BF16 并自动释放停表。"""
    kube, pod = base_mod._kube_pod()
    # 先在申请 Colab 前预检并清理 pod 工作目录，确保 0 GPU 浪费
    _clean_pod_work(kube, pod)
    manifest = {
        "series_slug": SERIES_SLUG,
        "shots": [
            {"idx": s["idx"], "speaker": s["speaker"], "length": s["length"], "seed": s["seed"], "prompt": s["prompt"]}
            for s in SHOTS
        ],
    }

    env_comfy = (os.environ.get("FILMKIT_COMFY_URL") or "").strip().rstrip("/")
    ready: dict = {}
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
            print("=== Requesting Colab high-VRAM GPU (G4/A100/H100) for H3 BF16 + 768P (single worker) ===", flush=True)
            sess = colab_session.open_gpu_session(
                log=lambda m: print(m, flush=True),
                gpu_order=os.environ.get("FILMKIT_COLAB_GPUS") or "G4,A100,H100",
                session=os.environ.get("FILMKIT_COLAB_SESSION") or "filmkit-mb",
            )
            try:
                cli_session = sess.cli_session_name
                env_banner = (
                    "# ==================================================================\n"
                    f"# 【FILMKIT 当前绑定 · {SERIES_NAME}】H3 BF16 + 768P 单路高精渲染（需 >=65GB 显存）\n"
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
                ready = sess.run_cell(
                    2,
                    compute._build_launch_code(control_token, with_indextts=False, dual_worker=False),
                    "FILMKIT_READY:",
                    240.0,
                )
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

        worker_src = _pod_worker_code(comfy_url, json.dumps(manifest, ensure_ascii=False), with_upscale=False)
        local_worker = LOCAL_SERIES_DIR / "_pod_worker.py"
        local_worker.parent.mkdir(parents=True, exist_ok=True)
        local_worker.write_text(worker_src, encoding="utf-8")
        _clean_pod_work(kube, pod)
        subprocess.run(
            ["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(local_worker), f"memento/{pod}:{POD_WORK}/worker.py"],
            check=True,
        )
        print("=== Launching 14-shot H3 BF16 768P daemon worker inside k3s-nas pod ===", flush=True)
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


def master_h3_768p() -> Path:
    """用 Real-Camera 2.0（去 AI 发呆留白 + 连续片场底噪 + 无暗角自然 35mm 颗粒 + 纯净字幕）压制 768P 样片并同步至演播台。"""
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

    work = local_ep / "_work_768p_bf16"
    work.mkdir(parents=True, exist_ok=True)
    segments, durations, sub_entries, sub_pauses = [], [], [], []
    cur_t = 0.0
    for s in SHOTS:
        idx = s["idx"]
        src = local_clips / f"shot_{idx:02d}_h3_768p_bf16.mp4"
        norm_path = work / f"norm_{idx:02d}.mp4"
        vid.normalize_clip(ff, src, norm_path, w_out, h_out, 24, crf=16, preset="medium", threads=4)
        trim_path = work / f"seg_{idx:02d}.mp4"
        final_seg, dur, did_trim = vid.trim_clip_dead_air(
            ff, norm_path, trim_path, ffprobe=fp, lead_max=0.22, tail_keep=0.35, min_dur=1.8, crf=16, preset="medium", threads=4,
        )
        if not did_trim:
            shutil.copy2(norm_path, trim_path)
            dur = vid.probe_duration(trim_path, ff, fp)
        print(f"  [s{idx:02d}] dur={dur:.2f}s (trimmed={did_trim})", flush=True)
        segments.append(trim_path.name)
        durations.append(dur)
        pauses = detect_speech_pauses(ff, trim_path, noise_db=-30.0, min_dur=0.18)
        sub_pauses.append([cur_t + t for t in pauses])
        sub_entries.append((cur_t + 0.12, max(cur_t + 0.8, cur_t + dur - 0.12), s["line"]))
        cur_t += dur

    total = sum(durations)
    ass_name = f"{SERIES_SLUG}_768p.ass"
    vid.write_ass(
        work / ass_name, sub_entries, width=w_out, height=h_out, preset="cinema_sub",
        title_banner="", split_sentences=True, highlight_keywords=(),
        subtitle_pauses=sub_pauses, strip_speaker=True,
    )
    vid.concat_video(ff, work, segments, "_cat.mp4")
    native_audio = vid.concat_audio(ff, work, segments, durations, "_cat_audio.m4a", fp, room_tone=True)
    out_mp4 = vid.finalize(
        ff, work, "_cat.mp4", f"{SERIES_SLUG}_h3_bf16_768p_nosr.mp4",
        subtitle_filter=vid.build_ass_filter(ass_name),
        native_audio=native_audio, native_volume=1.0,
        fade_out=0.5, video_fade_out=0.5, total=total,
        crf=16, preset="medium", threads=4,
        loudnorm=True, target_lufs=-15.0, film_finish="natural",
    )
    ok, errs, warns = verify_film(out_mp4, ff, fp)
    print(f"VERIFY: ok={ok} errors={errs} warnings={warns}", flush=True)
    assert ok, f"Verify failed: {errs}"

    final_local = LOCAL_SERIES_DIR / f"{SERIES_SLUG}_h3_bf16_768p_nosr.mp4"
    shutil.copy2(out_mp4, final_local)
    shutil.copy2(out_mp4, ARTIFACT_DIR / final_local.name)
    print(f"MASTER_DONE: {final_local} ({total:.2f}s, {final_local.stat().st_size/1024/1024:.2f} MB)", flush=True)

    # 同步成片与 14 镜动态候选到线上 Studio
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
print('STUDIO_SYNCED_MATCHMAKER_BIDDING: 14')
"""
    subprocess.run(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", sync_py],
        check=True,
    )
    return final_local


def watch_and_release() -> None:
    """接力监控已在 pod 中运行的 worker.py（支持长达 4 小时），完成后自动释放 Colab GPU 并核实停表。"""
    kube, pod = base_mod._kube_pod()
    ready = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
    control_url = str(ready.get("control_url") or "")
    control_token = str(ready.get("control_token") or "")
    cli_session = str(ready.get("cli_session") or "")
    cli_endpoint = str(ready.get("cli_endpoint") or "")
    print(f"=== Resuming pod worker watch (4h window) for session={cli_session} endpoint={cli_endpoint} ===", flush=True)
    try:
        _wait_pod_worker(kube, pod, timeout_sec=14400.0)
    finally:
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


def master_skit_30fps() -> Path:
    """0 GPU 零算力本地重压「视频号爆梗轻综艺 30fps 完整闭环版」：
    1) 30fps 手机感帧率（破除 24fps 竖屏短剧切片指纹）
    2) 顶部轻综艺生活贴条「家宴催婚反杀实录」+ skit_variety 亮色关键词强调花字
    3) 片尾 0.8s 喜剧定格不黑屏 + 2.3s 完整闭环收尾花字「终极赢家：亲妈 · 全篇完」
    4) Real-Camera 2.0 连续餐厅底噪 + 无暗角自然 35mm 细颗粒 + 彻底净身容器元数据（零 filmkit/ep01 字样）
    """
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

    work = local_ep / "_work_skit_30fps_v2"
    work.mkdir(parents=True, exist_ok=True)
    segments, durations, sub_entries, sub_pauses = [], [], [], []
    cur_t = 0.0
    for s in SHOTS:
        idx = s["idx"]
        src = local_clips / f"shot_{idx:02d}_h3_768p_bf16.mp4"
        norm_path = work / f"norm_{idx:02d}.mp4"
        vid.normalize_clip(ff, src, norm_path, w_out, h_out, 30, crf=16, preset="medium", threads=4)
        trim_path = work / f"seg_{idx:02d}.mp4"
        final_seg, dur, did_trim = vid.trim_clip_dead_air(
            ff, norm_path, trim_path, ffprobe=fp, lead_max=0.22, tail_keep=0.35, min_dur=1.8, crf=16, preset="medium", threads=4,
        )
        if not did_trim:
            shutil.copy2(norm_path, trim_path)
            dur = vid.probe_duration(trim_path, ff, fp)
        # 末镜追加 0.8s 尾帧定格（不黑屏，给片尾「全篇完」喜剧定格留出完整闭环空间）
        if idx == SHOTS[-1]["idx"]:
            freeze_path = work / f"seg_{idx:02d}_freeze.mp4"
            vid.run([
                ff, "-y", "-v", "error", "-i", str(trim_path),
                "-vf", "tpad=stop_mode=clone:stop_duration=0.80",
                "-af", "apad=pad_dur=0.80",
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
        sub_end = max(cur_t + 0.8, cur_t + dur - (0.95 if idx == SHOTS[-1]["idx"] else 0.12))
        sub_entries.append((cur_t + 0.12, sub_end, s["line"]))
        cur_t += dur

    total = sum(durations)
    ass_name = f"{SERIES_SLUG}_skit_30fps.ass"
    skit_keywords = (
        "招标", "一号供应商", "卖保险", "不达标", "年金险",
        "退保证金", "二十四小时售后", "差评", "赔不起", "两百块", "帮她不帮你",
    )
    vid.write_ass(
        work / ass_name, sub_entries, width=w_out, height=h_out, preset="skit_variety",
        title_banner="", split_sentences=True, highlight_keywords=skit_keywords,
        subtitle_pauses=sub_pauses, strip_speaker=True,
        top_badge="家宴催婚反杀实录", top_badge_dur=6.5,
        outro_badge=(max(0.0, total - 2.3), total - 0.08, "终极赢家：亲妈 · 全篇完"),
    )
    vid.concat_video(ff, work, segments, "_cat.mp4")
    native_audio = vid.concat_audio(ff, work, segments, durations, "_cat_audio.m4a", fp, room_tone=True)
    out_mp4 = vid.finalize(
        ff, work, "_cat.mp4", f"{SERIES_SLUG}_skit_30fps_v2.mp4",
        subtitle_filter=vid.build_ass_filter(ass_name),
        native_audio=native_audio, native_volume=1.0,
        fade_out=0.35, video_fade_out=0.0, total=total,
        crf=16, preset="medium", threads=4,
        loudnorm=True, target_lufs=-15.0, film_finish="natural",
        output_fps=30, strip_metadata=True,
    )
    ok, errs, warns = verify_film(out_mp4, ff, fp)
    print(f"SKIT_VERIFY: ok={ok} errors={errs} warnings={warns}", flush=True)
    assert ok, f"Skit verify failed: {errs}"

    final_local = LOCAL_SERIES_DIR / f"{SERIES_SLUG}_skit_30fps_v2.mp4"
    shutil.copy2(out_mp4, final_local)
    shutil.copy2(out_mp4, ARTIFACT_DIR / final_local.name)
    print(f"SKIT_MASTER_DONE: {final_local} ({total:.2f}s, {final_local.stat().st_size/1024/1024:.2f} MB)", flush=True)

    # 同步成片至线上 Studio 并更新分集为 viral_skit / skit_variety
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
s.update_episode('{ep_id}', export_profile='viral_skit', subtitle_preset='skit_variety', title_banner='家宴催婚反杀实录', end_card='终极赢家：亲妈 · 全篇完')
s.close()
print('STUDIO_UPDATED_VIRAL_SKIT_V2')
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
    elif mode == "watch_and_release":
        watch_and_release()
    elif mode == "master_h3":
        master_h3_768p()
    elif mode == "master_skit":
        master_skit_30fps()
    elif mode == "all":
        stage_to_pod(allow_missing_kf=False)
        render_h3_bf16_768p()
        master_h3_768p()
    else:
        raise SystemExit(f"Unknown mode: {mode}")


if __name__ == "__main__":
    main()
