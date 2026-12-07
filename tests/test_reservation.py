"""保留配额与借槽调度的标准库 unittest 入口。

项目约定的有界流程检查仍是 ``python3 -m examples.walk`` 与
``python3 -m examples.reservation_walk``（后者含真实 HTTP 与交接包）；
本模块把其中的纯复演断言接入 unittest 发现，方便 ``python3 -m unittest
discover -s tests`` 或 IDE 测试运行器使用。
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples import reservation_walk as rw  # noqa: E402


class ReservationSemanticsTests(unittest.TestCase):
    def test_same_tick_triple_and_priority_refill(self):
        rw.verify_triple()

    def test_short_task_borrows_and_risky_tasks_denied(self):
        rw.verify_borrow_cases()

    def test_reserve_quota_capped_by_current_capacity(self):
        rw.verify_quota_capping()

    def test_protected_spills_to_idle_common_capacity(self):
        rw.verify_protected_common_spill()

    def test_protection_config_validation(self):
        rw.verify_validation()

    def test_unprotected_legacy_fifo_unchanged(self):
        rw.verify_legacy()


if __name__ == '__main__':
    unittest.main(verbosity=2)
