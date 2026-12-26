'use strict';

const $ = id => document.getElementById(id);
const rows = JSON.parse($('features').textContent);
const catalog = new Map(rows.map(r => [r.id,r]));
const people = ['Tony','Sara'];
const priorities = ['优先','以后','不做'];
const modules = ['全部功能', ...new Set(rows.map(r => r.paths[0].split(' › ')[0]))];
const paths = [...new Set(rows.flatMap(r => r.paths))];
const records = {Tony:new Map(), Sara:new Map()};
const pending = new Map();
let person, editing = false, review = false, refreshing = false, importing = false;
let area = modules[0], filter = '全部', lastRead, toastTimer, offline = false;

function element(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
}
function press(button, active) { button.setAttribute('aria-pressed', String(active)); }
function notify(message) {
  clearTimeout(toastTimer);
  $('status').textContent = message;
  toastTimer = setTimeout(() => $('status').textContent = '', 3400);
}
function blank() { return {priority:'',actions:[],note:'',revision:0}; }
function marked(c) { return !!(c.priority || c.note.trim() || c.actions.length); }
function colleague() { return person === 'Tony' ? 'Sara' : 'Tony'; }
function same(a,b) {
  return a.priority === b.priority && a.note.trim() === b.note.trim() &&
    a.actions.length === b.actions.length && a.actions.every(x => b.actions.includes(x));
}
function value(who,r) {
  if (person === who && pending.has(r.id)) return pending.get(r.id).choice;
  const saved = records[who].get(r.id);
  if (saved) return saved;
  if (who === 'Tony' && r.defaultPriority) {
    return {...blank(),priority:r.defaultPriority,actions:r.defaultActions || [],preset:true};
  }
  return blank();
}
function pair(r) {
  const t = value('Tony',r);
  return [t.preset && $('hideDefaults').checked ? blank() : t, value('Sara',r)];
}
function category([a,b]) {
  if (marked(a) && marked(b)) return same(a,b) ? '两人一致' : '有差异';
  if (marked(a)) return '仅 Tony';
  if (marked(b)) return '仅 Sara';
  return '均未选';
}
function summarize(c) {
  return [c.priority || '待定',c.actions.join('、'),c.note.trim(),c.preset ? '历史预选' : ''].filter(Boolean).join(' · ');
}
function source(c) {
  if (c.preset) return '历史预选';
  if (c.revision) return marked(c) ? '个人填写' : '已清除';
  return '未填写';
}
function dateText(iso) {
  return new Intl.DateTimeFormat('zh-CN',{ timeZone:'Europe/London',month:'numeric',day:'numeric',
    hour:'2-digit',minute:'2-digit',hour12:false }).format(new Date(iso));
}
function remember(c) {
  const own = records[c.person];
  if (c.revision > (own.get(c.id)?.revision || 0)) own.set(c.id,c);
}
function status() {
  const blocked = [...pending.values()].some(d => d.error);
  const warning = blocked || offline;
  $('cloud').dataset.warn = String(warning);
  $('cloud').textContent = blocked ? '有修改未同步' : pending.size ? '正在保存 '+pending.size+' 项…' :
    offline ? '同步失败，显示上次结果' : refreshing ? '正在刷新…' :
    review ? '已更新 '+lastRead.toLocaleTimeString('en-GB') : '已与云端同步';
  $('refresh').disabled = refreshing || importing;
  $('legacy').disabled = !!pending.size || importing || refreshing;
  $('compare').disabled = !!pending.size || importing;
  $('personBtn').disabled = importing;
  $('export').disabled = $('copy').disabled = importing || !!pending.size;
}
function problemList() {
  const panel = $('problems');
  panel.replaceChildren();
  for (const [id,draft] of pending) {
    if (!draft.error) continue;
    const box = element('div');
    box.append(element('b','',id+' '+catalog.get(id).label+' · '+draft.error));
    const remote = draft.remote;
    if (remote) box.append(element('p','','云端 · '+summarize(remote)),element('p','','本页 · '+summarize(draft.choice)));
    const retry = element('button','btn',remote ? '保存本页版本' : '重试同步');
    retry.onclick = () => {
      if (remote) draft.choice.revision = remote.revision;
      draft.error = draft.remote = null;
      problemList();
      flush(id);
    };
    box.append(retry);
    const revert = element('button','btn',remote ? '使用云端版本' : '放弃本页修改并刷新');
    revert.onclick = () => {
      if (!remote && !confirm('放弃这项尚未保存的修改？')) return;
      if (remote) remember(remote);
      pending.delete(id);
      problemList();
      render();
      status();
      if (!remote) refresh();
    };
    box.append(revert);
    panel.append(box);
  }
  panel.hidden = !panel.children.length;
}
function redrawStamp(id) {
  const target = $(id)?.querySelector('.stamp');
  if (target) target.textContent = stamp(catalog.get(id));
}
function stamp(r) {
  if (pending.has(r.id)) return pending.get(r.id).error ? '未保存' : '正在保存…';
  const c = value(person,r);
  return c.preset ? '历史预选 · 可调整' : c.updated ? '已保存 · '+dateText(c.updated) : '';
}
function change(r, fields, delay=0) {
  const previous = value(person,r);
  const d = pending.get(r.id) || {sending:false, error:null, timer:null};
  d.choice = { ...previous, ...fields, preset:false };
  pending.set(r.id,d);
  clearTimeout(d.timer);
  if (!d.error) d.timer = setTimeout(() => flush(r.id),delay);
  else problemList();
  progress();
  status();
  redrawStamp(r.id);
}
async function flush(id) {
  const d = pending.get(id);
  if (!d || d.error || d.sending) return;
  clearTimeout(d.timer);
  d.sending = true;
  status();
  const sent = d.choice;
  const { priority, actions, note, revision } = sent;
  try {
    const res = await fetch('/api/choice',{ method:'PUT',headers:{'Content-Type':'application/json'},
      redirect:'error', keepalive:true, signal:AbortSignal.timeout(12000),
      body:JSON.stringify({person,id,priority,actions,note,revision}) });
    const result = await res.json();
    if (res.status === 409 && result.current) {
      d.remote = result.current;
      d.error = '另一台设备刚修改了这项，请选择要保留的版本。';
    } else if (!res.ok || result.id !== id || result.person !== person || !(result.revision > 0)) {
      d.error = res.status === 403 ? '身份已变更，请核实登录账号。' : '无法保存，请检查登录状态和网络。';
    } else {
      remember(result);
      if (sent === d.choice) pending.delete(id);
      else d.choice.revision = result.revision;
    }
  } catch { d.error = '暂时无法确认保存结果，重试时会核对云端版本。'; }
  finally {
    d.sending = false;
    if (d.error) problemList();
    redrawStamp(id);
    status();
    if (pending.has(id) && !d.error) return flush(id);
  }
}
async function refresh() {
  if (refreshing || importing || pending.size) return false;
  refreshing = true;
  status();
  try {
    const res = await fetch('/api/state',{cache:'no-store',redirect:'error',signal:AbortSignal.timeout(12000)});
    if (!res.ok) throw new Error('access');
    const state = await res.json();
    if (!people.includes(state.person) || (person && state.person !== person)) {
      location.reload();
      return false;
    }
    person = state.person;
    const focused = document.activeElement?.classList.contains('memo');
    // A delayed response must not advance the version of a note being edited.
    if (pending.size || (focused && !review)) return false;
    let changed = false, mineChanged = false;
    for (const c of state.records) {
      if (c.revision > (records[c.person].get(c.id)?.revision || 0)) {
        remember(c);
        changed = true;
        if (c.person === person) mineChanged = true;
      }
    }
    lastRead = new Date();
    offline = false;
    if (editing && changed) {
      if (review || mineChanged || $('query').value.trim()) render();
      else for (const el of $('list').querySelectorAll('article')) updatePeer(el,catalog.get(el.id));
    }
    if (!editing) {
      for (const name of people) {
        const button = $('choose'+name);
        button.disabled = name !== person;
        button.querySelector('em').textContent = name === person ? '进入' : '其他账号';
      }
      $('tryAgain').hidden = true;
      $('entryMessage').textContent = '当前登录为 '+person+'。使用本人账号填写，选择会自动保存到云端。';
    }
    return true;
  } catch {
    offline = true;
    if (!editing) {
      $('entryMessage').textContent = '无法读取清单。请确认登录获邀账号，然后重试。';
      $('tryAgain').hidden = false;
      for (const name of people) {
        $('choose'+name).disabled = true;
        $('choose'+name).querySelector('em').textContent = '未连接';
      }
    }
    return false;
  } finally { refreshing = false; status(); }
}
function progress() {
  if (!person) return;
  const all = review ? rows.map(pair) : rows.map(r => value(person,r));
  let n;
  const counters = [];
  if (review) {
    n = all.filter(p => p.some(marked)).length;
    for (const [i,name] of people.entries()) counters.push([name,all.filter(p => marked(p[i])).length]);
    counters.push(['差异',all.filter(p => category(p) === '有差异').length]);
  } else {
    n = all.filter(c => c.priority).length;
    for (const label of priorities) counters.push([label,all.filter(c => c.priority === label).length]);
  }
  $('progressLabel').textContent = review ? '有选择' : '已定优先级';
  $('decided').textContent = n+' / '+rows.length;
  $('bar').style.width = 100*n/rows.length+'%';
  $('counts').replaceChildren(...counters.map(([title,number]) => {
    const node = element('span','',title+' ');
    node.append(element('b','',number));
    return node;
  }));
}
function inArea(p,name) { return name === modules[0] || p.startsWith(name+' › '); }
function selectArea(name) {
  area = name;
  $('mobileModules').value = area;
  $('group').replaceChildren(new Option('全部分组',''));
  for (const p of paths) if (inArea(p,area)) $('group').add(new Option(area === modules[0] ? p : p.split(' › ')[1],p));
  render(true);
}
for (const name of modules) {
  const count = rows.filter(r => r.paths.some(p => inArea(p,name))).length;
  const b = element('button','',name);
  b.dataset.name = name;
  b.append(element('span','navCount',count));
  b.onclick = () => selectArea(name);
  $('modules').append(b);
  $('mobileModules').add(new Option(name+' · '+count,name));
}
function view(compare) {
  if (!person) return;
  if (compare && pending.size) return notify('请先完成同步');
  review = compare;
  $('compare').hidden = false;
  $('compare').textContent = person === 'Tony' ? '最终审核' : '选择对照';
  $('reviewOptions').hidden = !review;
  $('legacy').hidden = review || person !== 'Tony';
  $('workspaceTitle').textContent = review ? $('compare').textContent : person+' 的功能清单';
  $('guidance').textContent = review ? '并排核对两人的优先级、动作和备注。任一内容不同即标为有差异。'
    : '请按门店实际需求判断。下方会显示 '+colleague()+' 已填的内容，双方的选择分开保存。';
  $('copy').textContent = review ? '复制对照' : '复制选择';
  $('personBtn').textContent = person+' · 身份';
  $('export').textContent = review ? '导出对照 CSV' : '导出 CSV';
  press($('mine'),!review);
  press($('compare'),review);
  const labels = review ? ['有选择','仅 Tony','仅 Sara','两人一致','有差异','均未选','全部'] : ['全部','待定',...priorities,'已标记'];
  filter = labels[0];
  $('filters').replaceChildren(...labels.map(f => {
    const b = element('button','',f);
    b.onclick = () => { filter = f; render(true); };
    return b;
  }));
  resetFilters();
  status();
  if (review) refresh();
  window.scrollTo(0,0);
}
function enter(name) {
  if (name !== person || offline) return;
  editing = true;
  $('entry').hidden = $('privateFlag').hidden = true;
  $('workspace').hidden = $('commands').hidden = false;
  view(false);
  refresh();
}
function resetFilters() {
  $('query').value = $('evidence').value = '';
  $('hideDefaults').checked = $('priorityOnly').checked = false;
  filter = review ? '有选择' : '全部';
  selectArea(modules[0]);
}
function matches(r) {
  if (review) {
    const both = pair(r);
    if ($('priorityOnly').checked && !both.some(c => c.priority === '优先')) return false;
    return filter === '全部' || (filter === '有选择' ? both.some(marked) : category(both) === filter);
  }
  const c = value(person,r);
  if (filter === '全部') return true;
  if (filter === '待定') return !c.priority;
  if (filter === '已标记') return marked(c);
  return c.priority === filter;
}
function evidenceType(r) {
  if (r.paths[0].startsWith('业务任务 › ')) return 'workflow';
  if (r.evidence === '已看页面') return 'page';
  if (r.evidence === '应用卡片') return 'app';
  if (r.evidence.endsWith('入口')) return 'entry';
  return 'extra';
}
function compareCell(who,c) {
  const cell = element('div','response '+who+(marked(c) ? '' : ' emptyChoice'));
  const heading = element('div','decision',who);
  const choice = element('span','',c.priority || (marked(c) ? '待定' : '未选'));
  choice.dataset.priority = c.priority;
  heading.append(choice);
  cell.append(heading);
  if (c.actions.length) cell.append(element('p','',c.actions.join('、')));
  if (c.note.trim()) cell.append(element('p','','备注 · '+c.note));
  if (c.preset || c.updated) cell.append(element('small','',source(c)+(c.updated ? ' · '+dateText(c.updated) : '')));
  return cell;
}
function updatePeer(article,r) {
  const peer = colleague();
  const other = value(peer,r);
  const box = article.querySelector('.peer');
  box.hidden = !marked(other);
  box.replaceChildren();
  if (box.hidden) return;
  box.dataset.person = peer;
  box.append(element('b','',peer),element('span','',summarize(other)));
}
function scopeButtons(r,main) {
  if (r.evidence === '应用卡片') {
    main.append(element('p','note','卡片显示「'+r.controls.join('、')+'」'));
    return;
  }
  if (!r.controls.length) return;
  const chips = element('div','chips');
  chips.setAttribute('role','group');
  chips.setAttribute('aria-label',r.label+' 的范围');
  for (const action of r.controls) {
    const chip = element('button','',action);
    chip.title = '选择范围 · '+action;
    press(chip,value(person,r).actions.includes(action));
    chip.onclick = () => {
      const old = value(person,r).actions;
      const on = !old.includes(action);
      change(r, { actions:r.controls.filter(a => a === action ? on : old.includes(a)) });
      press(chip,on);
      if (!matches(r)) render();
    };
    chips.append(chip);
  }
  main.append(chips);
}
function showRow(r) {
  const c = value(person,r);
  const article = element('article',review ? 'item reviewRow' : 'item');
  article.id = r.id;
  article.dataset.choice = review ? '' : c.priority;
  const main = element('div');
  const title = element('div','title');
  title.append(element('code','',r.id),element('h2','',r.label));
  const cat = review && category(pair(r));
  const badge = review ? cat === '有差异' ? 'disagree' : cat === '两人一致' ? 'seen' : ''
    : r.evidence === '已看页面' ? 'seen' : r.evidence === '应用卡片' ? 'card' : '';
  title.append(element('span','badge '+badge,review ? cat : r.evidence));
  const ordered = r.paths.slice().sort((a,b) => Number(inArea(b,area))-Number(inArea(a,area)));
  main.append(title,element('p','path',ordered.join('　/　')),element('p','desc',r.task));
  if (r.note) main.append(element('p','note',r.note));
  article.append(main);
  if (review) {
    pair(r).forEach((v,i) => article.append(compareCell(people[i],v)));
    return article;
  }
  scopeButtons(r,main);
  main.append(element('div','peer'));
  updatePeer(article,r);
  const right = element('div');
  const options = element('div','options');
  options.setAttribute('role','group');
  options.setAttribute('aria-label',r.label+' 的优先级');
  for (const p of priorities) {
    const button = element('button','',p);
    button.dataset.value = p;
    press(button,c.priority === p);
    button.onclick = () => {
      const next = value(person,r).priority === p ? '' : p;
      change(r,{priority:next});
      article.dataset.choice = next;
      for (const b of options.children) press(b,b.dataset.value === next);
      if (!matches(r)) render();
    };
    options.append(button);
  }
  const note = element('input','memo');
  note.placeholder = '备注，如仅查询或限定门店';
  note.setAttribute('aria-label',r.label+' 的备注');
  note.maxLength = 240;
  note.value = c.note;
  note.autocomplete = 'off';
  note.oninput = () => change(r,{note:note.value},450);
  note.onblur = () => {
    flush(r.id);
    if (!matches(r)) setTimeout(() => render(),0);
  };
  right.append(options,note,element('span','stamp',stamp(r)));
  article.append(right);
  return article;
}
function render(toTop=false) {
  progress();
  for (const b of $('modules').children) press(b,b.dataset.name === area);
  for (const b of $('filters').children) press(b,b.textContent === filter);
  const group = $('group').value, evidence = $('evidence').value;
  const terms = $('query').value.trim().toLowerCase().split(/\s+/);
  const match = rows.filter(r => {
    if (!matches(r) || !r.paths.some(p => inArea(p,area))) return false;
    if (group && !r.paths.includes(group)) return false;
    if (evidence === 'request' || evidence === 'verify') {
      if (r.prioritySource !== evidence) return false;
    } else if (evidence === 'app') {
      if (!r.paths.some(p => inArea(p,'应用'))) return false;
    } else if (evidence && evidenceType(r) !== evidence) return false;
    const notes = pair(r).map(c => c.note);
    const all = [r.id,r.label,...r.paths,r.task,...r.controls,r.note,r.evidence,...notes].join(' ').toLowerCase();
    return terms.every(term => all.includes(term));
  });
  $('total').textContent = match.length+' 项';
  $('list').replaceChildren(...match.map(showRow));
  if (!match.length) $('list').append(element('p','empty','没有符合条件的功能。可以更换分组或清除筛选。'));
  if (toTop && document.querySelector('.catalog').getBoundingClientRect().top < 0) {
    document.querySelector('.catalog').scrollIntoView({block:'start'});
  }
}
function csvCell(value) {
  const text = String(value);
  const safe = /^[\s\uFEFF]*[=+\-@＝＋－＠]/u.test(text) ? "'"+text : text;
  return '"'+safe.replace(/"/g,'""')+'"';
}
function csvFields(c) {
  return [c.priority||'待定',c.actions.join('、'),c.note,source(c),c.updated||''];
}
function exportCsv() {
  const cols = ['优先级','所选范围','备注','来源','更新时间 UTC'];
  const data = [review
    ? ['编号','功能','路径','对照',...people.flatMap(name => cols.map(label => name+' '+label))]
    : ['编号','功能','路径',...cols,'填写人','用途','所见证据','可见内容','核对说明']];
  for (const r of rows) {
    const basic = [r.id,r.label,r.paths.join(' / ')];
    if (review) {
      // Export every actual choice even if the on-screen filter temporarily hides presets.
      const both = people.map(name => value(name,r));
      data.push([...basic,category(both),...both.flatMap(csvFields)]);
    } else {
      data.push([...basic,...csvFields(value(person,r)),person,r.task,r.evidence,r.controls.join('、'),r.note||'']);
    }
  }
  return '\uFEFF'+data.map(line => line.map(csvCell).join(',')).join('\r\n')+'\r\n';
}
function selection() {
  if (review) {
    const visible = [...$('list').querySelectorAll('article')].map(el => catalog.get(el.id));
    return visible.map(r => r.id+' '+r.label+' · '+pair(r).map((c,i) =>
      people[i]+' '+(marked(c) ? summarize(c) : '未选')).join(' / ')).join('\n');
  }
  return rows.filter(r => marked(value(person,r))).map(r => {
    const c = value(person,r);
    return [person,r.id+' '+r.label,summarize(c),c.preset ? r.note || r.task : ''].filter(Boolean).join(' · ');
  }).join('\n');
}
$('export').onclick = () => {
  const url = URL.createObjectURL(new Blob([exportCsv()], {type:'text/csv;charset=utf-8'}));
  const link = element('a');
  link.href = url;
  link.download = 'p9-pospal-London-'+(review ? 'Tony-Sara' : person)+'-'+new Date().toISOString().slice(0,10)+'.csv';
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url),30000);
  notify('已生成全部 '+rows.length+' 项的清单');
};
$('copy').onclick = async () => {
  const text = selection();
  if (!text) return notify('尚无可复制的项目');
  try {
    await navigator.clipboard.writeText(text);
    notify('已复制 '+text.split('\n').length+' 项');
  } catch {
    const box = $('fallback').querySelector('textarea');
    box.value = text;
    $('fallback').showModal();
    box.select();
  }
};
$('close').onclick = () => $('fallback').close();
function parseCsv(text) {
  const lines = [];
  let line = [], field = '', quoted = false;
  text = text.replace(/^\uFEFF/,'').replace(/\r\n?/g,'\n');
  for (let i=0; i<text.length; i++) {
    const ch = text[i];
    if (ch === '"') {
      if (quoted && text[i+1] === '"') { field += '"'; i++; }
      else quoted = !quoted;
    } else if (!quoted && (ch === ',' || ch === '\n')) {
      line.push(field); field = '';
      if (ch === '\n') { lines.push(line); line = []; }
    } else field += ch;
  }
  if (quoted) throw Error('CSV 的引号不完整。');
  if (line.length || field) lines.push([...line,field]);
  return lines;
}
function importPlan(text) {
  const [head,...lines] = parseCsv(text);
  if (head?.slice(0,6).join(',') !== '编号,功能,路径,优先级,所选范围,备注') throw Error('请选择旧版个人清单导出的 CSV。');
  const seen = new Set(), changes = [];
  const legacy = !head.includes('填写人');
  const preDefaults = legacy && !lines.some(line => line[0] === 'L01');
  let skipped = 0;
  for (const line of lines) {
    if (line.length === 1 && line[0] === '') continue;
    const [id,label,,choice,actionText,note] = line;
    const r = catalog.get(id);
    if (!r || seen.has(id) || r.label !== label || line.length !== head.length ||
        (!legacy && line[head.indexOf('填写人')] !== 'Tony')) throw Error('编号、功能名、填写人或列数不匹配，请检查原文件。');
    seen.add(id);
    const actions = actionText ? actionText.split('、') : [];
    if (!['待定',...priorities].includes(choice) || actions.some(a => !r.controls.includes(a)) ||
        new Set(actions).size !== actions.length || note.length > 240 || /[\n\r\u0000]/.test(note)) {
      throw Error(id+' 的优先级、动作或备注格式不正确。');
    }
    const c = {priority:choice === '待定' ? '' : choice, actions,note};
    if (preDefaults && !marked(c)) continue;
    const cloud = value('Tony',r);
    if (same(c,cloud)) continue;
    if (cloud.revision) { skipped++; continue; }
    changes.push({r,c});
  }
  if (!seen.size) throw Error('未找到可导入的内容。');
  return {changes,skipped};
}
let planned = [];
$('legacy').onclick = () => $('legacyFile').click();
$('legacyFile').onchange = async e => {
  const file = e.target.files[0];
  e.target.value = '';
  if (!file || person !== 'Tony' || review) return;
  try {
    if (file.size > 1000000) throw Error('请选择小于 1 MB 的原始 CSV。');
    if (!(await refresh())) throw Error('请等待所有修改同步后再导入。');
    const {changes,skipped} = importPlan(await file.text());
    planned = changes;
    $('importSummary').textContent = '可导入 '+changes.length+' 项，跳过 '+skipped+' 项已编辑的云端记录。仅保存以下差异。';
    $('importPreview').replaceChildren(...changes.map(({r,c}) =>
      element('div','',r.id+' '+r.label+' · '+(marked(c) ? summarize(c) : '取消历史预选'))));
    $('applyImport').disabled = !changes.length;
    $('importDialog').showModal();
  } catch (err) { notify(err.message); }
};
$('cancelImport').onclick = () => $('importDialog').close();
$('importDialog').oncancel = e => { if (importing) e.preventDefault(); };
$('applyImport').onclick = async () => {
  if (person !== 'Tony' || review || pending.size || importing) return;
  importing = true;
  $('applyImport').disabled = $('cancelImport').disabled = true;
  let count = 0;
  for (const {r,c} of planned) {
    if (value(person,r).revision) continue;
    change(r,c);
    await flush(r.id);
    if (pending.has(r.id)) break;
    count++;
    $('importSummary').textContent = '已导入 '+count+' / '+planned.length+' 项';
  }
  importing = false;
  $('cancelImport').disabled = false;
  $('importDialog').close();
  status();
  render();
  notify('已保存 '+count+' 项。'+(pending.size ? '请处理未同步项后重新导入剩余内容。' : ''));
  planned = [];
};
$('mobileModules').onchange = e => selectArea(e.target.value);
$('group').onchange = $('evidence').onchange = $('query').oninput =
  $('hideDefaults').onchange = $('priorityOnly').onchange = () => render(true);
$('reset').onclick = resetFilters;
$('mine').onclick = () => view(false);
$('compare').onclick = () => view(true);
$('personBtn').onclick = () => {
  if (pending.size) return notify('请先完成同步');
  editing = false;
  $('workspace').hidden = $('commands').hidden = true;
  $('entry').hidden = $('privateFlag').hidden = false;
  window.scrollTo(0,0);
  refresh();
};
for (const name of people) $('choose'+name).onclick = () => enter(name);
$('tryAgain').onclick = $('refresh').onclick = () => {
  if (pending.size) return notify('请先处理未同步项');
  refresh();
};
window.addEventListener('beforeunload',e => {
  if (pending.size || importing) { e.preventDefault(); e.returnValue = true; }
});
document.addEventListener('visibilitychange',() => {
  if (document.hidden) for (const id of pending.keys()) flush(id);
  else if (!$('importDialog').open) refresh();
});
setInterval(() => {
  if (editing && !document.hidden && !$('importDialog').open) refresh();
},12000);
refresh();
