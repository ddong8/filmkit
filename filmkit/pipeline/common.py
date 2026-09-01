"""filmkit pipeline 公共:日志 + 常量。
"""
import time


def log(message):
    print(time.strftime("%H:%M:%S"), message, flush=True)



MIN_BYTES = 20_000
