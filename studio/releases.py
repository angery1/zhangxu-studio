"""读取本项目 GitHub 正式版。无遥测，不读取用户文档、仓库登录信息或浏览器凭据。"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import socket
import ssl
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request, HTTPSHandler

from . import VERSION

REPO = "angery1/zhangxu-studio"
OWNER_ID = 112261203
BASE = f"https://github.com/{REPO}/releases"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
CDN = frozenset(
    {
        "release-assets.githubusercontent.com",
        "objects.githubusercontent.com",
        "github-releases.githubusercontent.com",
    }
)
HASH = re.compile(r"[a-f0-9]{64}")
MODES = {"manual": "手动检查", "notify": "自动检查，有新版时提醒", "install": "自动下载，退出后安装"}


class UpdateError(Exception):
    pass


def require(condition, msg):
    if not condition:
        raise UpdateError(msg)


def version(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"(?:0|[1-9]\d{0,5})(?:\.(?:0|[1-9]\d{0,5})){2}", value, re.ASCII
    ):
        raise UpdateError("正式版版本号格式不正确。")
    return tuple(int(x) for x in value.split("."))


@dataclass(frozen=True)
class Asset:
    name: str
    size: int
    sha: str
    url: str


@dataclass(frozen=True)
class Release:
    number: str
    page: str
    notes: str
    archive: Asset | None = None
    sums: Asset | None = None


def parse(data, current=VERSION):
    msg = "发布信息与章序正式版不匹配，已停止更新。"
    require(isinstance(data, dict) and data.get("draft") is False and data.get("prerelease") is False, msg)
    tag = data.get("tag_name")
    require(isinstance(tag, str) and tag.startswith("v"), msg)
    number = tag[1:]
    newer = version(number) > version(current)
    page = BASE + "/tag/" + tag
    require(
        data.get("html_url") == page
        and isinstance(data.get("author"), dict)
        and data["author"].get("id") == OWNER_ID,
        msg,
    )
    notes = data.get("body") or ""
    require(isinstance(notes, str), msg)
    notes = notes[:6000].strip()
    if not newer:
        return Release(number, page, notes)

    def asset(name, limit):
        items = data.get("assets")
        require(isinstance(items, list), msg)
        matched = [a for a in items if isinstance(a, dict) and a.get("name") == name]
        require(len(matched) == 1, "新版尚未提供匹配的 Windows 安装包和校验表，请稍后重试。")
        a = matched[0]
        url = BASE + "/download/" + tag + "/" + name
        require(a.get("state") == "uploaded" and a.get("browser_download_url") == url, msg)
        require(isinstance(a.get("uploader"), dict) and a["uploader"].get("id") == OWNER_ID, msg)
        size = a.get("size")
        digest = a.get("digest")
        require(type(size) is int and 0 < size <= limit, msg)
        require(
            isinstance(digest, str) and digest.startswith("sha256:") and HASH.fullmatch(digest[7:]),
            "GitHub 未返回有效的 SHA-256 校验值，未下载更新。",
        )
        return Asset(name, size, digest[7:], url)

    return Release(
        number,
        page,
        notes,
        asset(f"ZhangXu-Studio-{number}-Windows-x64.zip", 256 << 20),
        asset("SHA256SUMS.txt", 65536),
    )


class Redirect(HTTPRedirectHandler):
    max_redirections = 4

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        require(
            target.scheme == "https" and target.netloc in CDN and req.full_url != API,
            "发布文件重定向到了非预期地址。",
        )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url):
    require(url == API or url.startswith(BASE + "/download/v"), "无效的更新地址。")
    opener = build_opener(HTTPSHandler(context=ssl.create_default_context()), Redirect())
    headers = {
        "User-Agent": "ZhangXu-Studio",
        "Accept": "application/vnd.github+json" if url == API else "application/octet-stream",
    }
    try:
        return opener.open(Request(url, headers=headers), timeout=12)
    except HTTPError as exc:
        exc.close()
        if exc.code in (403, 429):
            raise UpdateError("GitHub 暂时限制了查询，请稍后再试。") from None
        raise UpdateError(f"无法读取 GitHub 发布文件（HTTP {exc.code}），请稍后重试。") from None
    except (URLError, socket.timeout, ssl.SSLError, OSError):
        raise UpdateError("暂时无法连接 GitHub，请检查网络。离线排版可以继续使用。") from None


def latest(current=VERSION):
    with _open(API) as response:
        payload = response.read(1024 * 1024 + 1)
    require(len(payload) <= 1024 * 1024, "发布信息异常。")
    try:
        return parse(json.loads(payload), current)
    except (ValueError, RecursionError, TypeError):
        raise UpdateError("发布信息无法读取，请稍后再试。") from None


def _receive(asset, stream, progress):
    h = hashlib.sha256()
    total = 0
    deadline = time.monotonic() + 600
    last = -1
    with _open(asset.url) as response:
        while True:
            block = response.read(128 * 1024)
            if not block:
                break
            total += len(block)
            require(total <= asset.size and time.monotonic() < deadline, "下载超时或更新包长度异常。")
            h.update(block)
            stream.write(block)
            pct = total * 85 // asset.size
            if progress and pct != last:
                progress(pct, f"正在下载  {total / 1048576:.1f} / {asset.size / 1048576:.1f} MB")
                last = pct
    require(total == asset.size and h.hexdigest() == asset.sha, "发布文件未通过 SHA-256 核验，已停止安装。")


def download(release, dest: Path, progress):
    from io import BytesIO

    sums = BytesIO()
    _receive(release.sums, sums, None)
    try:
        lines = sums.getvalue().decode("utf-8-sig").splitlines()
    except UnicodeError:
        raise UpdateError("校验表格式错误。") from None
    archive = release.archive
    matches = [x.split() for x in lines if x.split() and x.split()[-1].lstrip("*") == archive.name]
    require(
        len(matches) == 1 and len(matches[0]) == 2 and matches[0][0] == archive.sha,
        "GitHub 和发布校验表的摘要不一致，已停止安装。",
    )
    progress(0, "正在连接发布服务器…")
    with dest.open("xb") as out:
        _receive(archive, out, progress)
    progress(86, "已核对安装包，正在检查文件清单…")
