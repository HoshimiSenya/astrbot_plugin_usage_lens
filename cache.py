"""图片缓存：内容没有变化时复用上一次渲染好的图片，省掉重复渲染的开销。

缓存以「内容指纹」为文件名。指纹由事实数据、渲染参数和样式版本共同决定，
任何一项变化都会得到新的指纹，因此不会出现「内容变了却还发旧图」的情况。

指纹算的是 insight 推导出来的事实，不是原始响应：Magpie 返回的 JSON 里
可能夹着每次都会变的读取时刻，直接拿原文当指纹会让缓存完全不命中。
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

from .insight import QuotaFacts, UsageFacts

FILE_SUFFIX = ".png"

# 改了排版或配色就把它加一，旧缓存自然失效，不用手动清目录。
STYLE_VERSION = 1


class ImageCache:
    """按内容指纹存取 PNG 图片的本地缓存。"""

    def __init__(
        self,
        cache_dir: Path | str,
        *,
        enabled: bool = True,
        max_bytes: int = 32 * 1024 * 1024,
        ttl_hours: float = 168.0,
    ) -> None:
        self.cache_dir = Path(cache_dir)
        self.enabled = enabled
        self.max_bytes = max(0, int(max_bytes))
        self.ttl_seconds = max(0.0, float(ttl_hours) * 3600.0)

    # ────────────────────────── 指纹 ──────────────────────────

    def fingerprint(self, kind: str, facts: UsageFacts | QuotaFacts, *, options: Any = None) -> str:
        """计算当前内容对应的指纹。

        Args:
            kind: 图片种类（usage / trend / quotas），不同种类不能互相命中。
            facts: 这次要渲染的事实。
            options: 参与指纹的渲染开关（例如超采样倍数）。

        Returns:
            十六进制指纹字符串，可直接当文件名使用。
        """

        payload = {
            "style": STYLE_VERSION,
            "kind": kind,
            "facts": _normalize(facts),
            "options": _normalize(options),
        }
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:40]

    def path_for(self, fingerprint: str) -> Path:
        """指纹对应的缓存文件路径。"""

        return self.cache_dir / f"{fingerprint}{FILE_SUFFIX}"

    # ────────────────────────── 读写 ──────────────────────────

    def lookup(self, fingerprint: str) -> Path | None:
        """命中缓存时返回图片路径，否则返回 None。"""

        if not self.enabled:
            return None
        path = self.path_for(fingerprint)
        try:
            if not path.is_file():
                return None
            if path.stat().st_size <= 0:
                path.unlink(missing_ok=True)
                return None
            if self.ttl_seconds > 0:
                age = time.time() - path.stat().st_mtime
                if age > self.ttl_seconds:
                    path.unlink(missing_ok=True)
                    return None
            # 只刷新访问时间，绝不动修改时间：命中缓存不应该看起来像「又写了一次文件」。
            try:
                stat = path.stat()
                os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            except OSError:
                pass
            return path
        except OSError:
            return None

    def store(self, fingerprint: str, png: bytes) -> Path | None:
        """写入缓存，返回落盘路径；失败时返回 None（不影响正常出图）。"""

        if not self.enabled or not png:
            return None
        path = self.path_for(fingerprint)
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(
                dir=str(self.cache_dir), prefix=".tmp-", suffix=FILE_SUFFIX
            )
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(png)
                os.replace(tmp_name, path)
            except BaseException:
                Path(tmp_name).unlink(missing_ok=True)
                raise
            self.prune()
            return path
        except OSError:
            return None

    # ────────────────────────── 清理 ──────────────────────────

    def prune(self) -> int:
        """按有效期与容量上限清理旧图片，返回删除的文件数。"""

        if not self.enabled:
            return 0
        try:
            files = [p for p in self.cache_dir.glob(f"*{FILE_SUFFIX}") if p.is_file()]
        except OSError:
            return 0

        removed = 0
        now = time.time()
        kept: list[tuple[float, int, Path]] = []
        for path in files:
            try:
                stat = path.stat()
            except OSError:
                continue
            if self.ttl_seconds > 0 and now - stat.st_mtime > self.ttl_seconds:
                try:
                    path.unlink()
                    removed += 1
                except OSError:
                    pass
                continue
            kept.append((stat.st_mtime, stat.st_size, path))

        if self.max_bytes <= 0:
            return removed

        total = sum(size for _mtime, size, _path in kept)
        if total <= self.max_bytes:
            return removed
        for _mtime, size, path in sorted(kept, key=lambda item: item[0]):
            if total <= self.max_bytes:
                break
            try:
                path.unlink()
                total -= size
                removed += 1
            except OSError:
                continue
        return removed


def _normalize(value: Any) -> Any:
    """把 dataclass/dict 转成可稳定序列化的结构。"""

    from dataclasses import asdict, is_dataclass
    from decimal import Decimal

    if is_dataclass(value) and not isinstance(value, type):
        return _normalize(asdict(value))
    if isinstance(value, dict):
        return {str(k): _normalize(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_normalize(v) for v in value]
    if isinstance(value, Decimal):
        # 用字符串比较，避免 0.1 + 0.2 这类浮点表示差异让指纹抖动。
        return format(value.normalize(), "f")
    return value
