"""章序 Studio 桌面工作台与独立分页入口。"""

import sys


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--proof-worker":
        from studio.proof import run_job

        return run_job(sys.argv[2])
    if len(sys.argv) == 3 and sys.argv[1] == "--office-check":
        from studio.diagnostics import office_check

        return office_check(sys.argv[2])
    if len(sys.argv) == 3 and sys.argv[1] == "--self-check":
        from studio.diagnostics import run

        return run(sys.argv[2])
    from studio.app import run

    return run()


if __name__ == "__main__":
    raise SystemExit(main())
