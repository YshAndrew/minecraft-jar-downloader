# -*- coding: utf-8 -*-
"""AMD 自检。

三种模式：

    python selftest.py                 # 离线：规则 / 路径 / 镜像 / 安装计划结构
    python selftest.py --online        # 联网：拉取真实版本元数据并生成安装计划（不下大文件）
    python selftest.py --install 1.20.1 "D:\\path\\.minecraft"
                                       # 真实完整安装（下载 jar / 支持库 / 资源）

CI 使用默认离线模式 + --online 元数据检查，避免每小时数百 MB 的下载。
"""

import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import install  # noqa: E402
import manifest as mf  # noqa: E402
import pcl  # noqa: E402


def _force_utf8():
    """Windows 控制台默认 cp1252，中文 print 会抛 UnicodeEncodeError；强制 UTF-8 输出。"""
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def check(label, condition, detail=""):
    if condition:
        print("  ✓ %s" % label, flush=True)
        return True
    print("  ✗ %s %s" % (label, detail), flush=True)
    raise AssertionError(label + " " + detail)


FIXTURE_VERSION = {
    "id": "1.20.1",
    "mainClass": "net.minecraft.client.main.Main",
    "assets": "5",
    "assetIndex": {"id": "5", "sha1": "abc123",
                   "url": "https://piston-meta.mojang.com/v1/packages/xx/5.json"},
    "downloads": {
        "client": {
            "url": "https://piston-data.mojang.com/v1/objects/xx/client.jar",
            "sha1": "c1ient",
            "size": 2000,
        }
    },
    "libraries": [
        # 通用支持库
        {"name": "com.google.guava:guava:31.1-jre",
         "downloads": {"artifact": {"path": "com/google/guava/guava/31.1-jre/guava-31.1-jre.jar",
                                    "url": "https://libraries.minecraft.net/com/google/guava/guava/31.1-jre/guava-31.1-jre.jar",
                                    "sha1": "guava", "size": 100}}},
        # 仅 Linux 可用 → 必须被规则过滤掉
        {"name": "io.netty:netty-transport-native-epoll:4.1.82.Final:linux-x86_64",
         "rules": [{"action": "allow", "os": {"name": "linux"}}],
         "downloads": {"artifact": {"path": "io/netty/epoll.jar", "url": "https://libraries.minecraft.net/x.jar",
                                    "sha1": "epoll", "size": 10}}},
        # 旧格式 natives（1.12 及更早）
        {"name": "org.lwjgl.lwjgl:lwjgl-platform:2.9.4",
         "natives": {"windows": "natives-windows"},
         "rules": [{"action": "allow", "os": {"name": "windows"}}],
         "downloads": {"classifiers": {"natives-windows": {
             "path": "org/lwjgl/lwjgl/lwjgl-platform/2.9.4/lwjgl-platform-2.9.4-natives-windows.jar",
             "url": "https://libraries.minecraft.net/org/lwjgl/lwjgl/lwjgl-platform/2.9.4/lwjgl-platform-2.9.4-natives-windows.jar",
             "sha1": "native", "size": 300}}}},
        # 新格式 natives（1.19+，靠名字区分架构）
        {"name": "org.lwjgl:lwjgl:3.3.1:natives-windows",
         "rules": [{"action": "allow", "os": {"name": "windows"}}],
         "downloads": {"artifact": {"path": "org/lwjgl/lwjgl/3.3.1/lwjgl-3.3.1-natives-windows.jar",
                                     "url": "https://libraries.minecraft.net/org/lwjgl/lwjgl/3.3.1/lwjgl-3.3.1-natives-windows.jar",
                                     "sha1": "lwjgl", "size": 400}}},
        # 没有 downloads 字段 → 按 Maven 坐标拼 URL
        {"name": "org.ow2.asm:asm:9.3", "rules": [{"action": "allow", "os": {"name": "windows"}}]},
    ],
    "logging": {"client": {"file": {"id": "client-1.12.xml",
                                    "url": "https://piston-meta.mojang.com/v1/packages/xx/client-1.12.xml",
                                    "sha1": "logcfg", "size": 50}}},
}

FIXTURE_ASSETS = {
    "id": "5",
    "objects": {
        "icons/icon_128x128.png": {"hash": "b62ca8ec10d07e6bf5ac8dae0c8c1d2e6a1e3356", "size": 700},
        "minecraft/lang/en_us.json": {"hash": "0a1b2c3d4e5f60718293a4b5c6d7e8f901234567", "size": 900},
    },
}


def _fixture_plan(mc_dir):
    """用内置样例构建安装计划（不联网）。"""
    originals = (mf.fetch_manifest, mf.fetch_version_json, mf.fetch_asset_index)

    def fake_manifest(source="auto", **kwargs):
        return {"latest": {"release": "1.20.1"}, "versions": [
            {"id": "1.20.1", "type": "release", "url": "https://example.invalid/1.20.1.json", "sha1": "f" * 40}]}

    try:
        mf.fetch_manifest = fake_manifest
        mf.fetch_version_json = lambda entry, source="auto", use_cache=True: FIXTURE_VERSION
        mf.fetch_asset_index = lambda info, source="auto", use_cache=True: FIXTURE_ASSETS
        return install.build_plan("1.20.1", mc_dir, source="official")
    finally:
        mf.fetch_manifest, mf.fetch_version_json, mf.fetch_asset_index = originals


def test_offline():
    print("[1/3] 规则与路径解析 ...", flush=True)
    check("Windows x64 通用库启用", mf.rules_allow(None))
    check("Linux 库被过滤", not mf.rules_allow([{"action": "allow", "os": {"name": "linux"}}]))
    check("x86 架构规则被过滤", not mf.rules_allow([{"action": "allow", "os": {"name": "windows", "arch": "x86"}}]))
    check("arm64 架构规则被过滤",
          not mf.rules_allow([{"action": "allow", "os": {"name": "windows", "arch": "arm64"}}]))
    check("disallow 规则覆盖 allow",
          not mf.rules_allow([{"action": "allow"}, {"action": "disallow", "os": {"name": "windows"}}]))
    check("demo 特性默认不启用",
          not mf.rules_allow([{"action": "allow", "features": {"is_demo_user": True}}]))
    check("Maven 坐标转路径",
          mf.maven_to_path("org.lwjgl:lwjgl:3.3.1:natives-windows")
          == "org/lwjgl/lwjgl/3.3.1/lwjgl-3.3.1-natives-windows.jar")
    check("Maven 路径带扩展名",
          mf.maven_to_path("a.b:c:1.0@zip") == "a/b/c/1.0/c-1.0.zip")
    check("镜像映射 · 支持库",
          mf.mirror_url("https://libraries.minecraft.net/a/b.jar")
          == "https://bmclapi2.bangbang93.com/maven/a/b.jar")
    check("镜像映射 · 资源",
          mf.mirror_url("https://resources.download.minecraft.net/ab/abcd")
          == "https://bmclapi2.bangbang93.com/assets/ab/abcd")
    check("镜像映射 · 无镜像返回 None", mf.mirror_url("https://piston-meta.mojang.com/x.json") is None)
    check("大小格式化", install.human_size(1536) == "1.5 KB")

    print("[2/3] 安装计划结构（内置样例） ...", flush=True)
    tmp = tempfile.mkdtemp(prefix="amd_selftest_")
    plan = _fixture_plan(tmp)
    dests = {t.dest: t for t in plan.tasks}
    version_dir = pcl.version_dir(tmp, "1.20.1")

    check("客户端 jar 落在 versions/<id>/<id>.jar",
          os.path.join(version_dir, "1.20.1.jar") in dests)
    check("版本 json 路径正确",
          pcl.version_json_path(tmp, "1.20.1") == os.path.join(version_dir, "1.20.1.json"))
    check("通用支持库入列",
          os.path.join(tmp, "libraries", "com", "google", "guava", "guava", "31.1-jre", "guava-31.1-jre.jar") in dests)
    check("Linux 支持库被排除", not any("epoll" in d for d in dests))
    check("旧格式 natives 走 classifiers 且标记为支持库",
          os.path.join(tmp, "libraries", "org", "lwjgl", "lwjgl", "lwjgl-platform", "2.9.4",
                       "lwjgl-platform-2.9.4-natives-windows.jar") in dests)
    check("新格式 natives（按名字区分架构）入列", any("lwjgl-3.3.1-natives-windows.jar" in d for d in dests))
    check("无 downloads 的支持库按 Maven 坐标拼 URL",
          any(d.endswith(os.path.join("asm", "9.3", "asm-9.3.jar")) for d in dests))
    guava = dests[os.path.join(tmp, "libraries", "com", "google", "guava", "guava", "31.1-jre", "guava-31.1-jre.jar")]
    check("支持库有官方 + 镜像两个候选地址",
          guava.url.startswith("https://libraries.minecraft.net/")
          and guava.alt_url.startswith("https://bmclapi2.bangbang93.com/maven/"))
    check("资源对象落在 assets/objects/<ab>/<sha1>",
          os.path.join(tmp, "assets", "objects", "b6", "b62ca8ec10d07e6bf5ac8dae0c8c1d2e6a1e3356") in dests)
    check("资源对象同时带镜像地址",
          dests[os.path.join(tmp, "assets", "objects", "b6",
                             "b62ca8ec10d07e6bf5ac8dae0c8c1d2e6a1e3356")].alt_url.startswith(
              "https://bmclapi2.bangbang93.com/assets/"))
    check("日志配置落在 assets/log_configs",
          os.path.join(tmp, "assets", "log_configs", "client-1.12.xml") in dests)
    check("计划统计包含 2 个资源文件", plan.counts().get("asset") == 2)
    check("计划总字节数 > 0", plan.total_bytes > 0)
    check("安装计划摘要可读", "资源文件 2" in plan.summary_text())

    print("[3/3] 已存在文件跳过判断 ...", flush=True)
    probe = dests[os.path.join(tmp, "assets", "objects", "b6", "b62ca8ec10d07e6bf5ac8dae0c8c1d2e6a1e3356")]
    os.makedirs(os.path.dirname(probe.dest), exist_ok=True)
    with open(probe.dest, "wb") as fp:
        fp.write(b"x" * probe.size)
    check("大小一致 → 跳过", install._satisfied(probe))
    with open(probe.dest, "wb") as fp:
        fp.write(b"x" * (probe.size - 1))
    check("大小不符 → 重下", not install._satisfied(probe))
    check("不存在的文件 → 需要下载", not install._satisfied(
        install.Task(kind="asset", url="u", dest=os.path.join(tmp, "nope"), sha1="s", size=1)))
    print("离线自检通过 ✓", flush=True)


def test_online(version="1.20.1"):
    print("[联网] 拉取 %s 的元数据并生成安装计划 ..." % version, flush=True)
    tmp = tempfile.mkdtemp(prefix="amd_online_")
    t0 = time.monotonic()
    plan = install.build_plan(version, tmp, source="auto",
                              on_stage=lambda text: print("      %s" % text, flush=True))
    counts = plan.counts()
    print("      版本目录：%s" % plan.version_dir, flush=True)
    print("      文件构成：%s" % plan.summary_text(), flush=True)
    print("      总体积：%s（%d 个文件）" % (install.human_size(plan.total_bytes), len(plan.tasks)), flush=True)
    print("      资源索引：%s（%d 个对象）" % (plan.asset_index_id, len(plan.asset_index_json.get("objects") or {})), flush=True)
    print("      耗时 %.1fs" % (time.monotonic() - t0), flush=True)
    assert counts.get("client") == 1, "缺少客户端 jar 任务"
    assert counts.get("library", 0) >= 20, "支持库数量异常"
    assert counts.get("asset", 0) >= 500, "资源文件数量异常"
    print("联网计划检查通过 ✓", flush=True)


def run_install(version, mc_dir):
    print("[安装] %s → %s" % (version, mc_dir), flush=True)
    plan = install.build_plan(version, mc_dir, source="auto",
                              on_stage=lambda text: print("      %s" % text, flush=True))
    print("      %s，共 %s" % (plan.summary_text(), install.human_size(plan.total_bytes)), flush=True)

    last = {"t": 0.0}

    def on_event(tag, payload=None):
        if tag == "progress":
            now = time.monotonic()
            if now - last["t"] < 1.0:
                return
            last["t"] = now
            p = payload
            print("\r      %d/%d 文件 · %.1f/%.1f MB · %.1f MB/s   "
                  % (p["done_files"], p["total_files"], p["done_bytes"] / 1048576.0,
                     p["total_bytes"] / 1048576.0, p["speed"] / 1048576.0), end="", flush=True)
        elif tag in ("stage", "file_error"):
            print("\n      %s" % payload, flush=True)

    result = install.run_install(plan, on_event=on_event)
    print("\n      %s" % result.summary_text(), flush=True)
    for error in result.errors[:5]:
        print("      ! %s" % error, flush=True)
    if not result.ok:
        return 1
    print("安装完成 ✓  PCL 中选择「%s」即可启动" % version, flush=True)
    return 0


def main(argv):
    if "--install" in argv:
        idx = argv.index("--install")
        try:
            version, mc_dir = argv[idx + 1], argv[idx + 2]
        except IndexError:
            print("用法：python selftest.py --install <版本> <PCL 数据目录>", flush=True)
            return 2
        return run_install(version, mc_dir)
    test_offline()
    if "--online" in argv:
        test_online()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
