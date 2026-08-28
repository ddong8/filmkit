"""放到 ComfyUI 的 custom_nodes/ 下即可生效(删掉本文件即还原)。

修复:PyAV 18.0.0 自带的 libx264 多线程编码 1890x1080 会 access violation,
整个 ComfyUI 进程段错误(exit 139)。已用独立复现器确认:同尺寸单线程 5/5 通过,
多线程第一帧就崩;1344x768 多线程则正常 —— 是 x264 的线程竞态,与模型/显存无关。

强制 h264 编码器单线程。代价:1890x1080 / 124 帧约 38s(多线程约 10s)。
删掉本文件即还原。
"""
import logging

try:
    import av
    from av.container import OutputContainer

    _orig_add_stream = OutputContainer.add_stream

    def _add_stream_single_thread(self, codec_name=None, *args, **kwargs):
        stream = _orig_add_stream(self, codec_name, *args, **kwargs)
        try:
            if getattr(stream, "type", None) == "video" and "264" in str(codec_name):
                stream.thread_count = 1
                stream.thread_type = "NONE"
        except Exception:
            logging.exception("[x264-fix] 设置单线程失败,忽略")
        return stream

    OutputContainer.add_stream = _add_stream_single_thread
    logging.info("[x264-fix] libx264 已强制单线程 (PyAV %s)", av.__version__)
except Exception:
    logging.exception("[x264-fix] 补丁未生效")

NODE_CLASS_MAPPINGS = {}
