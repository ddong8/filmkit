"""filmkit/serve:出片队列(多任务、多 ComfyUI 实例并发、Web 面板)。

设计原则:**不碰已调好的出片链路**。队列把整条 make_film.py 当 worker 子进程跑,
上面架调度/持久化/Web,所以出片逻辑本身的任何改动都自动被队列继承。

分工:
- store.py      SQLite 任务库(状态机、重启回收),纯 Python 可单测
- worker.py     子进程执行器(逐行日志、取消)
- scheduler.py  并发调度(同一实例最多 1 个任务并行 + 全局上限),纯逻辑可单测
- server.py     Web 面板(http.server + SSE,全标准库)
"""
__version__ = "1.0"

# 队列库 + 任务日志统一放这个隐藏目录(不入库),一个目录管起来方便清理/备份
SERVE_BASE = ".filmkit_serve"
