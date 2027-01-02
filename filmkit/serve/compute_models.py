"""云算力按需模型清单（从 compute.py 抽离以降低单体耦合）。"""
from __future__ import annotations

# 允许下载的模型清单 (支持 2 元组 (repo, remote_rel) 或 3 元组 (repo, remote_rel, local_rel))
MODEL_BUNDLES: dict[str, list[tuple[str, ...]]] = {
    "infinitetalk": [
        # Wan 2.1 14B I2V 底座 (本地保存为大写 480P 对齐 filmkit/graphs.py)
        ("Kijai/WanVideo_comfy_fp8_scaled", "I2V/Wan2_1-I2V-14B-480p_fp8_e4m3fn_scaled_KJ.safetensors", "diffusion_models/Wan2_1-I2V-14B-480P_fp8_e4m3fn_scaled_KJ.safetensors"),
        # InfiniteTalk 单人 + 多人空间隔离双权重
        ("Kijai/WanVideo_comfy_fp8_scaled", "InfiniteTalk/Wan2_1-InfiniteTalk-Single_fp8_e4m3fn_scaled_KJ.safetensors", "diffusion_models/Wan2_1-InfiniteTalk-Single_fp8_e4m3fn_scaled_KJ.safetensors"),
        ("Kijai/WanVideo_comfy_fp8_scaled", "InfiniteTalk/Wan2_1-InfiniteTalk-Multi_fp8_e4m3fn_scaled_KJ.safetensors", "diffusion_models/Wan2_1-InfiniteTalk-Multi_fp8_e4m3fn_scaled_KJ.safetensors"),
        # VAE / 标准 HF 格式 CLIP Vision / T5 / LightX2V 4步蒸馏 LoRA / 中文 wav2vec2
        ("Kijai/WanVideo_comfy", "Wan2_1_VAE_bf16.safetensors", "vae/Wan2_1_VAE_bf16.safetensors"),
        ("Comfy-Org/Wan_2.1_ComfyUI_repackaged", "split_files/clip_vision/clip_vision_h.safetensors", "clip_vision/clip_vision_h.safetensors"),
        ("Kijai/WanVideo_comfy", "umt5-xxl-enc-bf16.safetensors", "text_encoders/umt5-xxl-enc-bf16.safetensors"),
        ("Kijai/WanVideo_comfy", "Lightx2v/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors", "loras/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors"),
        ("Kijai/wav2vec2_safetensors", "wav2vec2-chinese-base_fp16.safetensors", "wav2vec2/wav2vec2-chinese-base_fp16.safetensors"),
    ],
    "h3": [
        ("Comfy-Org/MiniMax-H3", "diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors"),
        ("Comfy-Org/MiniMax-H3", "text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"),
        ("Comfy-Org/MiniMax-H3", "vae/minimax_h3_video_vae_fp16.safetensors"),
        ("Comfy-Org/MiniMax-H3", "vae/minimax_h3_audio_vae_fp32.safetensors"),
    ],
    "h3_ref2va": [
        ("Comfy-Org/MiniMax-H3", "diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors"),
        ("Comfy-Org/MiniMax-H3", "text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"),
        ("Comfy-Org/MiniMax-H3", "vae/minimax_h3_video_vae_fp16.safetensors"),
        ("Comfy-Org/MiniMax-H3", "vae/minimax_h3_audio_vae_fp32.safetensors"),
    ],
    # 高精旗舰档（A100 80G / H100 80G / G4 96G 推荐，内置实测验证的写实去油 + 动作连续性修复 + v5.14.0 FL2VA Turbo 8步 v1.2 LoRA）
    "h3_bf16": [
        ("Comfy-Org/MiniMax-H3", "diffusion_models/minimax_h3_fl2va_pruned_bf16.safetensors"),
        ("Comfy-Org/MiniMax-H3", "text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors"),
        ("Comfy-Org/MiniMax-H3", "vae/minimax_h3_video_vae_fp16.safetensors"),
        ("Comfy-Org/MiniMax-H3", "vae/minimax_h3_audio_vae_fp32.safetensors"),
        ("fal/MiniMax-H3-Realism-People-LoRA", "h3-realism-people-t2v-i2v-r2v.safetensors", "loras/h3-realism-people-t2v-i2v-r2v.safetensors"),
        ("JOKER141/MiniMax-H3-General-Motion-Continuity-Repair", "Motion_Repair_V2.safetensors", "loras/Motion_Repair_V2.safetensors"),
        ("lightx2v/Minimax-h3-Turbo", "minimax_h3_fl2v_turbo_8step_v1.2_768p_comfyui_bf16.safetensors", "loras/minimax_h3_fl2v_turbo_8step_v1.2_768p_comfyui_bf16.safetensors"),
    ],
    # 纯净官方原生 MiniMax-H3 Ref2VA BF16 四件套（零 LoRA、零加速补丁，v6.4.0 实测画质与表演最佳基线）
    "h3_ref2va_native_bf16": [
        ("Comfy-Org/MiniMax-H3", "diffusion_models/minimax_h3_ref2va_pruned_bf16.safetensors"),
        ("Comfy-Org/MiniMax-H3", "text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors"),
        ("Comfy-Org/MiniMax-H3", "vae/minimax_h3_video_vae_fp16.safetensors"),
        ("Comfy-Org/MiniMax-H3", "vae/minimax_h3_audio_vae_fp32.safetensors"),
    ],
    "h3_ref2va_bf16": [
        ("Comfy-Org/MiniMax-H3", "diffusion_models/minimax_h3_ref2va_pruned_bf16.safetensors"),
        ("Comfy-Org/MiniMax-H3", "text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors"),
        ("Comfy-Org/MiniMax-H3", "vae/minimax_h3_video_vae_fp16.safetensors"),
        ("Comfy-Org/MiniMax-H3", "vae/minimax_h3_audio_vae_fp32.safetensors"),
        ("fal/MiniMax-H3-Realism-People-LoRA", "h3-realism-people-t2v-i2v-r2v.safetensors", "loras/h3-realism-people-t2v-i2v-r2v.safetensors"),
        ("JOKER141/MiniMax-H3-General-Motion-Continuity-Repair", "Motion_Repair_V2.safetensors", "loras/Motion_Repair_V2.safetensors"),
    ],
    # 独立轻量写实增强包与 LightX2V Turbo 蒸馏包 / 官方 3D 潜空间放大器可选包（默认高精超分仍锁死 SeedVR2 7B FP16）
    "h3_realism_loras": [
        ("fal/MiniMax-H3-Realism-People-LoRA", "h3-realism-people-t2v-i2v-r2v.safetensors", "loras/h3-realism-people-t2v-i2v-r2v.safetensors"),
        ("JOKER141/MiniMax-H3-General-Motion-Continuity-Repair", "Motion_Repair_V2.safetensors", "loras/Motion_Repair_V2.safetensors"),
    ],
    "h3_turbo_loras": [
        ("lightx2v/Minimax-h3-Turbo", "minimax_h3_fl2v_turbo_8step_v1.2_768p_comfyui_bf16.safetensors", "loras/minimax_h3_fl2v_turbo_8step_v1.2_768p_comfyui_bf16.safetensors"),
        ("lightx2v/Minimax-h3-Turbo", "minimax_h3_fl2v_turbo_4step_v1.3_768p_comfyui_bf16.safetensors", "loras/minimax_h3_fl2v_turbo_4step_v1.3_768p_comfyui_bf16.safetensors"),
    ],
    "h3_latent_3d": [
        ("Comfy-Org/MiniMax-H3", "latent_upscale_models/minimax_h3_latent_upscaler_3d_v1_bf16.safetensors"),
    ],
    "h3_latent_2d": [
        ("LBH-123-AI/Minimax_h3_latent_Upscaler", "minimax_h3_latent_upscaler_2d_conv_v1/minimax_h3_latent_upscaler_2d_conv_v1_bf16.safetensors", "latent_upscale_models/minimax_h3_latent_upscaler_2d_conv_v1_bf16.safetensors"),
    ],
    # v5.13.0：本地零 API 原生配乐引擎 MiniMax-Music-3 (ComfyUI 0.50+ 内置节点 MiniMaxMusic3TextEncode)
    "minimax_music3": [
        ("Comfy-Org/MiniMax-Music-3", "diffusion_models/minimax_music3_dit_int8_convrot.safetensors"),
        ("Comfy-Org/MiniMax-Music-3", "text_encoders/minimax_music3_text_encoder_pruned_int8_convrot.safetensors"),
        ("Comfy-Org/MiniMax-Music-3", "vae/minimax_music3_dav.safetensors"),
    ],
    "flashvsr": [
        ("1038lab/FlashVSR", "FlashVSR1_1.safetensors", "FlashVSR/FlashVSR1_1.safetensors"),
        ("1038lab/FlashVSR", "Wan2.1_VAE.safetensors", "FlashVSR/Wan2.1_VAE.safetensors"),
        ("1038lab/FlashVSR", "LQ_proj_in.safetensors", "FlashVSR/LQ_proj_in.safetensors"),
        ("1038lab/FlashVSR", "TCDecoder.safetensors", "FlashVSR/TCDecoder.safetensors"),
        ("1038lab/FlashVSR", "Prompt.safetensors", "FlashVSR/Prompt.safetensors"),
    ],
    "seedvr2": [
        ("Comfy-Org/SeedVR2", "diffusion_models/seedvr2_7b_int8_convrot.safetensors"),
        ("Comfy-Org/SeedVR2", "vae/ema_vae_fp16.safetensors"),
    ],
    "seedvr2_fp16": [
        ("Comfy-Org/SeedVR2", "diffusion_models/seedvr2_7b_fp16.safetensors"),
        ("Comfy-Org/SeedVR2", "vae/ema_vae_fp16.safetensors"),
    ],
    "seedvr2_sharp_fp16": [
        ("Comfy-Org/SeedVR2", "diffusion_models/seedvr2_7b_sharp_fp16.safetensors"),
        ("Comfy-Org/SeedVR2", "vae/ema_vae_fp16.safetensors"),
    ],
    "wan22_i2v": [
        ("Comfy-Org/Wan_2.2_ComfyUI_Repackaged", "split_files/diffusion_models/wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors"),
        ("Comfy-Org/Wan_2.2_ComfyUI_Repackaged", "split_files/diffusion_models/wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors"),
        ("Comfy-Org/Wan_2.2_ComfyUI_Repackaged", "split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors"),
        ("Comfy-Org/Wan_2.2_ComfyUI_Repackaged", "split_files/vae/wan_2.1_vae.safetensors"),
    ],
    # 嘴部局部像素级口型重驱动（不碰头姿/背景，配合 OmniVoice / CosyVoice3 克隆声使用）
    "latentsync": [
        ("ByteDance/LatentSync-1.6", "latentsync_unet.pt", "latentsync/latentsync_unet.pt"),
        ("ByteDance/LatentSync-1.6", "whisper/tiny.pt", "latentsync/whisper/tiny.pt"),
    ],
    "musetalk": [
        ("TMElyralab/MuseTalk", "musetalkV15/unet.pth", "musetalk/musetalkV15/unet.pth"),
        ("TMElyralab/MuseTalk", "musetalkV15/musetalk.json", "musetalk/musetalkV15/musetalk.json"),
    ],
}


def resolve_bundle_items(model_keys: list[str]) -> list[tuple[str, str, str]]:
    """将模型套餐解析并去重为 [(repo, remote_rel, local_rel), ...]。"""
    seen: set[str] = set()
    resolved: list[tuple[str, str, str]] = []
    for k in model_keys:
        for entry in MODEL_BUNDLES.get(k, []):
            if len(entry) == 3:
                repo, remote_rel, local_rel = entry
            else:
                repo, remote_rel = entry[0], entry[1]
                local_rel = remote_rel[len("split_files/"):] if remote_rel.startswith("split_files/") else remote_rel
            if local_rel in seen:
                continue
            seen.add(local_rel)
            resolved.append((repo, remote_rel, local_rel))
    return resolved
