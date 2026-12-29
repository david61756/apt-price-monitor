"""공개 렌더가 로컬 매물과 관심 매물번호를 포함하지 않는지 검사."""
from pathlib import Path
from tempfile import TemporaryDirectory

import monitor
from dashboard import render_dashboard

cfg = monitor.load_config()
c = cfg["complexes"][0]
c["watch"] = ["PRIVATE_WATCH"]
q = {"complex": c["name"], "area": c["areas"][0], "article_no": "PRIVATE_ID"}
qs = {"quotes": {"PRIVATE_ID": q}, "last_error": "PRIVATE_ERROR"}
with TemporaryDirectory() as tmp:
    path = Path(tmp) / "index.html"
    for local in (False, True):
        render_dashboard({}, cfg, path, qs, local=local)
        html = path.read_text()
        for token in ("PRIVATE_ID", "PRIVATE_WATCH", "PRIVATE_ERROR", "manualComplex"):
            assert (token in html) == local, token
    try:
        render_dashboard({}, cfg, monitor.DASHBOARD_PATH.parent / "forbidden.html", qs, local=True)
    except ValueError:
        pass
    else:
        raise AssertionError("docs에 로컬 출력 허용됨")
print("공개·로컬 분리 검사 통과")
