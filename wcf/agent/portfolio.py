"""The assistant on the portfolio page: answers about the whole VPBank book without opening a case.

It reads only what the Morning Radar already shows on the page (wcf/radar.py): totals per group,
the call list, counts per industry and per starting week. Customers appear only by their code
(DN-SMExxxx), never by name, and nothing that needs the customer's consent (CIC, product choice)
is in it. Questions about one customer's product or CIC are sent to that customer's case page.
"""
import re
from collections import defaultdict

from .. import fmt, radar
from ..privacy import alias

NAMES = {"goi_ngay": "Gọi hôm nay", "hen_lich": "Hẹn lịch", "xac_minh": "Xác minh trước", "theo_doi": "Theo dõi", "khong_can": "Không cần vốn"}
SME = re.compile(r"\b(?:DN-)?(SME\d{4})\b", re.I)
CALL_LIST = 10


def asked_codes(question):
    return list(dict.fromkeys(m.upper() for m in SME.findall(question or "")))[:3]


def _row(r):
    return {"ma": r["alias"], "nganh": r["nganh"], "nhom": NAMES[r["group"]],
            "thieu_tu": fmt.d(r["first_date"]) if r["first_date"] else None,
            "can": fmt.vnd(r["need"]) if r["need"] else "không cần thêm vốn", "noi_gi_khi_goi": r["reason"]}


def portfolio_context(question=None):
    scan = radar.scan()
    rows = scan["rows"]
    by_ind = defaultdict(lambda: {"so_khach": 0, "thieu": 0, "need": 0.0})
    for r in rows:
        x = by_ind[r["nganh"]]
        x["so_khach"] += 1
        x["thieu"] += r["need"] > 0
        x["need"] += r["need"]
    industries = sorted(by_ind.items(), key=lambda kv: -kv[1]["need"])
    found = {r["sme_id"]: r for r in rows}
    codes = asked_codes(question)
    return {
        "pham_vi": f"{scan['total']} khách doanh nghiệp chỉ tư vấn sản phẩm VPBank, dữ liệu chốt ngày 03/12/2026, dự báo số dư 26 tuần",
        "tong": {"so_khach": scan["total"], "so_khach_se_thieu_tien": scan["with_need"], "tong_nhu_cau": fmt.vnd(scan["need"])},
        "nhom": [{"nhom": NAMES[s["group"]], "y_nghia": s["hint"], "so_khach": s["count"],
                  "nhu_cau": fmt.vnd(s["need"]) if s["need"] else "không cần thêm vốn"} for s in scan["summary"]],
        "goi_truoc": [_row(r) for r in rows[:CALL_LIST]],
        "theo_nganh": [{"nganh": n, "so_khach": v["so_khach"], "so_khach_se_thieu_tien": v["thieu"], "nhu_cau": fmt.vnd(v["need"])}
                       for n, v in industries],
        "theo_tuan_bat_dau_thieu": [{"tuan_tu": fmt.d(w["start"]), "so_khach": w["count"], "nhu_cau": fmt.vnd(w["need"])}
                                    for w in scan["by_week"][:8] if w["count"]],
        "khach_duoc_hoi": [_row(found[c]) if c in found else {"ma": alias(c), "ghi_chu": "không thuộc danh mục chỉ tư vấn VPBank, mở hồ sơ để xem"}
                           for c in codes],
        "gioi_han": "Không có CIC, sản phẩm đề xuất hay tên khách: cần khách đồng ý và mở hồ sơ từng khách.",
    }


def answer(ctx, question):
    """Offline answer from the same context: used when no model is set or the model's answer fails the checks."""
    q = (question or "").lower()
    t, L = ctx["tong"], []
    if ctx["khach_duoc_hoi"]:
        for r in ctx["khach_duoc_hoi"]:
            if "ghi_chu" in r:
                L.append(f"{r['ma']}: {r['ghi_chu']}.")
            else:
                L.append(f"{r['ma']} ({r['nganh']}), nhóm {r['nhom'].lower()}: "
                         + (f"thiếu từ {r['thieu_tu']}, cần {r['can']}. " if r["thieu_tu"] else "không cần thêm vốn. ") + r["noi_gi_khi_goi"] + ".")
        L.append("Sản phẩm phù hợp và CIC: mở hồ sơ khách và ghi nhận đồng ý của khách để xem.")
        return "\n".join(L)
    if re.search(r"ngành|nganh|lĩnh vực", q):
        L.append("Ngành có nhu cầu vốn lớn nhất:")
        L += [f"- {x['nganh']}: {x['so_khach_se_thieu_tien']} trong {x['so_khach']} khách sẽ thiếu tiền, cần {x['nhu_cau']}" for x in ctx["theo_nganh"][:5]]
        return "\n".join(L)
    if re.search(r"tuần|tuan|khi nào|bao giờ|thời điểm", q):
        L.append("Số khách bắt đầu thiếu tiền theo tuần:")
        L += [f"- Tuần từ {w['tuan_tu']}: {w['so_khach']} khách, cần {w['nhu_cau']}" for w in ctx["theo_tuan_bat_dau_thieu"]]
        return "\n".join(L)
    if re.search(r"gọi|goi|ưu tiên|trước|hôm nay|liên hệ", q):
        L.append("Nên gọi trước những khách thiếu sớm nhất, rồi đến khách cần nhiều nhất:")
        L += [f"- {r['ma']} ({r['nganh']}): thiếu từ {r['thieu_tu']}, cần {r['can']}" for r in ctx["goi_truoc"][:5] if r["thieu_tu"]]
        L.append("Mở từng hồ sơ để xem phương án và soạn nội dung gọi.")
        return "\n".join(L)
    L.append(f"{t['so_khach_se_thieu_tien']} trong {t['so_khach']} khách sẽ thiếu tiền trong 26 tuần tới, tổng nhu cầu {t['tong_nhu_cau']}.")
    L += [f"- {g['nhom']}: {g['so_khach']} khách, {g['nhu_cau']}" for g in ctx["nhom"] if g["so_khach"]]
    L.append("Có thể hỏi: hôm nay gọi ai trước, ngành nào thiếu nhiều nhất, hoặc hỏi về một mã khách như SME1234.")
    return "\n".join(L)
