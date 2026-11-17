#!/usr/bin/env python3
"""把多篇 spec 汇总成一个跨篇生词库，并生成离线复习页（SM-2 间隔重复）。

用法：
    python build_library.py --root vocab-story [--out vocab-story/library]

产物（默认在 <root>/library/）：
    vocab-library.json   跨篇词库数据（同词多篇会攒多个例句）
    生词库-总表.csv       全部词的总表，可直接开 Excel 或导入 Anki
    生词复习页.html       单文件离线页面，复习进度存在浏览器 localStorage

设计要点：
- 同一个词在不同篇里出现，不合并成一条释义，而是**保留多个例句**——多语境多线索，
  符合“编码多样性”，复习时看到的是不同篇里的不同句子。
- 只汇总 target（目标词），整篇的基础词不进库，否则库会被 a/the/is 淹没。
- 排程用 SM-2（和 Anki 早期算法同源），四档评分映射 q=2/3/4/5。
- 复习进度只存在浏览器里；页面提供导出/导入 JSON，方便换机器或备份。
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
from pathlib import Path

MARK = re.compile(r"\[\[([^\]]+)\]\]")


def plain(text: str) -> str:
    return MARK.sub(lambda m: m.group(1), text)


def sentence_for(lines: list[dict], word: str) -> tuple[str, str]:
    pattern = re.compile(r"\[\[" + re.escape(word) + r"\]\]", re.IGNORECASE)
    for line in lines:
        if pattern.search(line["en"]):
            return plain(line["en"]), line.get("cn", "")
    return "", ""


def collect(root: Path) -> tuple[dict, list[dict]]:
    specs = sorted(root.glob("*/spec.json"))
    lib: dict[str, dict] = {}
    pieces: list[dict] = []
    for spec_path in specs:
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        slug = spec_path.parent.name
        title = spec.get("title") or slug
        table = {w["w"].lower(): w for w in spec.get("words", [])}
        lines = spec.get("lines", [])
        pieces.append({"slug": slug, "title": title, "count": len(spec.get("target", []))})
        for word in spec.get("target", []):
            key = word.lower()
            entry = table.get(key, {})
            item = lib.setdefault(key, {
                "w": word, "ph": "", "pos": "", "cn": [], "form": "",
                "notes": [], "examples": [], "pieces": [], "audio": "",
            })
            if not item["ph"]:
                item["ph"] = entry.get("ph", "")
            if not item["pos"]:
                item["pos"] = entry.get("pos", "")
            cn = (entry.get("cn") or "").strip()
            if cn and cn not in item["cn"]:
                item["cn"].append(cn)
            note = (entry.get("note") or "").strip()
            if note and note not in item["notes"]:
                item["notes"].append(note)
            en, zh = sentence_for(lines, word)
            if en and all(ex["en"] != en for ex in item["examples"]):
                item["examples"].append({"en": en, "cn": zh, "title": title, "slug": slug})
            if slug not in [p["slug"] for p in item["pieces"]]:
                item["pieces"].append({"slug": slug, "title": title})
            fname = word.replace("'", "_") + ".mp3"
            clip = spec_path.parent / "words" / fname
            if clip.exists() and not item["audio"]:
                item["audio"] = str(clip)
    return lib, pieces


def write_csv(lib: dict, path: Path) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["单词", "音标", "词性", "释义", "例句", "例句译文", "用法提示", "出处"])
        for key in sorted(lib):
            item = lib[key]
            first = item["examples"][0] if item["examples"] else {"en": "", "cn": ""}
            writer.writerow([
                item["w"], item["ph"], item["pos"], "；".join(item["cn"]),
                first["en"], first["cn"], " / ".join(item["notes"]),
                "、".join(p["title"] for p in item["pieces"]),
            ])


HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
:root{--bg:#faf9f6;--card:#fff;--line:#e6e3dc;--ink:#23211d;--dim:#6f6a61;--hint:#9a948a;
--accent:#0f6e56;--accent-soft:#e1f5ee;--warn:#a32d2d;--warn-soft:#fcebeb;--mid:#854f0b;--mid-soft:#faeeda}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);
font-family:-apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",system-ui,sans-serif;
line-height:1.6;-webkit-font-smoothing:antialiased}
.wrap{max-width:760px;margin:0 auto;padding:28px 20px 80px}
header{display:flex;align-items:baseline;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:6px}
h1{font-size:19px;font-weight:500;margin:0}
.meta{font-size:12px;color:var(--hint)}
.chips{display:flex;gap:8px;flex-wrap:wrap;margin:14px 0 22px}
.chip{font-size:12px;padding:4px 10px;border-radius:999px;background:#f1efe8;color:var(--dim);border:1px solid var(--line)}
.chip b{font-weight:500;color:var(--ink)}
.chip.due{background:var(--mid-soft);color:var(--mid);border-color:#f0dcb4}
.tabs{display:flex;gap:4px;border-bottom:1px solid var(--line);margin-bottom:22px}
.tab{padding:8px 14px;font-size:14px;color:var(--dim);background:none;border:none;border-bottom:2px solid transparent;cursor:pointer;font-family:inherit}
.tab.on{color:var(--accent);border-bottom-color:var(--accent);font-weight:500}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:30px 28px}
.word{font-size:34px;font-weight:500;letter-spacing:.3px;line-height:1.2}
.ph{color:var(--dim);font-size:15px;margin-top:6px;font-family:"Segoe UI",system-ui,sans-serif}
.spk{display:inline-flex;align-items:center;gap:6px;margin-top:14px;padding:6px 12px;font-size:13px;
border:1px solid var(--line);border-radius:999px;background:#fff;color:var(--dim);cursor:pointer;font-family:inherit}
.spk:hover{border-color:#cfcac0;color:var(--ink)}
.answer{margin-top:24px;padding-top:22px;border-top:1px dashed var(--line);display:none}
.answer.on{display:block}
.sense{font-size:20px;font-weight:500}
.pos{font-size:13px;color:var(--hint);margin-left:6px;font-weight:400}
.ex{margin:16px 0 4px;padding:14px 16px;background:#faf9f6;border-left:3px solid var(--accent-soft);border-radius:0 8px 8px 0}
.ex .en{font-size:15px}
.ex .en mark{background:var(--accent-soft);color:#085041;padding:0 3px;border-radius:3px}
.ex .cn{font-size:13px;color:var(--dim);margin-top:6px}
.ex .src{font-size:11px;color:var(--hint);margin-top:8px}
.note{font-size:13px;color:var(--dim);margin-top:14px;padding:10px 14px;background:var(--mid-soft);border-radius:8px}
.btns{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin-top:24px}
.btns button{padding:12px 6px;font-size:13px;border-radius:8px;border:1px solid var(--line);background:#fff;cursor:pointer;font-family:inherit;color:var(--dim);transition:.12s}
.btns button b{display:block;font-size:14px;font-weight:500;color:var(--ink);margin-bottom:2px}
.btns button:hover{transform:translateY(-1px)}
.btns .b1:hover{border-color:var(--warn);background:var(--warn-soft)}
.btns .b2:hover{border-color:#d9a44a;background:var(--mid-soft)}
.btns .b3:hover,.btns .b4:hover{border-color:var(--accent);background:var(--accent-soft)}
.reveal{width:100%;margin-top:26px;padding:13px;font-size:14px;border-radius:8px;border:1px solid var(--line);
background:#f1efe8;color:var(--ink);cursor:pointer;font-family:inherit}
.reveal:hover{background:#eae7df}
.bar{height:3px;background:var(--line);border-radius:2px;margin:18px 0 0;overflow:hidden}
.bar i{display:block;height:100%;background:var(--accent);width:0;transition:.25s}
.empty{text-align:center;padding:46px 10px;color:var(--dim);font-size:14px}
.empty b{display:block;font-size:17px;color:var(--ink);font-weight:500;margin-bottom:8px}
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{text-align:left;padding:9px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:12px;color:var(--hint);font-weight:400}
td.w{font-weight:500}
.st{font-size:11px;padding:2px 7px;border-radius:999px;white-space:nowrap}
.st.new{background:#f1efe8;color:var(--dim)}
.st.learn{background:var(--mid-soft);color:var(--mid)}
.st.done{background:var(--accent-soft);color:#085041}
.toolbar{display:flex;gap:8px;margin-bottom:14px;flex-wrap:wrap}
.toolbar input,.toolbar select{padding:8px 12px;font-size:13px;border:1px solid var(--line);border-radius:8px;font-family:inherit;background:#fff;color:var(--ink)}
.toolbar input{flex:1;min-width:160px}
.stat{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-bottom:20px}
.stat div{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px}
.stat b{display:block;font-size:22px;font-weight:500}
.stat span{font-size:12px;color:var(--hint)}
.forecast{display:flex;gap:6px;align-items:flex-end;height:90px;margin:18px 0 6px}
.forecast div{flex:1;background:var(--accent-soft);border-radius:4px 4px 0 0;min-height:3px;position:relative}
.forecast div span{position:absolute;bottom:-20px;left:0;right:0;text-align:center;font-size:10px;color:var(--hint)}
.ops{display:flex;gap:8px;flex-wrap:wrap;margin-top:34px}
.ops button{padding:9px 14px;font-size:13px;border:1px solid var(--line);border-radius:8px;background:#fff;cursor:pointer;font-family:inherit;color:var(--dim)}
.ops button:hover{color:var(--ink);border-color:#cfcac0}
.hide{display:none}
footer{margin-top:40px;font-size:12px;color:var(--hint);text-align:center}
@media(max-width:560px){.btns{grid-template-columns:repeat(2,1fr)}.stat{grid-template-columns:repeat(2,1fr)}.word{font-size:28px}}
</style>
</head>
<body>
<div class="wrap">
<header><h1>__TITLE__</h1><div class="meta" id="meta"></div></header>
<div class="chips" id="chips"></div>

<div class="tabs">
  <button class="tab on" data-v="review">复习</button>
  <button class="tab" data-v="list">词表</button>
  <button class="tab" data-v="stat">统计</button>
</div>

<section id="v-review">
  <div id="reviewBox"></div>
  <div class="bar"><i id="prog"></i></div>
</section>

<section id="v-list" class="hide">
  <div class="toolbar">
    <input id="q" placeholder="搜索单词或释义…">
    <select id="fst"><option value="">全部状态</option><option value="new">未学</option><option value="learn">学习中</option><option value="done">已掌握</option></select>
    <select id="fpc"><option value="">全部篇目</option></select>
  </div>
  <table><thead><tr><th>单词</th><th>释义</th><th>状态</th><th>下次复习</th></tr></thead><tbody id="rows"></tbody></table>
</section>

<section id="v-stat" class="hide">
  <div class="stat" id="statBox"></div>
  <h3 style="font-size:14px;font-weight:500;margin:26px 0 4px">未来 14 天到期</h3>
  <div class="forecast" id="forecast"></div>
  <div class="ops">
    <button id="exp">导出进度 JSON</button>
    <button id="imp">导入进度 JSON</button>
    <button id="reset">清空全部进度</button>
  </div>
  <input type="file" id="file" accept=".json" class="hide">
</section>

<footer id="foot"></footer>
</div>

<script id="DATA" type="application/json">__DATA__</script>
<script>
const WORDS = JSON.parse(document.getElementById('DATA').textContent);
const STORE = 'vocab-library-v1';
const DAY = 86400000;
const iso = d => new Date(d).toISOString().slice(0,10);
const today = () => iso(Date.now());
let state = {};
try { state = JSON.parse(localStorage.getItem(STORE) || '{}'); } catch (e) { state = {}; }
const save = () => localStorage.setItem(STORE, JSON.stringify(state));

function rec(w){ return state[w] || {ef:2.5, interval:0, reps:0, lapses:0, due:'', last:''}; }
function status(w){
  const r = rec(w);
  if (!r.reps && !r.last) return 'new';
  if (r.reps >= 3 && r.interval >= 14) return 'done';
  return 'learn';
}
function isDue(w){ const r = rec(w); return !r.due || r.due <= today(); }

function grade(w, q){
  const r = rec(w);
  if (q < 3){ r.reps = 0; r.interval = 1; r.lapses = (r.lapses||0) + 1; }
  else {
    r.reps = (r.reps||0) + 1;
    if (r.reps === 1) r.interval = 1;
    else if (r.reps === 2) r.interval = 3;
    else r.interval = Math.max(1, Math.round(r.interval * r.ef));
    const adj = 0.1 - (5-q)*(0.08 + (5-q)*0.02);
    r.ef = Math.max(1.3, r.ef + adj);
  }
  r.last = today();
  r.due = iso(Date.now() + r.interval * DAY);
  state[w] = r; save();
}

let queue = [], idx = 0, revealed = false;
function buildQueue(){
  queue = WORDS.filter(x => isDue(x.w)).map(x => x.w);
  idx = 0;
}
function shuffle(a){ for (let i=a.length-1;i>0;i--){ const j=Math.floor(Math.random()*(i+1)); [a[i],a[j]]=[a[j],a[i]]; } return a; }

function paintChips(){
  const total = WORDS.length, due = WORDS.filter(x => isDue(x.w)).length;
  const done = WORDS.filter(x => status(x.w) === 'done').length;
  const learn = WORDS.filter(x => status(x.w) === 'learn').length;
  document.getElementById('chips').innerHTML =
    `<span class="chip">总计 <b>${total}</b></span>` +
    `<span class="chip due">今日到期 <b>${due}</b></span>` +
    `<span class="chip">学习中 <b>${learn}</b></span>` +
    `<span class="chip">已掌握 <b>${done}</b></span>`;
}

function speak(text, src){
  if (src){
    const a = new Audio(src);
    a.play().catch(()=>tts(text));
  } else tts(text);
}
function tts(text){
  try {
    const u = new SpeechSynthesisUtterance(text);
    u.lang = 'en-US'; u.rate = 0.9;
    const v = speechSynthesis.getVoices().find(x => /en-US|en_GB/.test(x.lang));
    if (v) u.voice = v;
    speechSynthesis.cancel(); speechSynthesis.speak(u);
  } catch (e) {}
}

function renderReview(){
  const box = document.getElementById('reviewBox');
  const prog = document.getElementById('prog');
  if (!queue.length){
    box.innerHTML = `<div class="card"><div class="empty"><b>今天的复习清完了</b>到期词已全部过完，明天再来。<br>想加练可以在「词表」里点任意单词。</div></div>`;
    prog.style.width = '100%';
    return;
  }
  if (idx >= queue.length){ buildQueue(); idx = 0; }
  const w = queue[idx];
  const item = WORDS.find(x => x.w === w);
  const ex = item.examples[0] || {en:'', cn:'', title:''};
  const en = ex.en.replace(new RegExp('\\b(' + w.replace(/[.*+?^${}()|[\]\\]/g,'\\$&') + ')\\b','ig'), '<mark>$1</mark>');
  box.innerHTML = `
  <div class="card">
    <div class="word">${item.w}</div>
    <div class="ph">${item.ph || ''}<span style="margin-left:10px;color:#9a948a">${item.pos || ''}</span></div>
    <button class="spk" id="spk">▶ 发音</button>
    <div class="answer ${revealed ? 'on' : ''}" id="ans">
      <div class="sense">${item.cn.join('；') || '（缺释义）'}</div>
      ${ex.en ? `<div class="ex"><div class="en">${en}</div><div class="cn">${ex.cn || ''}</div><div class="src">— ${ex.title || ''}</div></div>` : ''}
      ${item.notes.length ? `<div class="note">${item.notes.join(' / ')}</div>` : ''}
    </div>
    ${revealed ? `<div class="btns">
      <button class="b1" data-q="2"><b>忘记</b>1 天后再来</button>
      <button class="b2" data-q="3"><b>模糊</b>勉强想起</button>
      <button class="b3" data-q="4"><b>想起</b>基本记住</button>
      <button class="b4" data-q="5"><b>秒懂</b>太简单了</button>
    </div>` : `<button class="reveal" id="rev">显示答案（空格）</button>`}
  </div>`;
  prog.style.width = ((idx) / queue.length * 100) + '%';
  document.getElementById('spk').onclick = () => speak(item.w, item.audio);
  const rev = document.getElementById('rev');
  if (rev) rev.onclick = () => { revealed = true; renderReview(); };
  box.querySelectorAll('.btns button').forEach(b => b.onclick = () => {
    grade(w, +b.dataset.q);
    idx++; revealed = false;
    paintChips(); renderReview();
    if (idx < queue.length) setTimeout(()=>speak(WORDS.find(x=>x.w===queue[idx]).w, WORDS.find(x=>x.w===queue[idx]).audio), 320);
  });
}

function renderList(){
  const q = document.getElementById('q').value.trim().toLowerCase();
  const fst = document.getElementById('fst').value;
  const fpc = document.getElementById('fpc').value;
  const rows = WORDS.filter(x => {
    if (q && !(x.w.toLowerCase().includes(q) || x.cn.join('').includes(q))) return false;
    if (fst && status(x.w) !== fst) return false;
    if (fpc && !x.pieces.some(p => p.slug === fpc)) return false;
    return true;
  });
  document.getElementById('rows').innerHTML = rows.map(x => {
    const r = rec(x.w), st = status(x.w);
    const label = {new:'未学', learn:'学习中', done:'已掌握'}[st];
    return `<tr><td class="w">${x.w}<div style="font-size:11px;color:#9a948a">${x.ph||''}</div></td>
      <td>${x.cn.join('；')}</td><td><span class="st ${st}">${label}</span></td>
      <td style="color:#9a948a">${r.due || '—'}</td></tr>`;
  }).join('') || `<tr><td colspan="4" style="text-align:center;color:#9a948a;padding:30px">没有匹配的词</td></tr>`;
}

function renderStat(){
  const c = {new:0, learn:0, done:0};
  WORDS.forEach(x => c[status(x.w)]++);
  document.getElementById('statBox').innerHTML = `
    <div><b>${WORDS.length}</b><span>词库总量</span></div>
    <div><b>${c.new}</b><span>未学</span></div>
    <div><b>${c.learn}</b><span>学习中</span></div>
    <div><b>${c.done}</b><span>已掌握</span></div>`;
  const days = [], count = [];
  for (let i=0;i<14;i++){ days.push(iso(Date.now()+i*DAY)); count.push(0); }
  WORDS.forEach(x => { const d = rec(x.w).due; const k = days.indexOf(d); if (k >= 0) count[k]++; });
  const max = Math.max(1, ...count);
  document.getElementById('forecast').innerHTML = days.map((d,i) =>
    `<div style="height:${count[i]/max*100}%" title="${d}：${count[i]} 词"><span>${d.slice(5)}</span></div>`).join('');
}

document.querySelectorAll('.tab').forEach(t => t.onclick = () => {
  document.querySelectorAll('.tab').forEach(x => x.classList.remove('on'));
  t.classList.add('on');
  ['review','list','stat'].forEach(v => document.getElementById('v-'+v).classList.toggle('hide', v !== t.dataset.v));
  if (t.dataset.v === 'list') renderList();
  if (t.dataset.v === 'stat') renderStat();
});
['q','fst','fpc'].forEach(id => document.getElementById(id).oninput = renderList);
document.addEventListener('keydown', e => {
  if (document.getElementById('v-review').classList.contains('hide')) return;
  if (e.code === 'Space'){ e.preventDefault(); if (!revealed){ revealed = true; renderReview(); } return; }
  if (revealed && ['1','2','3','4'].includes(e.key)){
    const btn = document.querySelector(`.btns button[data-q="${+e.key+1}"]`);
    if (btn) btn.click();
  }
});
document.getElementById('exp').onclick = () => {
  const blob = new Blob([JSON.stringify(state, null, 2)], {type:'application/json'});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = '生词复习进度-' + today() + '.json';
  a.click();
};
document.getElementById('imp').onclick = () => document.getElementById('file').click();
document.getElementById('file').onchange = ev => {
  const f = ev.target.files[0]; if (!f) return;
  const fr = new FileReader();
  fr.onload = () => {
    try { state = JSON.parse(fr.result); save(); buildQueue(); paintChips(); renderReview(); renderList(); renderStat(); alert('进度已导入'); }
    catch (err) { alert('文件解析失败'); }
  };
  fr.readAsText(f);
};
document.getElementById('reset').onclick = () => {
  if (!confirm('清空全部复习进度？这一步不可撤销。')) return;
  state = {}; save(); buildQueue(); paintChips(); renderReview(); renderList(); renderStat();
};

const pc = document.getElementById('fpc');
WORDS.flatMap(x => x.pieces).filter((p,i,a) => a.findIndex(y => y.slug === p.slug) === i)
  .forEach(p => { const o = document.createElement('option'); o.value = p.slug; o.textContent = p.title; pc.appendChild(o); });
document.getElementById('meta').textContent = '生成于 __GENERATED__';
document.getElementById('foot').textContent = '离线页面 · 进度存在本机浏览器 · 换设备请用「统计」里的导出/导入';
buildQueue();
shuffle(queue);
paintChips(); renderReview(); renderList(); renderStat();
</script>
</body>
</html>
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path("."), help="成品根目录，默认当前目录")
    parser.add_argument("--out", type=Path, default=None, help="输出目录，默认 <root>/library")
    args = parser.parse_args()

    root = args.root.resolve()
    out = (args.out or (root / "library")).resolve()
    out.mkdir(parents=True, exist_ok=True)

    lib, pieces = collect(root)
    if not lib:
        print(f"没找到任何 spec.json（在 {root} 下的子目录里找），先出成品再来建库。")
        return 1

    for item in lib.values():
        if item["audio"]:
            item["audio"] = os.path.relpath(item["audio"], out).replace("\\", "/")

    payload = {k: lib[k] for k in sorted(lib)}
    (out / "vocab-library.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    write_csv(payload, out / "生词库-总表.csv")

    from datetime import datetime
    html = (HTML.replace("__TITLE__", f"生词复习 · {len(payload)} 词")
                .replace("__DATA__", json.dumps(list(payload.values()), ensure_ascii=False))
                .replace("__GENERATED__", datetime.now().strftime("%Y-%m-%d %H:%M")))
    (out / "生词复习页.html").write_text(html, encoding="utf-8")

    dup = sum(1 for v in lib.values() if len(v["pieces"]) > 1)
    print(f"汇总 {len(pieces)} 篇 → {len(lib)} 个不重复目标词（跨篇重复 {dup} 个）")
    for p in pieces:
        print(f"  · {p['title']}：{p['count']} 词")
    print(f"输出目录：{out}")
    print("  vocab-library.json / 生词库-总表.csv / 生词复习页.html")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
