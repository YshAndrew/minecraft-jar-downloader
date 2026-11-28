# -*- coding: utf-8 -*-
"""Mojang 版本元数据：版本清单 / 版本详情 / 资源索引，支持官方源与 BMCLAPI 镜像。

AMD · Andrew Minecraft Downloader

设计要点：
- 元数据（版本清单、版本 json、资源索引）体积小，默认走官方源，失败自动切镜像；
- 大文件（客户端 jar、支持库、资源对象）由 install.py 决定源；
- 全部元数据按 sha1 缓存到 %LOCALAPPDATA%\\AMD\\cache，重复安装不再重复拉取。
"""

import hashlib
import json
import os
import sys
import time
import urllib.request

APP_NAME = "AMD"
MANIFEST_URL = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
MIRROR_BASE = "https://bmclapi2.bangbang93.com"
MIRROR_MANIFEST_URL = MIRROR_BASE + "/mc/game/version_manifest_v2.json"
MAVEN_URL = "https://libraries.minecraft.net"
RESOURCES_URL = "https://resources.download.minecraft.net"
MANIFEST_TTL = 3600  # 版本清单缓存时长：1 小时
USER_AGENT = "AndrewMinecraftDownloader/2.0 (AMD)"
HTTP_TIMEOUT = 30

# 下载源选项（GUI 下拉框直接使用）
SOURCE_CHOICES = (
    ("auto", "自动（官方优先，失败时改用镜像）"),
    ("official", "官方源（piston-meta / mojang）"),
    ("mirror", "BMCLAPI 镜像（国内加速）"),
)
SOURCE_LABELS = dict(SOURCE_CHOICES)


class ManifestError(Exception):
    """版本元数据相关错误"""


# ---------------------------------------------------------------------------
# 目录与缓存
# ---------------------------------------------------------------------------

def app_data_dir():
    """跨平台应用数据目录（打包成 exe 后同样可用）。"""
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser(r"~\AppData\Local")
    else:
        base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    path = os.path.join(base, APP_NAME)
    os.makedirs(path, exist_ok=True)
    return path


def cache_dir():
    path = os.path.join(app_data_dir(), "cache")
    os.makedirs(path, exist_ok=True)
    return path


def _cache_file(name):
    return os.path.join(cache_dir(), name)


def http_get(url, timeout=HTTP_TIMEOUT):
    """打开 URL 返回响应对象（自动带 UA）。"""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    return urllib.request.urlopen(req, timeout=timeout)


def fetch_json(url, timeout=HTTP_TIMEOUT):
    with http_get(url, timeout) as resp:
        return json.load(resp)


def _fetch_json_first(urls, timeout=HTTP_TIMEOUT):
    """按顺序尝试多个 URL，返回第一个成功解析的 JSON。"""
    errors = []
    for url in urls:
        try:
            return fetch_json(url, timeout)
        except Exception as exc:  # noqa: BLE001 - 逐个源都试一遍
            errors.append("%s（%s）" % (url, exc))
    raise ManifestError("所有下载源均不可用：\n" + "\n".join(errors))


def ordered_urls(official, mirror, source):
    """按下载源偏好排序 URL；mirror 为 None 表示该文件没有镜像。

    无论哪个源，都保留另一个源作为兜底：某个源上单个文件 404 / 超时时还能换源重试。
    """
    if source == "official":
        return [official]
    if source == "mirror":
        return [mirror, official] if mirror and mirror != official else [official]
    if mirror and mirror != official:
        return [official, mirror]
    return [official]


def _read_cache(path):
    try:
        with open(path, "r", encoding="utf-8") as fp:
            return json.load(fp)
    except (OSError, ValueError):
        return None


def _write_cache(path, data):
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fp:
            json.dump(data, fp)
        os.replace(tmp, path)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# 版本清单
# ---------------------------------------------------------------------------

def fetch_manifest(source="auto", use_cache=True, force=False):
    """获取版本清单。

    - use_cache：缓存未过期时直接读本地；联网失败时自动降级使用旧缓存；
    - force：强制联网刷新。
    """
    cache = _cache_file("version_manifest_v2.json")
    if not force and use_cache and os.path.isfile(cache):
        if time.time() - os.path.getmtime(cache) < MANIFEST_TTL:
            cached = _read_cache(cache)
            if cached:
                return cached
    urls = ordered_urls(MANIFEST_URL, MIRROR_MANIFEST_URL, source)
    try:
        manifest = _fetch_json_first(urls)
    except ManifestError:
        stale = _read_cache(cache) if use_cache else None
        if stale:
            return stale
        raise
    _write_cache(cache, manifest)
    return manifest


def list_versions(manifest, include_snapshots=True):
    """返回 [(版本号, 类型), ...]：发布版在前、快照在后，各自按时间倒序。"""
    releases = [(v["id"], "release") for v in manifest.get("versions", []) if v.get("type") == "release"]
    snapshots = [(v["id"], "snapshot") for v in manifest.get("versions", []) if v.get("type") != "release"]
    if include_snapshots:
        return releases + snapshots
    return releases


def latest_release(manifest):
    latest = (manifest.get("latest") or {}).get("release")
    if latest:
        return latest
    for vid, kind in list_versions(manifest):
        if kind == "release":
            return vid
    raise ManifestError("版本清单中没有发布版")


def find_version(manifest, version_id):
    for entry in manifest.get("versions", []):
        if entry.get("id") == version_id:
            return entry
    raise ManifestError("清单中不存在版本：%s" % version_id)


# ---------------------------------------------------------------------------
# 版本详情 / 资源索引
# ---------------------------------------------------------------------------

def fetch_version_json(entry, source="auto", use_cache=True):
    """获取某个版本的完整 json（含 libraries / assets / downloads）。"""
    version_id = entry.get("id")
    digest = (entry.get("sha1") or "").lower()
    cache = _cache_file("version_%s.json" % (digest or version_id))
    if use_cache and digest and os.path.isfile(cache):
        cached = _read_cache(cache)
        if cached:
            return cached

    urls = ordered_urls(entry["url"], MIRROR_BASE + "/version/%s/json" % version_id, source)
    data = _fetch_json_first(urls)
    if use_cache:
        _write_cache(cache, data)
    return data


def fetch_asset_index(info, source="auto", use_cache=True):
    """获取资源索引 json（assets/indexes/<id>.json 的内容）。"""
    if not info or not info.get("url"):
        raise ManifestError("版本 json 中没有资源索引信息（assetIndex）")
    digest = (info.get("sha1") or "").lower()
    cache = _cache_file("assets_%s.json" % (digest or info.get("id") or "index"))
    if use_cache and digest and os.path.isfile(cache):
        cached = _read_cache(cache)
        if cached:
            return cached

    # 资源索引是 piston-meta 上的小文件，BMCLAPI 无对应接口，直接走官方（auto 模式下失败再试镜像根路径）
    urls = [info["url"]]
    data = _fetch_json_first(urls)
    if use_cache:
        _write_cache(cache, data)
    return data


# ---------------------------------------------------------------------------
# 支持库 / 规则
# ---------------------------------------------------------------------------

def maven_to_path(name):
    """把 Maven 坐标 (group:artifact:version[:classifier][@ext]) 转成仓库相对路径。"""
    raw = str(name)
    ext = "jar"
    if "@" in raw:
        raw, ext = raw.rsplit("@", 1)
    parts = raw.split(":")
    if len(parts) < 3:
        raise ValueError("非法的 Maven 坐标：%s" % name)
    group, artifact, version = parts[0], parts[1], parts[2]
    classifier = parts[3] if len(parts) > 3 else None
    filename = "%s-%s%s.%s" % (artifact, version, ("-" + classifier) if classifier else "", ext)
    return "/".join((group.replace(".", "/"), artifact, version, filename))


def mirror_url(url):
    """把官方下载地址映射到 BMCLAPI 镜像；没有对应镜像时返回 None。

    只映射 BMCLAPI 确实提供的两类路径：
    - libraries.minecraft.net/<maven 路径>  → bmclapi2.bangbang93.com/maven/<maven 路径>
    - resources.download.minecraft.net/<ab>/<hash> → bmclapi2.bangbang93.com/assets/<ab>/<hash>
    piston-data / launcher.mojang.com 上没有镜像接口，客户端 jar 用 /version/<id>/client 另行处理。
    """
    if not url:
        return None
    mappings = (
        (MAVEN_URL, MIRROR_BASE + "/maven"),
        (RESOURCES_URL, MIRROR_BASE + "/assets"),
    )
    for prefix, replacement in mappings:
        if str(url).startswith(prefix):
            return replacement + str(url)[len(prefix):]
    return None


def rules_allow(rules, features=None):
    """按版本 json 的 rules 判断当前平台（Windows x64）是否启用该项。

    与 PCL2 的行为保持一致：
    - 只支持 windows；os.version 不做严格匹配；
    - os.arch 为 x86 / arm* 的规则在当前 64 位 x64 环境下不成立；
    - features（如 is_demo_user / quick_play）默认都不满足。
    """
    if not rules:
        return True
    if isinstance(rules, dict):
        rules = [rules]
    features = features or {}
    allowed = False
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        action = str(rule.get("action", "allow")).lower()
        matched = True

        os_rule = rule.get("os") or {}
        name = os_rule.get("name")
        if name and str(name).lower() != "windows":
            matched = False
        if matched and os_rule.get("arch") is not None:
            arch = str(os_rule["arch"]).lower()
            if arch == "x86" or "arm" in arch:
                matched = False

        for key, value in (rule.get("features") or {}).items():
            if value and not features.get(key):
                matched = False

        if action == "allow":
            if matched:
                allowed = True
        elif matched:
            allowed = False
    return allowed


def client_jar_url(version_json, source="auto", version_id=""):
    """客户端 jar 的官方 / 镜像候选地址。"""
    info = (version_json.get("downloads") or {}).get("client") or {}
    official = info.get("url")
    mirror = (MIRROR_BASE + "/version/%s/client" % version_id) if version_id else None
    return official, mirror


def sha1_text(data):
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha1(data).hexdigest()
