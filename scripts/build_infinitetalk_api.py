#!/usr/bin/env python3
"""从 Kijai WanVideoWrapper 官方 V2V InfiniteTalk example workflow
构造 ComfyUI /prompt API 图。模型名替换为本机已下载的 fp8_scaled_KJ 文件。

用法: python build_infinitetalk_api.py [输出json路径]
输出: 每个节点的 class_type + inputs(连线 + widget 值)。
说明: widget 值按 example 的 widgets_values 顺序映射到非连线槽位;
      重启 ComfyUI 后请用 /object_info 校验一次(尤其 VHS 节点可能有隐藏槽偏移)。
"""
import json
import sys

EXAMPLE = (r"C:/Users/Admin/AppData/Local/Comfy-Desktop/ComfyUI-Installs/ComfyUI/ComfyUI"
           r"/custom_nodes/ComfyUI-WanVideoWrapper/example_workflows"
           r"/wanvideo_2_1_14B_V2V_InfiniteTalk_example_02.json")
OUT = sys.argv[1] if len(sys.argv) > 1 else r"D:/dev/1229/filmkit/scripts/infinitetalk_v2v_api.json"

# 模型文件名替换: example 用 GGUF Q8, 本机下的是 fp8_e4m3fn_scaled_KJ (Kijai 同款两个量化)
REPLACE = {
    "WanVideo\\InfiniteTalk\\InfiniteTalk\\Wan2_1-InfiniteTalk_Single_Q8.gguf":
        "Wan2_1-InfiniteTalk-Single_fp8_e4m3fn_scaled_KJ.safetensors",
    "WanVideo\\wan2.1-i2v-14b-480p-Q8_0.gguf":
        "Wan2_1-I2V-14B-480P_fp8_e4m3fn_scaled_KJ.safetensors",
    "wanvideo\\Wan2_1_VAE_bf16.safetensors": "Wan2_1_VAE_bf16.safetensors",
    "WanVideo\\Lightx2v\\lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors":
        "lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors",
    "MelBandRoFormer\\MelBandRoformer_fp16.safetensors": "MelBandRoformer_fp16.safetensors",
    "wav2vec2-chinese-base_fp16.safetensors": "wav2vec2-chinese-base_fp16.safetensors",
    "clip_vision_h.safetensors": "clip_vision_h.safetensors",
    "umt5-xxl-enc-bf16.safetensors": "umt5-xxl-enc-bf16.safetensors",
}


def repl(v):
    if isinstance(v, str):
        key = v
        for k in (key, key.replace("\\", "/")):
            if k in REPLACE:
                return REPLACE[k]
    return v


def main():
    w = json.load(open(EXAMPLE, encoding="utf-8"))
    links = {l[0]: (l[1], l[2]) for l in w["links"]}
    api = {}
    for n in w["nodes"]:
        if n.get("type") == "Note":
            continue
        nid = str(n["id"])
        inputs = {}
        # 连线槽
        for i in n.get("inputs", []):
            if i.get("link") is not None:
                frm, slot = links[i["link"]]
                inputs[i["name"]] = [str(frm), slot]
        # 参数槽(非连线), widgets_values 按此顺序一一对应
        param_slots = [i for i in n.get("inputs", []) if i.get("link") is None]
        wv = [repl(x) for x in (n.get("widgets_values") or [])]
        for k, i in enumerate(param_slots):
            if k < len(wv):
                inputs[i["name"]] = wv[k]
        api[nid] = {"class_type": n["type"], "inputs": inputs}
    json.dump(api, open(OUT, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print(f"已生成 API 图: {OUT}  (节点数 {len(api)})")
    for nid, v in api.items():
        print(f"  [{nid}] {v['class_type']}")


if __name__ == "__main__":
    main()
