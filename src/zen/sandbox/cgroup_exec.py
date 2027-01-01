"""Join a pre-created cgroup before replacing this process with runsc.

This tiny launcher closes the post-Popen attachment race: the process started by
Popen moves itself into the sandbox cgroup before execing runsc. The PID is
preserved across exec, and runsc descendants inherit the cgroup membership.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

_ID = re.compile(r"zen-[A-Za-z0-9_-]{1,58}\\Z")


def _join_cgroup(directory: str) -> None:
    path = Path(directory)
    if not path.is_absolute() or not _ID.fullmatch(path.name):
        raise ValueError("invalid cgroup directory")

    # Resolve and pin the directory before opening cgroup.procs. The caller
    # supplies a path created and validated by DelegatedCgroupManager.
    resolved = path.resolve(strict=True)
    if resolved != path or not resolved.is_dir():
        raise ValueError("cgroup directory is not a canonical directory")

    directory_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    directory_flags |= getattr(os, "O_CLOEXEC", 0)
    directory_flags |= getattr(os, "O_NOFOLLOW", 0)
    dir_fd = os.open(str(resolved), directory_flags)
    try:
        file_flags = os.O_WRONLY | getattr(os, "O_CLOEXEC", 0)
        file_flags |= getattr(os, "O_NOFOLLOW", 0)
        fd = os.open("cgroup.procs", file_flags, dir_fd=dir_fd)
        try:
            payload = f"{os.getpid()}\\n".encode("ascii")
            offset = 0
            while offset < len(payload):
                written = os.write(fd, payload[offset:])
                if written <= 0:
                    raise OSError("short cgroup.procs write")
                offset += written
        finally:
            os.close(fd)

        verify_fd = os.open(
            "cgroup.procs",
            os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0),
            dir_fd=dir_fd,
        )
        try:
            observed = os.read(verify_fd, 16 * 1024).decode("ascii", errors="strict")
        finally:
            os.close(verify_fd)
        if str(os.getpid()) not in observed.split():
            raise OSError("launcher PID was not present in cgroup.procs after attach")
    finally:
        os.close(dir_fd)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) < 4 or args[0] != "--cgroup-dir" or "--" not in args:
        print("ZEN_CGROUP_EXEC_INVALID_ARGUMENTS", file=sys.stderr)
        return 125

    separator = args.index("--")
    if separator != 2 or separator + 1 >= len(args):
        print("ZEN_CGROUP_EXEC_INVALID_ARGUMENTS", file=sys.stderr)
        return 125

    cgroup_dir = args[1]
    command = args[separator + 1 :]
    if not command or not os.path.isabs(command[0]):
        print("ZEN_CGROUP_EXEC_COMMAND_MUST_BE_ABSOLUTE", file=sys.stderr)
        return 125

    try:
        _join_cgroup(cgroup_dir)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"ZEN_CGROUP_EXEC_ATTACH_FAILED:{type(exc).__name__}", file=sys.stderr)
        return 125

    try:
        os.execvpe(command[0], command, os.environ)
    except OSError as exc:
        print(f"ZEN_CGROUP_EXEC_REPLACE_FAILED:{type(exc).__name__}", file=sys.stderr)
        return 126
    return 126


if __name__ == "__main__":
    raise SystemExit(main())
