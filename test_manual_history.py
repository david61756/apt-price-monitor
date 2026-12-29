"""집계 저장, 재조회, 중복 및 백업 회귀 검사. 운영 데이터에는 쓰지 않는다."""
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from manual_history import history
from quote_backup import backup, restore

cfg = {"complexes": [{"naver_id": "1", "areas": [59, 84]}, {"naver_id": "2", "areas": [59]}]}
sale = dict(key="매매 59㎡", n=2, min=50000, median=52000, mean=52000, max=54000, high=54000)
rent = dict(sale, key="전세 59㎡")
now = datetime(2026, 12, 29, 12)
with TemporaryDirectory() as tmp, patch("manual_history.load_config", return_value=cfg):
    root = Path(tmp) / "project"
    path = root / ".local-dashboard/history.sqlite3"

    def save(rows, day=0):
        return history({"id":"1", "rows":rows}, save=True, path=path, now=now+timedelta(days=day))

    assert save([sale, rent, dict(sale, key="매매 84㎡")])["saved"] == 3
    assert save([sale])["saved"] == 0
    changed = dict(sale, min=48000, median=51000, mean=51000)
    delta = save([changed])["records"][0]["delta"]
    assert delta == dict(n=0, min=-2000, median=-1000, mean=-1000, max=0, high=0)
    assert save([changed], 1)["saved"] == 1
    assert not history({"id":"2"}, path=path)["records"]
    for rows in ([], [sale, sale], [dict(sale, key="매매 51㎡")], [dict(sale, raw="x")],
                 [dict(sale, n=0)], [dict(sale, min=99999)]):
        try:
            save(rows)
        except ValueError:
            continue
        raise AssertionError(rows)
    dest = Path(tmp) / "backup"
    restored = Path(tmp) / "restored"
    backup(root, dest)
    restore(dest, restored)
    result = history({"id":"1"}, path=restored / ".local-dashboard/history.sqlite3")
    assert len(result["records"]) == 5
    try:
        restore(dest, restored)
    except FileExistsError:
        pass
    else:
        raise AssertionError("기존 파일 덮어쓰기")
print("수동 이력 및 복원 검사 통과")
