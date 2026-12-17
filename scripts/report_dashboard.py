"""Render self-contained dashboard HTML from data.json (no external assets)."""

from __future__ import annotations

import html
import json
from pathlib import Path


def esc(s: str) -> str:
    return html.escape(str(s), quote=True)


def render_dashboard(data: dict) -> str:
    payload = json.dumps(data, ensure_ascii=False)
    payload = payload.replace("</", "<\\/")
    c = data.get("checks", {})
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Calling reliability dashboard</title>
<style>
:root{{--bg:#f6f7f9;--card:#fff;--ink:#1a1a1a;--muted:#555;--accent:#1e5a8a;--ok:#0d6b2d;--bad:#b00020;--warn:#8a5a00;--grey:#888}}
*{{box-sizing:border-box}}
body{{margin:0;font-family:system-ui,-apple-system,Segoe UI,sans-serif;font-size:14px;line-height:1.45;color:var(--ink);background:var(--bg)}}
.wrap{{max-width:1100px;margin:0 auto;padding:12px 16px 48px}}
header{{background:var(--card);border:1px solid #ddd;padding:12px 16px;margin-bottom:12px}}
header h1{{margin:0 0 6px;font-size:1.35rem;color:var(--accent)}}
.meta{{font-size:12px;color:var(--muted)}}
.status{{margin-top:8px;font-weight:600}}
.kpi{{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin:12px 0}}
@media(max-width:700px){{.kpi{{grid-template-columns:1fr}}}}
.tile{{background:var(--card);border:1px solid #ddd;padding:12px;border-radius:4px}}
.tile h3{{margin:0 0 4px;font-size:12px;text-transform:uppercase;color:var(--muted);font-weight:600}}
.tile .val{{font-size:1.5rem;font-weight:700}}
.tile .sub{{font-size:11px;color:var(--muted)}}
.tile.fail .val{{color:var(--bad)}}
.tile.ok .val{{color:var(--ok)}}
section{{background:var(--card);border:1px solid #ddd;padding:12px 16px;margin:12px 0}}
section>h2{{margin:0 0 10px;font-size:1.1rem;color:var(--accent)}}
.source{{font-size:10px;color:var(--muted);border-bottom:1px dotted #aaa;cursor:help}}
.bar-row{{margin:8px 0}}
.bar-label{{font-size:12px;margin-bottom:2px}}
.bar{{display:flex;height:22px;border:1px solid #ccc;overflow:hidden;font-size:11px}}
.bar span{{display:flex;align-items:center;justify-content:center;color:#fff;min-width:2px}}
.MATCH{{background:#2e7d32}}.INVALID_SCENARIO{{background:#6d6d6d}}.DISPUTED{{background:#f9a825;color:#222}}
.LABEL_ONLY{{background:#7b1fa2}}.REAL_DEFECT{{background:var(--bad)}}
.legend{{display:flex;flex-wrap:wrap;gap:8px;font-size:11px;margin:8px 0}}
.legend i{{display:inline-block;width:12px;height:12px;margin-right:4px;vertical-align:middle}}
table.data{{width:100%;border-collapse:collapse;font-size:12px}}
table.data th,table.data td{{border:1px solid #ddd;padding:4px 6px;text-align:left}}
table.data th{{background:#eef2f6}}
tr.open td{{background:#ffeaea}}
tr.fixed td{{background:#f4fff6}}
.tabs{{display:flex;gap:4px;flex-wrap:wrap;margin-bottom:8px}}
.tab{{padding:6px 10px;border:1px solid #ccc;background:#eee;cursor:pointer;font-size:12px}}
.tab.active{{background:var(--accent);color:#fff;border-color:var(--accent)}}
.panel{{display:none}}.panel.active{{display:block}}
.explorer{{display:grid;grid-template-columns:1fr;gap:8px}}
@media(min-width:900px){{.explorer.split{{grid-template-columns:1.2fr 1fr}}}}
#side{{border:1px solid #ddd;padding:8px;max-height:420px;overflow:auto;font-size:11px;background:#fafafa}}
.controls{{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:8px}}
.controls input,select{{font-size:12px;padding:4px}}
button{{font-size:12px;padding:4px 8px;cursor:pointer}}
.chart svg{{max-width:100%;height:auto}}
.greybox{{background:#eee;border:1px solid #ccc;padding:10px;color:#444}}
details.tech{{margin-top:8px}}
.collapsed-hint{{font-size:11px;color:var(--muted)}}
@media print{{
  .no-print{{display:none!important}}
  details.tech{{display:block}} details.tech>summary{{display:none}}
  .panel{{display:block!important}}
  section,header,.tile{{break-inside:avoid}}
}}
</style>
</head>
<body>
<div class="wrap">
<header>
  <h1>Calling reliability dashboard</h1>
  <div class="meta" id="hdr-meta"></div>
  <p class="status">Offline simulation only. No real phone calls yet.</p>
</header>
<div class="kpi" id="kpi"></div>
<section id="sec-bars">
  <h2>Results by category <span class="source" title="source: data.json categoryBars; triage from agreed class map; run 20261124T064811Z PRE-FIX">source</span></h2>
  <p class="collapsed-hint">INVALID means the test script, not the agent, was the problem.</p>
  <div class="tabs no-print" id="split-tabs"></div>
  <div id="cat-bars"></div>
  <div class="legend" id="legend"></div>
</section>
<section>
  <h2>Issues found <span class="source" title="source: data.json issues">source</span></h2>
  <table class="data" id="issues-tbl"><thead><tr><th>Problem</th><th>Example caller line</th><th>What agent did</th><th>Severity</th><th>Status</th><th>Guard test</th></tr></thead><tbody></tbody></table>
</section>
<section>
  <h2>Scenario explorer <span class="source" title="source: data.json cases">source</span></h2>
  <div class="controls no-print">
    <input type="search" id="q" placeholder="Search id or caller text" style="min-width:200px">
    <select id="f-set"><option value="">all sets</option></select>
    <select id="f-split"><option value="">all splits</option></select>
    <select id="f-class"><option value="">all classes</option></select>
    <label><input type="checkbox" id="f-mismatch"> mismatches only</label>
    <label><input type="checkbox" id="f-real"> REAL_DEFECT only</label>
  </div>
  <div class="explorer split" id="explorer">
    <div><table class="data" id="case-tbl"><thead><tr><th>id</th><th>set</th><th>cat</th><th>split</th><th>expected</th><th>actual</th><th>class</th><th>run</th></tr></thead><tbody></tbody></table></div>
    <div id="side"><em>Click a row for transcript.</em></div>
  </div>
</section>
<section>
  <h2>Speed and cost <span class="source" title="source: intent LLM n=36 from artifacts; harness wall n=222 in technical tab">source</span></h2>
  <div id="speed-tiles" class="kpi" style="grid-template-columns:repeat(4,1fr)"></div>
  <div class="chart" id="lat-chart"></div>
  <p class="greybox">Measured from this machine to Sarvam, not from the production server.</p>
</section>
<section>
  <h2>Safety checks (planted faults) <span class="source" title="source: pass3 canaries + cn_mutations README">source</span></h2>
  <table class="data" id="canary-tbl"></table>
</section>
<section class="greybox">
  <h2>Not tested yet</h2>
  <ul id="not-tested"></ul>
</section>
<section>
  <h2>Next steps</h2>
  <ol id="next-steps"></ol>
</section>
<section>
  <div class="tabs no-print" id="main-tabs">
    <button type="button" class="tab active" data-panel="p-dash">Dashboard</button>
    <button type="button" class="tab" data-panel="p-live">Live calls</button>
  </div>
  <div id="p-dash" class="panel active"></div>
  <div id="p-live" class="panel">
    <p id="live-tally"></p>
    <table class="data" id="live-tbl"><thead><tr><th>#</th><th>Phrase</th><th>Expected</th><th>Actual</th><th>Notes</th></tr></thead><tbody></tbody></table>
    <div class="no-print" style="margin-top:8px">
      <button type="button" id="export-live">Export CSV</button>
      <span class="source" title="Edits stored in browser localStorage only">localStorage</span>
    </div>
  </div>
</section>
<details class="tech no-print">
  <summary>Technical appendix</summary>
  <div id="tech-body"></div>
</details>
<p class="meta">Arithmetic: triage {esc(str(c.get('triage_match', '?')))} MATCH + {esc(str(c.get('triage_mismatch', '?')))} mismatch = {esc(str(c.get('triage_total', '?')))} ({esc(c.get('triage_ok', '?'))}). Cases in explorer: {esc(str(c.get('case_rows', '?')))}.</p>
</div>
<script>
const DATA = {payload};
(function(){{
  const $ = (s)=>document.querySelector(s);
  const meta = DATA.meta || {{}};
  $('#hdr-meta').innerHTML = 'Generated ' + meta.generated + ' &middot; branch <code>' + meta.branch + '</code> &middot; commit <code>' + meta.commit + '</code> &middot; scenarios sha256 <code>' + meta.scenarios_sha256 + '</code>';
  const kpi = DATA.kpi || {{}};
  const tiles = [
    ['Tests run', kpi.tests_run, kpi.tests_breakdown, ''],
    ['Scenarios matched', kpi.scenarios_matched, kpi.scenarios_matched_sub, ''],
    ['False AI connections', kpi.false_handoff, kpi.false_handoff_sub, kpi.false_handoff==='0'?'ok':'fail'],
    ['Real defects found / fixed', kpi.defects_found_fixed, kpi.defects_tooltip, 'ok'],
    ['Offline fixtures', kpi.fixtures, '', 'ok'],
    ['Unit suites', kpi.unit_suites, kpi.unit_fail_names, kpi.unit_fail_n? 'fail':'ok']
  ];
  $('#kpi').innerHTML = tiles.map(t=>`<div class="tile ${{t[3]}}"><h3 title="${{t[2]||''}}">${{t[0]}}</h3><div class="val">${{t[1]}}</div><div class="sub">${{t[2]||''}}</div></div>`).join('');
  const classes = ['MATCH','INVALID_SCENARIO','DISPUTED','LABEL_ONLY','REAL_DEFECT'];
  const colors = {{MATCH:'#2e7d32',INVALID_SCENARIO:'#6d6d6d',DISPUTED:'#f9a825',LABEL_ONLY:'#7b1fa2',REAL_DEFECT:'#b00020'}};
  $('#legend').innerHTML = classes.map(c=>`<span><i style="background:${{colors[c]}}"></i>${{c}}</span>`).join('');
  let splitFilter = 'ALL';
  const splits = ['ALL','DEV','HOLDOUT'];
  $('#split-tabs').innerHTML = splits.map(s=>`<button type="button" class="tab ${{s==='ALL'?'active':''}}" data-split="${{s}}">${{s}}</button>`).join('');
  function renderBars(){{
    const bars = (DATA.categoryBars||[]).filter(b=> splitFilter==='ALL' || b.split===splitFilter || (splitFilter==='ALL'));
    const use = splitFilter==='ALL' ? DATA.categoryBarsAll || DATA.categoryBars : (DATA.categoryBars||[]).filter(b=>b.split===splitFilter);
    $('#cat-bars').innerHTML = use.map(b=>{{
      const segs = classes.map(c=>{{const n=b.counts[c]||0; return n?`<span class="${{c}}" style="flex:${{n}};background:${{colors[c]}}" title="${{c}} ${{n}}">${{n}}</span>`:''}}).join('');
      const tot = classes.reduce((s,c)=>s+(b.counts[c]||0),0);
      return `<div class="bar-row"><div class="bar-label">${{b.category}} (${{tot}})</div><div class="bar">${{segs}}</div></div>`;
    }}).join('');
  }}
  $('#split-tabs').onclick = e=>{{ if(!e.target.dataset.split) return; splitFilter=e.target.dataset.split; document.querySelectorAll('#split-tabs .tab').forEach(t=>t.classList.toggle('active',t.dataset.split===splitFilter)); renderBars(); }};
  renderBars();
  $('#issues-tbl tbody').innerHTML = (DATA.issues||[]).map(r=>`<tr class="${{r.status==='open'?'open':'fixed'}}"><td>${{esc(r.problem)}}</td><td>${{esc(r.caller)}}</td><td>${{esc(r.agent)}}</td><td>${{esc(r.severity)}}</td><td>${{esc(r.status)}}</td><td>${{esc(r.guard)}}</td></tr>`).join('');
  function esc(s){{const d=document.createElement('div');d.textContent=s;return d.innerHTML;}}
  const cases = DATA.cases || [];
  const sets = [...new Set(cases.map(c=>c.set))].sort();
  const fset=$('#f-set'); sets.forEach(s=>{{const o=document.createElement('option');o.value=s;o.textContent=s;fset.appendChild(o);}});
  classes.forEach(c=>{{const o=document.createElement('option');o.value=c;o.textContent=c;$('#f-class').appendChild(o);}});
  function filterCases(){{
    const q=($('#q').value||'').toLowerCase();
    const fs=$('#f-set').value, fsp=$('#f-split').value, fc=$('#f-class').value;
    const mm=$('#f-mismatch').checked, rd=$('#f-real').checked;
    return cases.filter(c=>{{
      if(fs && c.set!==fs) return false;
      if(fsp && c.split!==fsp) return false;
      if(fc && c.triage_class!==fc) return false;
      if(mm && c.match==='yes') return false;
      if(rd && c.triage_class!=='REAL_DEFECT') return false;
      if(q && !(c.id.toLowerCase().includes(q)||(c.caller_lines||'').toLowerCase().includes(q))) return false;
      return true;
    }});
  }}
  function showCases(){{
    const rows = filterCases();
    $('#case-tbl tbody').innerHTML = rows.map((c,i)=>`<tr data-idx="${{cases.indexOf(c)}}" style="cursor:pointer"><td>${{c.id}}</td><td>${{c.set}}</td><td>${{c.category}}</td><td>${{c.split}}</td><td>${{esc(c.expected)}}</td><td>${{esc([c.actual_run1,c.actual_run2,c.actual_run3].filter(Boolean).join(' / '))}}</td><td>${{c.triage_class}}</td><td>${{esc(c.run_id)}}</td></tr>`).join('');
  }}
  ['q','f-set','f-split','f-class','f-mismatch','f-real'].forEach(id=>{{const el=$('#'+id); el&&el.addEventListener('input',showCases); el&&el.addEventListener('change',showCases);}});
  showCases();
  $('#case-tbl tbody').onclick = e=>{{ const tr=e.target.closest('tr'); if(!tr) return; const c=cases[+tr.dataset.idx]; if(!c||!c.transcript){{$('#side').innerHTML='<em>No transcript in artifact.</em>';return;}}
    $('#side').innerHTML = '<h3>'+esc(c.id)+'</h3>' + c.transcript.map(t=>`<div style="margin:6px 0;border-bottom:1px solid #ddd;padding-bottom:4px"><strong>Caller:</strong> ${{esc(t.caller||'(silence)')}}<br><strong>Agent:</strong> ${{esc(t.clip_text||t.clip||'')}} <small>(${{esc(t.clip||'')}})</small><br><small>state=${{esc(t.state)}} rule=${{esc(t.rule_label)}} llm=${{esc(t.intent_llm)}} conf=${{esc(t.confidence)}} accepted_by=${{esc(t.accepted_by)}} gate=${{esc(t.gate_action)}}</small></div>`).join('');
  }};
  const lat = DATA.latency || {{}};
  $('#speed-tiles').innerHTML = [
    ['Intent LLM p50', lat.p50+' ms', 'n='+lat.n],
    ['p95', lat.p95+' ms', ''],
    ['max', lat.max+' ms', 'timeouts@'+lat.timeout_ms+'ms: '+lat.timeouts],
    ['Cost 064811Z', '$'+lat.cost_usd, lat.llm_calls+' LLM calls']
  ].map(t=>`<div class="tile"><h3>${{t[0]}}</h3><div class="val">${{t[1]}}</div><div class="sub">${{t[2]}}</div></div>`).join('');
  const p50=+lat.p50||0,p95=+lat.p95||0,mx=+lat.max||800; const w=400,h=80,sc=w/mx;
  $('#lat-chart').innerHTML = `<svg width="${{w}}" height="${{h}}" viewBox="0 0 ${{w}} ${{h}}" role="img"><text x="0" y="12" font-size="10">Intent model latency (ms)</text>
    <rect x="0" y="20" width="${{p50*sc}}" height="20" fill="var(--accent)"/><text x="${{p50*sc+4}}" y="34" font-size="10">p50</text>
    <rect x="0" y="45" width="${{p95*sc}}" height="20" fill="#4a8ab8"/><text x="${{p95*sc+4}}" y="59" font-size="10">p95</text>
    <rect x="0" y="70" width="${{w}}" height="8" fill="#ccc"/><text x="0" y="78" font-size="9">max=${{mx}}</text></svg>`;
  $('#canary-tbl').innerHTML = '<tr><th>Fault</th><th>Caught by scenarios</th><th>Notes</th></tr>' + (DATA.canaries||[]).map(r=>`<tr><td>${{esc(r.fault)}}</td><td>${{esc(r.caught)}}</td><td>${{esc(r.note)}}</td></tr>`).join('');
  $('#not-tested').innerHTML = (DATA.not_tested||[]).map(x=>`<li>${{esc(x)}}</li>`).join('');
  $('#next-steps').innerHTML = (DATA.next_steps||[]).map(s=>`<li><strong>${{esc(s.owner)}}</strong> — ${{esc(s.text)}} <em>(done when: ${{esc(s.done)}})</em></li>`).join('');
  const live = DATA.live_phrases || [];
  const LS='reliability_live_v1';
  let saved={{}}; try{{saved=JSON.parse(localStorage.getItem(LS)||'{{}}');}}catch(e){{}}
  function renderLive(){{
    const opts=['','as expected','connected wrongly','ignored a real yes','dead air','other'];
    $('#live-tbl tbody').innerHTML = live.map((row,i)=>{{
      const k='r'+i; const s=saved[k]||{{}};
      const sel=opts.map(o=>`<option value="${{o}}" ${{s.actual===o?'selected':''}}>${{o||'—'}}</option>`).join('');
      return `<tr><td>${{i+1}}</td><td>${{esc(row.phrase)}}</td><td>${{esc(row.expected)}}</td><td><select class="live-act" data-k="${{k}}">${{sel}}</select></td><td><input class="live-note" data-k="${{k}}" value="${{esc(s.notes||'')}}" style="width:100%"></td></tr>`;
    }}).join('');
    updTally();
  }}
  function updTally(){{
    let d={{}}; document.querySelectorAll('.live-act').forEach(el=>{{const v=el.value||'pending'; d[v]=(d[v]||0)+1;}});
    $('#live-tally').textContent = 'Live call tally: ' + Object.entries(d).map(([k,v])=>k+': '+v).join(', ');
  }}
  renderLive();
  document.body.addEventListener('change',e=>{{ if(e.target.classList.contains('live-act')||e.target.classList.contains('live-note')){{ const k=e.target.dataset.k; saved[k]=saved[k]||{{}}; if(e.target.classList.contains('live-act')) saved[k].actual=e.target.value; else saved[k].notes=e.target.value; localStorage.setItem(LS,JSON.stringify(saved)); updTally(); }} }});
  $('#export-live').onclick=()=>{{
    const lines=['num,phrase,expected,actual,notes'];
    live.forEach((row,i)=>{{const s=saved['r'+i]||{{}}; lines.push([i+1,JSON.stringify(row.phrase),JSON.stringify(row.expected),JSON.stringify(s.actual||''),JSON.stringify(s.notes||'')].join(','));}});
    const a=document.createElement('a'); a.href='data:text/csv,'+encodeURIComponent(lines.join('\\n')); a.download='live_calls.csv'; a.click();
  }};
  $('#main-tabs').onclick=e=>{{const p=e.target.dataset.panel; if(!p) return; document.querySelectorAll('#main-tabs .tab').forEach(t=>t.classList.toggle('active',t.dataset.panel===p)); document.querySelectorAll('.panel').forEach(x=>x.classList.toggle('active',x.id===p));}};
  $('#tech-body').innerHTML = (DATA.technical||[]).map(block=>`<h3>${{esc(block.title)}}</h3><pre style="font-size:11px;white-space:pre-wrap">${{esc(block.body)}}</pre>`).join('');
}})();
</script>
</body>
</html>"""