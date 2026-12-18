#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把「风速软件代付登记」xlsx 的数据填充到支付宝批量付款文件上传模板(.xls)。

映射规则（可在 --map 中覆盖）：
    序号        -> 自增 1..N（文本，与模板示例一致）
    收款方支付宝账号 -> 源表「支付宝账号」列
    收款方姓名   -> 源表「人员」列
    金额        -> 源表「金额」列（文本，保留最多两位小数，与模板示例一致）
    备注        -> 默认「代付转账」（仅当该行有数据时填写）

用法：
    python3 fill_alipay.py --source 代付登记.xlsx --output 输出.xls
    python3 fill_alipay.py --source 代付登记.xlsx --output 输出.xls --remark 代付转账
    python3 fill_alipay.py --source 代付登记.xlsx --output 输出.xls --name-col 店铺名
"""
import argparse
import datetime as _dt
import os
import re
import sys

try:
    import openpyxl
except ImportError:  # pragma: no cover
    openpyxl = None

try:
    import xlrd
    from xlutils.filter import process, XLRDReader, XLWTWriter
except ImportError:  # pragma: no cover
    xlrd = None
    process = XLRDReader = XLWTWriter = None

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_TEMPLATE = os.path.join(os.path.dirname(HERE), "assets", "支付宝批量付款文件上传模板.xls")

# 源表表头别名（按顺序匹配，去掉空白与全角括号后比较）
HEADER_ALIASES = {
    "account": ["支付宝账号", "支付宝帐号", "支付宝账户", "收款方支付宝账号", "收款支付宝账号"],
    "name": ["人员", "登记人员", "客服", "姓名", "收款方姓名"],
    "amount": ["金额", "代付金额", "付款金额"],
    "remark": ["备注"],
}
# 常见可忽略/辅助列，仅用于识别表头行
KNOWN_HEADERS = set(sum(HEADER_ALIASES.values(), [])) | {
    "文本", "日期", "平台", "ID", "店铺名", "代付店铺信息说明", "活动标签",
    "是否能回帐", "是否能回款", "付款方式", "付款截图", "序号",
}

TEMPLATE_FIRST_DATA_ROW = 2  # 0-based：第 1 行标题、第 2 行表头，第 3 行起填数据
TEMPLATE_COLS = 5  # 序号 / 收款方支付宝账号 / 收款方姓名 / 金额 / 备注


def norm(v):
    """单元格值转字符串并清理首尾空白、换行、全角空格。"""
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v).replace("\u3000", " ").replace("\xa0", " ")
    return s.strip()


def norm_header(v):
    s = norm(v)
    s = re.sub(r"[\s（）()]", "", s)
    return s


def parse_amount(v):
    """返回 (金额文本, 浮点值)；无法解析返回 (None, None)。"""
    if v is None:
        return None, None
    if isinstance(v, bool):
        return None, None
    if isinstance(v, (int, float)):
        num = float(v)
    else:
        s = norm(v).replace(",", "").replace("，", "").replace("¥", "").replace("￥", "").replace("元", "")
        if not s:
            return None, None
        if not re.fullmatch(r"[+-]?\d+(\.\d+)?", s):
            return None, None
        num = float(s)
    if num <= 0:
        return None, None
    txt = f"{num:.2f}".rstrip("0").rstrip(".")
    # 超过两位小数视为异常
    if abs(num - round(num, 2)) > 1e-9:
        return None, None
    return txt, round(num, 2)


def load_source_rows(path, name_col_override=None):
    """读取源 xlsx，返回 (rows, header_info)。rows 为 dict 列表，已跳过空行。"""
    if openpyxl is None:
        raise RuntimeError("缺少 openpyxl，请先执行：python3 -m pip install openpyxl")
    wb = openpyxl.load_workbook(path, data_only=True)

    def find_header(ws):
        max_scan = min(ws.max_row, 15)
        for r in range(1, max_scan + 1):
            vals = [ws.cell(r, c).value for c in range(1, ws.max_column + 1)]
            nvals = [norm_header(v) for v in vals]
            hit = 0
            for key, aliases in HEADER_ALIASES.items():
                if any(a in nvals for a in aliases):
                    hit += 1
            if hit >= 3:
                return r, vals
        return None, None

    ws = None
    header_row = None
    header_vals = None
    for cand in wb.worksheets:
        hr, hv = find_header(cand)
        if hr:
            ws, header_row, header_vals = cand, hr, hv
            break
    if ws is None:
        raise RuntimeError(f"在 {os.path.basename(path)} 中找不到包含「支付宝账号 / 人员 / 金额」的表头行")

    nvals = [norm_header(v) for v in header_vals]

    def locate(aliases):
        for a in aliases:
            if a in nvals:
                return nvals.index(a) + 1
        return None

    cols = {}
    for key, aliases in HEADER_ALIASES.items():
        cols[key] = locate(aliases)

    if name_col_override:
        target = norm_header(name_col_override)
        if target not in nvals:
            raise RuntimeError(f"源表中找不到列「{name_col_override}」，可选表头：{header_vals}")
        cols["name"] = nvals.index(target) + 1

    missing = [k for k in ("account", "name", "amount") if not cols[k]]
    if missing:
        raise RuntimeError(f"源表缺少必要列：{missing}，实际表头：{header_vals}")

    rows = []
    for r in range(header_row + 1, ws.max_row + 1):
        rec = {k: (ws.cell(r, c).value if c else None) for k, c in cols.items()}
        # 整行空 → 跳过
        if all(norm(v) == "" for v in rec.values()):
            continue
        rows.append({
            "row": r,
            "account": norm(rec["account"]).replace(" ", ""),
            "name": norm(rec["name"]),
            "amount_raw": rec["amount"],
            "remark": norm(rec["remark"]) if rec.get("remark") is not None else "",
        })
    header_info = {
        "sheet": ws.title,
        "header_row": header_row,
        "headers": [norm(v) for v in header_vals],
        "cols": cols,
    }
    return rows, header_info


def build_records(rows, remark_text):
    """校验并转换为待写入记录；返回 (records, skipped)。"""
    records, skipped = [], []
    for idx, row in enumerate(rows, start=1):
        amt_txt, amt_val = parse_amount(row["amount_raw"])
        problems = []
        if not row["account"]:
            problems.append("支付宝账号为空")
        if not row["name"]:
            problems.append("收款方姓名（人员）为空")
        if amt_txt is None:
            problems.append(f"金额无效({row['amount_raw']!r})")
        if problems:
            skipped.append({"excel_row": row["row"], "reasons": problems, "raw": row})
            continue
        records.append({
            "no": str(len(records) + 1),
            "account": row["account"],
            "name": row["name"],
            "amount_text": amt_txt,
            "amount": amt_val,
            "remark": remark_text,
            "src_row": row["row"],
        })
    return records, skipped


def fill_template(template_path, output_path, records):
    """在模板副本上写入数据行，保留表头、说明区、合并单元格、列宽与样式。"""
    if xlrd is None or XLWTWriter is None:
        raise RuntimeError("缺少 xlrd/xlutils，请先执行：python3 -m pip install xlrd xlutils")
    rb = xlrd.open_workbook(template_path, formatting_info=True)
    sh = rb.sheet_by_index(0)
    if sh.nrows < TEMPLATE_FIRST_DATA_ROW or sh.ncols < TEMPLATE_COLS:
        raise RuntimeError("模板结构异常：表头两行或前 5 列缺失")

    # 用 xlutils 完整复制模板（样式表 style_list 与源 xf_index 一一对应）
    writer = XLWTWriter()
    process(XLRDReader(rb, os.path.basename(template_path)), writer)
    wtbook = writer.output[0][1]
    styles = writer.style_list
    ws = wtbook.get_sheet(0)
    try:
        ws.cell_overwrite_ok = True
    except Exception:
        pass

    def src_xf(r, c):
        """模板中该位置单元格的样式索引；不存在时回退到首条数据行。"""
        if r < sh.nrows and c < sh.ncols:
            return sh.cell(r, c).xf_index
        return sh.cell(TEMPLATE_FIRST_DATA_ROW, c).xf_index

    for i, rec in enumerate(records):
        r = TEMPLATE_FIRST_DATA_ROW + i
        values = [rec["no"], rec["account"], rec["name"], rec["amount_text"], rec["remark"]]
        for c in range(TEMPLATE_COLS):
            ws.write(r, c, values[c], styles[src_xf(r, c)])

    # 清掉模板里预置的示例序号 / 旧数据（数据行之后、模板原有行范围内，A-E 列）
    last_src_row = max(sh.nrows, TEMPLATE_FIRST_DATA_ROW + len(records))
    for r in range(TEMPLATE_FIRST_DATA_ROW + len(records), last_src_row):
        if r >= sh.nrows:
            break
        for c in range(TEMPLATE_COLS):
            if sh.cell(r, c).ctype != xlrd.XL_CELL_EMPTY and sh.cell(r, c).value != "":
                ws.write(r, c, "", styles[src_xf(r, c)])

    os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)
    wtbook.save(output_path)


def main():
    ap = argparse.ArgumentParser(description="把风速软件代付登记 xlsx 填充为支付宝批量付款模板 xls")
    ap.add_argument("--source", required=True, help="源表：风速软件代付登记 .xlsx")
    ap.add_argument("--output", required=True, help="输出：填好的 .xls 路径")
    ap.add_argument("--template", default=DEFAULT_TEMPLATE, help="支付宝批量付款模板 .xls")
    ap.add_argument("--remark", default="代付转账", help="备注列默认文本（默认：代付转账）")
    ap.add_argument("--name-col", default=None, help="收款方姓名取源表哪一列（默认：人员）")
    ap.add_argument("--allow-empty", action="store_true", help="没有有效记录时也生成文件（默认报错）")
    args = ap.parse_args()

    if not os.path.isfile(args.source):
        print(f"[错误] 源文件不存在：{args.source}", file=sys.stderr)
        sys.exit(2)
    if not os.path.isfile(args.template):
        print(f"[错误] 模板不存在：{args.template}", file=sys.stderr)
        sys.exit(2)

    rows, info = load_source_rows(args.source, args.name_col)
    records, skipped = build_records(rows, args.remark)

    if not records and not args.allow_empty:
        print("[错误] 没有可写入的有效记录。", file=sys.stderr)
        for s in skipped:
            print(f"  - 源表第 {s['excel_row']} 行：{'；'.join(s['reasons'])}", file=sys.stderr)
        sys.exit(3)

    # 支付宝单文件上限 3000 笔
    if len(records) > 3000:
        print(f"[错误] 有效记录 {len(records)} 笔，超过支付宝单文件 3000 笔上限，请拆分源表后分批生成。", file=sys.stderr)
        sys.exit(4)

    fill_template(args.template, args.output, records)

    total = round(sum(r["amount"] for r in records), 2)
    print("=== 支付宝批量付款文件已生成 ===")
    print(f"输出文件：{os.path.abspath(args.output)}")
    print(f"源表工作表：{info['sheet']}（表头在第 {info['header_row']} 行）")
    print(f"字段映射：支付宝账号=源表第{info['cols']['account']}列，收款方姓名=源表第{info['cols']['name']}列，"
          f"金额=源表第{info['cols']['amount']}列，备注=「{args.remark}」")
    print(f"写入笔数：{len(records)} 笔，合计金额：{total:.2f} 元")
    print("明细（序号 | 源表行 | 收款方姓名 | 支付宝账号 | 金额 | 备注）：")
    for r in records:
        print(f"  {r['no']:>3} | 第{r['src_row']}行 | {r['name']} | {r['account']} | {r['amount_text']} | {r['remark']}")
    if skipped:
        print(f"已跳过 {len(skipped)} 行（需人工核对）：")
        for s in skipped:
            print(f"  - 源表第 {s['excel_row']} 行：{'；'.join(s['reasons'])} | 原始：{s['raw']}")
    else:
        print("跳过行：无")


if __name__ == "__main__":
    main()
