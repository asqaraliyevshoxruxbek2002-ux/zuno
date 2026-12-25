const $ = (id) => document.getElementById(id);
const main = $('main');

// ---------- yordamchilar. Matn doim textContent orqali: ismlarni odamlar o'zi yozadi ----------
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
    else if (k === 'class') node.className = v;
    else if (k in node) node[k] = v;
    else node.setAttribute(k, v);
  }
  node.append(...children.filter((c) => c !== null && c !== undefined));
  return node;
}
function svg(tag, props = {}, text) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [k, v] of Object.entries(props)) node.setAttribute(k, v);
  if (text !== undefined) node.textContent = text;
  return node;
}
async function api(path, body) {
  let res;
  try {
    res = await fetch('/api/' + path, body && {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Zuno-Admin': '1' }, body: JSON.stringify(body),
    });
  } catch { throw new Error('Panel serveri javob bermayapti. Uni qayta ishga tushiring.'); }
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || 'Xatolik yuz berdi');
  return res.json();
}

const num = (n) => n.toLocaleString('ru');
const MONTHS = ['yan', 'fev', 'mar', 'apr', 'may', 'iyn', 'iyl', 'avg', 'sen', 'okt', 'noy', 'dek'];
const local = (sec) => new Date((sec + 5 * 3600) * 1000); // Toshkent vaqti, UTC maydonlaridan o'qiladi
const two = (n) => String(n).padStart(2, '0');
const day = (sec) => `${local(sec).getUTCDate()}-${MONTHS[local(sec).getUTCMonth()]}`;
const clock = (sec) => `${two(local(sec).getUTCHours())}:${two(local(sec).getUTCMinutes())}`;
const when = (sec) => (sec ? `${day(sec)}, ${clock(sec)}` : 'hech qachon');
const size = (b) => (b > 1e9 ? `${(b / 1e9).toFixed(1)} GB` : b > 1e6 ? `${(b / 1e6).toFixed(1)} MB` : `${Math.ceil(b / 1e3)} KB`);

// ---------- grafik asosi ----------
function ticks(max) {
  let step = 1;
  for (let k = 1; ; k *= 10) {
    const fit = [1, 2, 5].map((m) => m * k).find((s) => max / s <= 4);
    if (fit) { step = fit; break; }
  }
  const top = Math.max(4 * (max <= 4 ? 1 : 0), Math.ceil(max / step) * step);
  return Array.from({ length: Math.round(top / step) + 1 }, (_, i) => i * step);
}

function showTip(x, y, title, rows) {
  const tip = $('tip');
  tip.replaceChildren(el('span', {}, title), ...rows.map(([cls, value, name]) =>
    el('div', {}, el('i', { class: cls }), el('b', {}, num(value)), el('span', {}, name))));
  tip.hidden = false;
  const r = tip.getBoundingClientRect();
  tip.style.left = `${Math.min(x + 14, innerWidth - r.width - 8)}px`;
  tip.style.top = `${Math.max(8, y - r.height - 12)}px`;
}

// data: { labels, titles, series: [{ cls, name, values }], kind: 'bars' | 'area', empty, summary }
function chart(data) {
  const box = el('div', { class: 'chart' });
  const n = data.labels.length;
  const H = 250, L = 36, R = 10, T = 12, B = 26;
  let active = -1;

  function paint() {
    const W = box.clientWidth;
    if (!W) return;
    const max = Math.max(0, ...data.series.flatMap((s) => s.values));
    const marks = ticks(max), top = marks.at(-1);
    const bars = data.kind === 'bars';
    const band = (W - L - R) / (bars ? n : n - 1);
    const mid = (i) => L + band * (bars ? i + 0.5 : i);
    const y = (v) => T + (H - T - B) * (1 - v / top);
    const root = svg('svg', { viewBox: `0 0 ${W} ${H}`, height: H, tabindex: 0, role: 'img', 'aria-label': data.summary });

    for (const v of marks) {
      root.append(svg('line', { class: v ? 'grid' : 'base', x1: L, x2: W - R, y1: y(v), y2: y(v) }),
        svg('text', { x: L - 8, y: y(v) + 4, 'text-anchor': 'end' }, num(v)));
    }
    const every = Math.ceil(n / Math.max(2, Math.floor((W - L) / 62)));
    data.labels.forEach((t, i) => {
      if ((n - 1 - i) % every) return;
      const edge = !bars && i === n - 1 ? 'end' : !bars && i === 0 ? 'start' : 'middle';
      root.append(svg('text', { x: mid(i), y: H - 6, 'text-anchor': edge }, t));
    });

    const focus = svg('g');
    if (bars) {
      const w = Math.min(24, (band * 0.76 - 2) / 2);
      root.append(focus);
      data.series.forEach((s, k) => s.values.forEach((v, i) => {
        if (!v) return;
        const x = mid(i) + (k ? 1 : -1 - w), h = y(0) - y(v), r = Math.min(4, w / 2, h);
        root.append(svg('path', { class: s.cls === 's1' ? 'f1' : 'f2', d: `M${x} ${y(0)}v${r - h}q0 ${-r} ${r} ${-r}h${w - 2 * r}q${r} 0 ${r} ${r}v${h - r}z` }));
      }));
    } else {
      const pts = data.series[0].values.map((v, i) => `${mid(i)} ${y(v)}`).join('L');
      root.append(svg('path', { class: 'wash', d: `M${L} ${y(0)}L${pts}L${W - R} ${y(0)}z` }), svg('path', { class: 'line', d: `M${pts}` }), focus);
    }

    function select(i) {
      active = i;
      focus.replaceChildren();
      if (i < 0) { $('tip').hidden = true; return; }
      if (bars) focus.append(svg('rect', { class: 'band', x: mid(i) - band / 2, y: T, width: band, height: H - T - B, rx: 4 }));
      else focus.append(svg('line', { class: 'cross', x1: mid(i), x2: mid(i), y1: T, y2: H - B }),
        svg('circle', { class: 'dot', cx: mid(i), cy: y(data.series[0].values[i]), r: 5 }));
      const at = root.getBoundingClientRect();
      showTip(at.left + mid(i), at.top + y(Math.max(...data.series.map((s) => s.values[i]))), data.titles[i],
        data.series.map((s) => [s.cls, s.values[i], s.name]));
    }
    root.addEventListener('pointermove', (e) => {
      const x = e.clientX - root.getBoundingClientRect().left - L;
      const i = Math.max(0, Math.min(n - 1, bars ? Math.floor(x / band) : Math.round(x / band)));
      if (i !== active) select(i);
    });
    root.addEventListener('pointerleave', () => select(-1));
    root.addEventListener('blur', () => select(-1));
    root.addEventListener('keydown', (e) => {
      const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
      if (!step) return;
      e.preventDefault();
      select(active < 0 ? n - 1 : Math.max(0, Math.min(n - 1, active + step)));
    });
    active = -1;
    box.replaceChildren(root);
    if (!max) box.append(el('div', { class: 'empty' }, data.empty));
  }
  new ResizeObserver(paint).observe(box);

  const table = el('details', {}, el('summary', {}, "Jadval ko'rinishi"), el('div', { class: 'scroll' }, el('table', {},
    el('thead', {}, el('tr', {}, el('th', {}, 'Vaqt'), ...data.series.map((s) => el('th', { class: 'num' }, s.name)))),
    el('tbody', {}, ...data.titles.map((t, i) => el('tr', {}, el('td', {}, t), ...data.series.map((s) => el('td', { class: 'num' }, num(s.values[i])))))))));
  return [box, table];
}

// ---------- umumiy ----------
let period = '24h';
const PERIODS = { '24h': '24 soat', '10d': '10 kun', '30d': '30 kun' };
const sum = (a) => a.reduce((x, y) => x + y, 0);

function tile(label, value, note) {
  return el('div', { class: 'card tile' }, el('div', { class: 'label' }, label), el('div', { class: 'value' }, num(value)), el('div', { class: 'note' }, note));
}
function facts(rows) {
  return el('dl', { class: 'facts' }, ...rows.map(([k, v]) => el('div', {}, el('dt', {}, k), el('dd', {}, v))));
}
function change(now, before) {
  if (before === null) return "oldingi davr hali yozilmagan";
  const d = now - before;
  return d ? `oldingi davrdan ${d > 0 ? '+' : '−'}${num(Math.abs(d))}` : "oldingi davr bilan bir xil";
}

async function overview() {
  const d = await api('overview?period=' + period);
  const v = d.visibility, prev = v.previous;
  const on = sum(v.on), off = sum(v.off);
  const hourly = period === '24h';
  const titles = v.starts.map((s) => (hourly ? `${day(s)}, ${clock(s)}` : day(s)));
  const signed = (n) => (n > 0 ? '+' : n < 0 ? '−' : '') + num(Math.abs(n));
  const total = (label, text, note) => el('div', {}, el('span', { class: 'note' }, label), el('b', {}, text), el('span', { class: 'note' }, note));

  return [
    el('div', {}, el('h1', {}, 'Umumiy'), el('p', { class: 'lead' }, "Zuno'da ishlar qanday ketyapti")),
    el('div', { class: 'tiles' },
      tile('Foydalanuvchilar', d.users, `oxirgi 7 kunda +${num(d.users_week)}`),
      tile("Xaritada ko'rinishni yoqqan", d.visible, `hammaning ${d.users ? Math.round((d.visible / d.users) * 100) : 0} foizi`),
      tile('Hozir online', d.online, `bugun ${num(d.active_today)} kishi kirgan`),
      tile("Do'stliklar", d.friendships, `${num(d.friend_requests)} ta taklif javob kutmoqda`)),
    el('section', { class: 'card' },
      el('div', { class: 'head' }, el('h2', {}, "Xaritada ko'rinish"),
        el('div', { class: 'tabs' }, ...Object.entries(PERIODS).map(([key, name]) =>
          el('button', { type: 'button', 'aria-pressed': String(key === period), onclick: () => { period = key; load(); } }, name)))),
      el('div', { class: 'sums' },
        total('Yoqdi', num(on), change(on, prev && prev.on)),
        total("O'chirdi", num(off), change(off, prev && prev.off)),
        total('Farqi', signed(on - off), change(on - off, prev && prev.on - prev.off))),
      ...chart({
        kind: 'bars', labels: v.starts.map(hourly ? clock : day), titles,
        series: [{ cls: 's1', name: 'Yoqdi', values: v.on }, { cls: 's2', name: "O'chirdi", values: v.off }],
        empty: `Bu davrda hech kim yoqmagan yoki o'chirmagan. Hisob ${when(v.since)} dan yozilmoqda.`,
        summary: `Xaritada ko'rinish, ${PERIODS[period]}: ${on} marta yoqilgan, ${off} marta o'chirilgan`,
      }).toSpliced(1, 0, el('div', { class: 'legend' }, el('span', {}, el('i', { class: 's1' }), 'Yoqdi'), el('span', {}, el('i', { class: 's2' }), "O'chirdi")))),
    el('div', { class: 'split' },
      el('section', { class: 'card' }, el('div', { class: 'head' }, el('h2', {}, 'Yangi foydalanuvchilar, 30 kun')),
        ...chart({
          kind: 'area', labels: d.joined.starts.map(day), titles: d.joined.starts.map(day),
          series: [{ cls: 's1', name: 'yangi', values: d.joined.values }],
          empty: "30 kunda yangi foydalanuvchi yo'q", summary: `30 kunda ${sum(d.joined.values)} yangi foydalanuvchi`,
        })),
      el('section', { class: 'card' }, el('h2', {}, 'Muloqot'), facts([
        ["Yozish so'rovlari", num(d.requests)], ['Qabul qilingani', num(d.requests_accepted)],
        ["Do'stlik takliflari kutmoqda", num(d.friend_requests)],
        ['Shikoyat tushgan odamlar', num(d.reports)], ["To'xtatilgan hisoblar", num(d.suspended)]]))),
  ];
}

// ---------- foydalanuvchilar ----------
let query = '', page = 0, typing = 0;

function state(u) {
  return u.suspended ? el('span', { class: 'state stop' }, "to'xtatilgan")
    : u.visible ? el('span', { class: 'state on' }, "ko'rinadi") : el('span', { class: 'state' }, 'yashirin');
}
function suspendButton(u) {
  return el('button', {
    type: 'button', 'aria-label': `${u.name}: ${u.suspended ? 'tiklash' : "to'xtatish"}`,
    onclick: async (e) => {
      const text = u.suspended ? `${u.name} hisobi tiklansinmi? Unga tushgan shikoyatlar o'chadi.`
        : `${u.name} hisobi to'xtatilsinmi? U xaritadan yo'qoladi va ilovadan foydalana olmaydi.`;
      if (!confirm(text)) return;
      e.target.disabled = true;
      try { await api('suspend', { id: u.id, on: !u.suspended }); } catch (err) { alert(err.message); }
      load();
    },
  }, u.suspended ? 'Tiklash' : "To'xtatish");
}
const telegram = (u) => el('td', {},
  u.username ? el('a', { href: `https://t.me/${encodeURIComponent(u.username)}`, target: '_blank', rel: 'noreferrer' }, '@' + u.username) : "username yo'q",
  el('small', {}, `ID ${u.tg_id}`));
const person = (u) => el('td', { title: u.name }, u.name, el('small', {}, u.handle || 'ID tanlamagan'));
function table(heads, rows) {
  return el('div', { class: 'scroll' }, el('table', {},
    el('thead', {}, el('tr', {}, ...heads.map(([t, c]) => el('th', { class: c || '' }, t)))), el('tbody', {}, ...rows)));
}

async function people() {
  const d = await api(`users?q=${encodeURIComponent(query)}&page=${page}`);
  const pages = Math.max(1, Math.ceil(d.total / d.page_size));
  return [
    el('div', {}, el('h1', {}, 'Foydalanuvchilar'), el('p', { class: 'lead' }, `${num(d.total)} kishi. Joylashuvi bu yerda ko'rsatilmaydi.`)),
    el('section', { class: 'card' },
      el('div', { class: 'head' }, el('input', {
        id: 'find', type: 'search', placeholder: 'Ism, username yoki ID', value: query, 'aria-label': 'Ism, username yoki ID',
        oninput: (e) => { clearTimeout(typing); typing = setTimeout(() => { query = e.target.value; page = 0; load(); }, 300); },
      })),
      d.users.length ? table([['Ism'], ['Telegram'], ['Holati'], ["Do'stlari", 'num'], ['Shikoyat', 'num'], ["Qo'shilgan"], ['Oxirgi kirgan'], ['']],
        d.users.map((u) => el('tr', {}, person(u), telegram(u), el('td', {}, state(u)), el('td', { class: 'num' }, num(u.friends)), el('td', { class: 'num' }, num(u.reports)),
          el('td', {}, day(u.joined_at)), el('td', {}, when(u.seen_at)), el('td', {}, suspendButton(u))))) : el('p', { class: 'note' }, 'Bunday odam topilmadi.'),
      pages > 1 ? el('div', { class: 'pager' },
        el('button', { type: 'button', disabled: !page, onclick: () => { page -= 1; load(); } }, 'Oldingi'), `${page + 1} / ${pages}`,
        el('button', { type: 'button', disabled: page + 1 >= pages, onclick: () => { page += 1; load(); } }, 'Keyingi')) : null),
  ];
}

async function reports() {
  const d = await api('reports');
  return [
    el('div', {}, el('h1', {}, 'Shikoyatlar'), el('p', { class: 'lead' }, `${d.limit} xil odam shikoyat qilsa, hisob o'zi to'xtaydi.`)),
    el('section', { class: 'card' }, d.users.length
      ? table([['Kimga'], ['Telegram'], ['Shikoyat', 'num'], ['Oxirgisi'], ['Holati'], ['']], d.users.map((u) => el('tr', {}, person(u), telegram(u),
        el('td', { class: 'num' }, num(u.reports)), el('td', {}, u.reported_at ? when(u.reported_at) : ''), el('td', {}, state(u)), el('td', {}, suspendButton(u)))))
      : el('p', { class: 'note' }, "Hozircha shikoyat yo'q.")),
  ];
}

async function server() {
  const d = await api('server');
  const live = (p) => (p ? el('span', { class: `state ${p.ok ? 'on' : 'stop'}` }, p.ok ? `ishlayapti, ${num(p.ms)} ms` : 'javob bermayapti') : 'sozlanmagan');
  return [
    el('div', {}, el('h1', {}, 'Server'), el('p', { class: 'lead' }, 'Zuno ishlab turibdimi')),
    el('section', { class: 'card' }, facts([
      ['Ilova serveri', live(d.app)], ['Ilovaning tashqi havolasi', live(d.public)],
      ["Oxirgi marta kimdir kirgan", when(d.last_seen)], ['Baza hajmi', size(d.db_bytes)], ["Diskda bo'sh joy", size(d.disk_free)],
      ['Shikoyat xabarlari Telegramga', d.admin_id ? 'yoqilgan' : "yoqilmagan (.env da ADMIN_ID bo'sh)"]])),
  ];
}

// ---------- sahifalar ----------
const PAGES = { umumiy: overview, odamlar: people, shikoyatlar: reports, server };
let turn = 0;

async function load() {
  const name = PAGES[location.hash.slice(1)] ? location.hash.slice(1) : 'umumiy';
  document.querySelectorAll('nav a').forEach((a) => (a.hash === '#' + name ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current')));
  const mine = ++turn;
  main.classList.add('busy');
  let nodes;
  try {
    nodes = await PAGES[name]();
    $('fresh').textContent = `${clock(Date.now() / 1000)} da yangilandi`;
  } catch (e) { nodes = [el('section', { class: 'card error' }, e.message)]; }
  if (mine !== turn) return; // bu orada boshqa sahifa ochilgan
  const at = document.activeElement?.id === 'find' ? document.activeElement.selectionStart : -1;
  $('tip').hidden = true;
  main.replaceChildren(...nodes);
  main.classList.remove('busy');
  if (at >= 0 && $('find')) { $('find').focus(); $('find').setSelectionRange(at, at); }
}
addEventListener('hashchange', load);
// Odam jadvalni ochib yoki grafikni ko'rib turganda yangilab yubormaymiz.
setInterval(() => { if (!document.hidden && $('tip').hidden && !main.querySelector('details[open]') && document.activeElement?.id !== 'find') load(); }, 30000);

// Xotira yopiq bo'lsa ham panel ishlayveradi.
const memory = { get: (k) => { try { return localStorage.getItem(k); } catch { return null; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* yopiq */ } } };
document.documentElement.dataset.theme = memory.get('zuno-theme') || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
$('theme').addEventListener('click', () => {
  const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  document.documentElement.dataset.theme = next;
  memory.set('zuno-theme', next);
});
document.body.classList.toggle('folded', memory.get('zuno-fold') === '1');
$('fold').addEventListener('click', () => memory.set('zuno-fold', document.body.classList.toggle('folded') ? '1' : '0'));
load();
