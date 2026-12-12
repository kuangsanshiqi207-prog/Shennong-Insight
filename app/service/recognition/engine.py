"""推理引擎：模型加载、线程池、并发限流、超时。

对应 Spring 的 `@Component RecognitionEngine`，类比 JdbcTemplate 那种"持有资源"的组件。
三条硬规则见《服务端架构设计-FastAPI.md》§3.1：

1. 推理不得写在事件循环里，必须经线程池；
2. 名额在任务**真正结束**时归还（Python 线程无法中断，504 之后仍在跑）；
3. 线程池大小与并发上限保持一致。
"""
from __future__ import annotations

from typing import Any, Callable


class ConcurrencyGuard:
    """信号量 + 线程池 + 排队/执行双超时。"""

    def __init__(self, max_workers: int, queue_wait_ms: int, timeout_s: float) -> None:
        """保存参数并初始化 Semaphore / ThreadPoolExecutor。

        TODO: 构造 asyncio.Semaphore(max_workers) 与 ThreadPoolExecutor(max_workers)。
        """
        raise NotImplementedError

    async def run(self, fn: Callable[..., Any], *args: Any) -> Any:
        """在线程池里执行 fn(*args)。

        实现要点：
        - 抢名额：wait_for(sem.acquire(), queue_wait_ms/1000)，超时抛 RecognitionBusy（→429）
        - 执行：run_in_executor，用 asyncio.shield 包住，避免超时把线程"取消"
        - 超时：wait_for(shield(future), timeout_s)，超时抛 RecognitionTimeout（→504）
        - 归还：future.add_done_callback(release)，**不要**在 finally 里提前还

        TODO: 按上述要点实现。
        """
        raise NotImplementedError

    def shutdown(self) -> None:
        """关闭线程池。TODO"""
        raise NotImplementedError


class InferenceEngine:
    """模型持有者：lifespan 加载一次，请求期只调用 infer()。"""

    def __init__(self, settings: Any) -> None:
        self.settings = settings
        self.model_version = "unloaded"
        self._session: Any = None
        self._guard: ConcurrencyGuard | None = None

    def load(self) -> None:
        """在 lifespan 中调用一次，绝不在请求里加载。

        实现要点：
        - 有 SN_MODEL_PATH 且文件存在：onnxruntime.InferenceSession(
              sess_options 设置 intra_op_num_threads = settings.onnx_intra_threads,
              inter_op_num_threads = 1)
        - 否则退化为桩实现：按图片内容确定性生成概率，并真实占用 CPU 数百毫秒，
          用于在无模型环境下验证并发与超时

        TODO: 实现加载；成功后写 model_version（取文件名或 "stub-x.y"）。
        """
        raise NotImplementedError

    @property
    def ready(self) -> bool:
        """模型是否已就绪（/health/ready 使用）。"""
        return self._session is not None

    @property
    def inflight(self) -> int:
        """当前在跑推理数。TODO: 从 guard 读取。"""
        return 0

    async def infer(self, tensor: Any) -> Any:
        """把张量交给并发守卫执行，返回模型输出（概率/ logits）。"""
        raise NotImplementedError

    def close(self) -> None:
        """释放模型与线程池。"""
        if self._guard is not None:
            self._guard.shutdown()
        self._session = None
