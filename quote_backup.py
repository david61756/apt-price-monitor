"""로컬 호가 백업 및 비어 있는 경로로 복원. 기존 파일은 덮어쓰지 않는다."""
import argparse
import hashlib
import json
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent
FILES = ("quotes_state.json", ".local-dashboard/history.sqlite3")


def verify(path):
    if path.suffix == ".json":
        data = json.loads(path.read_text())
        if not isinstance(data["quotes"], dict):
            raise ValueError("호가 파일 형식 오류")
        print("개별 매물", len(data["quotes"]))
    else:
        with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("이력 DB 손상")
            print("수동 집계", db.execute("SELECT count(*) FROM snapshots").fetchone()[0])


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def backup(root, dest):
    if dest == root or root in dest.parents:
        raise ValueError("저장소 바깥을 지정하세요")
    dest.mkdir(mode=0o700, parents=True, exist_ok=False)
    checks = {}
    for name in FILES:
        src, target = root / name, dest / name
        if not src.exists():
            continue
        target.parent.mkdir(mode=0o700, exist_ok=True)
        if src.suffix == ".json":
            shutil.copyfile(src, target)
            if digest(src) != digest(target):
                raise ValueError("복사 중 원본 변경")
        else:
            with sqlite3.connect(src) as db, sqlite3.connect(target) as copy:
                db.backup(copy)
        target.chmod(0o600)
        verify(target)
        checks[name] = digest(target)
    if not checks:
        raise ValueError("백업할 데이터가 없습니다")
    (dest / "checks.json").write_text(json.dumps(checks, indent=2))
    print(dest)


def restore(src, root):
    checks = json.loads((src / "checks.json").read_text())
    for name, expected in checks.items():
        if name not in FILES or digest(src / name) != expected:
            raise ValueError("백업 검증 실패")
        verify(src / name)
        if (root / name).exists():
            raise FileExistsError(root / name)
    for name in checks:
        target = root / name
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with target.open("xb") as out:
            target.chmod(0o600)
            out.write((src / name).read_bytes())
        if digest(target) != checks[name]:
            raise ValueError("복원 검증 실패")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--restore", type=Path)
    parser.add_argument("--target", type=Path, default=BASE)
    args = parser.parse_args()
    if args.restore:
        restore(args.restore.resolve(), args.target.resolve())
    else:
        backup(BASE, Path.home() / "apt-monitor-backups" / datetime.now().strftime("%Y%m%d-%H%M%S"))
