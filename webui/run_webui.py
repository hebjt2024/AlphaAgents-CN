"""
AlphaAgents-CN Web UI 启动脚本

用法：
    python webui/run_webui.py              # 默认端口 8000
    python webui/run_webui.py --port 8080  # 指定端口
    python webui/run_webui.py --reload     # 开发模式（热重载）
"""

import argparse
import logging
import os
import shutil
import sys
from logging.handlers import RotatingFileHandler

# 确保项目根目录在 Python 路径中
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, project_root)

def _env_int(name: str, default: int) -> int:
    """读取非负整数环境变量；非法值回退默认（避免拼错配置导致启动崩溃）。"""
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(float(raw))
    except ValueError:
        return default
    return value if value >= 0 else default


#: 日志文件轮转阈值（可用环境变量覆盖）。
LOG_MAX_BYTES = _env_int("WEBUI_LOG_MAX_MB", 10) * 1024 * 1024
LOG_BACKUPS = _env_int("WEBUI_LOG_BACKUPS", 5)
#: 启动前磁盘告警阈值（MB）。低于该值时打印明确提示，避免"能启动但写不进库"。
MIN_FREE_MB = _env_int("WEBUI_MIN_FREE_MB", 200)


def free_disk_mb(path: str) -> float | None:
    """返回路径所在分区剩余空间（MB）；无法判断时返回 ``None``。"""
    try:
        return shutil.disk_usage(path).free / (1024 * 1024)
    except OSError:
        return None


def build_log_handlers(log_dir: str) -> list[logging.Handler]:
    """构建日志 handler：stdout + **轮转**文件。

    WHY 必须轮转：Docker 的 ``json-file`` max-size 只限制容器 stdout，
    管不到应用自己写的 ``logs/webui.log``。此前用 ``FileHandler``，该文件
    会随运行时间无限增长；部署在系统盘/小容量卷上时，最终会写满磁盘
    （表现为 ``OSError: [Errno 28] No space left on device``，连启动日志
    都刷不出去）。
    """
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    try:
        os.makedirs(log_dir, exist_ok=True)
        handlers.append(
            RotatingFileHandler(
                os.path.join(log_dir, "webui.log"),
                maxBytes=LOG_MAX_BYTES,
                backupCount=LOG_BACKUPS,
                encoding="utf-8",
            )
        )
    except OSError as exc:
        # 磁盘已满/目录不可写：退回只写 stdout，保证服务还能启动（至少可排查）。
        print(
            f"[启动警告] 无法写入 {log_dir}/webui.log（{exc}），"
            "本次仅输出到标准输出。请清理磁盘或调整 WEBUI_LOG_MAX_MB。",
            file=sys.stderr,
        )
    return handlers


def prepare_runtime() -> None:
    """启动前检查磁盘并配置**带轮转**的日志。"""
    _free_mb = free_disk_mb(project_root)
    if _free_mb is not None and _free_mb < MIN_FREE_MB:
        print(
            f"[启动前检查] 磁盘剩余空间仅 {_free_mb:.0f} MB（阈值 {MIN_FREE_MB} MB）。\n"
            "  继续启动可能导致 SQLite 写入失败 / 日志写入报 Errno 28。\n"
            "  建议先执行：docker system df && docker system prune -af\n"
            "            du -sh ./data ./logs ./eval_results\n"
            "  可用 WEBUI_MIN_FREE_MB 调整阈值。",
            file=sys.stderr,
        )
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        handlers=build_log_handlers(os.path.join(project_root, "logs")),
    )


if __name__ == "__main__":
    prepare_runtime()
    parser = argparse.ArgumentParser(description="AlphaAgents-CN Web UI")
    parser.add_argument("--port", type=int, default=8000, help="服务端口（默认 8000）")
    parser.add_argument(
        "--host",
        type=str,
        default=os.getenv("WEBUI_HOST") or "127.0.0.1",
        help="绑定地址（默认 127.0.0.1；需要局域网访问时显式设为 0.0.0.0）",
    )
    parser.add_argument("--reload", action="store_true", help="开发模式热重载")
    args = parser.parse_args()
    # 让启动告警看到真实绑定地址，而不是 .env 里写的值。
    os.environ["WEBUI_HOST"] = str(args.host)
    os.environ["WEBUI_PORT"] = str(args.port)

    import uvicorn

    print("=" * 58)
    print("  AlphaAgents-CN - A 股多智能体投研系统")
    print("=" * 58)
    print("  Web UI 服务启动中...")
    print(f"  地址: http://{args.host}:{args.port}")
    print(f"  模式: {'开发模式（热重载）' if args.reload else '生产模式'}")
    print("  停止: Ctrl+C")
    print("=" * 58)

    uvicorn.run(
        "webui.backend.server:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level="info",
    )
