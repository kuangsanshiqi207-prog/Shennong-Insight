"""推理引擎：模型加载、线程池、并发限流、超时。

三条硬规则见《服务端架构设计-FastAPI.md》§3.1：

1. 推理不得写在事件循环里，必须经线程池；
2. 名额在任务**真正结束**时归还（Python 线程无法中断，504 之后仍在跑）；
3. 线程池大小与并发上限保持一致。
"""
from __future__ import annotations

import asyncio
import hashlib
import os
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import numpy as np

from app.core.config.recognition import (
    ONNX_INTER_OP_THREADS,
    STUB_CLASSES,
    STUB_DELAY_S,
    STUB_LOGIT,
)
from app.core.exceptions import RecognizeBusy, RecognizeTimeout


class ConcurrencyGuard:
    """信号量 + 线程池 + 排队/执行双超时。"""

    def __init__(self, max_workers: int, queue_wait_ms: int, timeout_s: float) -> None:
        self._max_workers = max_workers
        self._sem = asyncio.Semaphore(max_workers)
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="infer")
        self._queue_wait_s = queue_wait_ms / 1000.0
        self._timeout_s = timeout_s

    async def run(self, fn: Callable[..., Any], *args: Any) -> Any:
        # 排队超时：拿不到名额直接 429
        try:
            await asyncio.wait_for(self._sem.acquire(), timeout=self._queue_wait_s)
        except TimeoutError:
            raise RecognizeBusy() from None

        loop = asyncio.get_running_loop()
        future = loop.run_in_executor(self._pool, fn, *args)
        # 名额在任务真正结束（future 完成）时才归还，超时也不提前还
        future.add_done_callback(lambda _f: self._sem.release())
        shield = asyncio.shield(future)
        try:
            return await asyncio.wait_for(shield, timeout=self._timeout_s)
        except TimeoutError:
            raise RecognizeTimeout() from None

    @property
    def inflight(self) -> int:
        # Semaphore 内部计数 0 表示名额用尽；私有属性但语义稳定
        return self._max_workers - self._sem._value

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=False)


class InferenceEngine:
    """模型持有者：lifespan 加载一次，请求期只调用 infer()。"""

    def __init__(self, settings: Any) -> None:
        self.settings = settings
        self.model_version = "unloaded"
        self._session: Any = None
        self._guard: ConcurrencyGuard | None = None
        self._stub = False

    def load(self) -> None:
        """在 lifespan 中调用一次，绝不在请求里加载。"""
        path = self.settings.model_path
        if path and os.path.exists(path):
            import onnxruntime as ort  # 延迟导入：mock/CI 环境不装 onnxruntime

            opts = ort.SessionOptions()
            opts.intra_op_num_threads = self.settings.onnx_intra_threads
            opts.inter_op_num_threads = ONNX_INTER_OP_THREADS
            self._session = ort.InferenceSession(path, sess_options=opts)
            self.model_version = os.path.basename(path)
        else:
            self._stub = True
            self.model_version = "stub-0.1"
        self._guard = ConcurrencyGuard(
            max_workers=self.settings.max_concurrency,
            queue_wait_ms=self.settings.queue_wait_ms,
            timeout_s=self.settings.infer_timeout_s,
        )

    @property
    def ready(self) -> bool:
        """模型是否已就绪（/health/ready 使用）。"""
        return self._session is not None or self._stub

    @property
    def inflight(self) -> int:
        """当前在跑推理数。"""
        return self._guard.inflight if self._guard is not None else 0

    async def infer(self, tensor: Any) -> Any:
        """把张量交给并发守卫执行，返回模型输出（logits，shape (N, C)）。"""
        if self._guard is None:
            raise RuntimeError("InferenceEngine 未 load()，不能 infer()")
        if self._stub:
            return await self._guard.run(self._stub_infer, tensor)
        input_name = self._session.get_inputs()[0].name
        return await self._guard.run(self._run_onnx, tensor, input_name)

    def _run_onnx(self, tensor: Any, input_name: str) -> Any:
        output = self._session.run(None, {input_name: tensor})
        return output[0]

    def _stub_infer(self, tensor: Any) -> Any:
        """无模型时确定性伪推理：真实占用 CPU 数百毫秒，用于验证并发与超时。"""
        x = np.asarray(tensor, dtype=np.float32)
        n = x.shape[0]
        time.sleep(STUB_DELAY_S)
        digest = int(hashlib.md5(x.tobytes()).hexdigest(), 16)
        logits = np.zeros((n, STUB_CLASSES), dtype=np.float32)
        for i in range(n):
            logits[i, (digest + i) % STUB_CLASSES] = STUB_LOGIT
        return logits

    def close(self) -> None:
        """释放模型与线程池。"""
        if self._guard is not None:
            self._guard.shutdown()
        self._session = None
