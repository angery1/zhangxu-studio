"""升级的协议、完整性和回退测试。所有模拟安装均位于 pytest 私有临时目录。"""

from __future__ import annotations

from dataclasses import asdict
from hashlib import sha256
from io import BytesIO
import json
from zipfile import ZipFile

import pytest

from studio import NAME, VERSION
from studio import installer as ins, releases as rel


def data(v="7.2.0", binary=b"portable"):
    name = f"ZhangXu-Studio-{v}-Windows-x64.zip"
    release = {
        "tag_name": "v" + v,
        "html_url": f"{rel.BASE}/tag/v{v}",
        "author": {"id": rel.OWNER_ID},
        "prerelease": False,
        "draft": False,
        "body": "新功能",
        "assets": [],
    }
    store = {}
    for key, content in [
        (name, binary),
        ("SHA256SUMS.txt", f"{sha256(binary).hexdigest()}  {name}\n".encode()),
    ]:
        url = f"{rel.BASE}/download/v{v}/{key}"
        store[url] = content
        release["assets"].append(
            {
                "name": key,
                "size": len(content),
                "uploader": {"id": rel.OWNER_ID},
                "state": "uploaded",
                "browser_download_url": url,
                "digest": "sha256:" + sha256(content).hexdigest(),
            }
        )
    return release, store


@pytest.mark.parametrize(
    "old,new,installed",
    [
        ("7.1.0", "7.0.1", False),
        ("7.1.0", "7.1.0", False),
        ("7.9.11", "7.10.0", True),
        ("7.1.9", "7.1.10", True),
    ],
)
def test_strict_numeric_versions(old, new, installed):
    assert bool(rel.parse(data(new)[0], old).archive) == installed


@pytest.mark.parametrize(
    "kind", ["tag", "owner", "draft", "preview", "renamed", "duplicate", "link", "digest", "size", "missing"]
)
def test_reject_unmatched_release(kind):
    sample, _ = data()
    a = sample["assets"][0]
    if kind == "tag":
        sample["tag_name"] = "v7.2.0-beta"
    if kind == "owner":
        sample["author"]["id"] = 123
    if kind == "draft":
        sample["draft"] = True
    if kind == "preview":
        sample["prerelease"] = True
    if kind == "renamed":
        a.update(name="other.zip")
    if kind == "duplicate":
        sample["assets"].append(a)
    if kind == "link":
        a.update(browser_download_url="https://example.invalid/other")
    if kind == "digest":
        a.update(digest="sha256:" + "0" * 63)
    if kind == "size":
        a.update(size=300 << 20)
    if kind == "missing":
        sample["assets"].pop()
    with pytest.raises(rel.UpdateError):
        rel.parse(sample, "7.0.0")


def test_only_release_files_and_anonymous_http(monkeypatch, tmp_path):
    sample, store = data()
    store[rel.API] = json.dumps(sample).encode()
    addresses = []

    def fake(url):
        addresses.append(url)
        return BytesIO(store[url])

    monkeypatch.setattr(rel, "_open", fake)
    release = rel.latest("7.0.1")
    rel.download(release, tmp_path / "update.zip", lambda *_: None)
    assert addresses == [rel.API, release.sums.url, release.archive.url]
    assert (tmp_path / "update.zip").read_bytes() == b"portable"
    store[release.archive.url] = b"Portable"
    with pytest.raises(rel.UpdateError):
        rel.download(release, tmp_path / "other.zip", lambda *_: None)
    store[release.sums.url] = b"0" * 64 + b"  update.zip"
    with pytest.raises(rel.UpdateError):
        rel.download(release, tmp_path / "bad.zip", lambda *_: None)


@pytest.mark.parametrize(
    "target",
    [
        "http://github.com/file",
        "https://example.invalid/",
        "file:///abc",
        "https://release-assets.githubusercontent.com@example.invalid/a",
    ],
)
def test_misplaced_redirects(target):
    with pytest.raises(rel.UpdateError):
        rel.Redirect().redirect_request(None, None, 302, "", {}, target)


def tiny_tree(root, number):
    (root / "_internal").mkdir(parents=True)
    (root / "_internal" / "base_library.zip").write_bytes(b"stub")
    (root / ins.EXE).write_bytes(number.encode())
    (root / "指南.txt").write_bytes(b"Guide")
    return ins.make_manifest(root, number)


def fake_zip(tmp_path, extra="", number="7.2.0"):
    root = tmp_path / "files"
    tiny_tree(root, number)
    dest = BytesIO()
    with ZipFile(dest, "w") as z:
        for f in root.rglob("*"):
            if f.is_file():
                z.write(f, NAME + "/" + f.relative_to(root).as_posix())
        if extra:
            z.writestr(extra, b"bad")
    return dest.getvalue()


@pytest.mark.parametrize(
    "name",
    [
        "../wrong",
        "/abc",
        "two/..",
        "x/y",
        "_internal\\foo.dll",
        "C:/a",
        "a:foo",
        "aux.txt",
        "nul",
        "name.",
        "A~1.txt",
    ],
)
def test_unexpected_members_never_extracted(tmp_path, name):
    zipdata = fake_zip(tmp_path, NAME + "/" + name)
    with pytest.raises(rel.UpdateError):
        ins.extract(BytesIO(zipdata), tmp_path / "target", "7.2.0")
    assert not (tmp_path / "target").exists()


@pytest.fixture
def package(tmp_path, monkeypatch):
    app = tmp_path / NAME
    stamp = tiny_tree(app, VERSION)
    future = f"{int(VERSION.split('.')[0]) + 1}.0.0"
    payload, store = data(v=future, binary=fake_zip(tmp_path, number=future))
    release = rel.parse(payload, VERSION)
    monkeypatch.setattr(rel, "_open", lambda url: BytesIO(store[url]))
    return app, release, stamp


def test_extras_abort_before_download_or_replace(package):
    app, release, stamp = package
    personal = app / "放在这里的个人文件.docx"
    personal.write_bytes(b"user")
    with pytest.raises(rel.UpdateError):
        ins.prepare(app, release, lambda *_: None)
    assert personal.read_bytes() == b"user" and not list(app.parent.glob(".zhangxu-update-*"))


def test_cancel_download_and_remove_cached_files(package):
    app, release, stamp = package

    def stop(pct, _):
        if pct >= 86:
            raise InterruptedError()

    with pytest.raises(InterruptedError):
        ins.prepare(app, release, stop)
    assert ins.verify(app, VERSION) == stamp
    assert not list(app.parent.glob(".zhangxu-update-*"))
    job = ins.prepare(app, release, lambda *_: None)
    ins.discard(app, job)
    assert not (app.parent / job.token).exists()


@pytest.mark.parametrize("failure", ["success", "after", "before", "extra", "changed", "probe"])
def test_switch_rollback_and_receipt(package, failure):
    app, release, stamp = package
    ticket = ins.prepare(app, release, lambda *_: None)
    stage = app.parent / ticket.token

    def probe(root, _):
        if failure == "probe":
            raise OSError("busy")
        return not (failure == "before" or failure == "after" and root == app)

    if failure == "extra":
        (app / "private.docx").write_bytes(b"mine")
    if failure == "changed":
        (stage / "payload" / ins.EXE).write_bytes(b"modified")
    if failure == "success":
        ins.switch(app, ticket, probe)
        assert ins.verify(app, ticket.new) == ticket.after
        assert ins.verify(stage / "previous", VERSION) == stamp
    else:
        with pytest.raises((rel.UpdateError, OSError)):
            ins.switch(app, ticket, probe)
        if failure == "extra":
            assert (app / "private.docx").read_bytes() == b"mine"
            return
        assert ins.verify(app, VERSION) == stamp
        if failure == "changed":
            return
    (stage / "result.json").write_text(json.dumps({"ticket": asdict(ticket), "ok": failure == "success"}))
    assert len(ins.collect(app)) == 1
    assert not stage.exists()


def test_old_backup_with_unexpected_file_is_not_cleaned(package):
    app, release, _ = package
    ticket = ins.prepare(app, release, lambda *_: None)
    stage = app.parent / ticket.token
    ins.switch(app, ticket, lambda *_: True)
    extra = stage / "previous" / "private.docx"
    extra.write_bytes(b"mine")
    (stage / "result.json").write_text(json.dumps({"ticket": asdict(ticket), "ok": True}))
    assert ins.collect(app) and extra.read_bytes() == b"mine"
