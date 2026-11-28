# -*- coding: utf-8 -*-
"""AMD GUI（tkinter + ttk 定制主题，纯标准库）。

Andrew Minecraft Downloader · 阿曼达 —— 把原版 Minecraft 完整装进 PCL 的数据目录。
视觉方向：低饱和「草方块」材质风 —— 石纸底色、苔藓绿主色、泥土棕点缀。
"""

import json
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import install
import manifest as mf
import pcl
from downloader import DownloadCancelled

APP_TITLE = "Andrew Minecraft Downloader"
APP_SUBTITLE = "阿曼达下载器 · 把原版装进 PCL"
APP_VERSION = "2.0.0"
PREFERRED_VERSION = "1.20.1"

# 低饱和材质配色（草方块主题）
C = {
    "bg":         "#efece4",  # 窗口底色 · 石纸
    "panel":      "#f7f5ef",  # 控件面板
    "panel_dk":   "#e3dfd3",  # 进度槽 / 凹槽
    "border":     "#d6d0c2",
    "text":       "#3a3f38",  # 墨绿灰正文
    "muted":      "#858a7f",
    "accent":     "#5f8a4e",  # 草绿主色
    "accent_dk":  "#47693a",  # 草绿深（按压）
    "accent_lt":  "#cfe0c6",  # 草绿浅（提示）
    "field_bg":   "#ffffff",
    "header":     "#2e3a2c",  # 深苔藓页眉
    "header_tx":  "#f2efe4",
    "header_sub": "#a8b8a0",
    "header_hi":  "#d4b25e",  # 暖金 · 标题首字母高亮
    "ok":         "#4e7a5a",
    "err":        "#a35d4c",
    "log_bg":     "#fbfaf5",
}


def font_family():
    """跨平台中文字体：Windows 用微软雅黑，其余用思源黑体（缺失时回退默认）。"""
    if sys.platform == "win32":
        return "Microsoft YaHei UI"
    return "Noto Sans CJK SC"


def mono_family():
    if sys.platform == "win32":
        return "Consolas"
    return "DejaVu Sans Mono"


def _font_str(fam, size):
    """转成 Tcl 可接受的字体字符串（含空格的家族名需加花括号）。"""
    return f"{{{fam}}} {size}" if " " in fam else f"{fam} {size}"


def default_dir():
    """默认保存目录：PCL 默认数据目录。"""
    return pcl.default_mc_dir()


def _resource_path(name):
    """兼容源码运行与 PyInstaller 单文件打包的资源定位。"""
    base = getattr(sys, "_MEIPASS", None)
    if base is None:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, "assets", name)


def _apply_window_icon(root):
    """设置窗口图标（assets/icon.png，由 tools/make_icon.py 生成）。"""
    try:
        img = tk.PhotoImage(file=_resource_path("icon.png"))
        root.iconphoto(True, img)
        root._amd_icon = img  # 防止被垃圾回收
    except Exception:
        pass


def setup_style(root):
    """注册整套定制主题（基于 clam，跨平台稳定）。"""
    fam = font_family()
    style = ttk.Style(root)
    style.theme_use("clam")

    style.configure("Amd.TFrame", background=C["bg"])
    style.configure("AmdPanel.TFrame", background=C["panel"])

    style.configure("Amd.TLabel", background=C["bg"], foreground=C["text"], font=(fam, 10))
    style.configure("AmdMuted.TLabel", background=C["bg"], foreground=C["muted"], font=(fam, 9))
    style.configure(
        "AmdHeader.TLabel", background=C["header"], foreground=C["header_tx"],
        font=(fam, 15, "bold"), padding=0, borderwidth=0, relief="flat",
    )
    style.configure(
        "AmdHeaderHi.TLabel", background=C["header"], foreground=C["header_hi"],
        font=(fam, 15, "bold"), padding=0, borderwidth=0, relief="flat",
    )
    style.configure("AmdSub.TLabel", background=C["header"], foreground=C["header_sub"], font=(fam, 9))
    style.configure("AmdStatus.TLabel", background=C["bg"], foreground=C["text"], font=(fam, 10))
    style.configure("AmdOk.TLabel", background=C["bg"], foreground=C["ok"], font=(fam, 10, "bold"))
    style.configure("AmdErr.TLabel", background=C["bg"], foreground=C["err"], font=(fam, 10, "bold"))

    style.configure(
        "Amd.TCheckbutton", background=C["bg"], foreground=C["text"], font=(fam, 9),
    )
    style.map("Amd.TCheckbutton", background=[("active", C["bg"])])

    style.configure(
        "Amd.TCombobox", fieldbackground=C["field_bg"], background=C["field_bg"],
        foreground=C["text"], bordercolor=C["border"], lightcolor=C["border"],
        darkcolor=C["border"], arrowsize=15, padding=4,
    )
    style.map(
        "Amd.TCombobox",
        fieldbackground=[("readonly", C["field_bg"])],
        foreground=[("readonly", C["text"])],
        bordercolor=[("focus", C["accent"])],
        lightcolor=[("focus", C["accent"])],
    )

    style.configure(
        "Amd.TEntry", fieldbackground=C["field_bg"], foreground=C["text"],
        bordercolor=C["border"], lightcolor=C["border"], darkcolor=C["border"], padding=4,
    )
    style.map(
        "Amd.TEntry",
        bordercolor=[("focus", C["accent"])],
        lightcolor=[("focus", C["accent"])],
        darkcolor=[("focus", C["accent"])],
    )

    style.configure(
        "Amd.TButton", background=C["accent"], foreground="#f6f4ec",
        bordercolor=C["accent_dk"], font=(fam, 10, "bold"), padding=(16, 6),
    )
    style.map(
        "Amd.TButton",
        background=[("active", C["accent_dk"]), ("disabled", "#b8b3a4")],
        foreground=[("disabled", "#eceae0")],
        bordercolor=[("disabled", "#a39d8f")],
    )

    style.configure(
        "AmdSec.TButton", background=C["panel"], foreground=C["text"],
        bordercolor=C["border"], font=(fam, 9), padding=(10, 4),
    )
    style.map(
        "AmdSec.TButton",
        background=[("active", C["panel_dk"]), ("disabled", C["bg"])],
        foreground=[("active", C["text"]), ("disabled", "#b9b4a8")],
        bordercolor=[("disabled", "#e0dbd0")],
    )

    style.configure(
        "Amd.Horizontal.TProgressbar", background=C["accent"], troughcolor=C["panel_dk"],
        bordercolor=C["border"], lightcolor=C["accent"], darkcolor=C["accent"],
    )

    # 下拉列表样式
    root.option_add("*TCombobox*Listbox.font", _font_str(fam, 10))
    root.option_add("*TCombobox*Listbox.background", C["field_bg"])
    root.option_add("*TCombobox*Listbox.foreground", C["text"])
    root.option_add("*Font", _font_str(fam, 10))
    return style


class AmdApp:
    def __init__(self, root):
        self.root = root
        root.title(f"{APP_TITLE} v{APP_VERSION}")
        root.geometry("800x680")
        root.minsize(740, 620)
        setup_style(root)
        _apply_window_icon(root)

        self.msg_queue = queue.Queue()
        self.worker = None
        self.scan_worker = None
        self.cancel = None
        self.scan_cancel = None
        self.dir_map = {}
        self.source_map = {}
        self.plan = None
        self.cfg = {}
        self._build_widgets()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self._load_config()
        self._start_dir_scan()
        self.refresh_versions()

    # ------------------------------------------------------------------
    # 界面构建
    # ------------------------------------------------------------------
    def _build_widgets(self):
        # ---- 页眉（标题首字母 A / M / D 以暖金高亮）----
        head = tk.Frame(self.root, bg=C["header"], height=66)
        head.pack(fill="x")
        head.pack_propagate(False)
        title_row = tk.Frame(head, bg=C["header"])
        title_row.pack(anchor="w", padx=18, pady=(10, 0))
        segments = (("A", True), ("ndrew ", False), ("M", True), ("inecraft ", False), ("D", True), ("ownloader", False))
        for text, highlight in segments:
            style_name = "AmdHeaderHi.TLabel" if highlight else "AmdHeader.TLabel"
            ttk.Label(title_row, text=text, style=style_name).pack(side="left")
        ttk.Label(head, text=APP_SUBTITLE, style="AmdSub.TLabel").pack(anchor="w", padx=18)

        # ---- 页脚（先 pack，避免被中间区域挤掉）----
        foot = tk.Frame(self.root, bg=C["bg"])
        foot.pack(fill="x", side="bottom")
        ttk.Label(
            foot,
            text=f"v{APP_VERSION} · 数据源 piston-meta.mojang.com · BMCLAPI 镜像 · MIT License",
            style="AmdMuted.TLabel",
        ).pack(anchor="e", padx=18, pady=(2, 8))

        # ---- 表单 ----
        body = ttk.Frame(self.root, style="Amd.TFrame", padding=(18, 12, 18, 6))
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(7, weight=1)

        pad = {"padx": (0, 8), "pady": 5}

        # PCL 数据目录
        ttk.Label(body, text="PCL 数据目录", style="Amd.TLabel").grid(row=0, column=0, sticky="w", **pad)
        self.dir_var = tk.StringVar()
        self.dir_cb = ttk.Combobox(body, textvariable=self.dir_var, state="readonly", style="Amd.TCombobox")
        self.dir_cb.grid(row=0, column=1, sticky="we", **pad)
        self.dir_cb.bind("<<ComboboxSelected>>", lambda _e: self.on_selection_change())
        small_row = ttk.Frame(body, style="Amd.TFrame")
        small_row.grid(row=0, column=2, sticky="w", **pad)
        ttk.Button(small_row, text="重新扫描", style="AmdSec.TButton", command=self._start_dir_scan).pack(side="left")
        ttk.Button(small_row, text="浏览…", style="AmdSec.TButton", command=self.choose_dir).pack(side="left", padx=(6, 0))

        # 游戏版本
        ttk.Label(body, text="游戏版本", style="Amd.TLabel").grid(row=1, column=0, sticky="w", **pad)
        self.version_var = tk.StringVar()
        self.version_cb = ttk.Combobox(body, textvariable=self.version_var, state="readonly", style="Amd.TCombobox")
        self.version_cb.grid(row=1, column=1, sticky="we", **pad)
        self.version_cb.bind("<<ComboboxSelected>>", lambda _e: self.on_selection_change())
        ttk.Button(body, text="刷新清单", style="AmdSec.TButton", command=self.refresh_versions).grid(
            row=1, column=2, sticky="w", **pad)

        # 下载源
        ttk.Label(body, text="下载源", style="Amd.TLabel").grid(row=2, column=0, sticky="w", **pad)
        self.source_var = tk.StringVar()
        self.source_cb = ttk.Combobox(body, textvariable=self.source_var, state="readonly", style="Amd.TCombobox")
        for key, label in mf.SOURCE_CHOICES:
            self.source_map[label] = key
        self.source_cb["values"] = [label for _key, label in mf.SOURCE_CHOICES]
        self.source_cb.grid(row=2, column=1, sticky="we", **pad)
        self.deep_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(body, text="深度校验（sha1，慢）", variable=self.deep_var,
                        style="Amd.TCheckbutton").grid(row=2, column=2, sticky="w", **pad)

        # 安装位置提示
        self.target_var = tk.StringVar(value="安装位置：等待选择 PCL 数据目录")
        ttk.Label(body, textvariable=self.target_var, style="AmdMuted.TLabel", wraplength=730,
                  justify="left").grid(row=3, column=0, columnspan=3, sticky="w", **pad)

        # 操作按钮
        action_row = ttk.Frame(body, style="Amd.TFrame")
        action_row.grid(row=4, column=0, columnspan=3, sticky="we", pady=(4, 6))
        self.start_btn = ttk.Button(action_row, text="开始安装", style="Amd.TButton", command=self.start_install)
        self.start_btn.pack(side="left")
        self.cancel_btn = ttk.Button(action_row, text="取消", style="AmdSec.TButton",
                                     command=self.cancel_install, state="disabled")
        self.cancel_btn.pack(side="left", padx=(8, 0))
        self.launch_btn = ttk.Button(action_row, text="启动 PCL", style="AmdSec.TButton",
                                     command=self.launch_pcl, state="disabled")
        self.launch_btn.pack(side="right")
        self.open_btn = ttk.Button(action_row, text="打开版本目录", style="AmdSec.TButton",
                                   command=self.open_version_dir, state="disabled")
        self.open_btn.pack(side="right", padx=(0, 8))

        # 进度与状态
        self.progress = ttk.Progressbar(body, mode="determinate", style="Amd.Horizontal.TProgressbar")
        self.progress.grid(row=5, column=0, columnspan=3, sticky="we", pady=(4, 2))
        self.status_var = tk.StringVar(value="就绪：等待扫描 PCL 目录 / 获取版本清单")
        self.status_label = ttk.Label(body, textvariable=self.status_var, style="AmdStatus.TLabel")
        self.status_label.grid(row=6, column=0, columnspan=3, sticky="w", pady=(2, 4))

        # 日志
        log_frame = ttk.Frame(body, style="Amd.TFrame")
        log_frame.grid(row=7, column=0, columnspan=3, sticky="nsew")
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)
        self.log = tk.Text(
            log_frame, height=7, wrap="none", relief="flat", borderwidth=0,
            bg=C["log_bg"], fg=C["text"], font=(mono_family(), 9),
            padx=8, pady=6, state="disabled",
        )
        self.log.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(log_frame, orient="vertical", command=self.log.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.log.configure(yscrollcommand=scroll.set)
        self.log.tag_configure("info", foreground=C["text"])
        self.log.tag_configure("muted", foreground=C["muted"])
        self.log.tag_configure("ok", foreground=C["ok"])
        self.log.tag_configure("err", foreground=C["err"])

        self.root.after(100, self._drain_queue)

    # ------------------------------------------------------------------
    # 配置
    # ------------------------------------------------------------------
    def _config_path(self):
        return os.path.join(mf.app_data_dir(), "config.json")

    def _load_config(self):
        try:
            with open(self._config_path(), "r", encoding="utf-8") as fp:
                self.cfg = json.load(fp)
        except (OSError, ValueError):
            self.cfg = {}
        source = self.cfg.get("source") or "auto"
        label = mf.SOURCE_LABELS.get(source, mf.SOURCE_CHOICES[0][1])
        self.source_var.set(label)
        self.deep_var.set(bool(self.cfg.get("deep_verify")))

    def _save_config(self):
        mc = self._selected_mc_dir()
        self.cfg.update({
            "mc_dir": mc,
            "version": self.version_var.get().strip(),
            "source": self.source_map.get(self.source_var.get(), "auto"),
            "deep_verify": bool(self.deep_var.get()),
        })
        try:
            with open(self._config_path(), "w", encoding="utf-8") as fp:
                json.dump(self.cfg, fp, ensure_ascii=False, indent=2)
        except OSError:
            pass

    # ------------------------------------------------------------------
    # PCL 目录扫描
    # ------------------------------------------------------------------
    def _start_dir_scan(self):
        if self.scan_worker and self.scan_worker.is_alive():
            if self.scan_cancel:
                self.scan_cancel.set()
        self.scan_cancel = threading.Event()
        self._set_status("正在扫描本机的 PCL 数据目录…")
        self._log("开始扫描 PCL 数据目录（.minecraft）…", "muted")
        self.scan_worker = threading.Thread(
            target=self._scan_dirs, args=(self.scan_cancel,), daemon=True)
        self.scan_worker.start()

    def _scan_dirs(self, cancel):
        try:
            dirs = pcl.detect_data_dirs(
                on_progress=lambda text: self.msg_queue.put(("scan", text)),
                cancel=cancel,
            )
            self.msg_queue.put(("dirs", dirs))
        except Exception as exc:  # noqa: BLE001
            self.msg_queue.put(("scan_error", str(exc)))

    def _apply_dirs(self, dirs):
        default = pcl.default_mc_dir()
        if not dirs:
            dirs = [default]
        self.dir_map = {}
        values = []
        for path in dirs:
            display = "%s    ·  %s" % (path, pcl.data_dir_label(path))
            self.dir_map[display] = path
            values.append(display)
        self.dir_cb["values"] = values

        saved = self.cfg.get("mc_dir")
        chosen = None
        for display, path in self.dir_map.items():
            if saved and os.path.normcase(os.path.abspath(saved)) == os.path.normcase(os.path.abspath(path)):
                chosen = display
                break
        if chosen is None:
            chosen = values[0]
        self.dir_var.set(chosen)
        self._log("找到 %d 个候选目录" % len(values), "muted")
        self.on_selection_change()

    def choose_dir(self):
        initial = self._selected_mc_dir() or os.path.expanduser("~")
        folder = filedialog.askdirectory(initialdir=initial, title="选择 PCL 的 .minecraft 目录")
        if not folder:
            return
        folder = os.path.normpath(folder)
        if os.path.basename(folder).lower() != ".minecraft":
            # 用户可能选到了 PCL 根目录，自动补上 .minecraft
            inner = os.path.join(folder, ".minecraft")
            if os.path.isdir(inner):
                folder = inner
        display = "%s    ·  %s" % (folder, pcl.data_dir_label(folder))
        self.dir_map[display] = folder
        values = list(self.dir_cb["values"])
        if display not in values:
            values.insert(0, display)
        self.dir_cb["values"] = values
        self.dir_var.set(display)
        self.on_selection_change()

    def _selected_mc_dir(self):
        text = self.dir_var.get().strip()
        if text in self.dir_map:
            return self.dir_map[text]
        return text or None

    # ------------------------------------------------------------------
    # 版本清单
    # ------------------------------------------------------------------
    def refresh_versions(self):
        self._set_status("正在获取版本清单…")
        source = self.source_map.get(self.source_var.get(), "auto")
        threading.Thread(target=self._load_versions, args=(source,), daemon=True).start()

    def _load_versions(self, source):
        try:
            manifest = mf.fetch_manifest(source)
            versions = mf.list_versions(manifest)
            latest = mf.latest_release(manifest)
            self.msg_queue.put(("versions", (versions, latest)))
        except mf.ManifestError as exc:
            self.msg_queue.put(("error", str(exc)))

    def _apply_versions(self, versions, latest):
        ids = [vid for vid, _kind in versions]
        self.version_cb["values"] = ids
        saved = self.cfg.get("version")
        if saved and saved in ids:
            self.version_var.set(saved)
        elif PREFERRED_VERSION in ids:
            self.version_var.set(PREFERRED_VERSION)
        else:
            self.version_var.set(latest)
        self._set_status("就绪：已加载 %d 个版本" % len(ids))
        self._log("版本清单已加载：%d 个（最新正式版 %s）" % (len(ids), latest), "muted")
        self.on_selection_change()

    # ------------------------------------------------------------------
    # 选择联动
    # ------------------------------------------------------------------
    def on_selection_change(self):
        mc = self._selected_mc_dir()
        version = self.version_var.get().strip()
        if mc and version:
            vdir = pcl.version_dir(mc, version)
            exists, complete = pcl.install_state(mc, version)
            if exists and complete:
                suffix = "（已存在：将校验并补全缺失文件）"
            elif exists:
                suffix = "（版本信息已存在，客户端 jar 缺失：将补全）"
            else:
                suffix = "（尚未安装）"
            self.target_var.set("安装位置：%s    %s" % (vdir, suffix))
        elif mc:
            self.target_var.set("安装位置：%s" % pcl.versions_dir(mc))
        else:
            self.target_var.set("安装位置：等待选择 PCL 数据目录")

        exe = pcl.find_launcher_exe(mc) if mc else None
        self._launcher_exe = exe
        self.launch_btn.state(["!disabled"] if exe else ["disabled"])
        self.open_btn.state(["!disabled"] if mc else ["disabled"])

    # ------------------------------------------------------------------
    # 安装流程
    # ------------------------------------------------------------------
    def start_install(self):
        if self.worker and self.worker.is_alive():
            messagebox.showinfo(APP_TITLE, "已有安装任务进行中，请稍候")
            return
        mc = self._selected_mc_dir()
        version = self.version_var.get().strip()
        if not mc:
            messagebox.showwarning(APP_TITLE, "请先选择 PCL 的数据目录（.minecraft）")
            return
        if not version:
            messagebox.showwarning(APP_TITLE, "请先选择游戏版本")
            return
        try:
            os.makedirs(mc, exist_ok=True)
        except OSError as exc:
            messagebox.showerror(APP_TITLE, "无法创建目录：\n%s\n\n%s" % (mc, exc))
            return

        self._save_config()
        self.cancel = threading.Event()
        self.plan = None
        self._clear_log()
        self.progress.configure(maximum=100, value=0)
        self._set_buttons(running=True)
        self.status_label.configure(style="AmdStatus.TLabel")
        self._set_status("开始安装 %s …" % version)

        source = self.source_map.get(self.source_var.get(), "auto")
        deep = bool(self.deep_var.get())
        self.worker = threading.Thread(
            target=self._install_worker, args=(mc, version, source, deep, self.cancel), daemon=True)
        self.worker.start()

    def _install_worker(self, mc, version, source, deep, cancel):
        try:
            self.msg_queue.put(("log", "目标目录：%s" % mc))
            self.msg_queue.put(("log", "下载源：%s" % mf.SOURCE_LABELS.get(source, source)))
            plan = install.build_plan(
                version, mc, source=source,
                on_stage=lambda text: self.msg_queue.put(("stage", text)),
                cancel=cancel,
            )
            self.msg_queue.put(("plan", plan))
            result = install.run_install(
                plan, cancel=cancel, deep_verify=deep,
                on_event=lambda tag, payload=None: self.msg_queue.put((tag, payload)),
            )
            self.msg_queue.put(("done", result))
        except DownloadCancelled:
            self.msg_queue.put(("cancelled", None))
        except (install.PlanError, mf.ManifestError) as exc:
            self.msg_queue.put(("error", str(exc)))
        except Exception as exc:  # noqa: BLE001 - 兜底，任何异常都要反馈给用户
            self.msg_queue.put(("error", "发生未预期错误：%r" % exc))

    def cancel_install(self):
        if self.cancel and not self.cancel.is_set():
            self.cancel.set()
            self._set_status("正在取消…（已下载文件会保留）")
            self.cancel_btn.state(["disabled"])
            self._log("用户取消安装", "err")

    def _finish_install(self):
        self._set_buttons(running=False)
        self.cancel = None
        self.worker = None

    # ------------------------------------------------------------------
    # 消息泵
    # ------------------------------------------------------------------
    def _drain_queue(self):
        try:
            while True:
                tag, payload = self.msg_queue.get_nowait()
                self._handle(tag, payload)
        except queue.Empty:
            pass
        self.root.after(100, self._drain_queue)

    def _handle(self, tag, payload):
        if tag == "scan":
            self._set_status(str(payload))
        elif tag == "scan_error":
            self._log("扫描目录失败：%s" % payload, "err")
            self._set_status("目录扫描失败，可手动选择")
        elif tag == "dirs":
            self._apply_dirs(payload)
        elif tag == "versions":
            self._apply_versions(*payload)
        elif tag == "stage":
            self._set_status(str(payload))
            self._log(str(payload))
        elif tag == "log":
            self._log(str(payload), "muted")
        elif tag == "plan":
            plan = payload
            self.plan = plan
            need = plan.total_bytes
            self.progress.configure(maximum=max(1, need), value=0)
            self._log("安装计划：%s，共 %s" % (plan.summary_text(), install.human_size(need)))
            for warning in plan.warnings:
                self._log("提示：%s" % warning, "err")
            free = pcl.disk_free_gb(plan.mc_dir)
            if free >= 0:
                self._log("目标磁盘剩余空间：%.1f GB" % free, "muted")
        elif tag == "progress":
            data = payload
            total = data["total_bytes"] or 1
            self.progress.configure(maximum=total, value=min(data["done_bytes"], total))
            self._set_status(self._format_progress(data))
        elif tag == "file_error":
            self._log(str(payload), "err")
        elif tag == "done":
            self._on_done(payload)
        elif tag == "cancelled":
            self._finish_install()
            self.status_label.configure(style="AmdStatus.TLabel")
            self._set_status("已取消（已下载的文件保留，可再次安装继续）")
            self._log("安装已取消", "err")
        elif tag == "error":
            self._finish_install()
            self.status_label.configure(style="AmdErr.TLabel")
            self._set_status("安装失败")
            self._log("错误：%s" % payload, "err")
            messagebox.showerror(APP_TITLE, str(payload))

    def _on_done(self, result):
        self._finish_install()
        if result.ok:
            self.progress.configure(value=self.progress["maximum"])
            self.status_label.configure(style="AmdOk.TLabel")
            self._set_status("安装完成 ✓  PCL 中已可选择「%s」直接启动" % self.version_var.get().strip())
            self._log("✓ %s" % result.summary_text(), "ok")
            self._log("✓ 版本目录：%s" % (self.plan.version_dir if self.plan else ""), "ok")
            version = self.version_var.get().strip()
            exe = pcl.find_launcher_exe(self._selected_mc_dir())
            if exe and messagebox.askyesno(
                    APP_TITLE,
                    "安装完成，文件已就绪。\n\n在 PCL 中选择版本「%s」即可直接启动。\n\n现在打开 PCL？" % version):
                self.launch_pcl()
        else:
            self.status_label.configure(style="AmdErr.TLabel")
            self._set_status("安装未完成：%d 个文件缺失 / %d 个失败"
                             % (len(result.missing), len(result.errors)))
            self._log(result.summary_text(), "err")
            detail = result.errors[:3] + result.missing[:3]
            messagebox.showerror(
                APP_TITLE,
                "安装未完成：\n\n%s\n\n可以再次点击「开始安装」，已下载的文件会被跳过。"
                % "\n".join(str(item) for item in detail))

    @staticmethod
    def _format_progress(data):
        done_mb = data["done_bytes"] / 1048576.0
        total_mb = data["total_bytes"] / 1048576.0
        speed = data["speed"] / 1048576.0
        parts = ["%d/%d 个文件" % (data["done_files"], data["total_files"])]
        parts.append("%.1f/%.1f MB" % (done_mb, total_mb))
        if speed > 0.01:
            parts.append("%.1f MB/s" % speed)
        if data.get("eta"):
            parts.append("剩余约 %ds" % data["eta"])
        if data.get("failed_files"):
            parts.append("失败 %d" % data["failed_files"])
        return " · ".join(parts)

    # ------------------------------------------------------------------
    # 辅助
    # ------------------------------------------------------------------
    def _set_buttons(self, running):
        state = ["disabled"] if running else ["!disabled"]
        self.start_btn.state(state)
        self.dir_cb.configure(state="disabled" if running else "readonly")
        self.version_cb.configure(state="disabled" if running else "readonly")
        self.source_cb.configure(state="disabled" if running else "readonly")
        self.cancel_btn.state(["!disabled"] if running else ["disabled"])
        self.open_btn.state(["disabled"] if running else (["!disabled"] if self._selected_mc_dir() else ["disabled"]))

    def _set_status(self, text):
        self.status_var.set(text)

    def _clear_log(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def _log(self, text, tag="info"):
        try:
            self.log.configure(state="normal")
            self.log.insert("end", time.strftime("%H:%M:%S ") + str(text) + "\n", tag)
            line_count = int(self.log.index("end-1c").split(".")[0])
            if line_count > 800:
                self.log.delete("1.0", "%d.0" % (line_count - 800))
            self.log.see("end")
            self.log.configure(state="disabled")
        except tk.TclError:
            pass

    def launch_pcl(self):
        mc = self._selected_mc_dir()
        exe = pcl.find_launcher_exe(mc) if mc else None
        if not exe:
            messagebox.showinfo(APP_TITLE, "没有在 .minecraft 同级目录找到 PCL 启动器。\n"
                                           "请手动打开 PCL，然后选择版本「%s」。"
                                % self.version_var.get().strip())
            return
        try:
            subprocess.Popen([exe], cwd=os.path.dirname(exe), close_fds=True)
            self._log("已启动 PCL：%s" % exe, "muted")
        except OSError as exc:
            messagebox.showerror(APP_TITLE, "启动 PCL 失败：\n%s" % exc)

    def open_version_dir(self):
        mc = self._selected_mc_dir()
        version = self.version_var.get().strip()
        if not mc or not version:
            return
        path = pcl.version_dir(mc, version)
        try:
            os.makedirs(path, exist_ok=True)
        except OSError:
            pass
        self._open_path(path)

    @staticmethod
    def _open_path(path):
        try:
            if sys.platform == "win32":
                os.startfile(path)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])
        except OSError:
            pass

    def on_close(self):
        if self.worker and self.worker.is_alive():
            if not messagebox.askyesno(APP_TITLE, "安装仍在进行，确定退出吗？\n\n已下载的文件会保留。"):
                return
            if self.cancel:
                self.cancel.set()
        if self.scan_cancel:
            self.scan_cancel.set()
        self._save_config()
        self.root.destroy()


def main():
    root = tk.Tk()
    AmdApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
