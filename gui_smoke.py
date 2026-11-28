# -*- coding: utf-8 -*-
"""GUI 冒烟测试（CI / 本机）：创建主窗口 → 等待版本清单与 PCL 目录扫描 → 关闭窗口。

用于在打包前捕获控件构建或界面更新链路中的运行时错误。
"""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import tkinter as tk  # noqa: E402

import gui  # noqa: E402
from gui import APP_TITLE, AmdApp  # noqa: E402


def _force_utf8():
    """Windows 控制台默认 cp1252，中文 print 会抛 UnicodeEncodeError；强制 UTF-8 输出。"""
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


_force_utf8()

TIMEOUT = 60  # 版本清单 + 目录扫描超时（秒）


def main():
    # CI 无人值守：弹窗一律替换为空操作，避免清单拉取失败时模态框阻塞整个任务
    gui.messagebox.showerror = lambda *a, **k: None
    gui.messagebox.showwarning = lambda *a, **k: None
    gui.messagebox.showinfo = lambda *a, **k: None
    gui.messagebox.askyesno = lambda *a, **k: False

    root = tk.Tk()
    app = AmdApp(root)
    deadline = time.time() + TIMEOUT
    state = {"versions": 0, "dir": ""}

    def poll():
        try:
            values = app.version_cb["values"]
            mc_dir = app.dir_var.get()
        except tk.TclError:
            values, mc_dir = None, ""
        if values:
            state["versions"] = len(values)
            state["dir"] = mc_dir
        if (state["versions"] and state["dir"]) or time.time() > deadline:
            root.destroy()
        else:
            root.after(200, poll)

    poll()
    root.mainloop()

    assert state["versions"] > 0, f"{TIMEOUT}s 内未加载到版本列表"
    assert state["dir"], "未选中任何 PCL 数据目录"
    print(f"GUI 冒烟通过：{APP_TITLE} · {state['versions']} 个版本 · 目录 {state['dir']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
