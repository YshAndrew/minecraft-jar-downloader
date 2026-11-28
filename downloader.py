# -*- coding: utf-8 -*-
"""下载引擎：流式下载 + sha1 校验 + 可取消 + 断点续跑（AMD · Andrew Minecraft Downloader）

- 所有文件先写入 <目标>.part，校验通过后才原子替换，绝不留下半截文件；
- 已存在且大小正确的文件由上层（install.py）跳过，实现「断点续跑」；
- 回调 on_bytes(n) 在下载线程中调用，只做计数，不碰界面。
"""

import hashlib
import os
import time
import urllib.request

from manifest import USER_AGENT

CHUNK = 128 * 1024  # 每块 128 KB


class DownloadError(Exception):
    """下载 / 校验失败"""


class DownloadCancelled(DownloadError):
    """用户取消了下载"""


def sha1_of(path, bufsize=1024 * 1024):
    h = hashlib.sha1()
    with open(path, "rb") as fp:
        while True:
            block = fp.read(bufsize)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def verify_sha1(path, expected_sha1):
    """校验文件 sha1 是否与期望值一致（不区分大小写）。"""
    if not expected_sha1:
        return True
    return sha1_of(path).lower() == str(expected_sha1).lower()


def file_size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return -1


def stream_download(url, dest_path, expected_sha1=None, expected_size=None,
                    on_bytes=None, cancel=None, timeout=30):
    """下载单个 URL 到 dest_path。

    - 先写 dest_path + ".part"，sha1 校验通过后 os.replace 到目标；
    - on_bytes(本次读取字节数)：进度回调；
    - cancel：threading.Event，set 后尽快中断并清理临时文件。
    """
    dest_path = os.path.abspath(dest_path)
    parent = os.path.dirname(dest_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = dest_path + ".part"

    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    digest = hashlib.sha1()
    downloaded = 0
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            with open(tmp_path, "wb") as fp:
                while True:
                    if cancel is not None and cancel.is_set():
                        raise DownloadCancelled("已取消")
                    block = resp.read(CHUNK)
                    if not block:
                        break
                    fp.write(block)
                    digest.update(block)
                    downloaded += len(block)
                    if on_bytes is not None:
                        on_bytes(len(block))
    except DownloadCancelled:
        _silent_remove(tmp_path)
        raise
    except Exception as exc:  # noqa: BLE001 - 统一包装成 DownloadError
        _silent_remove(tmp_path)
        raise DownloadError("下载失败：%s" % exc) from exc

    if expected_sha1:
        actual = digest.hexdigest().lower()
        if actual != str(expected_sha1).lower():
            _silent_remove(tmp_path)
            raise DownloadError("sha1 校验失败（期望 %s，实际 %s）" % (expected_sha1, actual))
    if expected_size and downloaded != expected_size:
        _silent_remove(tmp_path)
        raise DownloadError("文件大小不符（期望 %s 字节，实际 %s 字节）" % (expected_size, downloaded))

    os.replace(tmp_path, dest_path)
    return dest_path


def _silent_remove(path):
    try:
        if os.path.isfile(path):
            os.remove(path)
    except OSError:
        pass


def download(url, dest_path, expected_sha1=None, expected_size=None, progress_cb=None):
    """兼容旧接口：单文件下载，progress_cb(downloaded, total, speed)。"""
    start = time.monotonic()
    state = {"done": 0}

    def on_bytes(n):
        state["done"] += n
        if progress_cb:
            elapsed = max(time.monotonic() - start, 1e-6)
            progress_cb(state["done"], expected_size, state["done"] / elapsed)

    return stream_download(url, dest_path, expected_sha1, expected_size, on_bytes=on_bytes)
