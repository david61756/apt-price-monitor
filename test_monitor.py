"""monitor.py 등기일·동·거래주체 수집 로직 검증 (네트워크 없이). 실행: python test_monitor.py"""
import xml.etree.ElementTree as ET
from datetime import datetime

import monitor


def chk(name, cond):
    print(("✓" if cond else "✗ 실패:"), name)
    assert cond, name


def item(**kw):
    base = {"aptNm": "서원마을현대홈타운", "aptSeq": "41465-112", "umdNm": "상현동", "excluUseAr": "84.8518",
            "floor": "12", "dealAmount": "107,000", "dealYear": "2026", "dealMonth": "8", "dealDay": "5",
            "buildYear": "2001", "dealingGbn": "중개거래", "cdealType": " ", "cdealDay": " ",
            "aptDong": " ", "rgstDate": " ", "buyerGbn": "개인", "slerGbn": "개인"}
    base.update(kw)
    el = ET.Element("item")
    for k, v in base.items():
        ET.SubElement(el, k).text = v
    return el


# 1) 파싱: 국토부 'YY.MM.DD' 등기일 → ISO, 등기 전은 빈 값
r = monitor._parse_item(item(aptDong="203", rgstDate="26.11.20", slerGbn="법인"), "41465")
chk("등기일 'YY.MM.DD' → 'YYYY-MM-DD'", r["rgst_date"] == "2026-11-20")
chk("동·거래주체 저장", (r["apt_dong"], r["buyer_gbn"], r["sler_gbn"]) == ("203", "개인", "법인"))
r0 = monitor._parse_item(item(), "41465")
chk("등기 전: 등기일·동 빈 값", r0["rgst_date"] == "" and r0["apt_dong"] == "")
chk("형식 오류 등기일은 빈 값", monitor._yymmdd_iso("2026-11-20") == "" and monitor._yymmdd_iso("") == "")
chk("거래 ID는 그대로(기존 state 키와 호환)", monitor.deal_id(r) == "41465-112|2026-08-05|84.8518|12|107000")

# 2) 병합: 미확인 키는 빈 값으로라도 만들고, 새 값은 반영, 있는 값은 빈 값으로 덮지 않음
old = {"apt_seq": "41465-112", "date": "2026-08-05"}             # 필드 추가 전에 저장된 레코드
chk("처음 확인하면 변경으로 침", monitor.merge_reg_fields(old, r0) is True)
chk("미등기여도 rgst_date 키가 생겨 '확인함'이 남음", old.get("rgst_date") == "" and "apt_dong" in old)
chk("같은 값 재확인은 변경 아님", monitor.merge_reg_fields(old, r0) is False)
chk("등기되면 채움", monitor.merge_reg_fields(old, r) is True and old["rgst_date"] == "2026-11-20"
    and old["apt_dong"] == "203")
blank = monitor._parse_item(item(slerGbn="법인"), "41465")      # 같은 거래인데 등기일·동만 빈 값
chk("이미 있는 등기일·동을 빈 값으로 덮지 않음", monitor.merge_reg_fields(old, blank) is False
    and old["rgst_date"] == "2026-11-20" and old["apt_dong"] == "203")

# 3) 재확인 범위: 이번 달부터 끊김 없이 덮은 가장 오래된 달
now = datetime(2026, 12, 15, tzinfo=monitor.KST)
chk("정기 조회(이번 달+지난달)", monitor.reg_coverage_since({"202612", "202611"}, now) == "2026-11-01")
full = set(monitor.target_months(now, 9))
chk("9개월 재확인", monitor.reg_coverage_since(full, now) == "2026-03-01")
chk("중간이 비면 거기서 끊음", monitor.reg_coverage_since({"202612", "202611", "202609"}, now) == "2026-11-01")
chk("이번 달이 없으면 None", monitor.reg_coverage_since({"202611"}, now) is None)

# 4) 전월세 파싱: 보증금 0 월세는 남기고, 둘 다 0이면 드롭
def ritem(**kw):
    base = {"aptNm": "서원마을현대홈타운", "aptSeq": "41465-112", "umdNm": "상현동", "excluUseAr": "84.8518",
            "floor": "9", "deposit": "47,000", "monthlyRent": "0", "dealYear": "2026", "dealMonth": "11",
            "dealDay": "20", "contractType": "갱신", "contractTerm": "26.12~28.12", "preDeposit": "37,000",
            "preMonthlyRent": " ", "useRRRight": "사용"}
    base.update(kw)
    el = ET.Element("item")
    for k, v in base.items():
        ET.SubElement(el, k).text = v
    return el


rr = monitor._parse_rent_item(ritem(), "41465")
chk("전세 파싱(만원·계약구분·종전 보증금)", (rr["deposit"], rr["monthly"], rr["contract_type"], rr["pre_deposit"],
                                     rr["pre_monthly"]) == (47000, 0, "갱신", 37000, None))
chk("무보증 월세는 남김", monitor._parse_rent_item(ritem(deposit="0", monthlyRent="170"), "41465")["monthly"] == 170)
chk("보증금·월세 둘 다 0이면 드롭", monitor._parse_rent_item(ritem(deposit="0"), "41465") is None)

# 5) 전월세 동기화: 최근 2개월만 매번 교체, 옛 달은 한 번만, 실패한 달은 기존 값 유지, 설정 바뀌면 전부 다시
CXS = [{"name": "현대홈타운", "lawd_cd": "41465", "match": ["서원마을현대홈타운"], "areas": [84]}]
calls = []


def fake(lawd, ym, fail=()):
    calls.append(ym)
    if ym in fail:
        raise RuntimeError("timeout")
    return [rr, {**rr, "apt_nm": "다른단지"}]


st = {}
monitor.sync_rents(st, CXS, "k", ["41465"], now, 4, fetch=fake)
chk("처음엔 보관 기간 전체(4개월) 조회", calls == ["202612", "202611", "202610", "202609"])
chk("관심단지만·단지명 태깅", all(len(v) == 1 and v[0]["complex"] == "현대홈타운" for v in st["rents"].values()))
calls.clear()
monitor.sync_rents(st, CXS, "k", ["41465"], now, 4, fetch=fake)
chk("다음부터는 최근 2개월만", calls == ["202612", "202611"])
calls.clear()
done, failed = monitor.sync_rents(st, CXS, "k", ["41465"], now, 4,
                                  fetch=lambda l, ym: fake(l, ym, fail={"202612"}))
chk("실패한 달은 기존 값 유지·실패 보고", failed == ["41465|202612"] and len(st["rents"]["41465|202612"]) == 1)
calls.clear()
cx2 = [{**CXS[0], "areas": [84, 59]}]
monitor.sync_rents(st, cx2, "k", ["41465"], now, 4, fetch=fake)
chk("매칭 규칙이 바뀌면 보관 기간 전체 다시", len(calls) == 4)
monitor.sync_rents(st, cx2, "k", ["41465"], datetime(2027, 2, 1, tzinfo=monitor.KST), 4, fetch=fake)
chk("보관 기간 밖 달은 삭제", "41465|202609" not in st["rents"] and "41465|202702" in st["rents"])
monitor.sync_rents(st, [], "k", [], now, 4, fetch=fake)
chk("config에서 빠진 지역은 정리", st["rents"] == {} and st["rents_sig"] == {})

print("\n모두 통과")
