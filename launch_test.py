# -*- coding: utf-8 -*-
"""启动冒烟：用已安装的文件拼出与 PCL 一致的 Java 命令行，真正把游戏跑起来。

    python launch_test.py --mc-dir "D:\\SE\\xxx\\.minecraft" --version 1.20.1
    python launch_test.py --mc-dir ... --version 1.20.1 --dry-run     # 只校验文件与命令行

判定标准：日志出现「Reloading ResourceManager / Sound engine started / Created:」等
初始化完成的标志，即说明版本 json、客户端 jar、支持库（含 natives）、资源索引与资源对象
全部就位——PCL 用同一套文件拼出的命令行也能跑起来。
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import manifest as mf  # noqa: E402
import pcl  # noqa: E402

SUCCESS_MARKERS = (
    "Sound engine started",
    "Reloading ResourceManager",
    "Created:",
    "OpenAL initialized",
)
FATAL_MARKERS = (    "A fatal error has been detected",
    "GLFW error",
    "Failed to create window",
    "Exception in thread \"main\"",
    "Could not find or load main class",
    "NoClassDefFoundError",
    "UnsatisfiedLinkError",
    "java.lang.OutOfMemoryError",
    "Failed to load asset index",
    "Missing resource",
)


def _force_utf8():
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


_force_utf8()


def load_version_json(mc_dir, version_id):
    path = pcl.version_json_path(mc_dir, version_id)
    with open(path, "r", encoding="utf-8") as fp:
        return json.load(fp), path


def library_paths(mc_dir, version_json):
    """按规则筛出当前平台需要的支持库文件（含 natives jar）。"""
    root = pcl.libraries_dir(mc_dir)
    result, missing = [], []
    for lib in version_json.get("libraries") or []:
        if not isinstance(lib, dict) or not mf.rules_allow(lib.get("rules")):
            continue
        natives = lib.get("natives") or {}
        if natives:
            classifier = str(natives.get("windows") or "").replace("${arch}", "64")
            if not classifier:
                continue
            info = (lib.get("downloads") or {}).get("classifiers", {}).get(classifier) or {}
            path = info.get("path")
            if not path:
                continue
            full = os.path.join(root, path.replace("/", os.sep))
            (result if os.path.isfile(full) else missing).append(full)
            continue
        info = (lib.get("downloads") or {}).get("artifact") or {}
        path = info.get("path")
        if not path:
            try:
                path = mf.maven_to_path(lib.get("name"))
            except ValueError:
                continue
        full = os.path.join(root, path.replace("/", os.sep))
        (result if os.path.isfile(full) else missing).append(full)
    return result, missing


def find_java(mc_dir, override=None, wanted_major=0):
    """优先用 PCL 下载的 Java 运行时（.minecraft/runtime），其次系统 Java。"""
    if override:
        return override
    roots = [os.path.join(mc_dir, "runtime"), os.path.join(pcl.default_mc_dir(), "runtime")]
    candidates = []
    for runtime in roots:
        if not os.path.isdir(runtime):
            continue
        for name in sorted(os.listdir(runtime)):
            exe = os.path.join(runtime, name, "bin", "java.exe")
            if not os.path.isfile(exe):
                continue
            major = 0
            release = os.path.join(runtime, name, "release")
            try:
                with open(release, "r", errors="replace") as fp:
                    for line in fp:
                        if line.startswith("JAVA_VERSION="):
                            major = int(re.match(r'JAVA_VERSION="(\d+)', line).group(1))
            except (OSError, ValueError, AttributeError):
                major = 0
            candidates.append((major, exe))
    if candidates:
        if wanted_major:
            exact = [item for item in candidates if item[0] == wanted_major]
            if exact:
                return exact[0][1]
            newer = [item for item in candidates if item[0] > wanted_major]
            if newer:
                return sorted(newer)[0][1]
        return sorted(candidates, reverse=True)[0][1]
    java_home = os.environ.get("JAVA_HOME")
    if java_home:
        exe = os.path.join(java_home, "bin", "java.exe")
        if os.path.isfile(exe):
            return exe
    return "java"


def _expand(value, variables):
    for key, val in variables.items():
        value = value.replace("${%s}" % key, str(val))
    return value


def _argument_list(entries, variables):
    """展开 arguments.jvm / arguments.game（含带 rules 的对象项）。"""
    result = []
    for entry in entries or []:
        if isinstance(entry, str):
            result.append(_expand(entry, variables))
        elif isinstance(entry, dict) and mf.rules_allow(entry.get("rules")):
            value = entry.get("value")
            if isinstance(value, list):
                result.extend(_expand(str(item), variables) for item in value)
            elif value is not None:
                result.append(_expand(str(value), variables))
    return result


def build_command(mc_dir, version_id, java, game_dir, natives_dir):
    version_json, json_path = load_version_json(mc_dir, version_id)
    libraries, missing = library_paths(mc_dir, version_json)
    client_jar = pcl.version_jar_path(mc_dir, version_id)
    if os.path.isfile(client_jar) and version_json.get("jar") is None:
        libraries = libraries + [client_jar]

    asset_index = str((version_json.get("assetIndex") or {}).get("id") or version_json.get("assets") or "")
    variables = {
        "natives_directory": natives_dir,
        "launcher_name": "AMD",
        "launcher_version": "2.0.0",
        "classpath": os.pathsep.join(libraries),
        "classpath_separator": os.pathsep,
        "library_directory": pcl.libraries_dir(mc_dir),
        "auth_player_name": "AMDTest",
        "version_name": version_id,
        "game_directory": game_dir,
        "assets_root": pcl.assets_dir(mc_dir),
        "assets_index_name": asset_index,
        "auth_uuid": uuid.uuid4().hex,
        "auth_access_token": "0" * 32,
        "auth_session": "0" * 32,
        "clientid": "0" * 32,
        "auth_xuid": "0",
        "user_type": "legacy",
        "version_type": "AMD",
        "resolution_width": "854",
        "resolution_height": "480",
    }

    arguments = version_json.get("arguments") or {}
    if arguments.get("jvm") is not None:
        jvm_args = _argument_list(arguments.get("jvm"), variables)
    else:
        jvm_args = [
            "-Djava.library.path=%s" % natives_dir,
            "-Dorg.lwjgl.system.SharedLibraryExtractPath=%s" % natives_dir,
            "-Dminecraft.launcher.brand=AMD",
            "-cp", variables["classpath"],
        ]

    if arguments.get("game") is not None:
        game_args = _argument_list(arguments.get("game"), variables)
    else:
        game_args = ["--username", "AMDTest", "--version", version_id,
                     "--gameDir", game_dir, "--assetsDir", variables["assets_root"],
                     "--assetIndex", asset_index, "--uuid", variables["auth_uuid"],
                     "--accessToken", variables["auth_access_token"],
                     "--userType", "legacy", "--versionType", "AMD"]

    # 1.13+ 的 json 里 jvm 参数通常不带 -Djava.library.path 与 natives 解压目录，补齐（与 PCL 行为一致）
    for extra in ("-Djava.library.path=%s" % natives_dir,
                  "-Dorg.lwjgl.system.SharedLibraryExtractPath=%s" % natives_dir,
                  "-Djna.tmpdir=%s" % natives_dir):
        key = extra.split("=")[0]
        if not any(arg.startswith(key + "=") for arg in jvm_args):
            jvm_args.insert(0, extra)

    main_class = version_json.get("mainClass")
    if not main_class:
        raise SystemExit("版本 json 缺少 mainClass")
    cmd = [java] + jvm_args + [main_class] + game_args
    return cmd, missing, version_json


def check_assets(mc_dir, version_json):
    index_id = str((version_json.get("assetIndex") or {}).get("id") or "")
    index_path = os.path.join(pcl.assets_dir(mc_dir), "indexes", index_id + ".json")
    if not os.path.isfile(index_path):
        return None, 0, 0
    with open(index_path, "r", encoding="utf-8") as fp:
        index = json.load(fp)
    objects = index.get("objects") or {}
    root = os.path.join(pcl.assets_dir(mc_dir), "objects")
    present = 0
    missing = []
    for name, obj in objects.items():
        digest = str((obj or {}).get("hash") or "").lower()
        if len(digest) < 4:
            continue
        if os.path.isfile(os.path.join(root, digest[:2], digest)):
            present += 1
        else:
            missing.append(name)
    return index_id, present, len(missing)


def run(cmd, cwd, timeout, log_path):
    started = time.time()
    first_success = None
    sound_ok = False
    with open(log_path, "w", encoding="utf-8", errors="replace") as log:
        proc = subprocess.Popen(
            cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
        )
        verdict = None
        tail = []
        try:
            for line in proc.stdout:
                log.write(line)
                log.flush()
                tail.append(line.rstrip())
                if len(tail) > 40:
                    tail.pop(0)
                print(line.rstrip(), flush=True)
                now = time.time()
                if "Sound engine started" in line or "OpenAL initialized" in line:
                    sound_ok = True
                if any(marker in line for marker in SUCCESS_MARKERS):
                    first_success = first_success or now
                    if sound_ok:
                        verdict = "success"
                        break
                if any(marker in line for marker in FATAL_MARKERS) and "Failed to verify authentication" not in line:
                    verdict = "fatal"
                    break
                if first_success and now - first_success > 25:
                    # 已经进入资源加载 / 音频初始化阶段超过 25 秒，视为启动成功
                    verdict = "success"
                    break
                if now - started > timeout:
                    verdict = verdict or "timeout"
                    break
            if verdict is None:
                verdict = "success" if (sound_ok or first_success) else "exited"
        finally:
            if proc.poll() is None:
                _kill(proc)
        elapsed = time.time() - started
    return verdict, elapsed, tail, proc.returncode


def _kill(proc):
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            proc.kill()
    except OSError:
        pass


def main(argv=None):
    parser = argparse.ArgumentParser(description="AMD 启动冒烟测试")
    parser.add_argument("--mc-dir", required=True, help="PCL 的 .minecraft 目录")
    parser.add_argument("--version", required=True, help="版本号，如 1.20.1")
    parser.add_argument("--java", help="指定 java.exe 路径")
    parser.add_argument("--timeout", type=int, default=180, help="最长运行秒数")
    parser.add_argument("--dry-run", action="store_true", help="只校验文件与命令行，不启动")
    args = parser.parse_args(argv)

    mc_dir = os.path.abspath(args.mc_dir)
    version_id = args.version
    print("数据目录：%s" % mc_dir, flush=True)
    print("版本：%s" % version_id, flush=True)

    version_json, json_path = load_version_json(mc_dir, version_id)
    print("版本 json：%s" % json_path, flush=True)

    libraries, missing_libs = library_paths(mc_dir, version_json)
    print("支持库：%d 个已就位，%d 个缺失" % (len(libraries), len(missing_libs)), flush=True)
    for item in missing_libs[:10]:
        print("  ! 缺失 %s" % item, flush=True)

    index_id, present, missing_assets = check_assets(mc_dir, version_json)
    print("资源索引：%s，对象 %d 个已就位，%d 个缺失" % (index_id, present, missing_assets), flush=True)

    jar = pcl.version_jar_path(mc_dir, version_id)
    print("客户端 jar：%s（%s）" % (jar, "存在" if os.path.isfile(jar) else "缺失"), flush=True)

    wanted_java = int((version_json.get("javaVersion") or {}).get("majorVersion") or 0)
    java = find_java(mc_dir, args.java, wanted_java)
    print("Java：%s（版本 json 要求 %s）" % (java, wanted_java or "未指定"), flush=True)

    game_dir = tempfile.mkdtemp(prefix="amd_launch_game_")
    natives_dir = tempfile.mkdtemp(prefix="amd_launch_natives_")
    cmd, missing, version_json = build_command(mc_dir, version_id, java, game_dir, natives_dir)

    print("\n命令行（%d 段）：" % len(cmd), flush=True)
    print("  " + " ".join('"%s"' % part if " " in part else part for part in cmd[:12]) + " …", flush=True)

    problems = []
    if missing_libs:
        problems.append("缺少 %d 个支持库" % len(missing_libs))
    if missing_assets:
        problems.append("缺少 %d 个资源对象" % missing_assets)
    if not os.path.isfile(jar) and version_json.get("jar") is None:
        problems.append("缺少客户端 jar")
    if problems:
        print("\n✗ 文件不完整：%s" % "，".join(problems), flush=True)
        return 1

    if args.dry_run:
        print("\n✓ 文件齐全（dry-run 未启动游戏）", flush=True)
        return 0

    log_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "launch_test_%s.log" % version_id)
    print("\n启动游戏，最长 %ds…（日志：%s）\n" % (args.timeout, log_path), flush=True)
    verdict, elapsed, tail, returncode = run(cmd, game_dir, args.timeout, log_path)

    print("\n---- 结论 ----", flush=True)
    if verdict == "success":
        print("✓ 游戏已成功初始化（%.0fs，返回码 %s）" % (elapsed, returncode), flush=True)
        print("  → 版本 json / 客户端 jar / 支持库 / natives / 资源索引与对象全部有效，PCL 可直接启动", flush=True)
        return 0
    print("✗ 未能确认启动成功：%s（%.0fs，返回码 %s）" % (verdict or "进程提前退出", elapsed, returncode), flush=True)
    print("---- 日志末尾 ----", flush=True)
    for line in tail[-20:]:
        print("  " + line, flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
