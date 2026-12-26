(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  if (!$('insights-data')) return;
  const {departments, records, bands, unscored = []} = JSON.parse($('insights-data').textContent);
  const years = [...new Set(records.map(r => r.year))].sort().reverse();
  if (years.includes('Undated')) years.push(years.splice(years.indexOf('Undated'), 1)[0]);
  const colors = ['#085bc1', '#bf5408', '#047c65', '#734ac1', '#bb376d'];
  const roles = {main:'Theory', lab:'Lab', second:'Second'};
  let selected = [], band = 'all';
  const mean = values => values.length ? values.reduce((a,b) => a+b, 0) / values.length : null;
  const pct = n => n == null ? '—' : n.toFixed(1) + '%';
  const level = n => n > bands.mid ? 'high' : n > bands.low ? 'mid' : 'low';
  const phase = () => ['', 'phase1', 'phase2'][$('phase').selectedIndex];
  const annual = (rows, year, part = phase()) => mean(rows.filter(r =>
    r.year === year && (!part || r.phase === part)).map(r => r.score));
  function add(parent, tag, text, cls) {
    const el = document.createElement(tag);
    if (text != null) el.textContent = text;
    if (cls) el.className = cls;
    parent.append(el);
    return el;
  }
  function button(parent, text, click) {
    const el = add(parent, 'button', text);
    el.type = 'button';
    el.onclick = click;
    return el;
  }
  function table(target, headings) {
    target.replaceChildren();
    const table = target.tagName === 'TABLE' ? target : add(target,'table');
    const head = table.createTHead().insertRow();
    headings.forEach(h => add(head,'th',h));
    return table.createTBody();
  }
  function teachers(rows) {
    const groups = new Map();
    for (const r of rows) {
      if (!groups.has(r.teacher)) groups.set(r.teacher, []);
      groups.get(r.teacher).push(r);
    }
    return [...groups.values()];
  }
  function changeLabel(el, value) {
    el.textContent = value == null ? '—' : (value > 0 ? '+' : '') + value.toFixed(1) + ' pp';
    if (value) el.className = value > 0 ? 'gain' : 'loss';
  }
  function semesterNames(rows) {
    return [...new Set(rows.map(r => r.semester))].sort((a,b) => a.localeCompare(b,'en',{numeric:true}));
  }
  function heatmap() {
    const body = table($('grid'), ['Department / Semester', ...years]);
    for (const [id, name] of Object.entries(departments)) {
      const rows = records.filter(r => String(r.dept) === id);
      for (const semester of ['', ...semesterNames(rows)]) {
        const groups = teachers(semester ? rows.filter(r => r.semester === semester) : rows);
        const row = body.insertRow();
        if (!semester) row.className = 'total';
        const choose = year => {
          $('dept').value = id;
          $('year').value = year;
          toggleMap(false);
          changeDepartment(semester);
        };
        const label = name + ' \u00b7 ' + (semester || 'All semesters');
        button(row.insertCell(), label, () => choose($('year').value));
        for (const year of years) {
          const v = mean(groups.map(g => annual(g, year)).filter(n => n != null));
          const cell = row.insertCell();
          if (v == null) cell.textContent = '\u2014';
          else {
            const score = button(cell, pct(v), () => choose(year));
            score.className = level(v);
            score.setAttribute('aria-label', [label,year,pct(v)].join(', '));
          }
        }
      }
    }
  }
  function toggleMap(open) {
    $('map').hidden = !open;
    $('toggle').setAttribute('aria-expanded', String(open));
    if (open) heatmap();
  }
  function plot(list, timeline) {
    const root = $('plot');
    root.replaceChildren();
    const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
    root.append(svg);
    svg.setAttribute('viewBox','0 0 480 245');
    svg.setAttribute('role','img');
    svg.setAttribute('aria-label','Feedback scores by academic year');
    function draw(tag, attrs, text, parent = svg) {
      const node = document.createElementNS(svg.namespaceURI, tag);
      for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
      if (text != null) node.textContent = text;
      parent.append(node);
      return node;
    }
    const x = i => timeline.length === 1 ? 250 : 68 + i*368/(timeline.length-1);
    const y = v => 206 - v*1.78;
    for (let v=0; v<=100; v+=20) {
      draw('path',{d:'M48 '+y(v)+'H460',stroke:'#ccd6e6','stroke-dasharray':'4 4'});
      draw('text',{x:2,y:y(v)+4},v+'%');
    }
    timeline.forEach((year,i) => draw('text',{x:x(i),y:232,'text-anchor':'middle'},year));
    list.forEach((p,k) => {
      let last;
      timeline.forEach((year,i) => {
        const v = annual(p.rows, year);
        if (v == null) { last = null; return; }
        const point = {x:x(i),y:y(v)};
        if (last && Number.parseInt(year) === Number.parseInt(timeline[i-1])+1)
          draw('line',{x1:last.x,y1:last.y,x2:point.x,y2:point.y,stroke:colors[k],'stroke-width':3});
        const dot = draw('circle',{cx:point.x,cy:point.y,r:6,fill:colors[k],stroke:'white'});
        draw('title',{},p.name+' · '+year+' · '+pct(v),dot);
        if (list.length === 1) draw('text',{x:point.x,y:point.y-12,'text-anchor':'middle'},pct(v));
        last = point;
      });
    });
  }
  function formBreakdown(person, year) {
    $('form-breakdown').hidden = !person;
    if (!person) return;
    const pending = unscored.filter(r => r.teacher === person.teacher && r.year === year &&
      matchesFilters(r) && (!phase() || r.phase === phase()));
    const forms = [...person.current, ...pending];
    $('form-heading').textContent = person.name + ' - Form scores';
    $('form-count').textContent = person.current.length + ' of ' + forms.length +
      (forms.length === 1 ? ' form scored' : ' forms scored') + ' | Average ' + pct(person.score);
    const body = table($('form-scores'), ['Type','Subject','Semester','Timetable','Phase','Score']);
    for (const form of forms) {
      const row = body.insertRow();
      const part = {phase1:'Phase 1',phase2:'Phase 2'}[form.phase] || form.phase;
      for (const value of [roles[form.type] || form.type,form.subject,form.semester,form.section,part])
        row.insertCell().textContent = value;
      row.insertCell().textContent = form.score == null ? 'No score' : form.score.toFixed(2)+'%';
    }
  }
  function chart(list, year) {
    formBreakdown(list.length === 1 ? list[0] : null, year);
    $('chart').hidden = !list.length;
    if (!list.length) return;
    const solo = list.length === 1, first = list[0];
    $('mode').textContent = solo ? 'TEACHER TREND' : 'COMPARE · '+list.length+' OF 5';
    $('single').hidden = solo;
    $('graphTitle').textContent = solo ? first.name : 'Faculty comparison';
    $('caption').textContent = [solo && first.code, departments[$('dept').value],$('semester').value,year,$('phase').value].filter(Boolean).join(' · ');
    $('summary').replaceChildren();
    if (solo) {
      add($('summary'),'strong',pct(first.score));
      if (first.delta != null) changeLabel(add($('summary'),'b'),first.delta);
      else add($('summary'),'span','No prior-year score');
    } else list.forEach((p,k) => {
      const tag = button($('summary'), p.name+' ×', () => compare(p.teacher));
      tag.style.color = colors[k];
    });
    const timeline = year === 'Undated' ? [year] :
      years.filter(v => v !== 'Undated' && v <= year).slice(0,4).reverse();
    plot(list,timeline);
    const body = table($('history'), solo ? ['Year','Phase 1','Phase 2','Overall'] : ['Teacher',...timeline]);
    if (solo) timeline.forEach(v => {
      const row = body.insertRow();
      row.insertCell().textContent = v;
      for (const key of ['phase1','phase2','']) row.insertCell().textContent = pct(annual(first.rows,v,key));
    });
    else list.forEach(p => {
      const row = body.insertRow();
      row.insertCell().textContent = p.name;
      timeline.forEach(v => row.insertCell().textContent = pct(annual(p.rows,v)));
    });
    $('hint').textContent = 'Compare up to five teachers. Select a name to see one teacher’s details.';
  }
  function compare(id) {
    if (selected.includes(id)) selected = selected.filter(i => i !== id);
    else if (selected.length < 5) selected.push(id);
    render();
  }
  function matchesFilters(r) {
    return String(r.dept) === $('dept').value && matchesSemester(r) &&
      (!$('course').value || r.subject === $('course').value) &&
      (!$('role').value || r.type === $('role').value);
  }
  function render(reset = false) {
    const year = $('year').value, dept = $('dept').value;
    const previous = years.find(v => parseInt(v,10) === parseInt(year,10)-1);
    const query = $('q').value.trim().toLowerCase();
    const groups = teachers(records.filter(matchesFilters));
    const people = [];
    for (const rows of groups) {
      const score = annual(rows,year);
      if (score == null) continue;
      const before = annual(rows,previous);
      const delta = before == null ? null : Number((score-before).toFixed(1));
      const trend = delta == null ? '' : delta > 0 ? 'Improved' : delta < 0 ? 'Declined' : 'Unchanged';
      const current = rows.filter(r => r.year === year && (!phase() || r.phase === phase()));
      const person = current[0];
      if (!(person.name+' '+person.code).toLowerCase().includes(query) ||
          ($('trend').value && trend !== $('trend').value)) continue;
      people.push({...person,score,delta,rows,current});
    }
    $('cards').replaceChildren();
    for (const [key,label,range] of [['all','All teachers',departments[dept]],['high','High scores','89.6–100%'],
      ['mid','Middle band','74.6–89.5%'],['low','Needs attention','0–74.5%']]) {
      const card = button($('cards'),'',() => {band=key; render(true);});
      card.setAttribute('aria-pressed',String(band===key));
      add(card,'em',people.filter(p => key==='all'||level(p.score)===key).length,key);
      add(add(card,'span',label),'small',range);
    }
    const visible = people.filter(p => band==='all'||level(p.score)===band);
    selected = reset ? [] : selected.filter(id => visible.some(p => p.teacher === id));
    if (!selected.length && visible.length) selected = [visible[0].teacher];
    $('title').textContent = departments[dept]+' faculty · '+visible.length;
    const scroll = reset ? 0 : $('roster').scrollTop;
    const body = table($('faculty'),['Compare','Teacher','Subject','Average','Change']);
    for (const p of visible) {
      const row = body.insertRow();
      const check = add(row.insertCell(),'input');
      check.type = 'checkbox';
      check.checked = selected.includes(p.teacher);
      check.disabled = check.checked ? selected.length===1 : selected.length>=5;
      check.setAttribute('aria-label','Compare '+p.name);
      check.onchange = () => compare(p.teacher);
      if (check.checked) row.className = 'chosen';
      const cell = row.insertCell();
      button(cell,p.name,() => {
        selected=[p.teacher]; render();
        if (innerWidth<1100) $('chart').scrollIntoView({block:'nearest'});
      });
      add(cell,'small',p.code);
      const subjects = row.insertCell();
      subjects.textContent = [...new Set(p.current.map(r => r.subject))].join(', ');
      add(subjects,'small',[...new Set(p.current.map(r => roles[r.type]))].join(', '));
      const average = row.insertCell();
      add(average,'b',pct(p.score));
      add(average,'small',p.current.length + (p.current.length === 1 ? ' score' : ' scores'));
      changeLabel(row.insertCell(),p.delta);
    }
    if (!visible.length) add(body.insertRow(),'td','No matches. Try another year, phase or filter.').colSpan=5;
    $('roster').scrollTop = scroll;
    $('page').textContent = visible.length+' of '+people.length+' teachers';
    chart(selected.map(id => visible.find(p => p.teacher===id)),year);
  }
  function resetFilters() {
    for (const key of ['role','course','trend','q']) $(key).value='';
    band='all';
    render(true);
  }
  const matchesSemester = r => !$('semester').value || r.semester === $('semester').value;
  function changeDepartment(semester = '') {
    const rows = records.filter(r => String(r.dept) === $('dept').value);
    $('semester').replaceChildren(new Option('All semesters',''));
    for (const name of semesterNames(rows)) $('semester').add(new Option(name,name));
    $('semester').value = semester;
    changeSemester();
  }
  function changeSemester() {
    const subjects = records.filter(r => String(r.dept) === $('dept').value && matchesSemester(r)).map(r => r.subject);
    $('course').replaceChildren(new Option('All subjects',''));
    for (const sub of [...new Set(subjects)].sort()) $('course').add(new Option(sub,sub));
    resetFilters();
  }
  for (const [id,name] of Object.entries(departments)) $('dept').add(new Option(name,id));
  for (const year of years) $('year').add(new Option(year,year));
  $('dept').value = String(records.find(r => r.year===years[0]).dept);
  $('toggle').onclick = () => toggleMap($('map').hidden);
  $('map').querySelector('button').onclick = () => toggleMap(false);
  $('single').onclick = () => {selected=selected.slice(0,1); render();};
  $('clear').onclick = resetFilters;
  $('dept').onchange = () => changeDepartment();
  $('semester').onchange = changeSemester;
  $('phase').onchange = () => {if (!$('map').hidden) heatmap(); render(true);};
  for (const key of ['year','role','course','trend']) $(key).onchange = () => render(true);
  $('q').oninput = () => render(true);
  changeDepartment();
})();
