"""수집기 중복 실행 방지(OS 파일 잠금) 테스트 — 별도 프로세스로 검증."""
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

_SNIPPET = (
    "import sys; sys.path.insert(0, sys.argv[1]);"
    "from news_scraper.single_instance import acquire_single_instance_lock as a;"
    "ok = a(lock_path=sys.argv[2]);"
    "print('ACQUIRED' if ok else 'BUSY');"
    "sys.stdout.flush();"
    "sys.stdin.readline() if len(sys.argv) > 3 else None"
)


def _spawn(lock, hold=False):
    args = [sys.executable, "-c", _SNIPPET, str(REPO), str(lock)] + (["hold"] if hold else [])
    return subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)


def _try(lock):
    p = _spawn(lock)
    out, _ = p.communicate(timeout=30)
    return out.strip()


def test_second_process_blocked_then_succeeds_after_release(tmp_path):
    lock = tmp_path / "t.lock"
    holder = _spawn(lock, hold=True)
    try:
        assert holder.stdout.readline().strip() == "ACQUIRED"
        assert _try(lock) == "BUSY"
        assert _try(lock) == "BUSY"
    finally:
        holder.stdin.write("\n")
        holder.stdin.flush()
        holder.wait(timeout=30)
    assert _try(lock) == "ACQUIRED"


def test_lock_released_when_holder_killed(tmp_path):
    lock = tmp_path / "t.lock"
    holder = _spawn(lock, hold=True)
    assert holder.stdout.readline().strip() == "ACQUIRED"
    assert _try(lock) == "BUSY"
    holder.kill()
    holder.wait(timeout=30)
    assert _try(lock) == "ACQUIRED"  # 낡은 파일이 남아 있어도 막지 않음


def test_same_process_reacquire_and_release(tmp_path):
    from news_scraper.single_instance import (
        acquire_single_instance_lock, release_single_instance_lock)
    lock = tmp_path / "t.lock"
    assert acquire_single_instance_lock(lock_path=lock)
    assert acquire_single_instance_lock(lock_path=lock)
    assert _try(lock) == "BUSY"
    release_single_instance_lock(lock_path=lock)
    assert _try(lock) == "ACQUIRED"
