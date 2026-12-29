"""Windows 便携版更新。只替换完整的官方目录，保留上一个版本直到新版本通过启动检查。"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat
import subprocess
import sys
import time
from uuid import uuid4
from zipfile import ZipFile, BadZipFile

from . import NAME, VERSION
from .releases import HASH, UpdateError, download, require, version

EXE = NAME + ".exe"
MANIFEST = "installed-files.json"
STAGE = re.compile(r"\.zhangxu-update-[a-f0-9]{32}")
UNSAFE = "应用目录含个人文件、链接或改动，已保护原目录。请从发布页下载并解压到新文件夹。"
BAD_ZIP = "更新包结构不完整或包含非预期文件，已停止安装。"


def installed():
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        root = Path(sys.executable).absolute().parent
        if root.name == NAME and (root / MANIFEST).is_file() and Path(sys.executable).name == EXE:
            return root
    return None


def digest(path):
    h = sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(512 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _normal(path):
    info = path.lstat()
    return not (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400)


def _safe_root(path):
    require(
        path.is_absolute()
        and path.is_dir()
        and path.resolve() == path
        and all(_normal(p) for p in (path, *path.parents)),
        UNSAFE,
    )


def _valid_name(name):
    if not isinstance(name, str) or len(name) > 224:
        return False
    for part in name.split("/"):
        if (
            not part
            or part.startswith(" ")
            or part.endswith((".", " "))
            or re.search(r'[\x00-\x1f<>:"\\|?*~]', part)
        ):
            return False
        if PureWindowsPath(part).is_reserved():
            return False
    return True


def _scan(path):
    _safe_root(path)
    files = set()
    dirs = set()
    stack = [path]
    while stack:
        folder = stack.pop()
        for item in folder.iterdir():
            key = item.relative_to(path).as_posix()
            require(_normal(item) and _valid_name(key) and len(files) + len(dirs) < 5000, UNSAFE)
            if item.is_dir():
                stack.append(item)
                dirs.add(key)
            else:
                require(item.is_file(), UNSAFE)
                files.add(key)
    return files, dirs


def _dirs(files):
    return {p.as_posix() for name in files for p in Path(name).parents if p != Path(".")}


def _runtime(name):
    return name == EXE or name.startswith("_internal/") and name.count("/") == 1


def make_manifest(path, number=VERSION):
    """仅供打包脚本调用。"""
    files, dirs = _scan(path)
    files.discard(MANIFEST)
    require(EXE in files and "_internal/base_library.zip" in files and _dirs(files) == dirs, UNSAFE)
    data = {
        "schema": 1,
        "product": NAME,
        "version": number,
        "files": {key: digest(path / key) for key in sorted(files)},
    }
    (path / MANIFEST).write_bytes(json.dumps(data, ensure_ascii=False, indent=1).encode())
    return digest(path / MANIFEST)


def _decode(raw, number):
    require(len(raw) <= 1024 * 1024, BAD_ZIP)
    try:
        data = json.loads(raw)
    except (ValueError, TypeError, RecursionError):
        raise UpdateError(BAD_ZIP) from None
    require(
        isinstance(data, dict)
        and data.get("product") == NAME
        and data.get("schema") == 1
        and data.get("version") == number,
        BAD_ZIP,
    )
    files = data.get("files")
    require(
        isinstance(files, dict)
        and 2 <= len(files) <= 3000
        and EXE in files
        and "_internal/base_library.zip" in files,
        BAD_ZIP,
    )
    require(
        all(_valid_name(k) and isinstance(v, str) and HASH.fullmatch(v) for k, v in files.items()), BAD_ZIP
    )
    require(len({k.casefold() for k in (*files, MANIFEST)}) == len(files) + 1, BAD_ZIP)
    return files


def verify(path, number, stamp=None, *, agent=False):
    names, dirs = _scan(path)
    file = path / MANIFEST
    require(MANIFEST in names and file.stat().st_size <= 1024 * 1024, UNSAFE)
    raw = file.read_bytes()
    actual = sha256(raw).hexdigest()
    require(stamp is None or stamp == actual, UNSAFE)
    expected = _decode(raw, number)
    files = {name for name in expected if not agent or _runtime(name)}
    require(names == files | {MANIFEST} and dirs == _dirs(files), UNSAFE)
    for name in files:
        require(digest(path / name) == expected[name], UNSAFE)
    return actual


def extract(source, target, number):
    """在创建任何子文件之前，检查全部成员、大小、种类、别名及逐文件摘要清单。"""
    prefix = NAME + "/"
    require(not target.exists(), BAD_ZIP)
    with ZipFile(source) as z:
        entries = z.infolist()
        require(3 <= len(entries) <= 3001 and sum(x.file_size for x in entries) < 768 * 1024**2, BAD_ZIP)
        paths = {}
        for member in entries:
            name = member.filename.removeprefix(prefix)
            require(
                member.filename.startswith(prefix)
                and member.orig_filename == member.filename
                and _valid_name(name)
                and name not in paths
                and not member.is_dir()
                and stat.S_IFMT(member.external_attr >> 16) in (0, stat.S_IFREG)
                and not member.external_attr & 0x400
                and not member.flag_bits & 1
                and member.compress_type in (0, 8)
                and member.file_size < 256 * 1024**2,
                BAD_ZIP,
            )
            paths[name] = member
        require(MANIFEST in paths and paths[MANIFEST].file_size <= 1024 * 1024, BAD_ZIP)
        raw = z.read(paths[MANIFEST])
        files = _decode(raw, number)
        require(set(paths) == set(files) | {MANIFEST}, BAD_ZIP)
        target.mkdir()
        _safe_root(target)
        for name, entry in paths.items():
            dest = target / name
            dest.parent.mkdir(exist_ok=True, parents=True)
            require(dest.resolve() == dest and dest.is_relative_to(target), BAD_ZIP)
            with z.open(entry) as f, dest.open("xb") as out:
                shutil.copyfileobj(f, out, 512 * 1024)
    return verify(target, number, sha256(raw).hexdigest())


@dataclass(frozen=True)
class Ticket:
    token: str
    old: str
    new: str
    before: str
    after: str

    def valid(self):
        return (
            all(isinstance(v, str) for v in asdict(self).values())
            and STAGE.fullmatch(self.token)
            and HASH.fullmatch(self.before)
            and HASH.fullmatch(self.after)
            and version(self.new) > version(self.old)
        )


def _stage(app, ticket):
    require(ticket.valid() and app.name == NAME, UNSAFE)
    root = app.parent / ticket.token
    _safe_root(root)
    return root


def _remove_tree(folder, stage):
    """只对当前任务内已验证的目录逐项清理；拒绝链接和目录外路径。"""
    require(
        STAGE.fullmatch(stage.name)
        and folder.parent == stage
        and folder.name in ("agent", "payload", "previous"),
        UNSAFE,
    )
    files, dirs = _scan(folder)
    for key in files:
        item = folder / key
        require(item.resolve() == item and item.is_relative_to(folder), UNSAFE)
        item.unlink()
    for key in sorted(dirs, key=lambda x: x.count("/"), reverse=True):
        (folder / key).rmdir()
    folder.rmdir()


def discard(app, ticket):
    stage = _stage(app, ticket)
    require(not (stage / "previous").exists(), UNSAFE)
    verify(stage / "agent", ticket.old, ticket.before, agent=True)
    verify(stage / "payload", ticket.new, ticket.after)
    _remove_tree(stage / "payload", stage)
    _remove_tree(stage / "agent", stage)
    stage.rmdir()


def prepare(app, release, progress):
    require(
        app and app.name == NAME and release.archive and version(release.number) > version(VERSION),
        "此版本需要手动下载。请使用完整的 Windows 便携版。",
    )
    progress(0, "正在核对本机安装目录…")
    before = verify(app, VERSION)
    require(
        shutil.disk_usage(app.parent).free > max(500 << 20, release.archive.size * 7),
        "请为更新预留至少 500 MB 磁盘空间。",
    )
    stage = app.parent / (".zhangxu-update-" + uuid4().hex)
    stage.mkdir(mode=0o700)
    package = stage / "update.zip"
    target = stage / "payload"
    agent = stage / "agent"
    try:
        download(release, package, progress)
        after = extract(package, target, release.number)
        package.unlink()
        progress(95, "正在验证退出后安装程序…")
        files = _decode((app / MANIFEST).read_bytes(), VERSION)
        (agent / "_internal").mkdir(parents=True)
        for name in [MANIFEST, *[n for n in files if _runtime(n)]]:
            shutil.copyfile(app / name, agent / name)
        verify(agent, VERSION, before, agent=True)
        progress(100, "下载完成，安装包已验证。")
        return Ticket(stage.name, VERSION, release.number, before, after)
    except Exception as exc:
        try:
            package.unlink(missing_ok=True)
            for folder in (target, agent):
                if folder.exists():
                    _remove_tree(folder, stage)
            stage.rmdir()
        except (OSError, UpdateError):
            pass
        if isinstance(exc, BadZipFile):
            raise UpdateError(BAD_ZIP) from None
        raise


def _rename(src, dest):
    for attempt in range(20):
        try:
            require(not dest.exists() and not dest.is_symlink(), UNSAFE)
            src.rename(dest)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.25)


def switch(app, ticket, probe):
    stage = _stage(app, ticket)
    prev = stage / "previous"
    payload = stage / "payload"
    require(not prev.exists() and not prev.is_symlink(), UNSAFE)
    verify(app, ticket.old, ticket.before)
    verify(payload, ticket.new, ticket.after)
    require(probe(payload, ticket.new), "新版程序未通过启动检查，已保留原版。")
    # 同一父目录内改名。替换前再次查验，安装中途失败便回到旧版。
    verify(payload, ticket.new, ticket.after)
    verify(app, ticket.old, ticket.before)
    _rename(app, prev)
    try:
        _rename(payload, app)
        verify(app, ticket.new, ticket.after)
        require(probe(app, ticket.new), "新版程序未能启动，已恢复原版。")
    except Exception:
        if app.exists() and not payload.exists():
            _rename(app, payload)
        _rename(prev, app)
        raise


def _new_env():
    env = os.environ.copy()
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    env.pop("ZHANGXU_UPDATE_TICKET", None)
    return env


def _probe(app, number):
    result = subprocess.run(
        [str(app / EXE), "--verify-package", number],
        cwd=app,
        env=_new_env(),
        timeout=35,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return result.returncode == 0


def launch(app, ticket, restart):
    stage = _stage(app, ticket)
    verify(stage / "agent", ticket.old, ticket.before, agent=True)
    env = _new_env()
    env["ZHANGXU_UPDATE_TICKET"] = json.dumps([asdict(ticket), os.getpid(), bool(restart)])
    subprocess.Popen(
        [str(stage / "agent" / EXE), "--finish-update"],
        cwd=stage,
        env=env,
        creationflags=subprocess.CREATE_NO_WINDOW,
        close_fds=True,
    )


def _wait(pid):
    """只等待启动本进程的 Studio 正常退出，绝不结束其他实例。"""
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x100000, False, pid)
    if not handle:
        require(ctypes.get_last_error() == 87, "无法确认 Studio 已退出。")
        return
    try:
        require(kernel.WaitForSingleObject(handle, 60000) == 0, "Studio 尚未关闭，已取消更新。")
    finally:
        kernel.CloseHandle(handle)


def finish():
    """仅文件夹版的私有更新副本可进入此入口。安装位置和命令都是固定的。"""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return 2
    try:
        data, pid, restart = json.loads(os.environ.pop("ZHANGXU_UPDATE_TICKET", ""))
        ticket = Ticket(**data)
        agent = Path(sys.executable).absolute().parent
        stage = agent.parent
        app = stage.parent / NAME
        require(
            ticket.old == VERSION
            and _stage(app, ticket) == stage
            and agent.name == "agent"
            and type(pid) is int
            and pid > 0
            and type(restart) is bool,
            UNSAFE,
        )
        verify(agent, ticket.old, ticket.before, agent=True)
    except Exception:
        return 2
    ok = False
    try:
        _wait(pid)
        switch(app, ticket, _probe)
        ok = True
    except Exception:
        # 无法自动恢复时保留 previous 供用户找回，禁止清理。
        if not app.is_dir():
            import ctypes

            ctypes.windll.user32.MessageBoxW(
                0, "未能完成更新。旧版保存在\n" + str(stage / "previous"), NAME, 0x10
            )
            return 3
    try:
        with (stage / "result.json").open("x", encoding="utf-8") as f:
            json.dump({"ticket": asdict(ticket), "ok": ok}, f)
        if restart:
            verify(app, ticket.new if ok else ticket.old, ticket.after if ok else ticket.before)
            subprocess.Popen(
                [str(app / EXE)], cwd=app, env=_new_env(), creationflags=subprocess.CREATE_NO_WINDOW
            )
    except Exception:
        return 3
    return 0 if ok else 1


def collect(app):
    """仅在重启的工作台已进入事件循环后回收。若任何清单不匹配，保留全部现场。"""
    messages = []
    for path in app.parent.glob(".zhangxu-update-*"):
        if not STAGE.fullmatch(path.name):
            continue
        result = path / "result.json"
        try:
            if not result.is_file() or not _normal(result) or result.stat().st_size > 2048:
                continue
            _safe_root(path)
            info = json.loads(result.read_bytes())
            ticket = Ticket(**info["ticket"])
            ok = info["ok"]
            require(_stage(app, ticket) == path and type(ok) is bool, UNSAFE)
            expected = ticket.after if ok else ticket.before
            verify(app, ticket.new if ok else ticket.old, expected)
            old = path / ("previous" if ok else "payload")
            verify(old, ticket.old if ok else ticket.new, ticket.before if ok else ticket.after)
            verify(path / "agent", ticket.old, ticket.before, agent=True)
            require({f.name for f in path.iterdir()} == {old.name, "agent", "result.json"}, UNSAFE)
            _remove_tree(path / "agent", path)
            _remove_tree(old, path)
            result.unlink()
            path.rmdir()
            messages.append(
                "已更新到 " + ticket.new + "，原有偏好与风格已保留。"
                if ok
                else "安装未完成，已保留原版。请关闭其他章序窗口，再检查更新。"
            )
        except (OSError, ValueError, TypeError, KeyError, UpdateError):
            messages.append("检测到未完成的更新。为保护文件，未继续替换。")
    return messages
