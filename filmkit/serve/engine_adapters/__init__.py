"""引擎适配器子包：将 SeedVR2/FlashVSR 分段超分、火山方舟 Seedance 与 Gemini Omni 从 engines.py 解耦。"""
from filmkit.serve.engine_adapters.gemini_omni import (
    animate_via_gemini_omni,
    build_gemini_omni_prompt,
    build_pixel_face_crop,
)
from filmkit.serve.engine_adapters.upscale import upscale_clip_via_seedvr2_impl
from filmkit.serve.engine_adapters.volc_ark import (
    animate_via_volc_ark,
    build_volc_ark_multishot_prompt,
    build_volc_ark_prompt,
    extract_ark_video_url,
    group_shots_for_multishot,
)

__all__ = [
    "animate_via_gemini_omni",
    "animate_via_volc_ark",
    "build_gemini_omni_prompt",
    "build_pixel_face_crop",
    "build_volc_ark_multishot_prompt",
    "build_volc_ark_prompt",
    "extract_ark_video_url",
    "group_shots_for_multishot",
    "upscale_clip_via_seedvr2_impl",
]
