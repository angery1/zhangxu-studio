"""章序 Studio 桌面工作台与独立分页入口。"""

import sys


def main():
    if len(sys.argv) == 2 and sys.argv[1] == "--finish-update":
        from studio.installer import finish

        return finish()
    if len(sys.argv) == 3 and sys.argv[1] == "--verify-package":
        try:
            from studio import VERSION
            from studio.app import Studio
            from studio.installer import EXE
            from studio.visual import ASSETS
            from pathlib import Path

            return (
                0
                if (
                    sys.argv[2] == VERSION
                    and Studio
                    and Path(sys.executable).name == EXE
                    and (ASSETS / "demo.docx").is_file()
                )
                else 2
            )
        except Exception:
            return 2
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
