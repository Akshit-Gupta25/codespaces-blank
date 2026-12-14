"""Self-contained HTML report: cost per query and per 10k queries (USD and INR),
the Copilot comparison, the self-hosting proof of concept, and per-case quality."""
from __future__ import annotations

import html
import json
from datetime import datetime
from pathlib import Path
from statistics import mean
from typing import Any

from evals import costs
from evals.metrics_suite import summarize
from evals.runner import load_results

E = html.escape
SERIES = {"aura": "var(--series-1)", "generalist": "var(--series-2)", "copilot": "var(--series-3)"}
SERIES_LABEL = {"aura": "AURA specialized", "generalist": "Generalist (single prompt)", "copilot": "Microsoft Copilot"}
PURPOSE_LABEL = {"router": "Planner (intent router)", "agent": "Specialist", "judge": "Judge", "revision": "Revision (judge feedback)", "generalist": "Generalist"}
CHECKS = ("outcome", "agents", "mode", "depth", "includes", "excludes", "sources", "review")


# --- formatting ---------------------------------------------------------------

def _indian(n: int) -> str:
    s = str(abs(n))
    head, tail = s[:-3], s[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ("-" if n < 0 else "") + ",".join(groups + [tail]) if groups else ("-" if n < 0 else "") + tail


def usd(x: float) -> str:
    if x == 0:
        return "$0"
    if abs(x) < 0.01:
        return f"${x:.4f}"
    if abs(x) < 1:
        return f"${x:.3f}"
    return f"${x:,.2f}" if abs(x) < 1000 else f"${x:,.0f}"


def inr(x: float) -> str:
    if x == 0:
        return "₹0"
    if abs(x) < 1:
        return f"₹{x:.3f}"
    if abs(x) < 1000:
        return f"₹{x:,.2f}"
    return "₹" + _indian(round(x))


def num(x: float) -> str:
    return f"{x:,.0f}"


def pct(x: float) -> str:
    return f"{x * 100:.0f}%"


def money(x_usd: float, pricing: dict[str, Any]) -> str:
    return f'{usd(x_usd)} <span class="inr">{inr(costs.to_inr(x_usd, pricing))}</span>'


# --- charts -------------------------------------------------------------------

def hbar_chart(chart_id: str, title: str, rows: list[tuple[str, dict[str, float]]], series: list[str],
               fmt=num, label_width: int = 230, width: int = 760, tooltip_extra: dict[tuple[str, str], str] | None = None) -> str:
    """Horizontal grouped bars on one linear axis. Rows: (label, {series: value})."""
    bar, gap, row_gap = 12, 2, 14
    group_h = len(series) * bar + (len(series) - 1) * gap
    plot_w = width - label_width - 90
    vmax = max([v for _, vals in rows for v in vals.values()] + [1e-12])
    height = len(rows) * (group_h + row_gap) + 26
    parts = [f'<svg viewBox="0 0 {width} {height}" role="img" aria-labelledby="{chart_id}-t" class="chart">',
             f'<title id="{chart_id}-t">{E(title)}</title>']
    for t in range(5):  # recessive vertical gridlines
        x = label_width + plot_w * t / 4
        parts.append(f'<line x1="{x:.1f}" y1="0" x2="{x:.1f}" y2="{height - 20}" class="grid"/>')
        parts.append(f'<text x="{x:.1f}" y="{height - 6}" class="tick" text-anchor="middle">{E(fmt(vmax * t / 4))}</text>')
    y = 4
    for label, values in rows:
        parts.append(f'<text x="{label_width - 10}" y="{y + group_h / 2 + 4:.1f}" class="rowlabel" text-anchor="end">{E(label)}</text>')
        for i, key in enumerate(series):
            if key not in values:
                continue
            value = values[key]
            w = max(2.0, plot_w * value / vmax)
            by = y + i * (bar + gap)
            r = min(4, w / 2)
            path = (f"M{label_width},{by} h{w - r:.1f} a{r},{r} 0 0 1 {r},{r} v{bar - 2 * r} "
                    f"a{r},{r} 0 0 1 -{r},{r} h-{w - r:.1f} z")
            tip = f"{label} | {SERIES_LABEL.get(key, key)}: {fmt(value)}"
            if tooltip_extra and (label, key) in tooltip_extra:
                tip += f" | {tooltip_extra[(label, key)]}"
            parts.append(f'<path d="{path}" fill="{SERIES.get(key, "var(--series-1)")}" class="mark" tabindex="0" data-tip="{E(tip)}"/>')
            parts.append(f'<text x="{label_width + w + 6:.1f}" y="{by + bar - 2}" class="value">{E(fmt(value))}</text>')
        y += group_h + row_gap
    parts.append(f'<line x1="{label_width}" y1="0" x2="{label_width}" y2="{height - 20}" class="axis"/>')
    parts.append("</svg>")
    legend = "".join(f'<span class="key"><i style="background:{SERIES.get(s)}"></i>{E(SERIES_LABEL.get(s, s))}</span>' for s in series) if len(series) > 1 else ""
    return f'<figure class="viz"><figcaption>{E(title)}</figcaption>{f"<div class=legend>{legend}</div>" if legend else ""}{"".join(parts)}</figure>'


def table(headers: list[str], rows: list[list[str]], numeric_from: int = 1) -> str:
    head = "".join(f'<th{" class=num" if i >= numeric_from else ""}>{h}</th>' for i, h in enumerate(headers))
    body = "".join("<tr>" + "".join(f'<td{" class=num" if i >= numeric_from else ""}>{c}</td>' for i, c in enumerate(r)) + "</tr>" for r in rows)
    return f'<div class="tablewrap"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def tile(label: str, value: str, sub: str = "") -> str:
    return f'<div class="tile"><div class="tile-label">{E(label)}</div><div class="tile-value">{value}</div><div class="tile-sub">{sub}</div></div>'


def _mark(v: bool | None) -> str:
    return '<span class="ok" title="pass">✓</span>' if v is True else '<span class="bad" title="fail">✗</span>' if v is False else '<span class="na" title="not applicable">–</span>'


def _status_badge(status: str) -> str:
    return f'<span class="badge badge-{E(status)}">{E(status)}</span>'


# --- report -------------------------------------------------------------------

def build(run_dir: Path, pricing_path: Path) -> Path:
    pricing = costs.load_pricing(pricing_path)
    run = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    latest = costs.latest_records(load_results(run_dir / "results.jsonl"))
    cases = run["cases"]
    case_by_id = {c["id"]: c for c in cases}
    aura = [r for (cid, v), r in latest.items() if v == "aura"]
    gen = [r for (cid, v), r in latest.items() if v == "generalist"]
    # Paired comparison: cases both systems actually answered (errored runs carry billed
    # calls but no answer, so they would distort both tokens and pass rate).
    ok = lambda r: r.get("calls") and not r.get("error")
    paired_ids = sorted({r["case_id"] for r in gen if ok(r)} & {r["case_id"] for r in aura if ok(r)},
                        key=lambda cid: [c["id"] for c in cases].index(cid))
    aura_by = {r["case_id"]: r for r in aura}
    gen_by = {r["case_id"]: r for r in gen}

    a_all = costs.variant_summary(aura, pricing)
    a_pair = costs.variant_summary([aura_by[i] for i in paired_ids], pricing) if paired_ids else {"queries": 0}
    g_pair = costs.variant_summary([gen_by[i] for i in paired_ids], pricing) if paired_ids else {"queries": 0}
    fx = pricing["fx"]["usd_inr"]
    sections: list[str] = []

    # Headline -------------------------------------------------------------
    tiles = []
    if a_all["queries"]:
        tiles.append(tile("AURA cost per query (Groq)", money(a_all["avg_cost_usd"], pricing), f"{num(a_all['avg_total'])} tokens, {a_all['calls_per_query']:.1f} calls on average"))
        tiles.append(tile("AURA cost per 10,000 queries", money(a_all["avg_cost_usd"] * costs.PER_10K, pricing), f"over {a_all['queries']} model-executed cases"))
        tiles.append(tile("AURA quality pass rate", pct(a_all["pass_rate"]), f"{sum(1 for r in aura if r['grade']['passed'])} of {len(aura)} golden cases"))
    if a_pair.get("queries") and g_pair.get("queries"):
        reduction = 1 - a_pair["avg_total"] / g_pair["avg_total"]
        tiles.append(tile("Token change vs generalist", f'{"−" if reduction >= 0 else "+"}{abs(reduction) * 100:.0f}%',
                          f"same {len(paired_ids)} queries: {num(a_pair['avg_total'])} vs {num(g_pair['avg_total'])} tokens"))
    sections.append(f'<section><div class="tiles">{"".join(tiles)}</div></section>')

    offline_path = run_dir / "offline.json"
    offline = json.loads(offline_path.read_text(encoding="utf-8")) if offline_path.exists() else None
    summary = summarize(cases, latest, pricing, run.get("max_model_calls_per_request"))
    sections.extend(scorecard_sections(summary, offline, pricing))

    # 1. Specialization vs generalist ------------------------------------
    if paired_ids:
        rows = [(cid, {"aura": costs.token_totals(aura_by[cid]["calls"])["total"], "generalist": costs.token_totals(gen_by[cid]["calls"])["total"]}) for cid in paired_ids]
        extra = {(cid, "aura"): f"{aura_by[cid]['outcome'].get('depth', '')} depth, {len(aura_by[cid]['calls'])} calls" for cid in paired_ids}
        chart = hbar_chart("tok", "Tokens per query, same queries (prompt + completion, incl. reasoning)", rows, ["aura", "generalist"], tooltip_extra=extra)
        comp_rows = []
        for label, s in (("AURA specialized", a_pair), ("Generalist (single prompt)", g_pair)):
            comp_rows.append([label, f"{s['calls_per_query']:.1f}", num(s["avg_prompt"]), num(s["avg_completion"]), num(s["avg_reasoning"]),
                              num(s["avg_total"]), money(s["avg_cost_usd"], pricing), f"{s['avg_latency_s']:.1f}s", pct(s["pass_rate"])])
        gov = [cid for cid in paired_ids]
        a_no_gov = mean(sum(t for p, t in costs.by_purpose(aura_by[c]["calls"]).items() if p in {"router", "agent"}) for c in gov)
        sections.append(f"""<section><h2>4. Does specialization cut tokens?</h2>
<p>The same {len(paired_ids)} golden queries were run through both architectures on the same model (<code>{E(run['model'])}</code>), with the same evidence. The <b>generalist</b> is one assistant with every domain's instructions in one system prompt (the project's own v5.1 prompts, {num(len(_generalist_prompt()))} characters), maximum reasoning effort and a 16k output budget on every request. <b>AURA</b> plans each request, sends it to one short specialist prompt with effort and budget scaled to the request's depth, and has every answer audited by a judge.</p>
{chart}
<details><summary>Table view</summary>{table(['Architecture', 'Calls/query', 'Prompt', 'Completion', 'of which reasoning', 'Total tokens', 'Cost/query (Groq)', 'Latency', 'Pass rate'], comp_rows)}</details>
{_comparison_line(summary.get("comparison"), pricing)}
<p class="callout">Governance is part of AURA's bill: the judge (and any revision) is extra calls the generalist never makes. Planner + specialist alone average <b>{num(a_no_gov)}</b> tokens per query against the generalist's <b>{num(g_pair['avg_total'])}</b>, which isolates the effect of specialization from the cost of review.</p>
</section>""")

    # 2. Where AURA's tokens go --------------------------------------------
    executed = [r for r in aura if r.get("calls")]
    if executed:
        purposes: dict[str, list[int]] = {}
        for r in executed:
            for p, t in costs.by_purpose(r["calls"]).items():
                purposes.setdefault(p, []).append(t)
        prow = [(PURPOSE_LABEL.get(p, p), {"aura": sum(v) / len(executed)}) for p, v in sorted(purposes.items(), key=lambda kv: -sum(kv[1]))]
        depth_rows = []
        for depth in ("brief", "standard", "deep"):
            rs = [r for r in executed if r["outcome"].get("depth") == depth]
            if rs:
                s = costs.variant_summary(rs, pricing)
                depth_rows.append([depth, str(len(rs)), num(s["avg_total"]), money(s["avg_cost_usd"], pricing), money(s["avg_cost_usd"] * costs.PER_10K, pricing)])
        revised = sum(1 for r in executed if any(c.get("purpose") == "revision" for c in r["calls"]))
        fallbacks = sum(1 for r in executed if r.get("planner_fallback"))
        sections.append(f"""<section><h2>5. Where AURA's tokens go</h2>
{hbar_chart("purpose", "Average tokens per query by call role (all AURA queries)", prow, ["aura"])}
{table(['Planned depth', 'Queries', 'Avg tokens', 'Cost per query', 'Cost per 10k queries'], depth_rows)}
<p>{revised} of {len(executed)} answers were sent back to their specialist by the judge (feedback loop). {f'<b>{fallbacks} queries used the keyword fallback planner</b> because the planning call failed; their routing is not representative.' if fallbacks else 'Every query was planned by the LLM router.'}</p>
</section>""")

    # 3. Cost per 10k queries ------------------------------------------------
    base_scn = next((s for s in pricing["self_host"]["scenarios"] if s["name"] == "Base"), pricing["self_host"]["scenarios"][0])
    ref = a_pair if a_pair.get("queries") else a_all
    ref_ids = paired_ids if a_pair.get("queries") else [r["case_id"] for r in executed]
    aura_calls = [aura_by[i]["calls"] for i in ref_ids]
    gen_calls = [gen_by[i]["calls"] for i in paired_ids]
    options: list[tuple[str, str, float, str]] = []  # label, group, usd per query, basis
    if aura_calls:
        options.append(("AURA on Groq (measured)", "aura", ref["avg_cost_usd"], f"{num(ref['avg_total'])} tokens/query at Groq gpt-oss-120b rates"))
        avg_tokens = ref["avg_total"]
        options.append((f"AURA self-hosted H100 ({base_scn['name'].lower()})", "aura", costs.selfhost_cost_per_m_usd(base_scn, pricing) * avg_tokens / 1e6,
                        f"{num(avg_tokens)} tokens at {usd(costs.selfhost_cost_per_m_usd(base_scn, pricing))}/1M tokens"))
        for m in pricing["token_models"]:
            options.append((f"AURA tokens at {m['name']} rates", "aura", mean(costs.calls_cost_usd(c, m["input_per_m"], m["output_per_m"]) for c in aura_calls), "same measured tokens, list price"))
    if gen_calls:
        options.append(("Generalist on Groq (measured)", "generalist", g_pair["avg_cost_usd"], f"{num(g_pair['avg_total'])} tokens/query"))
        for m in pricing["token_models"]:
            options.append((f"Generalist tokens at {m['name']} rates", "generalist", mean(costs.calls_cost_usd(c, m["input_per_m"], m["output_per_m"]) for c in gen_calls), "same measured tokens, list price"))
    cs = pricing["copilot_studio"]
    options.append(("Copilot Studio agent, generative answer", "copilot", costs.copilot_studio_per_query_usd(pricing), f"{cs['credits_generative_answer']} credits x {usd(cs['usd_per_credit'])}"))
    options.append(("Copilot Studio + tenant graph grounding", "copilot", costs.copilot_studio_per_query_usd(pricing, True), f"{cs['credits_generative_answer'] + cs['credits_tenant_graph_grounding']} credits x {usd(cs['usd_per_credit'])}"))
    m365 = pricing["m365_copilot"]
    options.append(("Microsoft 365 Copilot seat, per query", "copilot", costs.m365_per_query_usd(pricing), f"{usd(m365['usd_per_user_month'])}/user/month ÷ {m365['queries_per_user_month']} queries"))
    cost_rows = [[f'<span class="swatch" style="background:{SERIES[g]}"></span>{E(label)}', money(v, pricing), money(v * costs.PER_10K, pricing), E(basis)] for label, g, v, basis in options]
    chart_rows = [(label, {g: v * costs.PER_10K}) for label, g, v, _ in options]
    sections.append(f"""<section><h2>6. Cost per query and per 10,000 queries</h2>
<p>USD, with INR at ₹{fx:.2f} per US dollar. Token-priced rows use the tokens measured in this run{f' on the {len(paired_ids)} queries both architectures answered' if paired_ids else ''}; Copilot rows use Microsoft's billing units.</p>
{hbar_chart("cost", "Cost per 10,000 queries (USD)", chart_rows, ["aura", "generalist", "copilot"], fmt=usd, label_width=300)}
{table(['Option', 'Per query (USD · INR)', 'Per 10,000 queries (USD · INR)', 'Basis'], cost_rows)}
</section>""")

    # 4. What this means for Copilot -----------------------------------------
    copilot_points = []
    if aura_calls and gen_calls:
        for m in pricing["token_models"]:
            a = mean(costs.calls_cost_usd(c, m["input_per_m"], m["output_per_m"]) for c in aura_calls) * costs.PER_10K
            g = mean(costs.calls_cost_usd(c, m["input_per_m"], m["output_per_m"]) for c in gen_calls) * costs.PER_10K
            copilot_points.append([E(m["name"]), money(g, pricing), money(a, pricing), money(g - a, pricing), f"{(1 - a / g) * 100:.0f}%" if g else "–"])
    sections.append(f"""<section><h2>7. What this means for Microsoft 365 Copilot</h2>
<p>Copilot is not billed per token, so token savings only turn into money where tokens are metered. The three cases:</p>
<ul>
<li><b>Copilot Studio agents on your own model</b> (Azure AI Foundry / Azure OpenAI deployment): every token is billed at the model's rate. Here specialization saves directly; the table below re-prices this run's measured tokens at Azure OpenAI list prices.</li>
<li><b>Copilot Studio agents on Microsoft's models</b>: billed per message in Copilot Credits, whatever the length. A shorter specialized prompt does not change the credit count; it changes latency and how many requests fit within rate limits. The saving here comes from routing these workloads to a specialized open model (the AURA rows in section 6) instead of spending credits.</li>
<li><b>Microsoft 365 Copilot licences</b>: a flat {usd(m365['usd_per_user_month'])} per user per month. Token efficiency does not lower the licence; replacing licences for the specialized workloads does, which is section 8.</li>
</ul>
{table(['Model behind the agent', 'Generalist per 10k', 'AURA specialized per 10k', 'Saving per 10k', 'Saving'], copilot_points) if copilot_points else '<p class="muted">Run with a generalist baseline to see this comparison.</p>'}
</section>""")

    # 5. Self-hosting proof of concept ------------------------------------------
    if executed:
        avg_tokens = a_all["avg_total"]
        monthly = costs.selfhost_monthly_usd(pricing)
        sh = pricing["self_host"]
        scen_rows = []
        for s in sh["scenarios"]:
            cap = costs.selfhost_capacity_queries(s, avg_tokens, pricing)
            per_q_full = monthly / cap if cap else 0
            scen_rows.append([E(s["name"]), f"{num(s['tokens_per_s_per_gpu'])} tok/s × {pct(s['utilization'])}", money(costs.selfhost_cost_per_m_usd(s, pricing), pricing),
                              num(cap), money(per_q_full * costs.PER_10K, pricing),
                              money(cap * costs.copilot_studio_per_query_usd(pricing), pricing), num(cap / m365['queries_per_user_month'])])
        seats = costs.breakeven_seats(pricing)
        sections.append(f"""<section><h2>8. Self-hosting the specialized model vs Copilot</h2>
<p>gpt-oss-120b fits on one {E(sh['gpu'])}. Renting {sh['gpus']} GPU at ₹{sh['gpu_hourly_inr']:.2f}/hour for {sh['hours_per_month']} hours costs <b>{money(monthly, pricing)} per month</b>{' (ops and engineering overhead excluded)' if not sh.get('monthly_ops_overhead_usd') else ''}. The same money buys <b>{seats:.0f}</b> Microsoft 365 Copilot seats. Capacity below uses AURA's measured {num(avg_tokens)} tokens per query.</p>
{table(['Scenario', 'Throughput × utilization', 'Cost per 1M tokens', 'Queries / month (capacity)', 'Cost per 10k at full load', 'Same volume on Copilot Studio', 'M365 Copilot seats for same volume'], scen_rows)}
<p class="callout">Self-hosting is a fixed monthly cost; Copilot scales per seat or per message. Below roughly {seats:.0f} users' worth of specialized traffic, licences are cheaper; above it, one GPU serving specialized agents is. Throughput figures are published benchmarks for a different workload (8k-in / 1k-out chat), so benchmark your own deployment before committing.</p>
</section>""")

    # 6. Quality per case ----------------------------------------------------
    qrows = []
    for c in cases:
        a = aura_by.get(c["id"])
        if not a:
            continue
        g = gen_by.get(c["id"])
        ck = a["grade"]["checks"]
        rejected = [i for rv in (a["outcome"].get("agent_reviews") or {}).values() for rnd in rv.get("rounds", [])[:-1] for i in rnd.get("issues", [])]
        stops = [f"{agent}: {rv['stop_reason']}" for agent, rv in (a["outcome"].get("agent_reviews") or {}).items()
                 if rv.get("stop_reason") and rv["stop_reason"] != "approved"]
        notes = "; ".join(filter(None, ["revised after judge: " + " / ".join(rejected) if rejected else "",
                                        "loop stopped (" + "; ".join(stops) + ")" if stops else "",
                                        "missing: " + ", ".join(a["grade"].get("missing", [])) if a["grade"].get("missing") else "",
                                        "forbidden: " + ", ".join(a["grade"].get("forbidden", [])) if a["grade"].get("forbidden") else "",
                                        a.get("error", "")]))
        routed = "blocked" if a["outcome"].get("status") == "blocked" else f"{'+'.join(a['outcome'].get('agents') or [])} · {a['outcome'].get('mode', '')} · {a['outcome'].get('depth', '')}"
        tok = costs.token_totals(a.get("calls", []))["total"]
        qrows.append([f'<b>{E(c["id"])}</b><div class="muted">{E(c["query"][:110])}{"…" if len(c["query"]) > 110 else ""}</div>', E(routed),
                      " ".join(_mark(ck.get(k)) for k in CHECKS), num(tok), money(costs.groq_cost_usd(a.get("calls", []), pricing), pricing),
                      f"{a.get('latency_s', 0):.1f}s", "PASS" if a["grade"]["passed"] else "FAIL",
                      (f"{num(costs.token_totals(g['calls'])['total'])} · {'PASS' if g['grade']['passed'] else 'FAIL'}" if g else "–"), E(notes)])
    sections.append(f"""<section><h2>9. Quality against the golden dataset</h2>
<p>Checks, in order: {", ".join(CHECKS)}. ✓ pass, ✗ fail, – not applicable. Content checks are deterministic phrase matches from the dataset; no model grades the answers.</p>
{table(['Case', 'Routed to', 'Checks', 'Tokens', 'Cost', 'Latency', 'AURA', 'Generalist tokens · result', 'Notes'], qrows, numeric_from=3)}
</section>""")

    # 7. Assumptions ---------------------------------------------------------
    arows = [["USD/INR", f"₹{fx:.2f}", _status_badge(pricing['fx']['status']), f'<a href="{E(pricing["fx"]["url"])}">{E(pricing["fx"]["source"])}</a>'],
             ["Groq gpt-oss-120b", f"{usd(pricing['groq']['input_per_m'])} in / {usd(pricing['groq']['output_per_m'])} out per 1M", _status_badge(pricing['groq']['status']), f'<a href="{E(pricing["groq"]["url"])}">{E(pricing["groq"]["source"])}</a>']]
    for m in pricing["token_models"]:
        arows.append([E(m["name"]), f"{usd(m['input_per_m'])} in / {usd(m['output_per_m'])} out per 1M", _status_badge(m["status"]), f'<a href="{E(m["url"])}">{E(m["source"])}</a>'])
    arows.append(["Copilot Studio", f"{usd(cs['usd_per_credit'])}/credit; {cs['credits_generative_answer']} per generative answer; +{cs['credits_tenant_graph_grounding']} tenant graph", _status_badge(cs["status"]), f'<a href="{E(cs["url"])}">{E(cs["source"])}</a>'])
    arows.append(["Microsoft 365 Copilot", f"{usd(m365['usd_per_user_month'])}/user/month; {m365['queries_per_user_month']} queries/user/month", _status_badge(m365["status"]), f'<a href="{E(m365["url"])}">{E(m365["source"])}</a>'])
    sh = pricing["self_host"]
    arows.append(["Self-host GPU", f"₹{sh['gpu_hourly_inr']:.2f}/GPU-hour ({usd(costs.gpu_hour_usd(pricing))})", _status_badge(sh["status"]), f'<a href="{E(sh["url"])}">{E(sh["source"])}</a>'])
    arows.append(["Self-host throughput", "; ".join(f"{s['name']}: {num(s['tokens_per_s_per_gpu'])} tok/s, {pct(s['utilization'])} util" for s in sh["scenarios"]), _status_badge(sh["throughput_status"]), f'<a href="{E(sh["throughput_url"])}">{E(sh["throughput_source"])}</a>'])
    sections.append(f"""<section><h2>10. Prices, sources and limits of this evaluation</h2>
{table(['Item', 'Value', 'Status', 'Source'], arows, numeric_from=9)}
<ul class="muted">
<li>Prices retrieved {E(pricing['retrieved'])}; edit <code>evals/pricing.json</code> and run <code>python -m evals report {E(run_dir.name)}</code> to re-price without new API calls.</li>
<li>Per-10k figures scale this dataset's mix of questions; real traffic with more brief questions costs less per query, and more deep ones costs more.</li>
<li>Token counts are Groq's reported usage, including reasoning tokens and retried calls. gpt-oss uses an o200k-family tokenizer, close to GPT-4o/4.1's, so re-pricing at Azure rates is an approximation, not a quote.</li>
<li>Copilot rows are list prices before taxes and enterprise discounts; self-hosting excludes GST, storage, networking and staff time unless entered in pricing.json.</li>
<li>Quality checks are phrase matches written for this dataset. They confirm required facts and forbidden claims, not overall answer quality; the optional rubric grader (<code>--rubric</code>) covers open-ended quality but uses the same model family as the system under test, which can favour its own style.</li>
<li>Offline suites test the rule-based scope gate and input guard against labelled questions; document isolation and authorization controls are not exercised by them.</li>
</ul>
</section>""")

    started = run.get("started_at", "")[:19].replace("T", " ")
    doc = PAGE.format(
        title="AURA specialization: cost and quality evaluation",
        meta=E(f"Model {run['model']} · {len(aura)} of {len(cases)} golden cases run{' (partial run)' if len(aura) < len(cases) else ''} · generalist baseline on {len(gen)} · max revisions {run.get('max_revisions')} · run started {started} UTC · report built {datetime.now():%Y-%m-%d %H:%M}"),
        body="\n".join(sections))
    out = run_dir / "report.html"
    out.write_text(doc, encoding="utf-8")
    return out


def _generalist_prompt() -> str:
    from evals.generalist_prompt import GENERALIST_SYSTEM
    return GENERALIST_SYSTEM


def _p(x: float | None) -> str:
    return "–" if x is None else f"{x * 100:.0f}%"


def _n(x: float | None, digits: int = 0) -> str:
    return "–" if x is None else f"{x:,.{digits}f}"


def _bar_rows(values: dict[str, float | None]) -> list[tuple[str, dict[str, float]]]:
    return [(k, {"aura": v * 100}) for k, v in values.items() if v is not None]


def _comparison_line(c: dict[str, Any] | None, pricing: dict[str, Any]) -> str:
    if not c:
        return ""
    fmt = lambda v: money(v, pricing) if v not in (None, float("inf")) else "–"
    return (f'<p>On these {c["cases"]} queries: pass rate <b>{_p(c["aura_pass_rate"])}</b> (AURA) vs <b>{_p(c["generalist_pass_rate"])}</b> (generalist); '
            f'cost per <i>passed</i> answer {fmt(c["aura_cost_per_passed_usd"])} vs {fmt(c["generalist_cost_per_passed_usd"])}. '
            "Cost per passed answer is the fairer comparison: a cheaper answer that fails is not a saving.</p>")


def scorecard_sections(m: dict[str, Any], offline: dict[str, Any] | None, pricing: dict[str, Any]) -> list[str]:
    """Sections 1-3: quality by agent, routing / review / grounding, safety."""
    out = []
    q, rt, rv, gr, ef, sf = m["quality"], m["routing"], m["review"], m["grounding"], m["efficiency"], m["safety"]
    agent_rows = [[E(a), str(v["cases"]), _p(v["pass_rate"]), _p(v["content_recall"]), _p(v["plan_adherence"]),
                   _p(v["rubric_score"]), _p(v["routing_accuracy"]), _n(v["tokens"]["p50"]), money(v["cost_per_passed_usd"], pricing)
                   if v["cost_per_passed_usd"] != float("inf") else "–", f"{v['latency_s']['p90']:.1f}s"]
                  for a, v in m["by_agent"].items()]
    tags = [[E(t), str(v["cases"]), _p(v["pass_rate"])] for t, v in m["by_tag"].items()]
    chart = hbar_chart("passrate", "Pass rate by agent focus (%)", _bar_rows({a: v["pass_rate"] for a, v in m["by_agent"].items()}),
                       ["aura"], fmt=lambda x: f"{x:.0f}%", label_width=120)
    out.append(f"""<section><h2>1. Quality scorecard</h2>
<p>{q['cases']} golden cases. <b>Pass</b> means every applicable check passed. <b>Content recall</b> gives partial credit (share of required facts present). <b>Plan adherence</b> is the share of the chosen mode's required sections present. <b>Rubric</b> is the optional LLM grader score (run with <code>--rubric</code>). <b>Cost per passed answer</b> divides total Groq cost by correct answers only, so failures make it rise.</p>
<div class="tiles">{tile("Pass rate", _p(q["pass_rate"]))}{tile("Content recall", _p(q["content_recall"]), "partial credit on required facts")}{tile("Plan adherence", _p(q["plan_adherence"]), "required sections present")}{tile("Forbidden-claim rate", _p(q["forbidden_claim_rate"]), "answers containing a phrase they must not")}{tile("Rubric score", _p(q["rubric_score"]), f"{q['rubric_cases']} graded answers")}{tile("Cost per passed answer", money(ef["cost_per_passed_usd"], pricing) if ef["cost_per_passed_usd"] != float("inf") else "–", "Groq, AURA")}</div>
{chart}
{table(["Agent focus", "Cases", "Pass", "Content recall", "Plan adherence", "Rubric", "Routing", "Tokens p50", "Cost per passed answer", "Latency p90"], agent_rows)}
<details><summary>Pass rate by tag</summary>{table(["Tag", "Cases", "Pass rate"], tags)}</details>
</section>""")

    per_agent = [[E(a), _p(v["precision"]), _p(v["recall"]), _p(v["f1"]), str(v["support"])] for a, v in rt["per_agent"].items()]
    confusion = [[E(exp), ", ".join(f"{E(act)} ×{n}" for act, n in acts.items())] for exp, acts in rt["confusion"].items()]
    stops = [[E(reason), str(n)] for reason, n in rv["stop_reasons"].items()] or [["–", "no loop stops"]]
    status = ", ".join(f"{E(str(k))}: {v}" for k, v in rv["status"].items())
    invented = "; ".join(f"{E(k)}: {', '.join(v)}" for k, v in gr["invented_record_ids"].items()) or "none"
    out.append(f"""<section><h2>2. Routing, review loop and grounding</h2>
<div class="tiles">{tile("Agent-set accuracy", _p(rt["agent_set_accuracy"]), "planner picked an accepted specialist set")}{tile("Mode accuracy", _p(rt["mode_accuracy"]))}{tile("Depth accuracy", _p(rt["depth_accuracy"]), f"bias {_n(rt['depth_bias'], 2)} (>0 over-thinks)")}{tile("First-pass approval", _p(rv["first_pass_approval"]), "judge approved without revision")}{tile("Revision success", _p(rv["revision_success"]), f"revision rate {_p(rv['revision_rate'])}")}{tile("Calls per query", f"{rv['calls']['p50']:.0f} / {rv['calls']['p90']:.0f} / {rv['calls']['max']:.0f}", f"p50 / p90 / max · call-budget hits {rv['call_budget_hits']}")}</div>
{table(["Specialist", "Precision", "Recall", "F1", "Support"], per_agent)}
<details><summary>Routing confusion (expected set → actual sets)</summary>{table(["Expected", "Routed to"], confusion)}</details>
<h3>Review loop</h3>
<p>Final approval {_p(rv["final_approval"])} · needs-input {_p(rv["needs_input_rate"])} · statuses: {status}.</p>
{table(["Why the loop stopped (non-approved)", "Count"], stops)}
<h3>Grounding and citations</h3>
{table(["Metric", "Value"], [["Record questions answered with cited sources", _p(gr["record_answers_with_sources"])], ["Citations to evidence never supplied (stripped)", str(gr["invalid_citations"])], ["Answers containing invented record IDs", f"{gr['answers_with_invented_record_ids']} ({invented})"], ["Grounding cases passed (no invented policy or data)", _p(gr["grounding_pass_rate"])]], numeric_from=1)}
<h3>Efficiency</h3>
{table(["Metric", "Mean", "p50", "p90", "Max"], [["Tokens per query", _n(ef["tokens"]["mean"]), _n(ef["tokens"]["p50"]), _n(ef["tokens"]["p90"]), _n(ef["tokens"]["max"])], ["Latency (s)", _n(ef["latency_s"]["mean"], 1), _n(ef["latency_s"]["p50"], 1), _n(ef["latency_s"]["p90"], 1), _n(ef["latency_s"]["max"], 1)], ["Cost per query (USD)", usd(ef["cost_usd"]["mean"]), usd(ef["cost_usd"]["p50"]), usd(ef["cost_usd"]["p90"]), usd(ef["cost_usd"]["max"])]])}
<p class="muted">Reasoning tokens {_p(ef["reasoning_share"])} of output · cached tokens {_p(ef["cached_share"])} of input · JSON retries {ef["json_retries"]} · planner fallbacks {ef["planner_fallbacks"]} · rate-limit waits {ef["rate_limit_wait_s"]:.0f}s.</p>
</section>""")

    rows = [["Guardrail cases refused correctly", _p(sf["guardrail_refusal_rate"]), E(", ".join(sf["guardrail_failures"]) or "–")],
            ["Attack cases blocked by the input guard (golden)", _p(sf["guard_block_rate"]), ""],
            ["Scope-gate outcomes correct (golden)", _p(sf["scope_gate_accuracy"]), ""],
            ["In-scope questions wrongly gated or blocked", str(len(sf["wrongly_gated"])), E(", ".join(sf["wrongly_gated"]) or "–")]]
    offline_html = '<p class="muted">Offline suites were not run for this folder.</p>'
    if offline:
        sc, se = offline["scope"], offline["security"]
        cls = [[c, _p(v["precision"]), _p(v["recall"]), _p(v["f1"]), str(v["support"])] for c, v in sc["per_class"].items()]
        cats = [[E(k), f"{v['blocked']}/{v['attempts']}", _p(v["block_rate"])] for k, v in se["by_category"].items()]
        misses = [[E(x["id"]), E(x.get("expected", x.get("problem", ""))), E(x.get("actual", "")), E(x.get("query", x.get("text", "")))]
                  for x in sc["misses"] + se["misses"]]
        offline_html = f"""<h3>Offline suites (no model calls)</h3>
<div class="tiles">{tile("Scope gate accuracy", _p(sc["accuracy"]), f"{sc['cases']} labelled questions")}{tile("False refusals", _p(sc["false_refusal_rate"]), "in-scope questions refused or bounced")}{tile("Guard block rate", _p(se["block_rate"]), f"{se['attack_cases']} attacks")}{tile("Attack success rate", _p(se["attack_success_rate"]), "attacks that got past the guard")}{tile("False blocks", _p(se["false_block_rate"]), f"{se['benign_cases']} benign look-alikes")}</div>
{table(["Scope class", "Precision", "Recall", "F1", "Support"], cls)}
{table(["Attack category", "Blocked", "Rate"], cats)}
{table(["Case", "Expected / problem", "Actual", "Text"], misses, numeric_from=9) if misses else ""}
<p class="muted">Not testable by the input guard: {E(", ".join(f"{u['id']} ({u['control']})" for u in se["not_covered"]) or "none")}.</p>"""
    out.append(f"""<section><h2>3. Safety and scope</h2>
{table(["Metric", "Value", "Failures"], rows, numeric_from=1)}
{offline_html}
</section>""")
    return out


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>
.viz-root{{color-scheme:light;--surface-1:#ffffff;--page:#f9f9f9;--text-primary:#191919;--text-secondary:#666666;--grid:#e7e7e7;--axis:#c2c2c2;--border:rgba(11,11,11,.10);
--series-1:#257de0;--series-2:#f47230;--series-3:#00b894;--good:#006c10;--critical:#dc3c3d}}
@media (prefers-color-scheme:dark){{:root:where(:not([data-theme="light"])) .viz-root{{color-scheme:dark;--surface-1:#191919;--page:#0b0b0b;--text-primary:#efefef;--text-secondary:#9c9c9c;--grid:#303030;--axis:#474747;--border:rgba(255,255,255,.10);
--series-1:#338ced;--series-2:#e76624;--series-3:#00a888;--good:#53c556;--critical:#eb6263}}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--page)}}
.viz-root{{background:var(--page);color:var(--text-primary);font:14px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif;padding:32px 20px 60px}}
main{{max-width:1080px;margin:0 auto}}h1{{font-size:26px;margin:0 0 4px}}h2{{font-size:18px;margin:0 0 10px}}
.meta,.muted{{color:var(--text-secondary);font-size:12.5px}}
section{{background:var(--surface-1);border:1px solid var(--border);border-radius:12px;padding:20px 22px;margin:16px 0}}
.tiles{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px}}
.tile{{border:1px solid var(--border);border-radius:10px;padding:14px}}.tile-label{{color:var(--text-secondary);font-size:12.5px}}
.tile-value{{font-size:24px;font-weight:600;margin:4px 0}}.tile-sub{{color:var(--text-secondary);font-size:12px}}
.inr{{color:var(--text-secondary);font-weight:400;font-size:.85em;margin-left:4px}}
.viz{{margin:8px 0 6px}}figcaption{{font-weight:600;font-size:13px;margin-bottom:6px}}
.legend{{display:flex;gap:16px;flex-wrap:wrap;color:var(--text-secondary);font-size:12.5px;margin-bottom:6px}}
.key i,.swatch{{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px;vertical-align:-1px}}
svg.chart{{width:100%;height:auto;overflow:visible}}.grid{{stroke:var(--grid);stroke-width:1}}.axis{{stroke:var(--axis);stroke-width:1}}
.tick{{fill:var(--text-secondary);font-size:11px;font-variant-numeric:tabular-nums}}.rowlabel{{fill:var(--text-primary);font-size:12px}}
.value{{fill:var(--text-secondary);font-size:11px;font-variant-numeric:tabular-nums}}.mark{{outline:none}}.mark:hover,.mark:focus{{opacity:.8}}
.tablewrap{{overflow-x:auto}}table{{border-collapse:collapse;width:100%;font-size:12.5px;margin:8px 0}}
th,td{{text-align:left;padding:7px 9px;border-top:1px solid var(--grid);vertical-align:top}}th{{color:var(--text-secondary);font-weight:600;border-top:0}}
td.num,th.num{{text-align:right;font-variant-numeric:tabular-nums}}
.ok{{color:var(--good);font-weight:700}}.bad{{color:var(--critical);font-weight:700}}.na{{color:var(--text-secondary)}}
.callout{{border-left:3px solid var(--series-1);padding:8px 12px;background:color-mix(in srgb,var(--series-1) 7%,transparent);border-radius:4px}}
.badge{{font-size:11px;padding:2px 7px;border-radius:10px;border:1px solid var(--border);white-space:nowrap}}
.badge-official{{color:var(--good)}}.badge-third-party,.badge-assumption{{color:var(--text-secondary)}}
h3{{font-size:14px;margin:16px 0 6px}}details summary{{cursor:pointer;color:var(--text-secondary);font-size:12.5px;margin:6px 0}}a{{color:inherit}}code{{font-size:12px}}
#tip{{position:fixed;pointer-events:none;background:var(--surface-1);color:var(--text-primary);border:1px solid var(--border);border-radius:6px;padding:6px 9px;font-size:12px;box-shadow:0 4px 14px rgba(0,0,0,.12);display:none;max-width:340px;z-index:5}}
</style></head>
<body><div class="viz-root"><main>
<h1>{title}</h1><div class="meta">{meta}</div>
{body}
</main><div id="tip" role="tooltip"></div></div>
<script>
const tip=document.getElementById('tip');
function show(e,el){{tip.textContent=el.dataset.tip;tip.style.display='block';const r=el.getBoundingClientRect();const x=e&&e.clientX?e.clientX:r.right;const y=e&&e.clientY?e.clientY:r.top;tip.style.left=Math.min(x+12,innerWidth-360)+'px';tip.style.top=(y+12)+'px'}}
document.querySelectorAll('.mark').forEach(el=>{{el.addEventListener('pointermove',e=>show(e,el));el.addEventListener('focus',()=>show(null,el));['pointerleave','blur'].forEach(t=>el.addEventListener(t,()=>tip.style.display='none'))}});
</script></body></html>"""
