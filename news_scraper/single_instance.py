"""수집기 중복 실행 방지 — OS 파일 잠금.

잠금은 프로세스가 살아 있는 동안만 유지되고, 죽으면 OS 가 자동으로 푼다
(PID 파일 존재 여부에는 의존하지 않는다 — 낡은 파일 문제 없음).
main.py 와 run_scheduler.py 는 둘 다 스케줄러를 돌리므로 같은 이름을 쓴다.
"""

import logging
import os
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

# 저장소 루트 (CWD 와 무관)
_REPO_ROOT = Path(__file__).resolve().parent.parent

# 잠금 핸들 — GC 로 닫혀 잠금이 풀리지 않도록 모듈 전역에 보관
_held_fds = {}


def _try_lock(fd: int) -> bool:
    """fd 의 0번 바이트에 배타 비차단 잠금. 성공 True / 이미 잠김 False."""
    try:
        if os.name == "nt":
            import msvcrt
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def acquire_single_instance_lock(name: str = "collector", lock_path=None) -> bool:
    """잠금 획득. 성공 True, 다른 프로세스가 이미 쥐고 있으면 False.

    lock_path 는 테스트용 주입 경로 (기본: 저장소 루트의 newsquant_<name>.lock).
    """
    path = Path(lock_path) if lock_path else _REPO_ROOT / f"newsquant_{name}.lock"
    key = str(path)
    if key in _held_fds:
        return True  # 이 프로세스가 이미 보유

    # 잘라내지 않고 연다 (다른 보유자의 내용을 건드리지 않음)
    fd = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o644)
    if not _try_lock(fd):
        os.close(fd)
        return False

    _held_fds[key] = fd
    try:
        # 사람이 볼 수 있게 PID 기록 — 0번 바이트는 잠금 영역이라 1번부터 쓴다
        os.lseek(fd, 1, os.SEEK_SET)
        os.ftruncate(fd, 1)
        os.write(fd, f"{os.getpid()}\n".encode())
    except OSError:
        pass  # PID 기록 실패는 무시 — 잠금이 진실
    return True


def release_single_instance_lock(name: str = "collector", lock_path=None) -> None:
    """잠금 해제 (테스트용 — 실제 실행에서는 프로세스 종료 시 OS 가 해제)."""
    path = Path(lock_path) if lock_path else _REPO_ROOT / f"newsquant_{name}.lock"
    fd = _held_fds.pop(str(path), None)
    if fd is not None:
        os.close(fd)  # 핸들을 닫으면 OS 잠금도 풀린다


def exit_if_already_running(name: str = "collector") -> None:
    """이미 실행 중이면 안내 후 종료(exit 1). 엔트리포인트 맨 앞에서 호출."""
    if not acquire_single_instance_lock(name):
        msg = "NewsQuant 수집기가 이미 실행 중입니다. 이 창은 종료합니다."
        logger.error(msg)
        print(msg)  # cp949 콘솔에서도 찍히도록 '—' 같은 문자는 쓰지 않는다
        sys.exit(1)
