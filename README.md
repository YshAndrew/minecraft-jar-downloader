# Andrew Minecraft Downloader（AMD · 阿曼达）

把 Minecraft **原版客户端完整装进 PCL 的文件目录**（`.minecraft`）的小工具：版本 json、客户端 jar、全部支持库（含 natives）、资源索引与数千个资源对象，一次装好，PCL 里直接就能启动。

纯 Python 标准库实现，零第三方依赖，可打包为免 Python 环境的单文件 exe。

> 为什么需要它：PCL 自带的下载在部分网络环境下会卡在「获取版本列表 / 下载支持库 / 补全资源文件」上，或者只装了一半。AMD 走同一套 Mojang 官方元数据（可切 BMCLAPI 镜像），把官方启动器与 PCL 共同认的目录结构一次性写全，装完 PCL 不再提示补全。

## 它装了什么

以 1.20.1 为例，装完后 `.minecraft` 里是这样的（与官方启动器 / PCL2 完全一致）：

```
.minecraft/
├─ assets/
│  ├─ indexes/5.json                 资源索引
│  ├─ log_configs/client-1.12.xml    log4j 配置
│  └─ objects/<ab>/<sha1>            3577 个资源对象（约 650 MB）
├─ libraries/                        64 个支持库 + natives jar
│  ├─ org/lwjgl/lwjgl/3.3.1/lwjgl-3.3.1-natives-windows.jar
│  └─ com/google/guava/guava/31.1-jre/guava-31.1-jre.jar …
├─ versions/1.20.1/
│  ├─ 1.20.1.json                    版本 json（id 与文件夹名一致）
│  └─ 1.20.1.jar                     客户端 jar
└─ launcher_profiles.json            缺失时自动补一份
```

PCL 打开这个目录后，版本列表里会多出 `1.20.1`，点启动即可（Java 由 PCL 自己选：`.minecraft/runtime` 里的运行时或系统 Java）。

## 功能

- **完整安装**：客户端 jar + 版本 json + 支持库（含 Windows natives）+ 资源索引 + 资源对象 + 日志配置，一次装齐，PCL 无需再补全
- **自动识别 PCL 目录**：扫描本机所有磁盘，找出 `%APPDATA%\.minecraft` 与各种 PCL 便携版目录（`.minecraft` 旁边有 `Plain Craft Launcher.exe` / `PCL.ini`），下拉框直接选，也可手动浏览
- **版本可选**：版本列表实时取自 Mojang 官方清单，发布版 / 快照均可，默认 `1.20.1`（不在清单中时用最新正式版）
- **双下载源**：官方源 / BMCLAPI 镜像 / 自动（官方优先，失败切镜像），大文件逐个文件独立重试
- **sha1 全校验**：每个文件下载后按官方 sha1 逐字节校验；大小不符或校验失败的临时文件立即删除
- **断点续跑**：已有且大小一致的文件直接跳过，中断后重跑只补缺的；可选「深度校验」对已有文件重算 sha1
- **并发下载**：默认 16 线程，界面显示文件数、总体积、实时速度、剩余时间
- **不破坏已有整合包**：只新增 `versions/<id>/`，支持库 / 资源对象按官方路径写入，内容一致的文件不会被改写；资源索引号若已被整合包里的其他版本占用且内容不同，本版本会自动改用 `<索引号>-amd.json` 并在自己的版本 json 里指向它，整合包原来的索引一个字节都不动
- **装完即验**：安装结束自动复核全部文件，缺失会明确列出；`launch_test.py` 可再用真实 Java 命令行把游戏跑起来验证

## 运行（源码）

```bash
python main.py
```

需要 Python 3.8+，无需安装任何第三方包。界面里：

1. 选「PCL 数据目录」（自动扫描结果里挑一个，或点「浏览…」指定 `.minecraft`）
2. 选「游戏版本」
3. 选「下载源」（国内网络建议 BMCLAPI 或自动）
4. 点「开始安装」，进度条下方会显示 `文件数 / MB / 速度 / 剩余时间`，日志区滚动具体阶段
5. 完成后可直接点「启动 PCL」，在 PCL 中选择刚装好的版本启动

## 命令行

```bash
# 完整安装（等价于界面操作，适合脚本 / 远程）
python selftest.py --install 1.20.1 "D:\SE\这才是真正的SE5\.minecraft"

# 只生成安装计划（不下载大文件），核对文件数与体积
python selftest.py --online

# 启动冒烟：用已装好的文件拼出与 PCL 一致的命令行，真跑一次游戏
python launch_test.py --mc-dir "D:\SE\这才是真正的SE5\.minecraft" --version 1.20.1
python launch_test.py --mc-dir ... --version 1.20.1 --dry-run    # 只校验文件齐全
```

## 自检

```bash
python selftest.py            # 离线：规则 / Maven 路径 / 镜像映射 / 安装计划结构 / 跳过判断
python selftest.py --online   # 联网：拉真实元数据生成计划并核对数量
python gui_smoke.py           # GUI 冒烟（需图形环境）
```

## 打包 exe

本地（Windows，需先执行 `python tools/make_icon.py` 生成图标）：

```bash
pip install pyinstaller
pyinstaller --onefile --windowed --name AndrewMinecraftDownloader --icon assets/icon.ico --add-data "assets/icon.png;assets" main.py
```

产物在 `dist/AndrewMinecraftDownloader.exe`，目标电脑无需安装 Python。

## GitHub Actions 自动构建

`.github/workflows/build-exe.yml` 在 Windows runner 上跑三段：

1. **check**（Python 3.8 / 3.12 矩阵）：语法检查 + 离线自检，保证 README 里「Python 3.8+」的说法成立
2. **build**：生成图标 → 联网计划检查（真实拉 1.20.1 元数据）→ GUI 冒烟 → PyInstaller 打包 → 启动 exe 冒烟 → 上传产物
3. **release**：推 `v*` 标签（如 `v2.0.0`）或发布 Release 时，自动把 exe 挂到 Release 上

推送到 `main` / 提 PR 时都会触发，产物在 Actions 页面的 Artifacts 里下载。

## 支持范围

- ✅ 原版客户端（所有在官方清单里、且带 `assetIndex` 的版本；1.6 及更早的 `virtual` / `map_to_resources` 资源映射也已处理）
- ✅ 装进 PCL 默认目录、PCL 便携目录、任意 `.minecraft`
- ❌ 不负责 Forge / Fabric / NeoForge 等加载器安装，也不处理整合包 —— 先用 PCL 装好加载器，再用本工具补齐原版文件即可
- ❌ 不下载 Java 运行时（交给 PCL，它会自动挑选或下载）

## 常见问题

**PCL 里看不到新版本？** 在 PCL 的版本选择页点右上角「刷新」，或重启 PCL。

**启动时提示资源文件不完整？** 说明安装中断或用了不完整的计划，重新点「开始安装」即可，已有文件会被跳过；也可用 `python launch_test.py --dry-run` 看缺哪些。

**速度很慢？** 下载源换成「BMCLAPI 镜像」；官方源在部分网络下会被限速。

**会不会动我现有的整合包？** 只新增 `versions/<新版本>/`；支持库 / 资源对象按官方路径写入，内容一致的文件不会被改写；资源索引若已包含官方全部对象则保留原文件。

## 许可

MIT License，见 [LICENSE](LICENSE)。

图标由 `tools/make_icon.py` 生成（16x16 草方块像素画放大到 256x256，纯标准库），可自行修改后重新生成。
