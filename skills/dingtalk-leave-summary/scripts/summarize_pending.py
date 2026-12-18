#!/usr/bin/env python3
"""解析 dws oa approval list-pending 的 JSON 输出，汇总休班审批。

用法:
    python3 summarize_pending.py <json_file>

输入 JSON 文件为以下命令的输出（dws 输出可能带非 JSON 前缀，脚本自动截取第一个 '{'）:
    dws oa approval list-pending --verbose --format json > /tmp/oa_pending.json

输出（stdout）:
    1. 按天休班人数汇总（日期 + 星期几 + 人名列表，按人数降序）
    2. 全部提交人审批提交顺序（从早到晚，覆盖所有单据，同秒标注并列）
    3. 提交人清单（按首次提交时间排序，一人多单合并显示）
"""
import json
import re
import sys
import datetime
from collections import defaultdict
from datetime import date, timedelta

WEEK = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']


def main():
    raw = open(sys.argv[1]).read()
    data = json.loads(raw[raw.find('{'):])
    vals = (data.get('result') or {}).get('values') or []
    print(f'待审批总数: {len(vals)}')
    if not vals:
        print('（当前无待处理审批）')
        return

    day_people = defaultdict(set)   # 'YYYY-MM-DD' -> {提交人}
    rows = []                       # (提交时间, 提交人, 日期区间描述, 时长, 事由, 覆盖日期)
    others = []                     # 非请假类审批（补卡、报销等），单独列出不参与休班统计
    for v in vals:
        ts = int(v['processCreateTime']) / 1000
        t = datetime.datetime.fromtimestamp(ts, datetime.timezone(datetime.timedelta(hours=8)))
        f = v['formMassage']
        m1 = re.search(r'开始时间:(\d{4}-\d{2}-\d{2}) (上午|下午)', f)
        m2 = re.search(r'结束时间:(\d{4}-\d{2}-\d{2}) (上午|下午)', f)
        if not (m1 and m2):
            others.append((t, v['originatorName'], v['title'], f.replace('<br>', '; ')))
            continue
        d1, p1 = m1.group(1), m1.group(2)
        d2, p2 = m2.group(1), m2.group(2)
        a, b = date.fromisoformat(d1), date.fromisoformat(d2)
        span_days = []
        d = a
        while d <= b:
            key = d.isoformat()
            day_people[key].add(v['originatorName'])
            span_days.append(key)
            d += timedelta(days=1)
        reason = f.split('请假事由:')[-1]
        duration_m = re.search(r'时长:([0-9.]+天)', f)
        rows.append((t, v['originatorName'],
                     f'{d1[5:]} {p1} ~ {d2[5:]} {p2}',
                     duration_m.group(1) if duration_m else '?',
                     reason, span_days))

    print('\n--- 按天休班人数（人数降序） ---')
    ranked = sorted(day_people.items(), key=lambda x: (-len(x[1]), x[0]))
    for k, people in ranked:
        print(f'{k[5:]}（{WEEK[date.fromisoformat(k).weekday()]}）: {len(people)} 人 -> {sorted(people)}')

    print('\n--- 全部提交人审批提交顺序（从早到晚，覆盖全部单据） ---')
    rows.sort()
    for i, (t, n, span, dur, reason, _) in enumerate(rows, 1):
        # 同秒提交的多个单据标注为并列
        tie = ''
        if i > 1 and t == rows[i - 2][0]:
            tie = ' [并列]'
        elif i < len(rows) and t == rows[i][0]:
            tie = ' [并列]'
        print(f'{i:>2}. {t.strftime("%m-%d %H:%M:%S")}  {n}{tie}  |  {span}  |  {dur}  |  {reason}')

    print('\n--- 提交人清单（按各自首次提交时间排序，一人多单合并） ---')
    first_time = {}
    person_rows = defaultdict(list)
    for t, n, span, dur, reason, _ in rows:
        first_time[n] = min(first_time.get(n, t), t)
        person_rows[n].append(f'{span}({dur})')
    for i, n in enumerate(sorted(first_time, key=lambda x: first_time[x]), 1):
        print(f'{i:>2}. {first_time[n].strftime("%H:%M:%S")}  {n}  |  {len(person_rows[n])} 单: ' + '; '.join(person_rows[n]))

    if others:
        print('\n--- 其他审批（非请假，不计入休班统计） ---')
        for t, n, title, detail in sorted(others):
            print(f'{t.strftime("%m-%d %H:%M:%S")}  {n}  |  {title}  |  {detail}')


if __name__ == '__main__':
    main()
