#!/usr/bin/env python3
# 配置驱动的一键出片:make_film.py <config.yaml>
#  流程: [每镜] H3 生成 -> SeedVR2 超分  ->  拼接 + BGM + 烧字幕 -> 成片
#  可断点续跑(产物已存则跳过);单镜失败不影响其它。
import sys, os, json, time, glob, subprocess, urllib.request
try:
    import yaml
except ImportError:
    print("需要 pyyaml"); sys.exit(1)

HOST='http://127.0.0.1:8188'
PY='/home/top/expand/anaconda3/envs/comfyui/bin/python'
SEEDVR2_ND='/data2/comfyui/ComfyUI/custom_nodes/ComfyUI-SeedVR2_VideoUpscaler'
SEEDVR2_DIR='/data2/comfyui/models/SEEDVR2'
FONTS='/usr/share/fonts/opentype/noto'

# 友好名 -> 实际权重文件
DIFFUSION={'pruned_int8':'minimax_h3_fl2va_pruned_int8_convrot.safetensors',
           'int8':'minimax_h3_fl2va_int8_convrot.safetensors'}
ENCODER={'int8':'qwen3vl_32b_minimax_h3_int8_convrot.safetensors',
         'nvfp4':'qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors'}
UPSCALE={'7b_fp8':'seedvr2_ema_7b_fp8_e4m3fn_mixed_block35_fp16.safetensors',
         '3b_fp16':'seedvr2_ema_3b_fp16.safetensors'}
VVAE='minimax_h3_video_vae_fp16.safetensors'; AVAE='minimax_h3_audio_vae_fp32.safetensors'

def log(m): print(time.strftime('%H:%M:%S'), m, flush=True)

def snap_len(n):   # H3 帧数须落在 17k+5 网格(124=17*7+5)
    k=round((n-5)/17); return max(5, 5+k*17)

def h3_prompt(text, seed, prefix, cfg, length):
    return {
      "1":{"class_type":"UNETLoader","inputs":{"unet_name":DIFFUSION[cfg['diffusion']],"weight_dtype":"default"}},
      "2":{"class_type":"CLIPLoader","inputs":{"clip_name":ENCODER[cfg['encoder']],"type":"minimax","device":"default"}},
      "3":{"class_type":"VAELoader","inputs":{"vae_name":VVAE}},
      "4":{"class_type":"VAELoader","inputs":{"vae_name":AVAE}},
      "5":{"class_type":"MiniMaxH3ImageToVideo","inputs":{"clip":["2",0],"vae":["3",0],"prompt":text,
            "width":cfg['width'],"height":cfg['height'],"length":length}},
      "6":{"class_type":"RandomNoise","inputs":{"noise_seed":seed}},
      "7":{"class_type":"KSamplerSelect","inputs":{"sampler_name":cfg.get('sampler','res_multistep')}},
      "8":{"class_type":"BasicScheduler","inputs":{"model":["1",0],"scheduler":cfg.get('scheduler','simple'),"steps":cfg['steps'],"denoise":1.0}},
      "9":{"class_type":"BasicGuider","inputs":{"model":["1",0],"conditioning":["5",0]}},
      "10":{"class_type":"SamplerCustomAdvanced","inputs":{"noise":["6",0],"guider":["9",0],"sampler":["7",0],"sigmas":["8",0],"latent_image":["5",1]}},
      "11":{"class_type":"VAEDecode","inputs":{"samples":["10",0],"vae":["3",0]}},
      "12":{"class_type":"VAEDecodeAudio","inputs":{"samples":["10",0],"vae":["4",0]}},
      "13":{"class_type":"CreateVideo","inputs":{"images":["11",0],"fps":cfg['fps'],"audio":["12",0],"bit_depth":8}},
      "14":{"class_type":"SaveVideo","inputs":{"video":["13",0],"filename_prefix":prefix,"format":"auto","codec":"h264"}},
    }

def submit(p):
    data=json.dumps({"prompt":p,"client_id":"makefilm"}).encode()
    r=urllib.request.urlopen(urllib.request.Request(HOST+"/prompt",data=data,headers={"Content-Type":"application/json"}))
    return json.load(r)["prompt_id"]

def wait(pid,timeout=2400):
    t0=time.time()
    while time.time()-t0<timeout:
        try: h=json.load(urllib.request.urlopen(HOST+"/history/"+pid))
        except Exception: h={}
        if pid in h:
            st=h[pid].get("status",{})
            if st.get("completed"): return True
            if st.get("status_str")=="error": return False
        time.sleep(6)
    return False

def srt_ts(sec):
    ms=int(round(sec*1000)); h=ms//3600000; ms%=3600000; m=ms//60000; ms%=60000; s=ms//1000; ms%=1000
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

def run(ff, cfg, W):
    shots=cfg['shots']; style=cfg.get('style','')
    genp=lambda i: f"{W}/video/{cfg['title']}_shot{i:02d}"
    upf=lambda i: f"{W}/up/{cfg['title']}_shot{i:02d}_up.mp4"
    os.makedirs(f"{W}/video",exist_ok=True); os.makedirs(f"{W}/up",exist_ok=True)
    # 每镜可单独设 length(不写则用全局);snap 到 17k+5 网格。durs=各镜时长,starts=累计起点
    lengths=[snap_len(s.get('length', cfg['length'])) for s in shots]
    durs=[L/cfg['fps'] for L in lengths]
    starts=[sum(durs[:i]) for i in range(len(durs))]
    # 每镜: 生成 + 超分
    for i,shot in enumerate(shots,1):
        if os.path.exists(upf(i)) and os.path.getsize(upf(i))>500000:
            log(f"shot{i:02d}: 已有超分,跳过"); continue
        g=sorted(glob.glob(genp(i)+"_*.mp4"))
        if not g:
            log(f"shot{i:02d}: 生成中...")
            pid=submit(h3_prompt(style+shot['prompt'], shot.get('seed',1000+i), f"{cfg['title']}_shot{i:02d}", cfg, lengths[i-1]))
            # SaveVideo 存到 ComfyUI output 根;移动到 W/video
            if not wait(pid): log(f"shot{i:02d}: 生成失败"); continue
            src=sorted(glob.glob(f"/data2/comfyui/output/{cfg['title']}_shot{i:02d}_*.mp4"))
            if src: os.replace(src[-1], genp(i)+"_gen.mp4")
            g=sorted(glob.glob(genp(i)+"_*.mp4"))
        gen=g[-1]; log(f"shot{i:02d}: 超分中...")
        cmd=(f'cd {SEEDVR2_ND}; CUDA_DEVICE_ORDER=PCI_BUS_ID CUDA_VISIBLE_DEVICES={cfg.get("upscale_gpu",0)} {PY} inference_cli.py "{gen}" '
             f'--dit_model {UPSCALE[cfg["upscale_model"]]} --model_dir {SEEDVR2_DIR} --resolution {cfg["upscale_res"]} '
             f'--batch_size 8 --blocks_to_swap 0 --vae_encode_tiled --vae_decode_tiled --output_format mp4 --output "{upf(i)}"')
        subprocess.run(['bash','-c',cmd],capture_output=True,text=True)
        if os.path.exists(upf(i)) and os.path.getsize(upf(i))>500000:   # SeedVR2 输出 mp4v -> 转 h264 让中间片也能播
            t=upf(i)+".h264.mp4"
            subprocess.run(['bash','-c',f'{ff} -y -i "{upf(i)}" -c:v libx264 -crf 18 -preset veryfast -pix_fmt yuv420p -movflags +faststart "{t}"'],capture_output=True)
            if os.path.exists(t) and os.path.getsize(t)>100000: os.replace(t, upf(i))
        log(f"shot{i:02d}: 超分{'完成' if os.path.exists(upf(i)) else '失败'}")
    # 字幕 SRT
    srt=f"{W}/{cfg['title']}.srt"
    with open(srt,'w') as f:
        for i,shot in enumerate(shots,1):
            if not shot.get('subtitle'): continue
            f.write(f"{i}\n{srt_ts(starts[i-1]+0.1)} --> {srt_ts(starts[i-1]+durs[i-1]-0.1)}\n{shot['subtitle']}\n\n")
    # 拼接 + BGM + 烧字幕
    ups=[upf(i) for i in range(1,len(shots)+1) if os.path.exists(upf(i))]
    if not ups: log("无可拼接片段"); return
    lst=f"{W}/_list.txt"; open(lst,'w').write("".join(f"file '{u}'\n" for u in ups))
    tmp=f"{W}/_cat.mp4"
    subprocess.run(['bash','-c',f'{ff} -y -f concat -safe 0 -i {lst} -an -c:v copy {tmp}'],capture_output=True)
    out=f"{W}/{cfg['title']}_final.mp4"
    vf=(f"subtitles={srt}:fontsdir={FONTS}:force_style='{cfg.get('subtitle_style','FontName=Noto Sans CJK SC,FontSize=24,PrimaryColour=&H00FFFFFF,OutlineColour=&HDD000000,BorderStyle=1,Outline=2,Shadow=1,Alignment=2,MarginV=45')}'")
    total=sum(durs[i-1] for i in range(1,len(shots)+1) if os.path.exists(upf(i))); fo=max(0,total-2.5)
    bgm=cfg.get('bgm')
    if bgm and os.path.exists(bgm):
        cmd=[ff,'-y','-i',tmp,'-i',bgm,'-map','0:v','-map','1:a','-vf',vf,'-c:v','libx264','-crf','18','-preset','medium','-pix_fmt','yuv420p','-c:a','aac','-b:a','192k','-shortest','-af',f'afade=t=out:st={fo}:d=2.5','-movflags','+faststart',out]
    else:
        cmd=[ff,'-y','-i',tmp,'-vf',vf,'-c:v','libx264','-crf','18','-preset','medium','-pix_fmt','yuv420p','-movflags','+faststart','-an',out]
    subprocess.run(cmd,capture_output=True)
    for p in (lst,tmp):
        try: os.remove(p)
        except: pass
    ok=os.path.exists(out)
    log(f"{'✅ 成片' if ok else '❌ 拼接失败'} -> {out}" + (f" ({os.path.getsize(out)//1024//1024}M)" if ok else ""))

if __name__=="__main__":
    if len(sys.argv)<2: print("用法: make_film.py <config.yaml>"); sys.exit(1)
    cfg=yaml.safe_load(open(sys.argv[1]))
    ff='/usr/local/bin/ffmpeg'
    W=cfg.get('workdir', f"/data2/comfyui/output/films/{cfg['title']}")
    os.makedirs(W,exist_ok=True)
    log(f"=== 开始出片: {cfg['title']} ({len(cfg['shots'])} 镜) ===")
    run(ff,cfg,W)
    log("=== 完成 ===")
