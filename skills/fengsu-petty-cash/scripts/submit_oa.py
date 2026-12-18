#!/usr/bin/env python3
"""把备用金申请作为钉钉 OA「付款申请」提交。

封装已验证的完整流程：上传 xls 附件 -> 用高级模式(--request)按控件 id 组装表单
-> 流程预演 -> 发起实例 -> 只读核验附件落点。

设计要点（踩坑固化）：
- 「付款申请」模板有两个 label 均为「附件」的控件：套件内隐藏字段
  DDAttachment_WOYFSC24YYO 和套件外真正展示字段 DDAttachment_KY3QY8YN。
  必须用高级模式 --request 并给每条 formComponentValue 带 id，把附件挂到
  DDAttachment_KY3QY8YN；简单模式按 label 匹配会错挂到隐藏字段，审批页看不到。
- 所有业务值由调用方（Agent）在向用户汇总确认后传入；本脚本只负责执行与核验。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import date
from decimal import Decimal


PROCESS_CODE = "PROC-6C97241C-CDEB-41F8-BCBE-2E28A32F256E"
DEPT_ID = "583228646"  # 打单客服部，历史备用金单均从该部门发起
ATTACH_FIELD_ID = "DDAttachment_KY3QY8YN"  # 展示用附件控件（套件外）
HIDDEN_ATTACH_ID = "DDAttachment_WOYFSC24YYO"  # 套件内隐藏附件控件，必须留空


def run_dws(args: list[str]) -> dict:
    """调用 dws 命令并要求 JSON 输出，返回解析后的 dict。"""
    cmd = ["dws", *args, "--format", "json"]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"命令失败：{' '.join(cmd)}\nstderr: {proc.stderr.strip()}\nstdout: {proc.stdout.strip()}"
        )
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"dws 输出不是合法 JSON：{proc.stdout[:500]}") from exc
    if data.get("success") is False and "result" not in data:
        raise RuntimeError(f"dws 返回失败：{json.dumps(data, ensure_ascii=False)[:500]}")
    return data


def upload_attachment(xls_path: str, file_name: str) -> dict:
    data = run_dws([
        "oa", "approval", "attachment", "upload",
        "--file", xls_path,
        "--file-name", file_name,
    ])
    payload = data.get("data") or {}
    for key in ("fileId", "spaceId", "fileName", "fileSize", "fileType"):
        if key not in payload:
            raise RuntimeError(f"附件上传返回缺少字段 {key}: {payload}")
    return payload


def build_request(entries: list[dict], attach: dict, pay_date: str) -> dict:
    total = sum((Decimal(str(e["amount"])) for e in entries), Decimal("0"))
    payees = "".join(e["name"] for e in entries)  # 历史习惯：姓名直接连写，无分隔符

    attach_value = json.dumps([{
        "spaceId": str(attach["spaceId"]),
        "fileName": attach["fileName"],
        "fileSize": str(attach["fileSize"]),
        "fileType": attach["fileType"],
        "fileId": str(attach["fileId"]),
    }], ensure_ascii=False)

    return {
        "processCode": PROCESS_CODE,
        "deptId": DEPT_ID,
        "formComponentValues": [
            {"id": "付款事由", "name": "付款事由", "value": "客服备用金申请"},
            {"id": "付款总额", "name": "付款总额", "value": format(total, "f")},
            {"id": "付款方式", "name": "付款方式", "value": "银行存款"},
            {"id": "支付日期", "name": "支付日期", "value": pay_date},
            {"id": "支付对象", "name": "支付对象", "value": payees},
            {"id": ATTACH_FIELD_ID, "name": "附件", "value": attach_value},
        ],
    }


def forecast(request: dict) -> list[str]:
    # forecast 接口的 formComponentValues 需多包一层二维数组
    payload = dict(request)
    payload["formComponentValues"] = [request["formComponentValues"]]
    data = run_dws([
        "oa", "approval", "forecast-process",
        "--request", json.dumps(payload, ensure_ascii=False),
    ])
    result = data.get("result") or {}
    if not result.get("forecastSuccess"):
        raise RuntimeError(f"流程预演失败：{json.dumps(data, ensure_ascii=False)[:500]}")
    return [node.get("activityName", "?") for node in result.get("workflowActivityRuleVOs", [])]


def create_instance(request: dict) -> str:
    data = run_dws([
        "oa", "approval", "create-instance",
        "--request", json.dumps(request, ensure_ascii=False),
        "--yes",
    ])
    result = data.get("result")
    if not isinstance(result, str) or not result:
        raise RuntimeError(f"发起审批未返回实例 ID：{json.dumps(data, ensure_ascii=False)[:500]}")
    return result


class DuplicateError(RuntimeError):
    """已存在内容相同的在途审批，拒绝重复发起。"""


DUPLICATE_KEYS = ("付款事由", "付款总额", "付款方式", "支付日期", "支付对象")


def check_duplicates(request: dict) -> list[str]:
    """查当天该模板下仍在流转(RUNNING)的实例，返回与本次关键字段完全相同的实例 ID。

    只做只读查询，不改任何单据。已终止(TERMINATED)的单不算重复，可重新发起。
    """
    today = date.today().isoformat()
    data = run_dws([
        "oa", "approval", "list-initiated",
        "--process-code", PROCESS_CODE,
        "--start", f"{today}T00:00:00+08:00",
        "--end", f"{today}T23:59:59+08:00",
        "--cursor", "0",
        "--limit", "20",
    ])
    result = data.get("result") or {}
    running = [
        inst for inst in result.get("processInstanceList", [])
        if inst.get("processInstanceStatus") == "RUNNING"
    ]
    if not running:
        return []

    want = {
        v["id"]: v["value"]
        for v in request["formComponentValues"]
        if v["id"] in DUPLICATE_KEYS
    }
    duplicates: list[str] = []
    for inst in running:
        detail = run_dws(["oa", "approval", "detail", "--instance-id", inst["processInstanceId"]])
        fields = {
            v.get("id"): v.get("value")
            for v in (detail.get("result") or {}).get("formValueVOS", [])
        }
        if all(str(fields.get(k, "")) == str(val) for k, val in want.items()):
            duplicates.append(inst["processInstanceId"])
    return duplicates


def verify(instance_id: str, expect_attach_value: str) -> dict:
    data = run_dws(["oa", "approval", "detail", "--instance-id", instance_id])
    result = data.get("result") or {}
    fields = {v.get("id"): v for v in result.get("formValueVOS", [])}

    shown = fields.get(ATTACH_FIELD_ID, {}).get("value")
    hidden = fields.get(HIDDEN_ATTACH_ID, {}).get("value")
    attach_ok = bool(shown) and str(shown) == expect_attach_value and not hidden

    return {
        "instance_id": instance_id,
        "status": result.get("status"),
        "originator_dept": result.get("originatorDeptName"),
        "attachment_ok": attach_ok,
        "shown_attach_value": shown,
        "hidden_attach_value": hidden,
        "form_values": {
            k: v.get("value")
            for k, v in fields.items()
            if v.get("value") not in (None, "", "[]")
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xls", required=True, help="已生成的备用金申请 xls 路径")
    parser.add_argument("--entries", required=True, help='人员金额 JSON 数组，如 [{"name":"陶惠营","amount":"3000"}]')
    parser.add_argument("--attach-name", help="附件显示文件名（不含扩展名由调用方给全名）")
    parser.add_argument("--pay-date", default=date.today().isoformat(), help="支付日期 yyyy-MM-dd，默认今天")
    parser.add_argument("--allow-duplicate", action="store_true",
                        help="显式允许重复提交；仅当用户明确知晓已有相同在途审批并要求再提交时使用")
    args = parser.parse_args()

    try:
        entries = json.loads(args.entries)
        if not isinstance(entries, list) or not entries:
            raise ValueError("--entries 必须是非空数组")
        for e in entries:
            if "name" not in e or "amount" not in e:
                raise ValueError("--entries 每项需含 name 与 amount")

        # 先组单（不上传、不发起），用表单值查重——避免为重复请求白白上传附件
        probe_attach = {
            "spaceId": "0", "fileName": "probe", "fileSize": "0",
            "fileType": "xls", "fileId": "0",
        }
        probe_request = build_request(entries, probe_attach, args.pay_date)
        if not args.allow_duplicate:
            duplicates = check_duplicates(probe_request)
            if duplicates:
                raise DuplicateError(
                    "已存在内容相同的在途(OA RUNNING)审批，拒绝重复提交："
                    + "、".join(duplicates)
                    + "。如确需再提交，请先确认已处理旧单，或在用户明确同意后加 --allow-duplicate。"
                )

        attach_name = args.attach_name or f"备用金申请_{len(entries)}人_{args.pay_date.replace('-', '')}.xls"
        attach = upload_attachment(args.xls, attach_name)
        request = build_request(entries, attach, args.pay_date)
        nodes = forecast(request)
        instance_id = create_instance(request)
        attach_value = request["formComponentValues"][-1]["value"]
        result = verify(instance_id, attach_value)
    except DuplicateError as exc:
        print(f"重复拦截：{exc}", file=sys.stderr)
        return 3
    except (ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1

    result["workflow_nodes"] = nodes
    result["attachment_id"] = ATTACH_FIELD_ID
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["attachment_ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
