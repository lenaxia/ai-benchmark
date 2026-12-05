from aibench.bench.workloads.base import RequestRecord, Workload
from aibench.bench.workloads.cache import CacheWorkload
from aibench.bench.workloads.decode import DecodeAtContextWorkload
from aibench.bench.workloads.decode_zh import DecodeZhAtContextWorkload
from aibench.bench.workloads.prefill import PrefillWorkload

__all__ = [
    "Workload",
    "RequestRecord",
    "DecodeAtContextWorkload",
    "DecodeZhAtContextWorkload",
    "PrefillWorkload",
    "CacheWorkload",
]
