import sys, time
sys.path.insert(0, r"D:/dev/1229/filmkit")
from filmkit import graphs
from filmkit.comfy import ComfyClient

client = ComfyClient.discover(None)
print("已连", client.host)

vidp = r"D:/dev/1229/filmkit/films/malang/video/malang_shot03_gen.mp4"
audiop = r"D:/dev/1229/filmkit/films/malang/dialogue/d01.mp3"
v = client.upload(vidp); a = client.upload(audiop)
print("上传视频:", v["name"])
print("上传音频:", a["name"])

cfg = {"title": "malang", "width": 832, "height": 480, "length": 90, "fps": 24}
graph, trim = graphs.infinitetalk_lips_graph(cfg, v["name"], a["name"], 3002,
    "filmkit/malang_shot03_lips", 24, frames=90, motion_frame=9)
print(f"口型图 {len(graph)} 节点, trim={trim}")
pid = client.submit(graph)
print("已提交, prompt_id =", pid[:12], "...")
try:
    entry = client.wait(pid, timeout=3600, on_tick=lambda e: print(f"  {e:.0f}s…"))
    print("跑完了!")
    # 注意: VHS_VideoCombine 把产物归在 "gifs" 类别(不是 "videos"), 必须包含
    outs = client.outputs(entry, kinds=("gifs", "videos", "images"))
    print("产物:", [o.get("filename") for o in outs])
    if outs:
        dest = r"D:/dev/1229/filmkit/films/malang/malang_shot03_lips.mp4"
        client.download(outs[-1], dest)
        print("已下载 ->", dest)
except Exception as e:
    print("!!! 失败:", str(e)[:2000])
