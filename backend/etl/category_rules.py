"""Cấu hình phân loại nhóm hàng theo từ khóa và tỷ lệ giá vốn giả định.

LƯU Ý QUAN TRỌNG:
- Bộ dữ liệu UCI Online Retail (#352) không có sẵn cột Nhóm hàng (Category)
  và Giá vốn hàng bán (COGS / UnitCost).
- Các quy tắc từ khóa và tỷ lệ giá vốn (cost_ratio trong khoảng 0.50 - 0.70)
  dưới đây là GIẢ ĐỊNH MÔ PHỎNG CÓ KIỂM SOÁT phục vụ minh họa và kiểm thử hệ thống,
  KHÔNG dùng để kết luận về lợi nhuận thực tế của doanh nghiệp.
- Các mã không phải sản phẩm thật (is_non_product = TRUE) không được tính vào
  nhóm hàng và lợi nhuận gộp.
"""

from __future__ import annotations

# Định nghĩa cố định (tên nhóm, biểu thức regex từ khóa trên Description, tỷ lệ giá vốn giả định)
# Thứ tự ưu tiên từ trên xuống dưới; nếu không khớp từ khóa nào -> gán nhóm "Khác".
CATEGORY_RULES: list[tuple[str, str, float]] = [
    ("Túi xách & Phụ kiện", r"BAG|TOTE|PURSE|LUNCH BOX|SHOPPER|POUCH|WALLET", 0.58),
    ("Nhà bếp & Bàn ăn", r"MUG|CUP|TEA|CAKE|PLATE|BOWL|JAR|GLASS|KITCHEN|CUTLERY|TRAY|SPOON|FORK|BOTTLE", 0.62),
    ("Đèn & Nến trang trí", r"LIGHT|LANTERN|CANDLE|HOLDER|LAMP|T-LIGHT|NIGHT LIGHT", 0.55),
    ("Lễ hội & Sự kiện", r"CHRISTMAS|XMAS|TREE|SANTA|EASTER|PARTY|BUNTING|GARLAND|WRAPPING|RIBBON", 0.52),
    ("Trang trí nhà cửa & Quà tặng", r"HEART|FRAME|SIGN|CLOCK|WALL|HANGING|VINTAGE|BOX|TIN|CUSHION|MIRROR|DOORMAT", 0.60),
    ("Văn phòng phẩm & Giấy gói", r"PEN|PENCIL|CARD|WRAP|PAPER|TAPE|STICKER|NOTEBOOK|BOOK|DIARY|MAGNET", 0.50),
    ("Đồ chơi & Trẻ em", r"TOY|DOLL|GAME|PUZZLE|KIDS|BABY|TEDDY|BALL|BLOCK", 0.64),
    ("Làm vườn & Ngoài trời", r"GARDEN|PLANT|POT|BIRD|SEED|FLOWER|OUTDOOR|WATERING", 0.66),
]

DEFAULT_CATEGORY = "Khác"
DEFAULT_COST_RATIO = 0.65
NON_PRODUCT_CATEGORY = "Non-Product"


def build_category_sql_case(desc_col: str = "description", non_prod_col: str = "is_non_product") -> str:
    """Sinh biểu thức SQL CASE gán nhóm hàng từ Description (bỏ qua mã phi sản phẩm)."""
    lines = [f"CASE WHEN {non_prod_col} THEN '{NON_PRODUCT_CATEGORY}'"]
    for cat_name, pattern, _ in CATEGORY_RULES:
        lines.append(f"    WHEN REGEXP_MATCHES(UPPER({desc_col}), '{pattern}') THEN '{cat_name}'")
    lines.append(f"    ELSE '{DEFAULT_CATEGORY}' END")
    return "\n".join(lines)


def build_cost_ratio_sql_case(cat_col: str = "category", non_prod_col: str = "is_non_product") -> str:
    """Sinh biểu thức SQL CASE ánh xạ tỷ lệ giá vốn giả định theo từng nhóm hàng."""
    lines = [f"CASE WHEN {non_prod_col} THEN NULL"]
    for cat_name, _, ratio in CATEGORY_RULES:
        lines.append(f"    WHEN {cat_col} = '{cat_name}' THEN {ratio}")
    lines.append(f"    ELSE {DEFAULT_COST_RATIO} END")
    return "\n".join(lines)
