"""JSON and self-contained HTML rendering for persisted reports."""

from __future__ import annotations

import html
import json
from typing import Any


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _json(value: Any) -> str:
    return _esc(json.dumps(value, ensure_ascii=False, indent=2))


def _table(headers: list[str], rows: list[list[Any]]) -> str:
    head = "".join(f"<th>{_esc(item)}</th>" for item in headers)
    body = "".join("<tr>" + "".join(f"<td>{_esc(item)}</td>" for item in row) + "</tr>"
                   for row in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _metric_table(metrics: list[dict[str, Any]]) -> str:
    rows = []
    for item in metrics:
        rows.append([
            item.get("metric_name"), item.get("metric_version"), item.get("scored_count"),
            item.get("not_applicable_count"), item.get("scoring_failed_count"),
            item.get("execution_failed_count"), item.get("mean"), item.get("median"),
            item.get("min"), item.get("max"), item.get("stddev"), item.get("pass_rate"),
        ])
    return _table(["指标", "版本", "已评分", "NA", "评分失败", "执行失败",
                   "平均", "中位数", "最小", "最大", "标准差", "通过率"], rows)


def _distribution(content: dict[str, Any]) -> str:
    rows = []
    for name, distribution in (content.get("distributions") or {}).items():
        for bucket in distribution.get("buckets", []):
            rows.append([name, bucket["bucket"], bucket["count"]])
    return _table(["指标", "分数区间", "数量"], rows)


def _run_cases(cases: list[dict[str, Any]]) -> str:
    blocks = []
    for case in cases:
        metrics = "".join(
            f"<tr><td>{_esc(item['metric_name'])}</td><td>{_esc(item['score'])}</td>"
            f"<td>{_esc(item['status'])}</td><td>{_esc(item['reason'])}</td></tr>"
            for item in case.get("metric_results", []))
        blocks.append(f"""
<details class="case"><summary>{_esc(case['case_id'])} · {_esc(case['execution_status'])} ·
评分 {_esc(case['scoring_status'])} · {_esc(case['latency_ms'])} ms</summary>
<p><b>问题：</b>{_esc(case['question'])}</p>
<p><b>参考答案：</b></p><pre>{_esc(case['expected_output'])}</pre>
<p><b>实际答案：</b></p><pre>{_esc(case['actual_output'])}</pre>
<p><b>Prompt Context：</b></p><pre>{_esc(case['prompt_context'])}</pre>
<h4>指标</h4><table><thead><tr><th>指标</th><th>分数</th><th>状态</th>
<th>理由</th></tr></thead><tbody>{metrics}</tbody></table>
<h4>标识与证据</h4>
<p>gold_chunk_ids：{_esc(case['gold_chunk_ids'])}<br>
actual_chunk_ids：{_esc(case['actual_chunk_ids'])}<br>
evidence_unit_ids：{_esc(case['evidence_unit_ids'])}<br>
document_ids：{_esc(case['document_ids'])}</p>
<pre>{_json(case['evidence_chunks'])}</pre>
<pre>{_json(case['retrieval_rankings'])}</pre>
</details>""")
    return "".join(blocks)


def _run_body(report: dict[str, Any]) -> str:
    content = report["report_content"]
    run = content
    target = content["target"]
    execution = content["execution"]
    quality = content.get("data_quality", {})
    warnings = "".join(f"<li>{_esc(item)}</li>" for item in quality.get("warnings", []))
    meta = [
        ["Run ID", run["run_id"]], ["Run 名称", run["run_name"]],
        ["状态", run["run_status"]], ["数据集", content["dataset"]["dataset_name"]],
        ["版本", content["dataset"]["version_no"]], ["Target", target["target_name"]],
        ["Snapshot", target["target_snapshot_id"]],
        ["开始/结束", f"{content['execution_times']['started_at']} / "
                     f"{content['execution_times']['finished_at']}"],
        ["总耗时(ms)", content["execution_times"]["total_duration_ms"]],
    ]
    stats = [
        ["总 Case", execution["total_cases"]], ["成功", execution["successful_cases"]],
        ["失败", execution["failed_cases"]], ["完成率", execution["completion_rate"]],
        ["平均耗时(ms)", execution["avg_ms"]], ["P50(ms)", execution["p50_ms"]],
        ["P95(ms)", execution["p95_ms"]], ["P99(ms)", execution["p99_ms"]],
    ]
    return f"""
<h1>RAG 评测报告</h1>
<p class="muted">生成时间：{_esc(report['generated_at'])} · 版本 {_esc(report['report_version'])}</p>
<h2>基本信息</h2>{_table(["字段", "值"], meta)}
<h2>执行统计</h2>{_table(["字段", "值"], stats)}
<h2>指标总览</h2>{_metric_table(content.get('metrics', []))}
<p class="muted">整体均分：{_esc(content['overall']['overall_avg_score'])}；
口径：{_esc(content['overall']['average_scope'])}</p>
<h2>指标分布</h2>{_distribution(content)}
<h2>数据限制</h2><div class="warn"><ul>{warnings}</ul>
<p>{_json(quality.get('retrieval_id_alignment'))}</p></div>
<h2>Case 明细</h2>{_run_cases(report.get('cases', []))}
"""


def _comparison_cases(cases: list[dict[str, Any]]) -> str:
    blocks = []
    for case in cases:
        changes = "".join(
            f"<tr><td>{_esc(item['metric_name'])}</td><td>{_esc(item['baseline_score'])}</td>"
            f"<td>{_esc(item['candidate_score'])}</td><td>{_esc(item['delta'])}</td></tr>"
            for item in case.get("metric_changes", []))
        blocks.append(f"""
<details class="case"><summary>{_esc(case['case_id'])} · {_esc(case['change'])}</summary>
<p><b>问题：</b>{_esc(case['question'])}</p>
<table><thead><tr><th>指标</th><th>Baseline</th><th>Candidate</th>
<th>delta</th></tr></thead><tbody>{changes}</tbody></table>
<p><b>Baseline 答案：</b></p><pre>{_esc(case.get('baseline_answer'))}</pre>
<p><b>Candidate 答案：</b></p><pre>{_esc(case.get('candidate_answer'))}</pre>
<p><b>Baseline 证据：</b></p><pre>{_json(case.get('baseline_evidence'))}</pre>
<p><b>Candidate 证据：</b></p><pre>{_json(case.get('candidate_evidence'))}</pre>
</details>""")
    return "".join(blocks)


def _comparison_body(report: dict[str, Any]) -> str:
    content = report["report_content"]
    baseline = content["baseline"]
    candidate = content["candidate"]
    compatibility = content["compatibility"]
    conclusion = content["conclusion"]
    rows = [[item["metric_name"], item["baseline_avg_score"],
             item["candidate_avg_score"], item["delta"], item["relative_delta"],
             item["paired_cases"], item["improved_count"], item["regressed_count"],
             item["unchanged_count"], item["comparable"]]
            for item in content.get("metrics", [])]
    sides = _table(["字段", "Baseline", "Candidate"], [
        ["Run", baseline["run_id"], candidate["run_id"]],
        ["Target", baseline["target"]["target_name"], candidate["target"]["target_name"]],
        ["状态", baseline["run_status"], candidate["run_status"]],
        ["成功率", baseline["execution"]["success_rate"],
         candidate["execution"]["success_rate"]],
    ])
    warnings = "".join(f"<li>{_esc(item)}</li>" for item in compatibility.get("warnings", []))
    return f"""
<h1>Baseline / Candidate 对比报告</h1>
<p class="muted">{_esc(content['comparison_name'])} · 生成时间：{_esc(report['generated_at'])}</p>
<h2>基本信息</h2>{sides}
<h2>可比性</h2><div class="warn"><ul>{warnings}</ul>
<pre>{_json(compatibility)}</pre></div>
<h2>指标比较</h2>{_table(["指标", "Baseline", "Candidate", "delta", "相对变化",
"配对 Case", "提升", "下降", "持平", "可比"], rows)}
<h2>结论</h2><pre>{_json(conclusion)}</pre>
<h2>逐题比较</h2>{_comparison_cases(report.get('cases', []))}
"""


def to_html(report: dict[str, Any]) -> str:
    body = (_comparison_body(report) if report.get("report_type") == "comparison"
            or report.get("comparison_id") else _run_body(report))
    title = "RAG 评测对比报告" if report.get("comparison_id") else "RAG 评测报告"
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>
body{{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans CJK SC",sans-serif;
max-width:1200px;margin:32px auto;padding:0 24px;color:#1f2937;line-height:1.5}}
h1{{border-bottom:3px solid #2563eb;padding-bottom:8px}} h2{{margin-top:32px;color:#1e40af}}
table{{border-collapse:collapse;width:100%;margin:12px 0;font-size:13px}}
th,td{{border:1px solid #d1d5db;padding:6px 8px;text-align:left;vertical-align:top}}
th{{background:#eff6ff}} pre{{white-space:pre-wrap;word-break:break-word;background:#f8fafc;
padding:12px;border:1px solid #e5e7eb;max-height:420px;overflow:auto;font-size:12px}}
.muted{{color:#6b7280;font-size:13px}} .warn{{border-left:4px solid #f59e0b;
background:#fffbeb;padding:12px 16px;margin:12px 0}} .case{{margin:12px 0;
border:1px solid #d1d5db;border-radius:6px;padding:10px 14px}} summary{{cursor:pointer;
font-weight:600}}
</style></head><body>{body}</body></html>"""
