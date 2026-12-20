"""English wording for the Vietnamese text inside the organiser's dataset.

Applied once when a table is loaded (wcf/data.py), so every screen, export and prompt reads English.
The dataset files are not changed. Company names are proper names and stay as they are; codes stay codes.
A value with no entry here is shown as it is, so a new dataset never breaks: add the entry when it appears.
"""
import re

INDUSTRY = {
    "Chế biến thực phẩm": "Food processing", "Phân phối dược phẩm": "Pharmaceutical distribution",
    "Logistics và vận tải": "Logistics and transport", "Phân phối hàng tiêu dùng": "Consumer goods distribution",
    "Bao bì và nhựa": "Packaging and plastics", "Ẩm thực và đồ uống": "Food and beverage",
    "Nông sản và chế biến": "Agricultural products", "Xây dựng và MEP": "Construction and MEP",
    "Cơ khí chế tạo": "Mechanical engineering", "Gỗ và nội thất": "Wood and furniture",
    "Bán lẻ trên sàn thương mại điện tử": "E-commerce marketplace retail", "Dịch vụ B2B": "B2B services",
    "Dệt may gia công": "Textile and garment processing",
}
HOUSEHOLD = "Household business"
LEGAL_FORM = {"TNHH MTV": "Single-member LLC", "TNHH": "LLC", "CP": "Joint-stock company", "DNTN": "Private enterprise",
              "Hộ kinh doanh": HOUSEHOLD}
PROVINCE = {
    "Bình Dương": "Binh Duong", "Thành phố Hồ Chí Minh": "Ho Chi Minh City", "Bắc Ninh": "Bac Ninh", "Hà Nội": "Hanoi",
    "Đà Nẵng": "Da Nang", "Đồng Nai": "Dong Nai", "Quảng Ninh": "Quang Ninh", "Đồng Tháp": "Dong Thap", "Long An": "Long An",
    "Khánh Hòa": "Khanh Hoa", "Hưng Yên": "Hung Yen", "An Giang": "An Giang", "Hải Phòng": "Hai Phong", "Lâm Đồng": "Lam Dong",
    "Cần Thơ": "Can Tho",
}
COUNTERPARTY = {
    "Khách hàng siêu thị chuỗi 01": "Supermarket chain buyer 01", "Khách hàng doanh nghiệp FDI 02": "FDI company buyer 02",
    "Khách hàng nhà nhập khẩu 03": "Importer buyer 03", "Khách hàng nhà máy 04": "Factory buyer 04",
    "Khách hàng đại lý 05": "Dealer buyer 05", "Khách hàng sàn thương mại điện tử 01": "E-commerce marketplace buyer 01",
    "Sàn thương mại điện tử - kỳ đối soát": "E-commerce marketplace - settlement cycle",
    "Nhà cung cấp nguyên liệu 01": "Raw material supplier 01", "Nhà cung cấp bao bì 02": "Packaging supplier 02",
    "Nhà phân phối đầu vào 03": "Input distributor 03",
    "Khối lương": "Payroll", "Chủ mặt bằng": "Landlord", "Điện nước": "Utilities", "Chi phí vận hành": "Operating costs",
    "Chủ sở hữu": "Owner",
}
TX_PREFIX = {
    "thu khach hang": "receipt from", "chi nha cung cap": "payment to", "chi luong": "payroll", "chi mat bang": "rent to",
    "chi dien nuoc": "utilities", "chi van hanh khac": "other operating costs", "chi lai vay": "interest to",
    "phi ngan hang": "bank fee", "rut von chu": "owner withdrawal",
}
DOCUMENT = {
    "Giấy chứng nhận đăng ký doanh nghiệp": "Business registration certificate",
    "Giấy ủy quyền tra cứu CIC": "Authorisation to check CIC",
    "Tờ khai thuế 12 tháng gần nhất": "Tax returns, last 12 months",
    "Sao kê tài khoản thanh toán 12 tháng": "Current account statements, 12 months",
    "Báo cáo tài chính năm gần nhất và số liệu tạm": "Latest annual financial statements and interim figures",
    "Giấy chứng nhận đăng ký hộ kinh doanh": "Household business registration certificate",
}
PAIN = {
    "Khách hàng trả chậm hơn điều khoản": "Buyers pay later than agreed terms",
    "Đơn hàng lớn phải ứng nguyên liệu trước khi thu tiền": "Large orders need materials paid for before cash comes in",
    "Chuỗi bán lẻ hoặc siêu thị chiếm dụng vốn": "Retail chains or supermarkets hold on to the money",
    "Sàn thương mại điện tử giữ doanh thu nhiều ngày": "The e-commerce marketplace holds sales proceeds for days",
    "Không có dự báo dòng tiền 13 tuần": "No 13-week cash-flow forecast",
    "Hạn mức ngân hàng đã dùng gần hết": "Bank credit line almost fully used",
    "Không đủ tài sản bảo đảm cho khoản vay mới": "Not enough collateral for a new loan",
    "Hồ sơ đề nghị cấp tín dụng chưa đầy đủ": "Credit application file incomplete",
    "Mùa vụ buộc phải gom nguyên liệu trong một lần": "The season forces buying materials all at once",
    "Chủ doanh nghiệp đang lấy tiền cá nhân đắp tạm": "The owner is plugging gaps with personal money",
    "Phải trả lương đúng hạn dù chưa thu được nợ": "Wages are due before receivables are collected",
    "Nhà cung cấp đe dọa ngừng giao nếu trễ hạn": "Suppliers threaten to stop deliveries if paid late",
    "Có hợp đồng có lãi nhưng không đủ tiền để nhận": "Profitable contracts on offer but not enough cash to take them",
    "Khó so sánh chi phí thực giữa các kênh tài trợ": "Hard to compare the real cost of financing channels",
    "Nợ cũ đã quá hạn, khó được duyệt thêm": "Old debt is overdue, so new credit is hard to get",
    "Doanh thu còn nhưng lợi nhuận vận hành âm": "Sales continue but operating profit is negative",
}
EXPENSE = {
    "Chi lương và bảo hiểm": "Payroll and insurance", "Thuê mặt bằng": "Rent", "Điện, nước, viễn thông": "Utilities and telecom",
    "Vận hành và bán hàng": "Operations and sales", "Lãi vay hạn mức hiện hữu": "Interest on the existing credit line",
}
PROVIDER = {"Ngân hàng đang cấp hạn mức": "Bank providing the existing line", "NhanhVon (tổ chức giả lập)": "NhanhVon (simulated lender)",
            "VonLinhHoat (tổ chức giả lập)": "VonLinhHoat (simulated lender)"}
PRODUCT_NAME = {
    "Giải ngân hạn mức vốn lưu động đang có": "Drawdown of the existing working-capital line",
    "Thấu chi có tài sản bảo đảm": "Secured overdraft", "Thấu chi tín chấp theo dòng tiền": "Unsecured cash-flow overdraft",
    "Vay vốn lưu động ngắn hạn có bảo đảm": "Secured short-term working-capital loan",
    "Vay vốn lưu động tuần hoàn": "Revolving working-capital loan", "Bao thanh toán nội địa": "Domestic factoring",
    "Chiết khấu hóa đơn phải thu": "Receivable invoice discounting",
    "Tài trợ trước giao hàng theo hợp đồng": "Pre-shipment contract financing",
    "Tài trợ chuỗi cung ứng theo người mua": "Buyer-led supply chain finance",
    "Chiết khấu bộ chứng từ xuất khẩu": "Export document discounting", "Vay thời vụ nông nghiệp": "Seasonal agricultural loan",
    "Ứng doanh thu nhà bán trên sàn": "Marketplace seller revenue advance",
    "Vay nhanh tín chấp hạn mức thấp": "Fast unsecured small loan", "Ứng hóa đơn qua nền tảng": "Platform invoice advance",
    "Giải ngân hạn mức VPBank đang có": "Drawdown of the existing VPBank line",
    "Thấu chi VPBank có tài sản bảo đảm": "VPBank secured overdraft", "Thấu chi hóa đơn điện tử VPBank": "VPBank e-invoice overdraft",
    "Bao thanh toán nội địa VPBank": "VPBank domestic factoring", "Tài trợ đơn hàng VPBank": "VPBank purchase order financing",
    "Tài trợ chuỗi cung ứng VPBank": "VPBank supply chain finance",
    "Chiết khấu chứng từ xuất khẩu VPBank": "VPBank export document discounting",
    "Vay thời vụ nông nghiệp VPBank": "VPBank seasonal agricultural loan",
    "Ứng doanh thu nhà bán VPBank": "VPBank marketplace seller advance", "Hạn mức số Grow 500 VPBank": "VPBank Grow 500 digital line",
    "Vay vốn lưu động hộ kinh doanh VPBank": "VPBank household business working-capital loan",
}
PRODUCT_NOTE = {
    "Dùng phần hạn mức đã phê duyệt còn trống. Lãi suất trong bộ dữ liệu là giá đã được gán cho từng SME.":
        "Uses the unused part of a line already in place. The rate in the dataset is the price assigned to each SME.",
    "Hạn mức quay vòng cho thiếu hụt vài tuần. Chỉ nhận bất động sản, máy móc hoặc sổ tiết kiệm.":
        "Revolving line for gaps of a few weeks. Accepts only real estate, machinery or savings books.",
    "Dành cho SME nhóm nợ 1, doanh thu từ 10 tỷ, khoản vay không quá 2 tỷ.":
        "For SMEs in debt group 1 with revenue from VND 10bn; loan up to VND 2bn.",
    "Phù hợp vòng quay 2–6 tháng. Nhận hàng tồn kho hoặc tài sản cứng.":
        "Suits a 2-6 month cycle. Accepts inventory or hard assets.",
    "Tín chấp chỉ khi nhóm nợ 1 và doanh thu trên 20 tỷ; các trường hợp khác cần tài sản.":
        "Unsecured only for debt group 1 and revenue above VND 20bn; otherwise collateral is needed.",
    "Ứng trước hóa đơn đã xác nhận công nợ của khách doanh nghiệp. Không nhận khách lẻ và khoản sàn TMĐT.":
        "Advances on invoices a business buyer has confirmed. Not for retail buyers or marketplace receivables.",
    "Tỷ lệ ứng thấp hơn bao thanh toán BIDV, kỳ hạn ngắn hơn.": "Lower advance rate than BIDV factoring, shorter tenor.",
    "Ứng chi phí thực hiện hợp đồng đã ký với người mua có uy tín. Chưa cần hóa đơn đầu ra.":
        "Advances the cost of a signed contract with a reputable buyer. No sales invoice needed yet.",
    "Chỉ dùng khi người mua mở chương trình tài trợ chuỗi. Giá vốn thấp vì rủi ro bám người mua.":
        "Only when the buyer runs a supply chain programme. Cheap because the risk rests on the buyer.",
    "Ứng bộ chứng từ xuất đã có. Giá trị quy đổi trong bộ dữ liệu dùng tỷ giá minh họa cố định.":
        "Advances on export documents already issued. The dataset converts at a fixed illustrative exchange rate.",
    "Chỉ dành cho ngành nông sản, giải ngân chậm hơn kênh thương mại.":
        "Agricultural businesses only; slower to disburse than commercial channels.",
    "Ứng khoản sàn sắp thanh toán. Không dùng cho công nợ B2B thông thường.":
        "Advances marketplace payouts about to settle. Not for ordinary B2B receivables.",
    "Tổ chức cho vay giả lập, giải ngân trong ngày, trần 1,5 tỷ, nhận nhóm nợ đến nhóm 3.":
        "Simulated lender: same-day disbursement, cap VND 1.5bn, accepts debt groups up to 3.",
    "Tổ chức giả lập. Ứng hóa đơn tỷ lệ thấp, đắt hơn ngân hàng, nhận nhóm nợ đến nhóm 3.":
        "Simulated lender. Low advance rate on invoices, dearer than a bank, accepts debt groups up to 3.",
    "Chỉ dùng khi ngân hàng giao dịch chính là VPBank và còn hạn mức trống.":
        "Only when VPBank is the main bank and the line has room left.",
    "Cùng cơ chế thấu chi có tài sản. Lãi suất tuyệt đối không có trên website nên để minh họa.":
        "Same mechanism as a secured overdraft. No absolute rate on the website, so the rate is illustrative.",
    "Tín chấp trên hóa đơn điện tử. Cần co_hoa_don_dien_tu = 1. Trần đúng số công khai 500 triệu.":
        "Unsecured, based on e-invoices. Needs e-invoicing. Cap is the published VND 500m.",
    "Ứng hóa đơn B2B đã xác nhận. Lãi suất là minh họa vì website không nêu số tuyệt đối.":
        "Advances on confirmed B2B invoices. Rate is illustrative: the website gives no absolute figure.",
    "Ứng chi phí hợp đồng đã ký. Lãi suất là minh họa.": "Advances the cost of a signed contract. Rate is illustrative.",
    "Chỉ khi người mua đã mở chương trình chuỗi. Lãi suất là minh họa.":
        "Only when the buyer runs a supply chain programme. Rate is illustrative.",
    "Website nói có ưu đãi thêm cho doanh nghiệp xuất khẩu nhưng không nêu lãi suất tuyệt đối.":
        "The website mentions extra incentives for exporters but no absolute rate.",
    "Dành cho doanh nghiệp ngành nông sản. Hộ kinh doanh dùng P-VPB-HKD, không dùng sản phẩm này.":
        "For agricultural businesses. Household businesses use P-VPB-HKD instead.",
    "Ứng khoản sàn sắp về. Trần 500 triệu lấy từ Grow 500. Lãi suất không có trên trang nên để minh họa.":
        "Advances marketplace payouts about to arrive. VND 500m cap taken from Grow 500. Rate not published, so illustrative.",
    "Kênh số hạn mức thấp khi doanh nghiệp chưa có hóa đơn điện tử cho thấu chi Hilo. Lãi suất là minh họa.":
        "Small digital line for businesses without e-invoices for the Hilo overdraft. Rate is illustrative.",
    "Chỉ dành cho hộ kinh doanh thuộc ngành ưu tiên đã mã hóa trong bộ dữ liệu, hoạt động từ 6 tháng.":
        "Household businesses in the priority industries coded in the dataset, operating for 6 months or more.",
}
SOURCE_NOTE = {
    "Không lấy từ biểu lãi suất công khai.": "Not taken from a published rate sheet.",
    "Lãi suất lấy từ hạn mức đã gán trên từng hồ sơ, không phải một biểu phí niêm yết.":
        "Rate taken from the line assigned to each file, not from a published tariff.",
    "Website không công bố lãi suất tuyệt đối. Thông cáo 21/10/2026 nêu giảm tới 1,5 điểm phần trăm/năm so với lãi suất đang áp dụng; gói 10.000 tỷ (17/08–31/12/2026) nêu giảm 1%/năm so với lãi suất cơ sở. Dải dưới đây là minh họa để chấm điểm, không phải biểu phí.":
        "The website publishes no absolute rate. The 21/10/2026 release mentions cuts of up to 1.5 percentage points a year from current rates; the VND 10,000bn package (17/08-31/12/2026) mentions 1% a year below the base rate. The range below is illustrative for scoring, not a tariff.",
    "Trang Hilo công bố lãi từ 1,7%/tháng, hạn mức tới 500 triệu, giải ngân sau khoảng 2 ngày. 0,204 là 1,7% × 12 để so sánh với sản phẩm ghi theo năm, không phải lãi suất năm VPBank công bố. Ưu đãi từ 1,5%/tháng chỉ áp dụng 04/04/2026–04/10/2026 nên không dùng tại ngày chốt 03/12/2026.":
        "The Hilo page publishes rates from 1.7% a month, lines up to VND 500m, disbursement after about 2 days. 0.204 is 1.7% x 12 to compare with annual products, not an annual rate VPBank publishes. The promotion from 1.5% a month applies only 04/04/2026-04/10/2026, so it is not used at the 03/12/2026 cut-off.",
    "Grow 500 trên Hi1 công bố hạn mức tới 500 triệu, phê duyệt tự động, hiệu lực trang đến 31/12/2026. Trang không nêu lãi suất. Dải lãi trong file là minh họa. Số ngày giải ngân 2 là minh họa theo cách diễn đạt phê duyệt nhanh.":
        "Grow 500 on Hi1 publishes lines up to VND 500m, automatic approval, page valid until 31/12/2026. No rate published. The rate range in the file is illustrative. 2 days to disburse is illustrative, based on the 'fast approval' wording.",
    "Trần 500 triệu là số Grow 500 công bố. Lãi suất không được công bố. Dải minh họa cố ý cao hơn thấu chi hóa đơn 1,7%/tháng để không biến số giả thành giá chính thức.":
        "The VND 500m cap is the published Grow 500 figure. No rate published. The illustrative range is set deliberately above the 1.7% a month e-invoice overdraft so a made-up number is never read as an official price.",
    "Điều kiện công khai: hộ kinh doanh, cá nhân kinh doanh hoặc chủ doanh nghiệp tư nhân trong ngành trọng điểm, hoạt động liên tục từ 6 tháng, ân hạn gốc tới 12 tháng. Lãi suất tuyệt đối không có trên thông cáo. Trần 2 tỷ và dải lãi là minh họa. Du lịch và thủ công mỹ nghệ nằm trong thông cáo nhưng không có mã ngành trong bộ dữ liệu.":
        "Published conditions: household businesses, individual traders or sole proprietors in priority industries, operating continuously for 6 months, principal grace up to 12 months. No absolute rate in the release. The VND 2bn cap and the rate range are illustrative. Tourism and handicrafts are in the release but have no industry code in the dataset.",
}
OTHER = {"Số dư USD không được tự động cộng vào dự báo VND.": "USD balances are not added to the VND forecast automatically."}

# table -> column -> mapping (or a function)
COLUMNS = {
    "working_capital_cases": {"nganh": INDUSTRY, "loai_hinh": LEGAL_FORM, "tinh_thanh": PROVINCE},
    "sme_profiles": {"nganh": INDUSTRY, "loai_hinh": LEGAL_FORM, "tinh_thanh": PROVINCE},
    "accounts_payable": {"ten_nha_cung_cap": COUNTERPARTY},
    "accounts_receivable": {"ten_khach_hang": COUNTERPARTY},
    "sales_orders": {"ten_khach_hang": COUNTERPARTY},
    "customers": {"ten": COUNTERPARTY},
    "suppliers": {"ten": COUNTERPARTY},
    "bank_transactions": {"doi_tac": COUNTERPARTY, "noi_dung": "tx"},
    "credit_file_items": {"ten_ho_so": DOCUMENT},
    "pain_points": {"mo_ta": PAIN},
    "recurring_expenses": {"ten": EXPENSE},
    "bank_accounts": {"ghi_chu": OTHER},
    "financing_products": {"nha_cung_cap": PROVIDER, "ten_san_pham": PRODUCT_NAME, "mo_ta": PRODUCT_NOTE, "ghi_chu_nguon": SOURCE_NOTE},
}
_TX = re.compile(r"^(" + "|".join(sorted(map(re.escape, TX_PREFIX), key=len, reverse=True)) + r")\s+(.*)$")


def tx_text(v):
    """'thu khach hang Khách hàng siêu thị chuỗi 01' -> 'receipt from Supermarket chain buyer 01'."""
    m = _TX.match(str(v))
    if not m:
        return v
    return f"{TX_PREFIX[m.group(1)]} {COUNTERPARTY.get(m.group(2), m.group(2))}"


def translate(table, df):
    for col, how in COLUMNS.get(table, {}).items():
        if col not in df.columns:
            continue
        if how == "tx":
            df[col] = df[col].map(lambda v: tx_text(v) if isinstance(v, str) else v)
        else:
            df[col] = df[col].map(lambda v, m=how: m.get(v, v) if isinstance(v, str) else v)
    return df
