"""用 measure_pagination.py --resources 复测实际界面与本轮 Word 的资源消耗。"""

from __future__ import annotations

import json
from statistics import median
from time import monotonic, time

import psutil
from PyQt6.QtCore import QTimer, QEventLoop, Qt
from PyQt6.QtTest import QTest

MIB = 1024**2


def cpu(process):
    return sum(process.cpu_times()[:2])


def idle(ms):
    """使用应用自身事件循环，避免在静置期间轮询界面或采样任务管理器。"""
    loop = QEventLoop()
    timer = QTimer()
    timer.setSingleShot(True)
    timer.setTimerType(Qt.TimerType.PreciseTimer)
    timer.timeout.connect(loop.quit)
    timer.start(ms)
    loop.exec()


class ResourceProbe:
    def __init__(self):
        self.main = psutil.Process()
        self.born = time()
        self.started = cpu(self.main)
        self.children = {}
        self.stats = {"logical_cpus": psutil.cpu_count(), "word": {}, "worker": {}}
        self.timer = QTimer()
        self.timer.setInterval(300)
        self.timer.timeout.connect(self.sample)

    def start(self, win):
        self.win = win
        self.timer.start()

    def attach(self, pid, group):
        if not pid or pid in self.children:
            return
        child = psutil.Process(pid)
        if child.create_time() < self.born - 1:
            return
        if group == "word" and child.name().lower() != "winword.exe":
            return
        self.children[pid] = child, group

    def sample(self):
        # 只采集本次请求报告的独立进程，避开用户已经打开的 Word。
        job = self.win._active_proof
        if job:
            try:
                if job.proc:
                    self.attach(job.proc.processId(), "worker")
                for line in (job.root / "events.jsonl").read_text(encoding="utf8").splitlines():
                    self.attach(json.loads(line).get("owned_pid"), "word")
            except (OSError, ValueError, psutil.Error):
                pass
        for process, group in self.children.values():
            try:
                if not process.is_running():
                    continue
                data = self.stats[group]
                mem = process.memory_info()
                data["peak_mib"] = max(data.get("peak_mib", 0), round(getattr(mem, "peak_wset", mem.rss) / MIB, 2))
                data["sampled_cpu_s"] = max(data.get("sampled_cpu_s", 0), round(cpu(process), 4))
            except psutil.Error:
                pass

    def mark(self, label):
        mem = self.main.memory_info()
        self.stats[label] = {
            "rss_mib": round(mem.rss / MIB, 2),
            "private_mib": round(getattr(mem, "private", 0) / MIB, 2),
            "peak_mib": round(getattr(mem, "peak_wset", mem.rss) / MIB, 2),
            "cpu_s": round(cpu(self.main) - self.started, 4),
            "images_mib": round(
                sum(img.sizeInBytes() for v in self.win.stage.views for img in v.cache.values()) / MIB, 2
            ),
        }

    def exercise(self, source, wait, open_and_wait, stamps):
        win = self.win
        a, b = win.stage.views

        def indexed():
            return (
                win.stage.fresh
                and not win._active_proof
                and all(not v.index_timer.isActive() and len(v.anchor.pages) == v.num_pages for v in (a, b))
            )

        def points():
            return [
                {k: (page, rect.getRect()) for k, (page, rect) in view.anchor.locations.items()} for view in (a, b)
            ]

        wait(indexed)
        self.mark("indexed")
        wait(lambda: not win.proof_pool.hosts)
        self.timer.stop()
        idle(1100)
        self.mark("reading")
        t = monotonic()
        start = cpu(self.main)
        idle(8000)
        self.stats["idle_wall_s"] = round(monotonic() - t, 3)
        self.stats["idle_cpu_s"] = round(cpu(self.main) - start, 4)

        # 同样的 53 次跳页与连续回看 5 页。有固定操作间隔，不作帧率使用。
        start = cpu(self.main)
        for i in range(53):
            win.stage.go((7 * i + i // 5) % b.num_pages)
            QTest.qWait(65)
        idle(1000)
        self.mark("browsed")
        for i in range(52, 47, -1):
            win.stage.go((7 * i + i // 5) % b.num_pages)
            QTest.qWait(65)
        idle(800)
        self.stats["browse_cpu_s"] = round(cpu(self.main) - start, 4)
        self.mark("returned")

        original = stamps()
        anchors = points()
        self.stats["locations"] = list(map(len, anchors))
        elapsed = []
        start = cpu(self.main)
        for i in range(5):
            t = monotonic()
            win.open_path(source)
            open_and_wait("reopen_" + str(i + 1), t)
            wait(indexed)
            elapsed.append(round(monotonic() - t, 3))
            if stamps() != original or points() != anchors:
                raise ValueError("重开后文档、分页或文本定位发生变化。")
            idle(150)
        self.stats["five_reopens_cpu_s"] = round(cpu(self.main) - start, 4)
        self.stats["full_reopen_s"] = elapsed
        self.stats["median_full_reopen_s"] = median(elapsed)
        self.mark("final")
        self.stats["unchanged_files_and_locations"] = True
        return self.stats
