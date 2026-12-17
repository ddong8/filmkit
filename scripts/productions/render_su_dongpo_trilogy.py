#!/usr/bin/env python3
"""《苏东坡黄州打工日记》完整三部曲（第1～3集，共30镜）同卡热复用 A100 全自动制片 + SeedVR2 1080P 超分总控脚本。

架构特点：
  1) 复用当前已热启动的 Colab A100-SXM4-80GB（不重复抢卡、不重装 113GB H3 权重）。
  2) 第 1 集提取的单一 `苏轼.wav` 声纹锚点无缝继承给第 2、3 集，确保三集 30 镜同一副标准普通话声线。
  3) GPU 渲染与本机 Apple M4 FaceFusion 真人锁脸流水线异步并行（ep01 跑完立刻锁 ep01，GPU 同时直跑 ep02）。
  4) 30 镜 H3 BF16 跑完后，在同一张 A100 上 90 秒热下载 SeedVR2 7B FP16 权重，对已锁脸的 30 镜全量跑 1080x1920 时序超分并无损回挂原生音轨。
  5) 全部 30 镜 1080P 落盘校验完毕后（或发生不可恢复异常时）强制停表释放 A100（核实 active_assignments=0），最后本机 0-GPU 压制 3 集 1080P 30fps 终极自然胶片母带并同步演播台。
"""
from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import video as vid
from filmkit.pipeline import audio_sync, face_lock
from filmkit.pipeline.verify import verify as verify_film
from filmkit.serve import compute
from filmkit.serve.colab_cli import ColabCli
from filmkit.serve.colab_release import release_colab
from scripts import render_golden_anniversary_ep01_to_05 as base_mod
from scripts import render_su_dongpo_huangzhou as ep1_mod

SERIES_SLUG = ep1_mod.SERIES_SLUG
SERIES_NAME = ep1_mod.SERIES_NAME
LOCAL_SERIES_DIR = ep1_mod.LOCAL_SERIES_DIR
ARTIFACT_DIR = ep1_mod.ARTIFACT_DIR
SESSION_FILE = ep1_mod.SESSION_FILE
GEMINI_KEY_FILE = ep1_mod.GEMINI_KEY_FILE
STYLE_SONG_DOC = ep1_mod.STYLE_SONG_DOC
VOICE_SU_SHI = ep1_mod.VOICE_SU_SHI
_h3_spoken = ep1_mod._h3_spoken
_h3_silent = ep1_mod._h3_silent

SCENE_EAST_SLOPE = (
    "On the overgrown abandoned Song-era hillside 'East Slope' outside Huangzhou (1082 AD): "
    "sloping yellow-brown soil with wild weeds, scattered broken grey clay bricks and tiles, gnarled old mulberry tree, "
    "freshly dug muddy terrace rice plot, woven bamboo basket and forged iron hoe, misty Yangtze valley hills in background"
)
SCENE_SNOW_HALL = (
    "Inside Su Shi's humble newly built whitewashed clay-walled thatched studio 'Snow Hall' (Xuetang) on East Slope: "
    "uneven matte white lime-plaster rear wall painted with dark Chinese ink snowy bamboo and winter pines, "
    "worn pine table with stone inkstone and bamboo brushes, slanting warm afternoon sunlight through wooden lattice window"
)
SCENE_BAMBOO_RAIN = (
    "Along a muddy mountain footpath winding through dense swaying green bamboo grove on Shahu Road in Huangzhou during a sudden spring downpour: "
    "slate-grey storm clouds, slanting silver rain through wet emerald bamboo, muddy stepping stones and rain-rippled puddles"
)
SCENE_MOON_COURTYARD = (
    "Inside the quiet moonlit Song-era courtyard at Chengtian Temple in Huangzhou on a clear autumn night: "
    "luminous silvery-blue moonlight flooding worn grey stone flagstones like clear standing water, crisp dark bamboo and cypress shadows across the aged lime-plaster wall, "
    "weathered stone garden table holding a matte coarse-clay wine pitcher and pale celadon stoneware cup"
)
SCENE_RIVER_NIGHT = (
    "On the quiet misty rocky riverbank of the vast Yangtze River at Huangzhou under luminous cool-blue moonlight: "
    "shimmering dark river ripples stretching toward distant misty ridges, cool night river breeze"
)

EXTRA_SCENES_SPEC = [
    {"key": "east_slope", "name": "黄州东坡五十亩荒地", "description": SCENE_EAST_SLOPE, "asset": "scene_east_slope.jpg"},
    {"key": "snow_hall", "name": "东坡雪堂白灰泥屋", "description": SCENE_SNOW_HALL, "asset": "scene_snow_hall.jpg"},
    {"key": "bamboo_rain", "name": "沙湖道竹林骤雨山路", "description": SCENE_BAMBOO_RAIN, "asset": "scene_bamboo_rain.jpg"},
    {"key": "moon_courtyard", "name": "承天寺月影青砖庭院", "description": SCENE_MOON_COURTYARD, "asset": "scene_moon_courtyard.jpg"},
]

EP02_SHOTS: list[dict] = [
    {
        "idx": 1, "scene_key": "east_slope", "cast": ["苏轼"], "ref_cast": ["苏轼"], "speaker": "苏轼",
        "length": 111, "seed": 68101, "shot_scale": "medium", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "靠省钱撑不住了，老友帮讨来荒坡。",
        "acting": "肩扛旧铁锄立于杂草碎砖荒坡前环顾四周，无奈又豁达地苦笑摇头",
        "prompt": _h3_spoken(
            SCENE_EAST_SLOPE,
            "Grounded medium shot on the misty overgrown hillside: Su Shi in his black Dongpo cap and faded slate-indigo coarse hemp robe tucked at the waist stands among tall wild weeds and scattered broken grey bricks with the wooden-handled iron hoe resting on his shoulder, glancing across the wild slope with a wry resilient half-smile as he speaks.",
            "with wry practical self-mockery and quiet resilience",
            "靠省钱撑不住了，老友帮讨来荒坡。",
            "Morning breeze rustling wild hillside weeds, faint wood-and-iron tap of hoe handle on shoulder, distant countryside birds.",
        ),
    },
    {
        "idx": 2, "scene_key": "east_slope", "cast": ["苏轼"], "ref_cast": ["苏轼"], "speaker": "苏轼",
        "length": 111, "seed": 68102, "shot_scale": "medium_close", "camera_angle": "low_angle", "motion": "zoom_in_handheld",
        "line": "这五十亩废营地，满坡碎砖瓦砾。",
        "acting": "低身抡锄刨进碎砖黄土溅起尘灰，喘息着抬粗麻袖口轻拭额汗",
        "prompt": _h3_spoken(
            SCENE_EAST_SLOPE,
            "Low-angle realistic medium close-up on the rocky slope: Su Shi with sleeves tied back swings the forged iron hoe solidly into hard yellow earth and half-buried broken grey bricks, lifting a clod of soil with faint dust puffing upward, pausing briefly to wipe sweat from his brow with his forearm as he speaks.",
            "slightly winded from honest labor yet lightly amused",
            "这五十亩废营地，满坡碎砖瓦砾。",
            "Crisp metallic clink of forged iron hoe striking buried old brick, loose earth crumbling, natural heavy breathing and light breeze.",
        ),
    },
    {
        "idx": 3, "scene_key": "east_slope", "cast": [], "ref_cast": [], "speaker": "",
        "length": 95, "seed": 68103, "shot_scale": "extreme_close", "camera_angle": "high_angle", "motion": "zoom_in_handheld",
        "line": "",
        "acting": "沾满黄泥的手掌紧握木锄柄，虎口磨红微起水泡，汗珠滑落黄土",
        "prompt": _h3_silent(
            SCENE_EAST_SLOPE,
            "Extreme tactile documentary macro close-up (hands and wooden hoe handle only, no face): weathered middle-aged hands dusted with dry yellow clay and framed by tied-back faded slate-indigo hemp cuffs grip and shift firmly along the worn wooden hoe shaft, showing reddened thumb web and a small work blister as a bead of sweat rolls off onto dry soil.",
            "Dry friction of mud-dusted palms adjusting grip on seasoned wood shaft, faint grit falling onto dry earth, soft hillside wind.",
        ),
    },
    {
        "idx": 4, "scene_key": "east_slope", "cast": ["苏轼"], "ref_cast": ["苏轼"], "speaker": "苏轼",
        "length": 111, "seed": 68104, "shot_scale": "medium_close", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "从前写奏折的手，如今改拿铁锄头。",
        "acting": "将沾泥碎瓦片扔进竹筐，直起身扶腰苦笑摇头，充满真实烟火感",
        "prompt": _h3_spoken(
            SCENE_EAST_SLOPE,
            "Eye-level medium close-up beside the woven bamboo basket half-full of dug-up broken bricks: Su Shi tosses a dusty broken clay tile cleanly into the basket, straightens up resting one mud-dusted hand on his lower back, shaking his head with an honest tired chuckle as he speaks.",
            "warmly self-deprecating, tired yet genuinely lighthearted",
            "从前写奏折的手，如今改拿铁锄头。",
            "Dull clatter of old clay brick dropping into a woven bamboo basket, soft rustle of dusty hemp robe, quiet open-air breeze.",
        ),
    },
    {
        "idx": 5, "scene_key": "east_slope", "cast": ["苏轼"], "ref_cast": ["苏轼"], "speaker": "苏轼",
        "length": 107, "seed": 68105, "shot_scale": "medium", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "锄头下去虽费劲，心里反倒踏实。",
        "acting": "午后柔光下弯腰水田埂边，将一撮嫩绿稻秧稳稳插入湿润泥水中",
        "prompt": _h3_spoken(
            SCENE_EAST_SLOPE,
            "Authentic afternoon medium shot at the freshly terraced muddy rice paddy: Su Shi wearing mud-spattered straw sandals and tucked-up faded slate-indigo hemp robe bends steadily over shallow sunlit water, pressing a tuft of tender green rice seedlings carefully into soft dark mud so gentle sky ripples spread outward as he speaks calmly.",
            "calm, grounded, quietly reassured and sincere",
            "锄头下去虽费劲，心里反倒踏实。",
            "Soft wet squelch and gentle splash of fingers planting rice seedlings into shallow paddy water, mild afternoon breeze.",
        ),
    },
    {
        "idx": 6, "scene_key": "snow_hall", "cast": ["苏轼"], "ref_cast": ["苏轼"], "speaker": "苏轼",
        "length": 111, "seed": 68106, "shot_scale": "medium_close", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "在坡上起座泥屋，墙面亲手画满雪。",
        "acting": "雪堂白灰泥屋内蘸墨悬腕，用大狼毫在粗粝泥墙上从容绘出雪竹",
        "prompt": _h3_spoken(
            SCENE_SNOW_HALL,
            "Warm late-afternoon medium close-up inside the humble whitewashed 'Snow Hall' mud-plaster studio with slanting sunbeams through the wooden lattice window: Su Shi holds an ink-loaded bamboo painting brush smoothly in his right hand, sweeping a graceful black ink stroke of snowy bamboo onto the rough lime-plaster wall as he speaks.",
            "serene, creative, quietly delighted with rustic elegance",
            "在坡上起座泥屋，墙面亲手画满雪。",
            "Gentle textured whisper of wet calligraphy brush bristles gliding across rough lime-plaster wall, quiet tranquil room ambience.",
        ),
    },
    {
        "idx": 7, "scene_key": "snow_hall", "cast": ["苏轼"], "ref_cast": ["苏轼"], "speaker": "苏轼",
        "length": 107, "seed": 68107, "shot_scale": "medium", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "风吹过东边斜坡，我便叫东坡居士。",
        "acting": "搁笔退后半步端详墙上墨竹雪景，金光洒肩，眼底泛起滚烫的新生骄傲",
        "prompt": _h3_spoken(
            SCENE_SNOW_HALL,
            "Golden afternoon medium shot inside Snow Hall with dust motes glowing softly in the window sunbeam: Su Shi sets down his brush beside the stone inkstone, steps back half a pace to admire the ink-wash snowy bamboo across the plaster wall, then turns toward camera with luminous calm pride as he speaks.",
            "warm, composed, quietly proud with newfound identity",
            "风吹过东边斜坡，我便叫东坡居士。",
            "Soft wooden tap of bamboo brush laid beside stone inkstone, gentle rustle of outdoor wind past the wooden lattice window.",
        ),
    },
    {
        "idx": 8, "scene_key": "east_slope", "cast": ["苏轼"], "ref_cast": ["苏轼"], "speaker": "",
        "length": 95, "seed": 68108, "shot_scale": "close_up", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "",
        "acting": "金橘晚霞下双手端粗陶大碗畅快仰头喝凉井水，喉结滚动舒畅吁气",
        "prompt": _h3_silent(
            SCENE_EAST_SLOPE,
            "Warm golden-hour close-up on the newly tilled East Slope terrace at amber sunset: Su Shi with earth-dusted weathered hands and sweat-damp forehead raises a rustic coarse earthenware bowl of cool clear well water to his lips, drinking deeply in smooth unhurried gulps then lowering the bowl slightly with a quiet refreshed exhale.",
            "Clear refreshing gulping of cool well water from a coarse clay bowl, soft satisfied exhale, warm evening breeze rustling hillside leaves.",
        ),
    },
    {
        "idx": 9, "scene_key": "east_slope", "cast": ["苏轼"], "ref_cast": ["苏轼"], "speaker": "苏轼",
        "length": 111, "seed": 68109, "shot_scale": "medium", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "没了官场的俸禄，土地不会亏待人。",
        "acting": "夕阳斜照靠坐老桑树根旁，掰开糙面麦饼慢慢咀嚼，眉眼彻底安然",
        "prompt": _h3_spoken(
            SCENE_EAST_SLOPE,
            "Intimate warm-amber sunset medium shot beneath the gnarled old mulberry tree on East Slope: seated relaxed on the mossy tree root with mud-flecked straw sandals below, Su Shi breaks open a rustic steamed coarse-wheat flatbread in both hands, takes a small contented bite and smiles warmly toward camera as he speaks.",
            "deeply peaceful, grateful, heartfelt grounded warmth",
            "没了官场的俸禄，土地不会亏待人。",
            "Soft dry tear of coarse wheat flatbread broken by hand, gentle dusk cicadas and calm evening hillside breeze.",
        ),
    },
    {
        "idx": 10, "scene_key": "east_slope", "cast": ["苏轼"], "ref_cast": ["苏轼"], "speaker": "苏轼",
        "length": 115, "seed": 68110, "shot_scale": "medium", "camera_angle": "low_angle", "motion": "zoom_out",
        "line": "官衔随时能摘掉，手上的茧摘不掉。",
        "acting": "晚霞坡顶肩扛铁锄步履稳健，回头迎风朗然一笑",
        "prompt": _h3_spoken(
            SCENE_EAST_SLOPE,
            "Poetic sunset medium shot on the ridge of East Slope against glowing amber-blue dusk clouds over misty Yangtze hills: Su Shi rests the iron hoe easily over his shoulder as evening wind stirs his faded slate-indigo coarse hemp sleeves, turning back toward camera with a broad, unshakeable, luminous smile as he speaks.",
            "strong, serene, quietly triumphant and completely grounded",
            "官衔随时能摘掉，手上的茧摘不掉。",
            "Open hillside evening wind rippling coarse hemp fabric, gentle footsteps on freshly tilled earth, distant peaceful dusk ambience.",
        ),
    },
]

EP03_SHOTS: list[dict] = [
    {
        "idx": 1, "scene_key": "bamboo_rain", "cast": ["苏轼"], "ref_cast": ["苏轼"], "speaker": "苏轼",
        "length": 111, "seed": 68201, "shot_scale": "medium", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "出门看地遇暴雨，同行的全跑散了。",
        "acting": "骤雨砸竹林，披棕丝蓑衣戴竹斗笠独自站定，回头望空路淡然一笑",
        "prompt": _h3_spoken(
            SCENE_BAMBOO_RAIN,
            "Moody live-action medium shot on the rain-lashed muddy bamboo grove path: heavy silver spring rain slants through swaying dark-green bamboo as Su Shi in his worn woven bamboo conical hat and rough brown palm-fiber straw rain cape (suoyi) over his faded slate-indigo hemp robe stands unhurried holding a slender bamboo walking staff, glancing back down the empty misty path with calm amused composure as he speaks.",
            "calmly amused, unbothered, steady amid the storm",
            "出门看地遇暴雨，同行的全跑散了。",
            "Heavy spring rain pattering briskly against dense green bamboo leaves and woven straw hat, rushing wind through bamboo grove.",
        ),
    },
    {
        "idx": 2, "scene_key": "bamboo_rain", "cast": ["苏轼"], "ref_cast": ["苏轼"], "speaker": "苏轼",
        "length": 107, "seed": 68202, "shot_scale": "close_up", "camera_angle": "low_angle", "motion": "zoom_in_handheld",
        "line": "雨点打在竹叶上，吵得人心发慌。",
        "acting": "竹笠檐雨水成线滴落，脸颊挂着真实雨珠，目光却清澈平静",
        "prompt": _h3_spoken(
            SCENE_BAMBOO_RAIN,
            "Intimate slightly low-angle close-up beneath the dripping woven bamboo rain hat brim in pouring bamboo-forest rain: clear rainwater trickles in thin beads off the hat rim past Su Shi's rain-speckled 44-year-old face, his eyes steady and remarkably calm as he speaks softly.",
            "steady, reflective, serene contrast to the loud storm",
            "雨点打在竹叶上，吵得人心发慌。",
            "Crisp rhythmic drumming of raindrops hitting woven bamboo hat brim and forest canopy, soft steady rain pour.",
        ),
    },
    {
        "idx": 3, "scene_key": "bamboo_rain", "cast": [], "ref_cast": [], "speaker": "",
        "length": 95, "seed": 68203, "shot_scale": "extreme_close", "camera_angle": "low_angle", "motion": "zoom_in_handheld",
        "line": "",
        "acting": "粗编芒鞋稳稳踏进泥洼溅起水花，老竹杖从容点在湿石泥路上前行",
        "prompt": _h3_silent(
            SCENE_BAMBOO_RAIN,
            "Grounded low-angle documentary close-up on the rain-soaked muddy bamboo path (feet and bamboo staff only, no face): weathered bare ankles beneath mud-splashed slate-indigo hemp hems in traditional hand-woven wet straw sandals (mangxie) step steadily through a rain-rippled puddle beside mossy stones while a gnarled bamboo walking staff taps firmly onto the wet trail.",
            "Crisp splash of wet straw sandals stepping through muddy rainwater puddle, firm tap of bamboo walking staff on wet mossy stone, steady forest rain.",
        ),
    },
    {
        "idx": 4, "scene_key": "bamboo_rain", "cast": ["苏轼"], "ref_cast": ["苏轼"], "speaker": "苏轼",
        "length": 111, "seed": 68204, "shot_scale": "medium", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "竹杖芒鞋虽寒酸，走起来倒比马轻。",
        "acting": "林间雨雾中拄竹杖从容阔步前行，蓑衣滴水却越走越轻快",
        "prompt": _h3_spoken(
            SCENE_BAMBOO_RAIN,
            "Atmospheric medium tracking shot along the rain-veiled bamboo footpath: Su Shi in his dripping woven bamboo hat and brown palm-fiber straw rain cape strides lightly forward using his slender bamboo walking staff with effortless buoyant ease, smiling softly through the slanting rain as he speaks.",
            "lighthearted, breezy, quietly liberated and joyful",
            "竹杖芒鞋虽寒酸，走起来倒比马轻。",
            "Soft swish of wet palm-fiber straw rain cape, rhythmic tap of bamboo staff on wet mud trail, continuous rain in bamboo leaves.",
        ),
    },
    {
        "idx": 5, "scene_key": "bamboo_rain", "cast": ["苏轼"], "ref_cast": ["苏轼"], "speaker": "苏轼",
        "length": 111, "seed": 68205, "shot_scale": "close_up", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "人生哪能总放晴，淋透了也就习惯。",
        "acting": "林边驻足抬手抹去下颌雨水，深吸清凉竹林雨气，爽朗一笑",
        "prompt": _h3_spoken(
            SCENE_BAMBOO_RAIN,
            "Natural eye-level close-up at the edge of the wet bamboo grove as the heavy downpour softens into fine drizzle: Su Shi raises the back of his rain-wet hand to wipe drops from his chin, draws a deep refreshing breath of cool rain-scented air and chuckles warmly as he speaks.",
            "candid, philosophical, warm carefree resilience",
            "人生哪能总放晴，淋透了也就习惯。",
            "Softening pitter-patter of light drizzle on bamboo leaves, deep calm breath, faint rustle of wet straw cape.",
        ),
    },
    {
        "idx": 6, "scene_key": "bamboo_rain", "cast": [], "ref_cast": [], "speaker": "",
        "length": 95, "seed": 68206, "shot_scale": "extreme_close", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "",
        "acting": "破云暖金斜阳刺透湿润竹林，竹叶尖一颗晶莹水珠滴落闪耀金光",
        "prompt": _h3_silent(
            SCENE_BAMBOO_RAIN,
            "Poetic cinematic nature macro close-up at the clearing hillside bamboo grove (no people): warm golden late-afternoon sunbeams break suddenly through parting slate-blue storm clouds across glistening emerald bamboo leaves, as a single luminous raindrop trembles and falls from a wet leaf tip catching golden sunlight while delicate sunlit mist rises behind.",
            "Single crisp water droplet falling off a wet bamboo leaf, gentle clearing hillside breeze, first peaceful post-rain birdsong.",
        ),
    },
    {
        "idx": 7, "scene_key": "bamboo_rain", "cast": ["苏轼"], "ref_cast": ["苏轼"], "speaker": "苏轼",
        "length": 107, "seed": 68207, "shot_scale": "medium_close", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "回头看刚才的路，雨停风也散了。",
        "acting": "摘下斗笠夹在腋下，暖金斜阳映照湿润鬓角与眉眼，回头望来路豁然通透",
        "prompt": _h3_spoken(
            SCENE_BAMBOO_RAIN,
            "Radiant golden post-storm medium close-up on the glistening hillside path: wearing his matte black Song Dongpo cap with damp temple strands and holding the wet woven bamboo hat tucked under his left arm, Su Shi gazes gently back along the sunlit rain-washed bamboo trail then looks toward camera with serene open clarity as he speaks.",
            "tranquil, crystal-clear, gently moved and completely free",
            "回头看刚才的路，雨停风也散了。",
            "Fresh mountain breeze rustling damp bamboo leaves, distant quiet birdsong, calm clear open air.",
        ),
    },
    {
        "idx": 8, "scene_key": "moon_courtyard", "cast": ["苏轼"], "ref_cast": ["苏轼"], "speaker": "苏轼",
        "length": 111, "seed": 68208, "shot_scale": "medium", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "当晚月色照进屋，睡不着便出院门。",
        "acting": "银白如水月光下，在青砖竹柏影中负手缓行，恬淡宁静",
        "prompt": _h3_spoken(
            SCENE_MOON_COURTYARD,
            "Serene moonlit medium shot inside the quiet Song temple courtyard flooded with clear silvery-blue autumn moonlight: wearing his matte black Dongpo cap and humble faded slate-indigo coarse hemp straight robe with hands clasped gently behind his back, Su Shi strolls slowly across worn stone flagstones as delicate bamboo and cypress shadows sway softly across his robe and the aged plaster wall.",
            "quiet, intimate, gentle midnight wonder",
            "当晚月色照进屋，睡不着便出院门。",
            "Soft cloth-shoe footsteps on cool moonlit stone flagstones, faint night breeze rustling courtyard bamboo, distant gentle crickets.",
        ),
    },
    {
        "idx": 9, "scene_key": "moon_courtyard", "cast": ["苏轼"], "ref_cast": ["苏轼"], "speaker": "苏轼",
        "length": 111, "seed": 68209, "shot_scale": "medium_close", "camera_angle": "eye_level", "motion": "zoom_in_handheld",
        "line": "江上清风山间月，不要一文钱去买。",
        "acting": "院中石桌旁提壶斟满青瓷小盏，迎着清凉夜风向明月举杯含笑",
        "prompt": _h3_spoken(
            SCENE_MOON_COURTYARD,
            "Intimate moonlit medium close-up at the weathered stone courtyard table: illuminated softly by luminous silver moonlight, Su Shi sits beside the matte coarse-clay wine pitcher, gently lifting a humble pale celadon cup of clear wine slightly toward the night sky with bright, generous, deeply peaceful eyes as he speaks.",
            "generous, luminous, quietly smiling with boundless freedom",
            "江上清风山间月，不要一文钱去买。",
            "Faint delicate clink of celadon cup lifted from stone table, soft cool night breeze whispering through bamboo leaves, serene night quiet.",
        ),
    },
    {
        "idx": 10, "scene_key": "moon_courtyard", "cast": ["苏轼"], "ref_cast": ["苏轼"], "speaker": "苏轼",
        "length": 115, "seed": 68210, "shot_scale": "medium", "camera_angle": "eye_level", "motion": "zoom_out",
        "line": "起起落落这一生，一蓑烟雨便够了。",
        "acting": "浩瀚月色长江畔拄竹杖迎风而立，素袍衣袂轻扬，回眸从容一笑收官",
        "prompt": _h3_spoken(
            SCENE_RIVER_NIGHT,
            "Poetic grand closing medium shot on the misty moonlit riverbank of the vast Yangtze River at Huangzhou: standing near mossy riverside stones holding his slender old bamboo walking staff, Su Shi's faded slate-indigo coarse hemp wide sleeves flutter softly in the cool night river breeze as he gazes briefly across the silver-shimmering river then turns calmly toward camera with timeless, unshakeable peace as he speaks.",
            "timeless, expansive, completely serene and deeply moving",
            "起起落落这一生，一蓑烟雨便够了。",
            "Vast tranquil lapping of Yangtze River waves along stones, cool night breeze fluttering coarse hemp sleeves, deep peaceful river night.",
        ),
    },
]

EPISODES_CFG = {
    "ep01": {
        "title": "第1集：房梁上的一百五十文",
        "shots": ep1_mod.SHOTS,
        "facelock_ids": [1, 2, 3, 5, 6, 7, 9, 10],
        "pod_work": ep1_mod.POD_WORK,
        "story_text": (
            "北宋元丰三年，44岁的苏东坡被贬黄州官俸断绝。他把每月四千五百文分成三十串挂在临皋亭屋梁，"
            "每日用竹画叉挑下一串限额开销，省下几文存进大竹筒留待老友；花十文买五花肉，用黑铁铛暗炭细烟慢煨出东坡肉，"
            "灯下一碗热饭吃出千金从容。"
        ),
    },
    "ep02": {
        "title": "第2集：荒坡上的五十亩地",
        "shots": EP02_SHOTS,
        "facelock_ids": [1, 2, 4, 5, 6, 7, 8, 9, 10],
        "pod_work": f"/data/filmkit/films/_batch_{SERIES_SLUG}_ep02",
        "story_text": (
            "靠省钱终究撑不住一家生计，老友马正卿替苏轼讨来城东五十亩废营荒坡。满坡碎砖瓦砾，从前写奏折的手改握铁锄磨出水泡，"
            "一锄一秧开垦出良田，在坡上起白灰泥屋亲手画满雪景名曰雪堂，自号东坡居士。官衔随时能摘掉，手上的茧摘不掉。"
        ),
    },
    "ep03": {
        "title": "第3集：一蓑烟雨任平生（大结局）",
        "shots": EP03_SHOTS,
        "facelock_ids": [1, 2, 4, 5, 7, 8, 9, 10],
        "pod_work": f"/data/filmkit/films/_batch_{SERIES_SLUG}_ep03",
        "story_text": (
            "沙湖道看地突遇暴雨，同行皆狼狈四散，唯有苏轼披棕丝蓑衣、戴竹斗笠、拄竹杖穿芒鞋从容慢行。雨霁回首斜阳照林，"
            "夜里月色如水照见承天寺竹柏疏影，江上清风与山间明月不要一文钱去买。起起落落这一生，一蓑烟雨便够了。"
        ),
    },
}


def stage_ep02_ep03() -> dict:
    kube, pod = base_mod._kube_pod()
    assets_dir = LOCAL_SERIES_DIR / "assets"
    pod_assets = f"/data/filmkit/assets/{SERIES_SLUG}"
    subprocess.run(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--",
         "mkdir", "-p", f"{pod_assets}/scenes",
         f"/data/filmkit/films/{SERIES_SLUG}_ep02/keyframes",
         f"/data/filmkit/films/{SERIES_SLUG}_ep02/clips_h3",
         f"/data/filmkit/films/{SERIES_SLUG}_ep02/clips_facelock",
         f"/data/filmkit/films/{SERIES_SLUG}_ep02/clips_1080p_seedvr2",
         f"/data/filmkit/films/{SERIES_SLUG}_ep03/keyframes",
         f"/data/filmkit/films/{SERIES_SLUG}_ep03/clips_h3",
         f"/data/filmkit/films/{SERIES_SLUG}_ep03/clips_facelock",
         f"/data/filmkit/films/{SERIES_SLUG}_ep03/clips_1080p_seedvr2",
         f"/data/filmkit/films/{SERIES_SLUG}_ep01/clips_1080p_seedvr2"],
        check=True,
    )
    for sc in EXTRA_SCENES_SPEC:
        src = assets_dir / sc["asset"]
        assert src.is_file() and src.stat().st_size > 20_000, f"missing scene: {src}"
        subprocess.run(
            ["kubectl", "--kubeconfig", kube, "-n", "memento", "cp",
             str(src), f"memento/{pod}:{pod_assets}/scenes/{sc['asset']}"],
            check=True,
        )
    for ep_slug in ("ep02", "ep03"):
        kf_dir = LOCAL_SERIES_DIR / ep_slug / "keyframes"
        for i in range(1, 11):
            src = kf_dir / f"shot_{i:02d}.jpg"
            assert src.is_file() and src.stat().st_size > 20_000, f"missing {ep_slug} kf {i}: {src}"
            subprocess.run(
                ["kubectl", "--kubeconfig", kube, "-n", "memento", "cp",
                 str(src), f"memento/{pod}:/data/filmkit/films/{SERIES_SLUG}_{ep_slug}/keyframes/shot_{i:02d}.jpg"],
                check=True,
            )

    payload = {
        "series_slug": SERIES_SLUG,
        "extra_scenes": EXTRA_SCENES_SPEC,
        "episodes": [
            {
                "ep_slug": ep_slug,
                "title": EPISODES_CFG[ep_slug]["title"],
                "story_text": EPISODES_CFG[ep_slug]["story_text"],
                "shots": [
                    {
                        "idx": s["idx"],
                        "scene_key": s["scene_key"],
                        "cast": s["cast"],
                        "speaker": s["speaker"],
                        "duration": round(s["length"] / 24.0, 2),
                        "shot_scale": s["shot_scale"],
                        "camera_angle": s["camera_angle"],
                        "motion": s["motion"],
                        "dialogue": f"{s['speaker']}：{s['line']}" if (s["speaker"] and s["line"]) else "",
                        "subtitle": s["line"],
                        "acting": s["acting"],
                        "prompt": s["prompt"],
                    }
                    for s in EPISODES_CFG[ep_slug]["shots"]
                ],
            }
            for ep_slug in ("ep02", "ep03")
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
assert proj, 'project su_dongpo_huangzhou missing'

existing_scenes = {{sc['name']: sc for sc in s.list_scenes(proj['id'])}}
scene_key_to_id = {{}}
for sc in data['extra_scenes']:
    ref_rel = f"assets/{{data['series_slug']}}/scenes/{{sc['asset']}}"
    if sc['name'] not in existing_scenes:
        created = s.create_scene(proj['id'], sc['name'], description=sc['description'], reference_path=ref_rel)
        scene_key_to_id[sc['key']] = created['id']
    else:
        s.update_scene(existing_scenes[sc['name']]['id'], description=sc['description'], reference_path=ref_rel)
        scene_key_to_id[sc['key']] = existing_scenes[sc['name']]['id']

ep_ids = {{}}
eps_now = {{e['slug']: e for e in s.list_episodes(proj['id'])}}
if 'ep01' in eps_now:
    ep_ids['ep01'] = eps_now['ep01']['id']

for ep_in in data['episodes']:
    slug = ep_in['ep_slug']
    ep = eps_now.get(slug)
    if not ep:
        ep = s.create_episode(proj['id'], title=ep_in['title'], slug=slug, aspect='vertical', engine='h3', story_text=ep_in['story_text'], subtitle_preset='cinema_sub', export_profile='clean_film')
    else:
        s.update_episode(ep['id'], title=ep_in['title'], story_text=ep_in['story_text'], export_profile='clean_film', subtitle_preset='cinema_sub')
    ep_ids[slug] = ep['id']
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
        for sh in ep_in['shots']
    ])
    for sh_row, sh_meta in zip(shots, ep_in['shots']):
        kf_rel = f"films/{{data['series_slug']}}_{{slug}}/keyframes/shot_{{sh_meta['idx']:02d}}.jpg"
        if (Path('/data/filmkit') / kf_rel).is_file():
            s.add_shot_candidate(sh_row['id'], path=kf_rel, kind='image', source='gemini_song_v1')

s.close()
print('TRILOGY_META:' + json.dumps({{'project_id': proj['id'], 'episodes': ep_ids}}, ensure_ascii=False))
"""
    res = subprocess.run(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", sync_py],
        capture_output=True, text=True, check=True,
    )
    meta = {}
    for ln in res.stdout.splitlines():
        if ln.startswith("TRILOGY_META:"):
            meta = json.loads(ln[len("TRILOGY_META:"):])
    (LOCAL_SERIES_DIR / "trilogy_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"TRILOGY_STAGED: {meta}", flush=True)
    return meta


def _pod_worker_code_for_ep(ep_slug: str, comfy_url: str, manifest_json: str, pod_work: str) -> str:
    # 复用 ep1 的核心 worker 逻辑，仅替换 EP_SLUG / POD_WORK，并优先继承 ep01 提取的 苏轼.wav 声纹锚点
    src = ep1_mod._pod_worker_code(comfy_url, manifest_json)
    src = src.replace(repr(ep1_mod.POD_WORK), repr(pod_work))
    src = src.replace(f"/data/filmkit/films/{SERIES_SLUG}_ep01", f"/data/filmkit/films/{SERIES_SLUG}_{ep_slug}")
    src = src.replace("sdp_kf_", f"sdp_{ep_slug}_kf_")
    src = src.replace("sdp_s{", f"sdp_{ep_slug}_s{{")
    src = src.replace("SU_DONGPO_HUANGZHOU 10/10", f"SU_DONGPO_{ep_slug.upper()} 10/10")
    return src


def _clean_pod_dir(kube: str, pod: str, pod_work: str) -> None:
    py = (
        "import os, pathlib, signal\n"
        f"work = pathlib.Path({pod_work!r})\n"
        "work.mkdir(parents=True, exist_ok=True)\n"
        "me = os.getpid()\n"
        "target = str(work / 'worker.py').encode()\n"
        "for p in pathlib.Path('/proc').iterdir():\n"
        "    if not p.name.isdigit(): continue\n"
        "    pid = int(p.name)\n"
        "    if pid == me: continue\n"
        "    try:\n"
        "        parts = (p / 'cmdline').read_bytes().split(b'\\x00')\n"
        "        if b'-c' not in parts and any(target in x for x in parts):\n"
        "            os.kill(pid, signal.SIGTERM)\n"
        "    except Exception: pass\n"
        "for fn in ('DONE.marker', 'ERROR.marker', 'runner.log', 'worker_stderr.log', 'worker.pid'):\n"
        "    (work / fn).unlink(missing_ok=True)\n"
        "print('CLEAN_OK')\n"
    )
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", py], check=True)


def _wait_pod_dir(kube: str, pod: str, pod_work: str, label: str, timeout_sec: float = 14400.0) -> None:
    printed = 0
    exited_strikes = 0
    deadline = time.time() + timeout_sec
    poll_py = (
        "import os, pathlib\n"
        f"work = pathlib.Path({pod_work!r})\n"
        "log_f = work / 'runner.log'\n"
        "if log_f.is_file(): print(log_f.read_text(encoding='utf-8', errors='ignore'), end='')\n"
        "print('\\n___MARKER___')\n"
        "pid_f = work / 'worker.pid'\n"
        "alive = False\n"
        "if pid_f.is_file():\n"
        "    try:\n"
        "        pid = int(pid_f.read_text().strip())\n"
        "        os.kill(pid, 0)\n"
        "        alive = (b'worker.py' in pathlib.Path(f'/proc/{pid}/cmdline').read_bytes())\n"
        "    except Exception: alive = False\n"
        "if (work / 'DONE.marker').is_file(): print('DONE')\n"
        "elif (work / 'ERROR.marker').is_file():\n"
        "    print('ERROR')\n"
        "    print((work / 'ERROR.marker').read_text(encoding='utf-8', errors='ignore'))\n"
        "elif alive: print('RUNNING')\n"
        "else:\n"
        "    print('EXITED')\n"
        "    err_f = work / 'worker_stderr.log'\n"
        "    if err_f.is_file(): print(err_f.read_text(encoding='utf-8', errors='ignore')[-1200:])\n"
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
                        print(f"[{label}] {ln}", flush=True)
                    printed = len(log_lines)
                status_block = (parts[1] if len(parts) > 1 else "").strip()
                first_line = status_block.splitlines()[0].strip() if status_block else ""
                if first_line == "DONE":
                    return
                if first_line == "ERROR":
                    raise RuntimeError(f"{label} failed: {status_block}")
                if first_line == "RUNNING":
                    exited_strikes = 0
                elif first_line == "EXITED":
                    exited_strikes += 1
                    if exited_strikes >= 2:
                        raise RuntimeError(f"{label} exited unexpectedly:\n{status_block}")
        except RuntimeError:
            raise
        except Exception as exc:
            print(f"[{label}:poll-retry] {exc}", flush=True)
        time.sleep(15.0)
    raise RuntimeError(f"{label} timed out")


def _pod_worker_status(kube: str, pod: str, pod_work: str) -> str:
    py = (
        "import os, pathlib\n"
        f"work = pathlib.Path({pod_work!r})\n"
        "if (work / 'DONE.marker').is_file():\n"
        "    print('DONE')\n"
        "else:\n"
        "    pid_f = work / 'worker.pid'\n"
        "    alive = False\n"
        "    if pid_f.is_file():\n"
        "        try:\n"
        "            pid = int(pid_f.read_text().strip())\n"
        "            os.kill(pid, 0)\n"
        "            alive = (b'worker.py' in pathlib.Path(f'/proc/{pid}/cmdline').read_bytes())\n"
        "        except Exception:\n"
        "            alive = False\n"
        "    print('RUNNING' if alive else 'IDLE')\n"
    )
    res = subprocess.run(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", py],
        capture_output=True, text=True, check=True, timeout=30,
    )
    return res.stdout.strip().splitlines()[-1].strip()


def launch_h3_ep_on_hot_comfy(ep_slug: str, comfy_url: str) -> None:
    kube, pod = base_mod._kube_pod()
    cfg = EPISODES_CFG[ep_slug]
    pod_work = cfg["pod_work"]
    cur_status = _pod_worker_status(kube, pod, pod_work)
    if cur_status == "DONE":
        print(f"[H3-{ep_slug}] ALREADY DONE on pod, skipping re-launch.", flush=True)
        return
    if cur_status == "RUNNING":
        print(f"[H3-{ep_slug}] ALREADY RUNNING on pod, attaching seamlessly...", flush=True)
        _wait_pod_dir(kube, pod, pod_work, f"H3-{ep_slug}", timeout_sec=14400.0)
        return
    _clean_pod_dir(kube, pod, pod_work)
    # 继承 ep01 提取的 苏轼.wav 声纹锚点，保证全三集音色 100% 统一
    copy_anchor_py = (
        "import shutil; from pathlib import Path\n"
        f"src = Path({ep1_mod.POD_WORK!r}) / 'voice_anchors' / '苏轼.wav'\n"
        f"dst = Path({pod_work!r}) / 'voice_anchors' / '苏轼.wav'\n"
        "dst.parent.mkdir(parents=True, exist_ok=True)\n"
        "if src.is_file() and src.stat().st_size > 16000:\n"
        "    shutil.copy2(src, dst)\n"
        "    print(f'VOICE_ANCHOR_INHERITED:{dst.stat().st_size}')\n"
        "else:\n"
        "    print('VOICE_ANCHOR_NOT_FOUND_YET')\n"
    )
    r = subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", copy_anchor_py], capture_output=True, text=True, check=True)
    print(f"[{ep_slug}] {r.stdout.strip()}", flush=True)

    manifest = {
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
            for s in cfg["shots"]
        ],
    }
    worker_src = _pod_worker_code_for_ep(ep_slug, comfy_url, json.dumps(manifest, ensure_ascii=False), pod_work)
    ast.parse(worker_src)
    local_w = LOCAL_SERIES_DIR / f"_pod_worker_{ep_slug}.py"
    local_w.write_text(worker_src, encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(local_w), f"memento/{pod}:{pod_work}/worker.py"], check=True)
    subprocess.run(
        [
            "kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--",
            "sh", "-c",
            f"nohup python3 -u {pod_work}/worker.py >{pod_work}/worker_stderr.log 2>&1 < /dev/null & echo $! > {pod_work}/worker.pid; sleep 1",
        ],
        check=True,
    )
    _wait_pod_dir(kube, pod, pod_work, f"H3-{ep_slug}", timeout_sec=14400.0)


def pull_and_facelock_episode(ep_slug: str) -> Path:
    kube, pod = base_mod._kube_pod()
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    raw_dir = LOCAL_SERIES_DIR / ep_slug / "clips_768p_bf16"
    lock_dir = LOCAL_SERIES_DIR / ep_slug / "clips_768p_facelock"
    raw_dir.mkdir(parents=True, exist_ok=True)
    lock_dir.mkdir(parents=True, exist_ok=True)
    pod_ep = f"/data/filmkit/films/{SERIES_SLUG}_{ep_slug}"

    for i in range(1, 11):
        dst = raw_dir / f"shot_{i:02d}_h3_768p_bf16.mp4"
        if not (dst.is_file() and dst.stat().st_size > 200_000 and vid.mp4_valid(dst, ff, fp)):
            subprocess.run(
                ["kubectl", "--kubeconfig", kube, "-n", "memento", "cp",
                 f"memento/{pod}:{pod_ep}/clips_h3/shot_{i:02d}_h3_768p_bf16.mp4", str(dst)],
                check=True,
            )

    char_src = str((LOCAL_SERIES_DIR / "assets" / "char_su_shi.jpg").resolve())
    face_ids = set(EPISODES_CFG[ep_slug]["facelock_ids"])
    for i in range(1, 11):
        src = raw_dir / f"shot_{i:02d}_h3_768p_bf16.mp4"
        dst = lock_dir / f"shot_{i:02d}_h3_768p_bf16.mp4"
        if dst.is_file() and dst.stat().st_size > 200_000 and vid.mp4_valid(dst, ff, fp):
            print(f"[FL-{ep_slug} s{i:02d}] CACHED", flush=True)
        elif i not in face_ids:
            shutil.copy2(src, dst)
            print(f"[FL-{ep_slug} s{i:02d}] DETAIL_COPY", flush=True)
        else:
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
                log=lambda m, ep=ep_slug, idx=i: print(f"[FL-{ep} s{idx:02d}] {m}", flush=True),
            )
            print(f"[FL-{ep_slug} s{i:02d}] LOCKED in {time.time()-t0:.1f}s -> {out_p.stat().st_size/1024/1024:.2f} MB meta={meta}", flush=True)
        # 同步锁脸单镜回 pod，供同卡 SeedVR2 1080P 直接超分
        subprocess.run(
            ["kubectl", "--kubeconfig", kube, "-n", "memento", "cp",
             str(dst), f"memento/{pod}:{pod_ep}/clips_facelock/shot_{i:02d}_h3_768p_bf16.mp4"],
            check=True,
        )
    print(f"=== [FL-{ep_slug}] ALL 10 CLIPS LOCKED & UPLOADED TO POD ===", flush=True)
    return lock_dir


def hot_install_seedvr2_on_a100(cli_session: str) -> None:
    """在已运行的 A100 实例上 90 秒热下载 SeedVR2 7B FP16 权重（不重启 ComfyUI、不断隧道）。"""
    cli = ColabCli(log=lambda m: print(f"[seedvr2-dl] {m}", flush=True))
    dl_code = r"""
import os, subprocess, pathlib
models_dir = pathlib.Path('/content/ComfyUI/models')
items = [
    ('https://huggingface.co/Comfy-Org/SeedVR2/resolve/main/diffusion_models/seedvr2_7b_fp16.safetensors', models_dir / 'diffusion_models' / 'seedvr2_7b_fp16.safetensors'),
    ('https://huggingface.co/Comfy-Org/SeedVR2/resolve/main/vae/ema_vae_fp16.safetensors', models_dir / 'vae' / 'ema_vae_fp16.safetensors'),
]
for url, dst in items:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_file() and dst.stat().st_size > 100_000_000:
        print(f'CACHED {dst.name} ({dst.stat().st_size/1e9:.2f}GB)', flush=True)
        continue
    print(f'DOWNLOADING {dst.name}...', flush=True)
    subprocess.run([
        'aria2c', '-x', '16', '-s', '16', '-k', '4M', '--console-log-level=warn',
        '--summary-interval=15', '-d', str(dst.parent), '-o', dst.name, url,
    ], check=True)
    print(f'DONE {dst.name} ({dst.stat().st_size/1e9:.2f}GB)', flush=True)
print('SEEDVR2_HOT_READY')
"""
    out = cli.exec_code(cli_session, dl_code, idle_timeout=240.0, overall_timeout=600.0)
    print(out, flush=True)
    assert "SEEDVR2_HOT_READY" in out, f"SeedVR2 hot download failed: {out[-500:]}"


def _pod_upscale_trilogy_code(comfy_url: str, pod_work: str) -> str:
    return f"""#!/usr/bin/env python3
import json, sys, time
from pathlib import Path
sys.path.insert(0, '/app')
from filmkit import graphs, video as vid
from filmkit.comfy import ComfyClient
from filmkit.serve.engines import upscale_clip_via_seedvr2

COMFY_URL = {comfy_url!r}.rstrip('/')
WORK = Path({pod_work!r})
WORK.mkdir(parents=True, exist_ok=True)
LOG_FILE = WORK / "runner.log"

def log(msg):
    line = f"[{{time.strftime('%H:%M:%S')}}] {{msg}}"
    print(line, flush=True)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(line + "\\n")

def main():
    t_all = time.time()
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    client = ComfyClient(COMFY_URL, timeout=240)
    try:
        client.free()
    except Exception:
        pass
    time.sleep(2)
    models, notes = graphs.resolve_all(client, {{"engine": "external", "upscale_model": "7b_fp16"}}, with_upscale=True)
    log(f"SEEDVR2 READY {{COMFY_URL}} | upscale={{models.get('upscale')}} | notes={{notes}}")

    settings = {{"upscale_model": "7b_fp16", "upscale_res": 1080}}
    done_total = 0
    for ep_slug in ("ep01", "ep02", "ep03"):
        ep_dir = Path(f"/data/filmkit/films/{SERIES_SLUG}_{{ep_slug}}")
        src_dir = ep_dir / "clips_facelock"
        dst_dir = ep_dir / "clips_1080p_seedvr2"
        dst_dir.mkdir(parents=True, exist_ok=True)
        for idx in range(1, 11):
            src = src_dir / f"shot_{{idx:02d}}_h3_768p_bf16.mp4"
            if not src.is_file():
                src = ep_dir / "clips_h3" / f"shot_{{idx:02d}}_h3_768p_bf16.mp4"
            dst = dst_dir / f"shot_{{idx:02d}}_1080p.mp4"
            assert src.is_file() and src.stat().st_size > 200_000, f"missing source clip: {{src}}"
            if dst.is_file() and dst.stat().st_size > 500_000 and vid.mp4_valid(dst, ff, fp):
                w, h = vid.probe_resolution(dst, ff, fp)
                if min(w, h) >= 1080:
                    done_total += 1
                    log(f"[{{ep_slug}} s{{idx:02d}}] CACHED {{w}}x{{h}} [{{done_total}}/30]")
                    continue
            t0 = time.time()
            last_err = None
            for retry in range(3):
                try:
                    raw_up = WORK / f"raw_up_{{ep_slug}}_{{idx:02d}}.mp4"
                    _, sr_tag = upscale_clip_via_seedvr2(src, settings, raw_up, client=client, models=models)
                    vid.run([
                        ff, "-y", "-v", "error",
                        "-i", str(raw_up), "-i", str(src),
                        "-map", "0:v:0", "-map", "1:a:0?",
                        "-c:v", "copy", "-c:a", "copy", "-shortest", "-movflags", "+faststart",
                        str(dst),
                    ])
                    raw_up.unlink(missing_ok=True)
                    assert vid.mp4_valid(dst, ff, fp), "invalid upscaled mp4"
                    w, h = vid.probe_resolution(dst, ff, fp)
                    assert min(w, h) >= 1080, f"unexpected resolution {{w}}x{{h}}"
                    done_total += 1
                    log(f"[{{ep_slug}} s{{idx:02d}}] DONE {{w}}x{{h}} {{dst.stat().st_size/1024/1024:.2f}} MB in {{time.time()-t0:.1f}}s [{{done_total}}/30]")
                    last_err = None
                    break
                except Exception as e:
                    last_err = e
                    log(f"[{{ep_slug}} s{{idx:02d}}] RETRY {{retry+1}} ERR: {{e}}")
                    try:
                        client.free()
                    except Exception:
                        pass
                    time.sleep(5)
            if last_err is not None:
                raise RuntimeError(f"{{ep_slug}} shot {{idx:02d}} upscale failed: {{last_err}}")

    log(f"=== TRILOGY 30/30 1080P SEEDVR2 DONE in {{(time.time()-t_all)/60:.1f}} min ===")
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


def run_upscale_trilogy_on_hot_comfy(comfy_url: str) -> None:
    kube, pod = base_mod._kube_pod()
    pod_work = f"/data/filmkit/films/_upscale_{SERIES_SLUG}_trilogy"
    cur_status = _pod_worker_status(kube, pod, pod_work)
    if cur_status == "DONE":
        print("[SR1080P] ALREADY DONE on pod, skipping re-launch.", flush=True)
        return
    if cur_status == "RUNNING":
        print("[SR1080P] ALREADY RUNNING on pod, attaching seamlessly...", flush=True)
        _wait_pod_dir(kube, pod, pod_work, "SR1080P", timeout_sec=14400.0)
        return
    _clean_pod_dir(kube, pod, pod_work)
    src = _pod_upscale_trilogy_code(comfy_url, pod_work)
    ast.parse(src)
    local_w = LOCAL_SERIES_DIR / "_pod_upscale_trilogy.py"
    local_w.write_text(src, encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(local_w), f"memento/{pod}:{pod_work}/worker.py"], check=True)
    subprocess.run(
        [
            "kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--",
            "sh", "-c",
            f"nohup python3 -u {pod_work}/worker.py >{pod_work}/worker_stderr.log 2>&1 < /dev/null & echo $! > {pod_work}/worker.pid; sleep 1",
        ],
        check=True,
    )
    _wait_pod_dir(kube, pod, pod_work, "SR1080P", timeout_sec=14400.0)


def master_episode_1080p(ep_slug: str) -> Path:
    kube, pod = base_mod._kube_pod()
    trilogy_meta = json.loads((LOCAL_SERIES_DIR / "trilogy_meta.json").read_text(encoding="utf-8"))
    ep_id = trilogy_meta["episodes"][ep_slug]
    shots = EPISODES_CFG[ep_slug]["shots"]

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    assert vid.has_subtitles_filter(ff), f"ffmpeg missing libass: {ff}"
    w_out, h_out = 1080, 1920
    gem_key = GEMINI_KEY_FILE.read_text(encoding="utf-8").strip() if GEMINI_KEY_FILE.is_file() else ""

    local_ep = LOCAL_SERIES_DIR / ep_slug
    local_1080 = local_ep / "clips_1080p_seedvr2"
    local_1080.mkdir(parents=True, exist_ok=True)
    pod_ep = f"/data/filmkit/films/{SERIES_SLUG}_{ep_slug}"

    for i in range(1, 11):
        dst = local_1080 / f"shot_{i:02d}_1080p.mp4"
        if not (dst.is_file() and dst.stat().st_size > 500_000 and vid.mp4_valid(dst, ff, fp)):
            subprocess.run(
                ["kubectl", "--kubeconfig", kube, "-n", "memento", "cp",
                 f"memento/{pod}:{pod_ep}/clips_1080p_seedvr2/shot_{i:02d}_1080p.mp4", str(dst)],
                check=True,
            )

    # 输出 10 镜 1080P 首/中/尾质检拼图
    qc_out = ARTIFACT_DIR / f"{SERIES_SLUG}_{ep_slug}_1080p_qc.jpg"
    tmp_qc = local_1080 / "_qc_frames"
    tmp_qc.mkdir(parents=True, exist_ok=True)
    row_imgs = []
    for i in range(1, 11):
        clip = local_1080 / f"shot_{i:02d}_1080p.mp4"
        dur = max(1.0, float(vid.probe_duration(clip, ff, fp) or 4.0))
        tri = []
        for tag, ts in (("s", 0.2), ("m", dur * 0.5), ("e", max(0.3, dur - 0.25))):
            img = tmp_qc / f"s{i:02d}_{tag}.jpg"
            vid.run([ff, "-y", "-v", "error", "-ss", f"{ts:.2f}", "-i", str(clip), "-frames:v", "1", "-vf", "scale=240:-2", "-q:v", "3", str(img)])
            tri.append(img)
        row = tmp_qc / f"row_{i:02d}.jpg"
        vid.run([ff, "-y", "-v", "error", "-i", str(tri[0]), "-i", str(tri[1]), "-i", str(tri[2]), "-filter_complex", "hstack=inputs=3", "-q:v", "3", str(row)])
        row_imgs.append(row)
    left, right = tmp_qc / "left.jpg", tmp_qc / "right.jpg"
    vid.run([ff, "-y", "-v", "error", *[x for p in row_imgs[:5] for x in ("-i", str(p))], "-filter_complex", "vstack=inputs=5", "-q:v", "3", str(left)])
    vid.run([ff, "-y", "-v", "error", *[x for p in row_imgs[5:] for x in ("-i", str(p))], "-filter_complex", "vstack=inputs=5", "-q:v", "3", str(right)])
    vid.run([ff, "-y", "-v", "error", "-i", str(left), "-i", str(right), "-filter_complex", "hstack=inputs=2", "-q:v", "3", str(qc_out)])
    print(f"[{ep_slug}] QC_1080P_SHEET: {qc_out}", flush=True)

    work = local_ep / "_work_1080p_30fps"
    work.mkdir(parents=True, exist_ok=True)
    segments, durations, sub_entries, asr_report = [], [], [], []
    cur_t = 0.0
    for s in shots:
        idx = s["idx"]
        src = local_1080 / f"shot_{idx:02d}_1080p.mp4"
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
                    print(f"  [ASR {ep_slug} s{idx:02d}] ratio={asr_res.get('match_ratio')} complete={asr_res.get('complete')} accent={asr_res.get('accent_issues')} spoken={asr_res.get('spoken_text')}", flush=True)
                except Exception as exc:
                    print(f"  [ASR {ep_slug} s{idx:02d}] skipped: {exc}", flush=True)
            aligned = audio_sync.align_clauses_to_audio(
                ff, trim_path, dur, expected_line=s["line"], asr_result=asr_res, offset=cur_t,
            )
            if aligned:
                sub_entries.extend(aligned)
            else:
                st0, en0, _ = audio_sync.detect_speech_window(ff, trim_path, dur)
                sub_entries.append((round(cur_t + st0, 3), round(cur_t + en0, 3), s["line"]))
        cur_t += dur

    if asr_report:
        (local_ep / "asr_audit_1080p.json").write_text(json.dumps(asr_report, ensure_ascii=False, indent=2), encoding="utf-8")

    total = sum(durations)
    ass_name = f"{SERIES_SLUG}_{ep_slug}_1080p.ass"
    vid.write_ass(
        work / ass_name, sub_entries, width=w_out, height=h_out, preset="cinema_sub",
        title_banner="", split_sentences=False, highlight_keywords=(), strip_speaker=True,
    )
    vid.concat_video(ff, work, segments, "_cat.mp4")
    native_audio = vid.concat_audio(ff, work, segments, durations, "_cat_audio.m4a", fp, room_tone=True)
    out_name = f"{SERIES_SLUG}_{ep_slug}_1080p_30fps_final.mp4"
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
    print(f"[{ep_slug}] VERIFY_1080P: ok={ok} errors={errs} warnings={warns}", flush=True)
    assert ok, f"{ep_slug} verify failed: {errs}"

    final_local = LOCAL_SERIES_DIR / out_name
    shutil.copy2(out_mp4, final_local)
    shutil.copy2(out_mp4, ARTIFACT_DIR / out_name)
    print(f"[{ep_slug}] MASTER_1080P_DONE: {final_local} ({total:.2f}s, {final_local.stat().st_size/1024/1024:.2f} MB)", flush=True)

    # 同步 1080P 单镜与成片至 k3s-nas 线上演播台（标记 story_confirmed=1 + 1080p 候选 + 刷新 720p faststart 在线播放版）
    subprocess.run(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "cp",
         str(final_local), f"memento/{pod}:{pod_ep}/{SERIES_SLUG}_{ep_slug}_final.mp4"],
        check=True,
    )
    sync_py = f"""
import sys
from pathlib import Path
sys.path.insert(0, '/app')
from filmkit.serve.studio_store import StudioStore
from filmkit.serve.stream_copy import transcode_stream_copy

s = StudioStore(Path('/data/filmkit/.filmkit_serve/studio.db'))
s.confirm_episode_story('{ep_id}', True)
for sh in s.list_shots('{ep_id}'):
    idx = sh['sort_order']
    s.add_shot_candidate(sh['id'], path=f'films/{SERIES_SLUG}_{ep_slug}/clips_1080p_seedvr2/shot_{{idx:02d}}_1080p.mp4', kind='clip', source='comfy_h3_ref2va:bf16_768p_24s+fl+seedvr2:7b_fp16')
s.close()
dst = transcode_stream_copy(Path('{pod_ep}/{SERIES_SLUG}_{ep_slug}_final.mp4'))
print('STUDIO_SYNCED_1080P_{ep_slug}:', dst, f'{{dst.stat().st_size/1024/1024:.2f}} MB')
"""
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", sync_py], check=True)
    return final_local


def run_trilogy_hot() -> None:
    sess = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
    comfy_url = str(sess["comfy_url"]).rstrip("/")
    control_url = str(sess.get("control_url") or "")
    control_token = str(sess.get("control_token") or "")
    cli_session = str(sess.get("cli_session") or "filmkit-dongpo")
    cli_endpoint = str(sess.get("cli_endpoint") or "")
    kube, pod = base_mod._kube_pod()

    fl_threads: list[tuple[str, threading.Thread]] = []
    fl_errors: list[str] = []

    def _bg_facelock(ep_slug: str) -> None:
        try:
            pull_and_facelock_episode(ep_slug)
        except Exception as exc:
            fl_errors.append(f"{ep_slug}: {exc}")
            print(f"[FL-{ep_slug}] ERROR: {exc}", flush=True)

    try:
        # 1) 等待正在运行的 ep01 完成
        print("=== [STAGE 1/5] Waiting for live ep01 H3 BF16 on hot A100 ===", flush=True)
        _wait_pod_dir(kube, pod, ep1_mod.POD_WORK, "H3-ep01", timeout_sec=14400.0)
        t1 = threading.Thread(target=_bg_facelock, args=("ep01",), daemon=True)
        t1.start()
        fl_threads.append(("ep01", t1))

        # 2) 同卡无缝续跑 ep02
        print("=== [STAGE 2/5] Running ep02 H3 BF16 on same hot A100 ===", flush=True)
        launch_h3_ep_on_hot_comfy("ep02", comfy_url)
        t2 = threading.Thread(target=_bg_facelock, args=("ep02",), daemon=True)
        t2.start()
        fl_threads.append(("ep02", t2))

        # 3) 同卡无缝续跑 ep03
        print("=== [STAGE 3/5] Running ep03 H3 BF16 on same hot A100 ===", flush=True)
        launch_h3_ep_on_hot_comfy("ep03", comfy_url)
        t3 = threading.Thread(target=_bg_facelock, args=("ep03",), daemon=True)
        t3.start()
        fl_threads.append(("ep03", t3))

        # 4) 在同一张 A100 上 90 秒热下载 SeedVR2 7B FP16，同时等本机 3 集锁脸线程收尾上传
        print("=== [STAGE 4/5] Hot-downloading SeedVR2 7B FP16 on A100 & joining facelock ===", flush=True)
        hot_install_seedvr2_on_a100(cli_session)
        for ep_s, th in fl_threads:
            th.join()
        if fl_errors:
            raise RuntimeError(f"Facelock errors: {fl_errors}")

        # 5) 同卡全量跑 3 集共 30 镜 SeedVR2 7B FP16 1080P 超分
        print("=== [STAGE 5/5] Upscaling all 30 face-locked clips to 1080x1920 via SeedVR2 7B FP16 ===", flush=True)
        run_upscale_trilogy_on_hot_comfy(comfy_url)
    finally:
        # 无论成功或失败，释放 Colab A100 停表防空跑计费
        print("=== [CLEANUP] Releasing Colab A100 session ===", flush=True)
        release_colab(
            control_url, control_token,
            cli_session=cli_session, cli_endpoint=cli_endpoint,
            log=lambda m: print(m, flush=True),
        )

    # 6) 0-GPU 本地压制全部 3 集 1080P 30fps 终极自然胶片母带并同步演播台
    print("=== [MASTERING] Building 1080P 30fps final masters for ep01, ep02, ep03 (0 GPU) ===", flush=True)
    for ep_slug in ("ep01", "ep02", "ep03"):
        master_episode_1080p(ep_slug)
    print("=== ALL 3 EPISODES 1080P FINAL MASTERS COMPLETE ===", flush=True)


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "stage"
    if mode == "stage":
        stage_ep02_ep03()
    elif mode == "run_hot":
        if not (LOCAL_SERIES_DIR / "trilogy_meta.json").is_file():
            stage_ep02_ep03()
        run_trilogy_hot()
    elif mode == "master_all":
        for ep_slug in ("ep01", "ep02", "ep03"):
            master_episode_1080p(ep_slug)
    else:
        raise SystemExit(f"Unknown mode: {mode}")


if __name__ == "__main__":
    main()
