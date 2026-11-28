# 更新日志

## v2.0.0 — 从「下载 jar」升级为「把原版完整装进 PCL」

这一版的目标变了：不再只是把 `minecraft_client_1.20.1.jar` 丢进下载文件夹，而是按官方启动器 / PCL2 的目录规范，把**一整个可启动的版本**写进 PCL 的 `.minecraft`。

### 新增

- `install.py`：完整安装引擎
  - 安装计划 = 客户端 jar + 版本 json + 支持库（含新旧两种 natives 写法）+ 资源索引 + 资源对象 + log4j 配置
  - 按 `rules` 过滤（os / arch / features），与 PCL2 的判定保持一致
  - 16 线程并发下载，每个文件独立重试 3 次；自动在官方源与 BMCLAPI 镜像之间切换
  - 每个文件 sha1 全量校验，先写 `.part` 再原子替换
  - 已有且大小一致的文件直接跳过 → 断点续跑；可选深度 sha1 校验
  - 资源索引号冲突时自动改用 `<id>-amd.json` 并只改本版本 json，不动整合包原有索引
  - 1.6 及更早版本的 `virtual` / `map_to_resources` 资源映射（硬链接，省空间）
- `pcl.py`：PCL 数据目录探测
  - 识别 `%APPDATA%\.minecraft` 与各种便携版（`.minecraft` 同级有 `Plain Craft Launcher*.exe` / `PCL.ini`）
  - 扫描所有本地磁盘（深度 2），按「便携版优先 + 最近使用时间」排序
  - 目录布局助手（versions / libraries / assets / natives）与安装状态判断
- `launch_test.py`：启动冒烟
  - 用已安装文件拼出与 PCL 等价的 Java 命令行（版本 json 的 jvm/game 参数 + `${}` 变量）
  - 真实启动游戏，等到 `Reloading ResourceManager` / `Sound engine started` / `OpenAL initialized` 判定成功
  - `--dry-run` 只校验文件齐全与命令行拼装
- GUI 全面改版（沿用原「草方块」配色）
  - 单页流程：选 PCL 数据目录 → 选版本 → 选下载源 → 开始安装
  - PCL 目录下拉框（自动扫描结果 + 手动浏览）、版本下拉框（实时清单，默认 1.20.1）
  - 下载源：自动 / 官方源 / BMCLAPI 镜像；「深度校验」开关
  - 实时进度：文件数、总体积、速度、剩余时间；日志区滚动阶段与错误
  - 完成后可直接「启动 PCL」「打开版本目录」；配置记忆到 `%LOCALAPPDATA%\AMD\config.json`

### 改变

- `manifest.py`：新增版本详情 / 资源索引获取与 sha1 缓存、双源（官方 / BMCLAPI）、`rules_allow`、`maven_to_path`、`mirror_url`
- `downloader.py`：新增 `stream_download`（可取消、逐块回调、大小与 sha1 双重校验），保留旧 `download` 兼容接口
- `selftest.py`：改为「离线单元 + 联网计划 + 可选真实安装」三段，覆盖规则、路径、镜像、计划结构与跳过判断
- `gui_smoke.py`：等待版本清单 + PCL 目录扫描两个异步链路都就绪
- CI：语法检查、离线自检、联网计划检查、GUI 冒烟、打包 exe
- README 重写为「装进 PCL」的说明与目录结构图

### 移除

- 服务端 jar / 客户端 jar 单独下载模式（`server`/`client` 单选 + 保存路径），现在只有「完整安装到 PCL」一种用法
- 旧的自检流程（下载最新服务端 jar 校验）改为安装计划检查，避免 CI 每小时拉几百 MB

### 验收记录（1.20.1）

- 安装到 `D:\SE\这才是真正的SE5\.minecraft`（PCL 便携版，旁边是 `Plain Craft Launcher.exe`，原本只装了 1.20.1 Forge 整合包）
- 计划 3643 个文件 / 704.2 MB：客户端 jar 1、支持库 64、资源文件 3577、日志配置 1
- 完成 149 个新文件下载（其余 3494 个整合包里已有，大小一致被跳过），0 失败、0 缺失，无残留 `.part`
- `launch_test.py`：Java 17 + `-Djava.library.path` 原生库全部加载，`Reloading ResourceManager: vanilla`、`OpenAL initialized`，游戏窗口正常创建
- PCL 2.10.3 启动后日志出现「从版本 jar 中的 version.json 获取到版本号：1.20.1」，`PCL.ini` 版本卡片记录 `CardCount:2` / `CardValue2:1.20.1:`，即 PCL 已识别该版本
- 另在 `%APPDATA%\.minecraft` 用「BMCLAPI 镜像」源做了一次全新安装（空目录 → 完整 1.20.1），验证镜像链路与索引号不冲突的场景
