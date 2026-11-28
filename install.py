# -*- coding: utf-8 -*-
"""完整安装：把原版 Minecraft 按官方 / PCL 通用布局装进 .minecraft。

AMD · Andrew Minecraft Downloader

装出来的目录结构与官方启动器、PCL2 完全一致，装完即可在 PCL 里直接启动：

    .minecraft/
      assets/indexes/<assetIndex>.json     资源索引
      assets/objects/<ab>/<sha1>           资源对象（约 3800 个文件）
      libraries/<maven 路径>               支持库 + natives jar
      versions/<id>/<id>.json              版本 json
      versions/<id>/<id>.jar               客户端 jar
      launcher_profiles.json               缺失时补一份（官方启动器兼容）
"""

import concurrent.futures
import json
import os
import threading
import time
from collections import deque
from dataclasses import dataclass, field

import manifest as mf
import pcl
from downloader import DownloadCancelled, DownloadError, file_size, stream_download

DEFAULT_WORKERS = 16
MAX_RETRY = 3
PROGRESS_INTERVAL = 0.15  # 进度事件最小间隔（秒）

KIND_LABELS = {
    "client": "客户端 jar",
    "library": "支持库",
    "asset": "资源文件",
    "logconfig": "日志配置",
}


_errors_lock = threading.Lock()


class PlanError(Exception):
    """安装计划 / 写入阶段错误"""


# ---------------------------------------------------------------------------
# 安装计划
# ---------------------------------------------------------------------------

@dataclass
class Task:
    kind: str
    url: str
    dest: str
    sha1: str = None
    size: int = 0
    alt_url: str = None
    label: str = ""

    @property
    def kind_label(self):
        return self.label or KIND_LABELS.get(self.kind, self.kind)


@dataclass
class Plan:
    version_id: str
    mc_dir: str
    source: str
    version_json: dict
    asset_index_json: dict
    asset_index_id: str
    tasks: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    legacy_target: str = None  # 旧版本（virtual / map_to_resources）才需要

    @property
    def version_dir(self):
        return pcl.version_dir(self.mc_dir, self.version_id)

    @property
    def total_bytes(self):
        return sum(t.size for t in self.tasks if t.size)

    def counts(self):
        result = {}
        for task in self.tasks:
            result[task.kind] = result.get(task.kind, 0) + 1
        return result

    def summary_text(self):
        counts = self.counts()
        parts = []
        for kind in ("client", "library", "asset", "logconfig"):
            if counts.get(kind):
                parts.append("%s %d" % (KIND_LABELS[kind], counts[kind]))
        return " · ".join(parts)


def human_size(num):
    num = float(num or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024 or unit == "GB":
            return ("%d %s" % (num, unit)) if unit == "B" else ("%.1f %s" % (num, unit))
        num /= 1024.0
    return "%.1f GB" % num


def build_plan(version_id, mc_dir, source="auto", on_stage=None, cancel=None, use_cache=True):
    """联网构建安装计划：版本 json + 支持库 + 资源索引 + 客户端 jar。"""
    def stage(text):
        if on_stage:
            on_stage(text)

    def check_cancel():
        if cancel is not None and cancel.is_set():
            raise DownloadCancelled("已取消")

    stage("获取版本清单…")
    manifest = mf.fetch_manifest(source, use_cache=use_cache)
    entry = mf.find_version(manifest, version_id)
    check_cancel()

    stage("获取版本详情…")
    version_json = mf.fetch_version_json(entry, source, use_cache=use_cache)
    check_cancel()

    asset_info = version_json.get("assetIndex") or {}
    asset_index_json = {"objects": {}}
    if asset_info.get("url"):
        stage("获取资源索引…")
        asset_index_json = mf.fetch_asset_index(asset_info, source, use_cache=use_cache)
    check_cancel()

    task_map = {}
    warnings = []

    def add(task):
        if task.dest not in task_map:
            task_map[task.dest] = task

    # 客户端 jar
    client = (version_json.get("downloads") or {}).get("client") or {}
    if client.get("url"):
        add(Task(
            kind="client",
            url=client["url"],
            alt_url=mf.MIRROR_BASE + "/version/%s/client" % version_id,
            dest=pcl.version_jar_path(mc_dir, version_id),
            sha1=client.get("sha1"),
            size=int(client.get("size") or 0),
        ))
    else:
        warnings.append("版本 json 中没有客户端 jar 下载信息，PCL 可能会要求自行补全")

    # 支持库（含旧格式 natives 分类器）
    stage("整理支持库清单…")
    for lib in version_json.get("libraries") or []:
        if not isinstance(lib, dict):
            continue
        if not mf.rules_allow(lib.get("rules")):
            continue
        for task in _library_tasks(lib, mc_dir, warnings):
            add(task)

    # 资源文件
    stage("整理资源文件清单…")
    objects = asset_index_json.get("objects") or {}
    for name, obj in objects.items():
        digest = str((obj or {}).get("hash") or "").lower()
        if len(digest) < 4:
            continue
        add(Task(
            kind="asset",
            url="%s/%s/%s" % (mf.RESOURCES_URL, digest[:2], digest),
            alt_url="%s/assets/%s/%s" % (mf.MIRROR_BASE, digest[:2], digest),
            dest=os.path.join(pcl.assets_dir(mc_dir), "objects", digest[:2], digest),
            sha1=digest,
            size=int((obj or {}).get("size") or 0),
        ))

    # 日志配置（1.12+ 的 log4j 配置，缺了 PCL 会自己下）
    log_file = ((version_json.get("logging") or {}).get("client") or {}).get("file") or {}
    if log_file.get("url"):
        add(Task(
            kind="logconfig",
            url=log_file["url"],
            alt_url=mf.mirror_url(log_file["url"]),
            dest=os.path.join(pcl.assets_dir(mc_dir), "log_configs", log_file.get("id") or "client.xml"),
            sha1=log_file.get("sha1"),
            size=int(log_file.get("size") or 0),
        ))

    legacy_target = None
    if asset_index_json.get("virtual"):
        legacy_target = os.path.join(
            pcl.assets_dir(mc_dir), "virtual", str(asset_index_json.get("id") or version_id))
    elif asset_index_json.get("map_to_resources"):
        legacy_target = os.path.join(mc_dir, "resources")

    if not task_map:
        raise PlanError("安装计划为空：版本 json 中没有任何可下载内容")

    return Plan(
        version_id=version_id,
        mc_dir=mc_dir,
        source=source,
        version_json=version_json,
        asset_index_json=asset_index_json,
        asset_index_id=str(asset_info.get("id") or ""),
        tasks=list(task_map.values()),
        warnings=warnings,
        legacy_target=legacy_target,
    )


def _library_tasks(lib, mc_dir, warnings):
    """把一个 library 条目翻译成需要下载的文件（可能 0~1 个）。"""
    name = str(lib.get("name") or "")
    downloads = lib.get("downloads") or {}
    libs_root = pcl.libraries_dir(mc_dir)
    official_root = str(lib.get("url") or mf.MAVEN_URL).rstrip("/")
    task_list = []

    natives = lib.get("natives") or {}
    if natives:
        classifier = natives.get("windows")
        if not classifier:
            return []
        classifier = str(classifier).replace("${arch}", "64")
        info = (downloads.get("classifiers") or {}).get(classifier) or {}
        try:
            rel = info.get("path") or mf.maven_to_path("%s:%s" % (name, classifier))
        except ValueError:
            warnings.append("无法解析支持库路径：%s" % name)
            return []
        url = info.get("url") or (official_root + "/" + rel.replace("\\", "/"))
        task_list.append(Task(
            kind="library",
            url=url,
            alt_url=mf.mirror_url(url),
            dest=os.path.join(libs_root, rel.replace("/", os.sep)),
            sha1=info.get("sha1"),
            size=int(info.get("size") or 0),
        ))
        return task_list

    info = downloads.get("artifact") or {}
    if info.get("url") or info.get("path"):
        try:
            rel = info.get("path") or mf.maven_to_path(name)
        except ValueError:
            warnings.append("无法解析支持库路径：%s" % name)
            return []
        url = info.get("url") or (official_root + "/" + rel.replace("\\", "/"))
        task_list.append(Task(
            kind="library",
            url=url,
            alt_url=mf.mirror_url(url),
            dest=os.path.join(libs_root, rel.replace("/", os.sep)),
            sha1=info.get("sha1"),
            size=int(info.get("size") or 0),
        ))
        return task_list

    if not name:
        return []
    try:
        rel = mf.maven_to_path(name)
    except ValueError:
        warnings.append("无法解析支持库路径：%s" % name)
        return []
    url = official_root + "/" + rel.replace("\\", "/")
    return [Task(
        kind="library",
        url=url,
        alt_url=mf.mirror_url(url),
        dest=os.path.join(libs_root, rel.replace("/", os.sep)),
        sha1=None,
        size=0,
    )]


# ---------------------------------------------------------------------------
# 执行安装
# ---------------------------------------------------------------------------

@dataclass
class Result:
    ok: bool
    cancelled: bool = False
    total_files: int = 0
    skipped_files: int = 0
    downloaded_files: int = 0
    total_bytes: int = 0
    downloaded_bytes: int = 0
    elapsed: float = 0.0
    errors: list = field(default_factory=list)
    missing: list = field(default_factory=list)

    def summary_text(self):
        if self.cancelled:
            return "已取消（完成 %d/%d 个文件）" % (self.downloaded_files + self.skipped_files, self.total_files)
        text = "完成 %d 个文件（跳过已有 %d 个），共 %s，用时 %.0fs" % (
            self.downloaded_files, self.skipped_files, human_size(self.total_bytes), self.elapsed)
        if self.skipped_files == self.total_files:
            text = "全部 %d 个文件已存在且校验通过，用时 %.0fs" % (self.total_files, self.elapsed)
        return text


class _Progress:
    """线程安全的进度聚合器：跨线程累加字节，按固定频率回调。"""

    def __init__(self, total_files, total_bytes, done_files, done_bytes, emit, interval=PROGRESS_INTERVAL):
        self._lock = threading.Lock()
        self.total_files = total_files
        self.total_bytes = total_bytes
        self.done_files = done_files
        self.done_bytes = done_bytes
        self.failed_files = 0
        self._emit = emit
        self._interval = interval
        self._samples = deque([(time.monotonic(), done_bytes)])
        self._last_emit = 0.0

    def add_bytes(self, count):
        with self._lock:
            self.done_bytes += count
        self._maybe_emit()

    def subtract_bytes(self, count):
        with self._lock:
            self.done_bytes = max(0, self.done_bytes - count)

    def file_finished(self):
        with self._lock:
            self.done_files += 1
        self._maybe_emit(force=True)

    def file_failed(self):
        with self._lock:
            self.failed_files += 1
        self._maybe_emit(force=True)

    def snapshot(self):
        with self._lock:
            return {
                "done_files": self.done_files,
                "total_files": self.total_files,
                "failed_files": self.failed_files,
                "done_bytes": self.done_bytes,
                "total_bytes": self.total_bytes,
            }

    def _speed(self):
        now = time.monotonic()
        while len(self._samples) > 2 and now - self._samples[0][0] > 3.0:
            self._samples.popleft()
        t0, b0 = self._samples[0]
        span = max(now - t0, 0.2)
        return max(0.0, (self.done_bytes - b0) / span)

    def _maybe_emit(self, force=False):
        now = time.monotonic()
        if not force and now - self._last_emit < self._interval:
            return
        self._last_emit = now
        with self._lock:
            if not self._samples or now - self._samples[-1][0] > 0.3:
                self._samples.append((now, self.done_bytes))
            elif len(self._samples) == 1:
                self._samples[0] = (now, self.done_bytes)
        data = self.snapshot()
        data["speed"] = self._speed()
        data["eta"] = ((data["total_bytes"] - data["done_bytes"]) / data["speed"]
                       if data["speed"] > 1 and data["total_bytes"] > data["done_bytes"] else None)
        self._emit("progress", data)


def run_install(plan, workers=DEFAULT_WORKERS, cancel=None, on_event=None, deep_verify=False):
    """执行安装计划。on_event(tag, payload) 在后台线程中被调用。"""
    cancel = cancel or threading.Event()
    emit = on_event or (lambda tag, payload=None: None)
    started = time.monotonic()

    def stage(text):
        emit("stage", text)

    # 1) 磁盘空间检查
    needed = sum(t.size for t in plan.tasks if t.size)
    free_gb = pcl.disk_free_gb(plan.mc_dir)
    if free_gb >= 0 and needed and free_gb * 1024 ** 3 < needed * 1.1:
        raise PlanError("磁盘空间不足：需要约 %s，%s 所在磁盘仅剩 %.1f GB"
                        % (human_size(needed), plan.mc_dir, free_gb))

    # 2) 写入版本信息（json / 资源索引 / 目录骨架）
    stage("写入版本信息…")
    _write_metadata(plan, emit)

    # 3) 盘点已有文件（断点续跑）
    stage("检查已安装文件…")
    pending = []
    skipped = 0
    skipped_bytes = 0
    for task in plan.tasks:
        if _satisfied(task, deep_verify):
            skipped += 1
            skipped_bytes += task.size
        else:
            pending.append(task)

    total_files = len(plan.tasks)
    progress = _Progress(total_files, plan.total_bytes, skipped, skipped_bytes, emit)

    if skipped:
        emit("log", "已存在且校验通过：%d 个文件，跳过下载" % skipped)
    emit("log", "待下载：%d 个文件 / %s（%d 线程）"
         % (len(pending), human_size(max(0, plan.total_bytes - skipped_bytes)), workers))

    # 4) 并发下载
    errors = []
    source = plan.source
    stop = threading.Event()

    def worker(task):
        if cancel.is_set() or stop.is_set():
            return
        urls = _task_urls(task, source)
        last_error = None
        for attempt in range(MAX_RETRY):
            if cancel.is_set() or stop.is_set():
                return
            url = urls[min(attempt, len(urls) - 1)]
            counted = [0]

            def on_bytes(count, counted=counted):
                counted[0] += count
                progress.add_bytes(count)

            try:
                stream_download(url, task.dest, task.sha1, task.size,
                                on_bytes=on_bytes, cancel=cancel)
                progress.file_finished()
                return
            except DownloadCancelled:
                progress.subtract_bytes(counted[0])
                return
            except Exception as exc:  # noqa: BLE001 - 单文件失败不终止整体
                progress.subtract_bytes(counted[0])
                last_error = exc
                if cancel.is_set():
                    return
                time.sleep(min(1.2 * (attempt + 1), 3.0))

        progress.file_failed()
        message = "%s → %s：%s" % (task.kind_label, os.path.basename(task.dest), last_error)
        with _errors_lock:
            errors.append(message)
        emit("file_error", message)

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, int(workers))) as pool:
            futures = [pool.submit(worker, task) for task in pending]
            for future in concurrent.futures.as_completed(futures):
                exc = future.exception()
                if exc:
                    errors.append("下载线程异常：%s" % exc)
                if cancel.is_set():
                    stop.set()
    except KeyboardInterrupt:
        cancel.set()

    elapsed = time.monotonic() - started
    if cancel.is_set():
        emit("log", "已取消安装，已完成的文件保留，可再次运行继续")
        return Result(ok=False, cancelled=True, total_files=total_files, skipped_files=skipped,
                      downloaded_files=max(0, progress.done_files - skipped),
                      total_bytes=plan.total_bytes, elapsed=elapsed, errors=errors)

    # 5) 旧版本资源映射（virtual / map_to_resources）
    if plan.legacy_target:
        stage("生成旧版资源映射…")
        try:
            _materialize_legacy(plan, cancel)
        except Exception as exc:  # noqa: BLE001
            errors.append("旧版资源映射失败：%s" % exc)

    # 6) 收尾校验
    stage("校验安装结果…")
    missing = [task.dest for task in plan.tasks if not _satisfied(task, deep_verify=False)]
    if not os.path.isfile(pcl.version_json_path(plan.mc_dir, plan.version_id)):
        missing.append(pcl.version_json_path(plan.mc_dir, plan.version_id))
    if not os.path.isfile(pcl.version_jar_path(plan.mc_dir, plan.version_id)) and \
            any(t.kind == "client" for t in plan.tasks):
        missing.append(pcl.version_jar_path(plan.mc_dir, plan.version_id))

    result = Result(
        ok=(not missing and not errors),
        total_files=total_files,
        skipped_files=skipped,
        downloaded_files=max(0, progress.done_files - skipped),
        total_bytes=plan.total_bytes,
        downloaded_bytes=max(0, plan.total_bytes - skipped_bytes),
        elapsed=elapsed,
        errors=errors,
        missing=missing,
    )
    emit("log", "校验完成：%d 个缺失 / %d 个失败" % (len(missing), len(errors)))
    return result


def _task_urls(task, source):
    urls = []
    for url in mf.ordered_urls(task.url, task.alt_url, source):
        if url and url not in urls:
            urls.append(url)
    return urls or [task.url]


def _satisfied(task, deep_verify=False):
    """已有文件是否可跳过：大小一致（深度校验模式下再比 sha1）。"""
    if not os.path.isfile(task.dest):
        return False
    if deep_verify and task.sha1:
        from downloader import verify_sha1
        return verify_sha1(task.dest, task.sha1)
    if task.size:
        return file_size(task.dest) == task.size
    return True


def _write_metadata(plan, emit=None):
    pcl.ensure_layout(plan.mc_dir)
    os.makedirs(plan.version_dir, exist_ok=True)

    data = dict(plan.version_json)
    # PCL / 官方启动器都要求 json 内的 id 与文件夹名一致
    data["id"] = plan.version_id

    # 资源索引：同一索引号可能已被整合包的另一个版本占用，此时另存一个索引号，
    # 只改本版本 json 的 assetIndex，绝不动别人的资源索引。
    if plan.asset_index_id and plan.asset_index_json.get("objects") is not None:
        index_id = _place_asset_index(plan, emit)
        if index_id != plan.asset_index_id:
            asset_index = dict(data.get("assetIndex") or {})
            asset_index["id"] = index_id
            data["assetIndex"] = asset_index
            data["assets"] = index_id
            plan.asset_index_id = index_id

    json_path = pcl.version_json_path(plan.mc_dir, plan.version_id)
    _atomic_write_json(json_path, data)


def _load_index(path):
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as fp:
            data = json.load(fp)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _object_hashes(index):
    return {
        str((obj or {}).get("hash") or "").lower()
        for obj in (index.get("objects") or {}).values()
    }


def _place_asset_index(plan, emit=None):
    """把官方资源索引放到 indexes/ 下，返回最终使用的索引号。

    - 索引号空闲 → 直接写入（与官方启动器一致）；
    - 已有同号索引且包含官方全部对象 → 复用，不覆盖；
    - 已有同号索引但内容不同（别的版本占用）→ 改用 <id>-amd 等新索引号，
      保证整合包原来的资源不受影响。
    """
    indexes_dir = os.path.join(pcl.assets_dir(plan.mc_dir), "indexes")
    official_hashes = _object_hashes(plan.asset_index_json)
    if not official_hashes:
        return plan.asset_index_id

    base = plan.asset_index_id
    candidates = [base, base + "-amd"] + ["%s-amd%d" % (base, i) for i in range(1, 100)]
    for index_id in candidates:
        path = os.path.join(indexes_dir, index_id + ".json")
        existing = _load_index(path)
        if existing is None:
            _atomic_write_json(path, plan.asset_index_json)
            if index_id != base and emit:
                emit("log", "索引号 %s 已被其他版本占用，本版本改用 %s.json" % (base, index_id))
            return index_id
        if official_hashes.issubset(_object_hashes(existing)):
            if emit:
                emit("log", "复用已有的资源索引 %s.json（已包含官方全部对象）" % index_id)
            return index_id
    raise PlanError("无法为资源索引找到可用的索引号（%s 已被占用）" % base)


def _atomic_write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fp:
        json.dump(data, fp, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _materialize_legacy(plan, cancel):
    """老版本（1.6 及更早）需要把资源对象映射成 assets/virtual/<id> 或 resources/。"""
    target = plan.legacy_target
    objects_root = os.path.join(pcl.assets_dir(plan.mc_dir), "objects")
    os.makedirs(target, exist_ok=True)
    for name, obj in (plan.asset_index_json.get("objects") or {}).items():
        if cancel.is_set():
            return
        digest = str((obj or {}).get("hash") or "").lower()
        if len(digest) < 4:
            continue
        src = os.path.join(objects_root, digest[:2], digest)
        dst = os.path.join(target, *str(name).split("/"))
        if os.path.isfile(dst) and file_size(dst) == (obj or {}).get("size", -1):
            continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        try:
            os.link(src, dst)  # 硬链接，省一半空间
        except OSError:
            import shutil
            shutil.copy2(src, dst)
