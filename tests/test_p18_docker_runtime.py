"""P18：容器运行期磁盘防护（日志轮转 / 调试产物清理 / 启动前检查）。

背景
----
线上曾出现 ``OSError: [Errno 28] No space left on device``：Docker 的
``json-file`` 轮转只覆盖容器 stdout，管不到应用自己写的 ``logs/webui.log``；
同时每次分析还会在 ``eval_results/`` 下留一份完整状态 JSON。两者都不清理，
长期运行最终会写满磁盘。

这里对三件事做回归保护：
1. 应用日志必须使用**轮转** handler，且在磁盘不可写时退回 stdout；
2. 完整状态日志按数量保留（默认最近 50 份）；
3. 启动前能拿到剩余磁盘空间，用于提前告警。
"""

from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from webui import run_webui


class LogHandlerTests(unittest.TestCase):
    def test_file_handler_is_rotating(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(
                os.environ,
                {"WEBUI_LOG_MAX_MB": "2", "WEBUI_LOG_BACKUPS": "3"},
            ):
                # 配置常量在导入时读取，直接构造 handler 验证参数
                from logging.handlers import RotatingFileHandler

                handlers = run_webui.build_log_handlers(tmp)
            rotating = [
                h for h in handlers if isinstance(h, RotatingFileHandler)
            ]
            self.assertTrue(rotating, "必须使用轮转文件 handler")
            self.assertEqual(rotating[0].maxBytes, run_webui.LOG_MAX_BYTES)
            self.assertEqual(rotating[0].backupCount, run_webui.LOG_BACKUPS)
            self.assertGreater(rotating[0].maxBytes, 0)
            for handler in handlers:
                handler.close()

    def test_unwritable_log_dir_falls_back_to_stdout(self):
        with tempfile.TemporaryDirectory() as tmp:
            blocker = Path(tmp) / "not_a_dir"
            blocker.write_text("x", encoding="utf-8")
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                handlers = run_webui.build_log_handlers(str(blocker))
            from logging.handlers import RotatingFileHandler

            self.assertFalse(
                any(isinstance(h, RotatingFileHandler) for h in handlers),
                "目录不可写时不应创建文件 handler",
            )
            self.assertTrue(handlers, "至少保留 stdout handler")
            self.assertIn("无法写入", stderr.getvalue())
            for handler in handlers:
                handler.close()

    def test_free_disk_mb_returns_number(self):
        value = run_webui.free_disk_mb(str(Path.cwd()))
        self.assertIsNotNone(value)
        self.assertGreater(value, 0)


class FullStateLogRetentionTests(unittest.TestCase):
    def test_keeps_only_latest_files(self):
        from tradingagents.graph.trading_graph import prune_full_state_logs

        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            for index in range(12):
                path = directory / f"full_states_log_2026-01-{index + 1:02d}.json"
                path.write_text("{}", encoding="utf-8")
                # 让修改时间与序号一致，便于断言"保留最新"
                os.utime(path, (index, index))
            removed = prune_full_state_logs(directory, keep=5)
            remaining = sorted(p.name for p in directory.glob("full_states_log_*.json"))
            self.assertEqual(removed, 7)
            self.assertEqual(len(remaining), 5)
            self.assertIn("full_states_log_2026-01-12.json", remaining)
            self.assertNotIn("full_states_log_2026-01-01.json", remaining)

    def test_keep_zero_does_nothing(self):
        from tradingagents.graph.trading_graph import prune_full_state_logs

        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "full_states_log_x.json").write_text("{}", encoding="utf-8")
            self.assertEqual(prune_full_state_logs(directory, keep=0), 0)
            self.assertEqual(len(list(directory.glob("*.json"))), 1)


if __name__ == "__main__":
    unittest.main()
