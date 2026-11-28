# -*- coding: utf-8 -*-
"""PCL 数据目录探测与目录结构（AMD · Andrew Minecraft Downloader）

PCL2 的「文件目录」就是 .minecraft。两种常见形态：

1. 默认版：%APPDATA%\\.minecraft（PCL 自身安装目录无关）；
2. 便携版：PCL2/PCL.exe 旁边的 .minecraft（该目录里有 PCL.ini，PCL 会优先使用它）。

本模块负责把它们找出来，并给出与 PCL / 官方启动器一致的目录布局。
"""

import os
import string
import sys

LAUNCHER_PREFIXES = ("plain craft launcher", "pcl")
LAUNCHER_SUFFIX = ".exe"

# 扫描时直接跳过的目录，避免拖慢速度
BLOCK_DIRS = {
    "windows", "windows.old", "program files", "program files (x86)", "programdata",
    "$recycle.bin", "system volume information", "recovery", "perflogs", "msocache",
    "config.msi", "node_modules", ".git", ".svn", "appdata", "temp", "tmp",
    "intel", "amd", "nvidia", "drivers", "dllfiles", "windowsapps",
}


def default_mc_dir():
    """PCL 默认使用的 %APPDATA%\\.minecraft。"""
    base = os.environ.get("APPDATA")
    if not base:
        base = os.path.expanduser(r"~\AppData\Roaming")
    return os.path.join(base, ".minecraft")


def versions_dir(mc_dir):
    return os.path.join(mc_dir, "versions")


def version_dir(mc_dir, version_id):
    return os.path.join(versions_dir(mc_dir), version_id)


def version_json_path(mc_dir, version_id):
    return os.path.join(version_dir(mc_dir, version_id), version_id + ".json")


def version_jar_path(mc_dir, version_id):
    return os.path.join(version_dir(mc_dir, version_id), version_id + ".jar")


def libraries_dir(mc_dir):
    return os.path.join(mc_dir, "libraries")


def assets_dir(mc_dir):
    return os.path.join(mc_dir, "assets")


def natives_dir(mc_dir, version_id):
    return os.path.join(version_dir(mc_dir, version_id), version_id + "-natives")


# ---------------------------------------------------------------------------
# PCL 识别
# ---------------------------------------------------------------------------

def _is_launcher_exe(name):
    low = name.lower()
    return low.startswith(LAUNCHER_PREFIXES) and low.endswith(LAUNCHER_SUFFIX)


def find_launcher_exe(mc_dir):
    """在 .minecraft 同级目录里找 PCL 启动器 exe（便携版）。"""
    if not mc_dir:
        return None
    parent = os.path.dirname(os.path.abspath(mc_dir))
    try:
        entries = sorted(os.scandir(parent), key=lambda e: e.name.lower())
    except OSError:
        return None
    for entry in entries:
        try:
            if entry.is_file() and _is_launcher_exe(entry.name):
                return entry.path
        except OSError:
            continue
    return None


def has_pcl_ini(mc_dir):
    return os.path.isfile(os.path.join(mc_dir, "PCL.ini"))


def is_pcl_data_dir(mc_dir):
    """判断一个目录是否像 PCL 的 .minecraft。"""
    if not mc_dir or not os.path.isdir(mc_dir):
        return False
    if has_pcl_ini(mc_dir):
        return True
    if find_launcher_exe(mc_dir):
        return True
    # 便携版里常有 PCL/ 子目录（配置、缓存）
    return os.path.isdir(os.path.join(os.path.dirname(os.path.abspath(mc_dir)), "PCL"))


def data_dir_label(mc_dir):
    """给下拉框用的简短说明。"""
    tags = []
    if find_launcher_exe(mc_dir):
        tags.append("PCL 便携版")
    elif has_pcl_ini(mc_dir):
        tags.append("PCL 便携目录")
    if os.path.normcase(os.path.abspath(mc_dir)) == os.path.normcase(os.path.abspath(default_mc_dir())):
        tags.append("PCL 默认目录")
    return " · ".join(tags) if tags else "未识别为 PCL 目录"


# ---------------------------------------------------------------------------
# 自动探测
# ---------------------------------------------------------------------------

def _consider_dir(folder, found):
    """folder 可能是 PCL 目录，也可能是含 PCL 的父目录。"""
    if not folder or not os.path.isdir(folder):
        return
    keys = set()
    try:
        for entry in os.scandir(folder):
            try:
                keys.add(entry.name.lower() + ("/" if entry.is_dir() else ""))
            except OSError:
                continue
    except OSError:
        return

    mc = os.path.join(folder, ".minecraft")
    has_mc = ".minecraft/" in keys
    has_exe = any(name.endswith(LAUNCHER_SUFFIX) and name.startswith(LAUNCHER_PREFIXES) for name in keys)
    if has_mc:
        if has_exe or has_pcl_ini(mc) or os.path.isdir(os.path.join(folder, "PCL")):
            found.append(mc)
    elif has_exe and os.path.basename(folder).lower() == "pcl":
        # PCL 文件夹本身：其父目录下才有 .minecraft
        _consider_dir(os.path.dirname(folder), found)


def _drive_roots():
    roots = []
    for letter in string.ascii_uppercase:
        root = "%s:\\" % letter
        if os.path.isdir(root):
            roots.append(root)
    return roots


def detect_data_dirs(max_depth=2, on_progress=None, cancel=None):
    """扫描本机所有磁盘，返回候选的 .minecraft 目录列表（已去重、已排序）。"""
    found = []
    seen = set()

    def add(path):
        if not path:
            return
        key = os.path.normcase(os.path.abspath(path))
        if key in seen:
            return
        seen.add(key)
        found.append(os.path.abspath(path))

    add(default_mc_dir())

    roots = []
    for env in ("USERPROFILE", "PUBLIC"):
        base = os.environ.get(env)
        if base and os.path.isdir(base):
            roots.append(base)
    roots.extend(_drive_roots())

    scanned = 0
    for root in roots:
        if cancel is not None and cancel.is_set():
            break
        if on_progress:
            on_progress("正在扫描 %s" % root)
        try:
            top_entries = [e for e in os.scandir(root) if e.is_dir()]
        except OSError:
            continue
        for entry in top_entries:
            if cancel is not None and cancel.is_set():
                break
            if entry.name.lower() in BLOCK_DIRS:
                continue
            scanned += 1
            _consider_dir(entry.path, found)
            if max_depth >= 2:
                try:
                    sub_entries = [e for e in os.scandir(entry.path) if e.is_dir()]
                except OSError:
                    continue
                for sub in sub_entries:
                    if cancel is not None and cancel.is_set():
                        break
                    if sub.name.lower() in BLOCK_DIRS:
                        continue
                    scanned += 1
                    if on_progress and scanned % 200 == 0:
                        on_progress("已检查 %d 个文件夹…" % scanned)
                    _consider_dir(sub.path, found)

    def score(path):
        """便携版优先，其次按最近使用时间（.minecraft 修改时间）排序。"""
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            mtime = 0.0
        return (
            2 if find_launcher_exe(path) else 0,
            1 if has_pcl_ini(path) else 0,
            mtime,
            path.lower(),
        )

    found.sort(key=score, reverse=True)
    return found


# ---------------------------------------------------------------------------
# 已有安装状态
# ---------------------------------------------------------------------------

def install_state(mc_dir, version_id):
    """返回 (是否已存在版本, 是否完整到可以启动)。

    完整 = versions/<id>/<id>.json + <id>.jar + assets/indexes 存在；
    更细的校验由 install.py 的计划阶段完成。
    """
    json_ok = os.path.isfile(version_json_path(mc_dir, version_id))
    jar_ok = os.path.isfile(version_jar_path(mc_dir, version_id))
    if not json_ok:
        return False, False
    return True, jar_ok


def disk_free_gb(path):
    try:
        import shutil
        usage = shutil.disk_usage(path)
        return usage.free / (1024.0 ** 3)
    except OSError:
        return -1.0


def ensure_layout(mc_dir):
    """创建 .minecraft 的必要目录（与官方启动器一致的最小集合）。"""
    for sub in ("versions", "libraries", "assets", os.path.join("assets", "indexes"),
                os.path.join("assets", "objects"), "logs"):
        os.makedirs(os.path.join(mc_dir, sub), exist_ok=True)
    profiles = os.path.join(mc_dir, "launcher_profiles.json")
    if not os.path.isfile(profiles):
        import json
        try:
            with open(profiles, "w", encoding="utf-8") as fp:
                json.dump({
                    "profiles": {},
                    "selectedProfile": "",
                    "clientToken": "",
                    "authenticationDatabase": {},
                    "launcherVersion": {"name": "AMD", "format": 21},
                }, fp, indent=2)
        except OSError:
            pass
