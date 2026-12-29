"""수동 집계 전용. 개별 매물이나 클립보드 원문은 보관하지 않는다."""
import json
import sqlite3
import re
from datetime import datetime
from pathlib import Path
from monitor import KST, load_config

DB = Path(__file__).resolve().parent / ".local-dashboard" / "history.sqlite3"


def validate(row, areas):
    fields = {"key", "n", "min", "median", "mean", "max", "high"}
    if not isinstance(row, dict) or set(row) != fields:
        raise ValueError
    match = re.fullmatch(r"(매매|전세) ([1-9][0-9]{0,3})㎡", str(row["key"]))
    if not match or (areas and int(match[2]) not in areas):
        raise ValueError
    for k in fields - {"key"}:
        x = row[k]
        if k == "high" and x is None:
            continue
        if type(x) not in (int, float) or not 0 < x <= 100_000_000:
            raise ValueError
        if type(x) != int and (k != "median" or not (x*2).is_integer()):
            raise ValueError
    if row["n"] > 100000:
        raise ValueError
    for k in ("median", "mean", "high"):
        if row[k] is not None and not row["min"] <= row[k] <= row["max"]:
            raise ValueError


def history(payload, *, save=False, path=DB, now=None):
    if not isinstance(payload, dict):
        raise ValueError
    nid = payload.get("id")
    c = next((c for c in load_config()["complexes"] if c.get("naver_id") == nid and nid), None)
    if not c:
        raise ValueError
    rows = payload.get("rows", [])
    if not isinstance(rows, list) or (save and not rows):
        raise ValueError
    for row in rows:
        validate(row, c.get("areas"))
    if len({r["key"] for r in rows}) != len(rows):
        raise ValueError
    stamp = (now or datetime.now(KST)).isoformat(timespec="seconds")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    saved = 0
    with sqlite3.connect(path) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS snapshots (
            id INTEGER PRIMARY KEY, nid TEXT NOT NULL, category TEXT NOT NULL,
            stamp TEXT NOT NULL, stats TEXT NOT NULL)""")
        if save:
            db.execute("BEGIN IMMEDIATE")
            for row in rows:
                key = row["key"]
                prev = db.execute("""SELECT stamp, stats FROM snapshots
                    WHERE nid=? AND category=? ORDER BY id DESC LIMIT 1""", (nid, key)).fetchone()
                if prev and prev[0][:10] == stamp[:10] and json.loads(prev[1]) == row:
                    continue
                db.execute("INSERT INTO snapshots(nid,category,stamp,stats) VALUES (?,?,?,?)",
                           (nid, key, stamp, json.dumps(row)))
                saved += 1
        records = []
        previous = {}
        for stamp, stats in db.execute("SELECT stamp,stats FROM snapshots WHERE nid=? ORDER BY id", (nid,)):
            r = json.loads(stats)
            old = previous.get(r["key"])
            delta = {k: r[k]-old[k] for k in ("n","min","median","mean","max","high")
                     if old and old[k] is not None and r[k] is not None}
            records.append(dict(r, stamp=stamp, delta=delta))
            previous[r["key"]] = r
    return {"saved": saved, "records": records[::-1]}
