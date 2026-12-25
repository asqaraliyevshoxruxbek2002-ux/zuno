const tg = window.Telegram?.WebApp;
const inTelegram = Boolean(tg?.initData);
const isPhone = ['ios', 'android', 'android_x'].includes(tg?.platform);
const $ = (id) => document.getElementById(id);
const SYNC_MS = 30000;
const TASHKENT = [69.2797, 41.3111];

let me = null;
let point = null;      // aniq joy faqat shu qurilmada va serverga yuborishda ishlatiladi
let people = [];
let selected = null;
let centered = false;
let radius = 400;
let range = 4000;
let around = false;    // yoqilsa, do'stlardan tashqari 4 km ichidagilar ham chiqadi
let seenAround = false; // oxirgi javobda atrofdagilar ham bor
let again = false;     // sync davomida yana so'ralgan bo'lsa
let syncing = false;
let manual = false;    // joy xaritadan qo'lda belgilangan
let picking = false;   // hozir xaritadan joy tanlanmoqda
let coarse = false;    // qurilma joyni juda noaniq berdi
let denied = false;    // Telegram'da joylashuv ruxsati rad etilgan
let needPlace = false; // geolokatsiyani yoqish eslatmasi chiqishi kerak
let reminded = false;  // u har ochilishda ko'pi bilan bir marta chiqadi
let autoPlace = false; // oynani ilova o'zi ochgan, joy topilsa o'zi yopiladi
let nextTry = 0;       // joylashuv olinmasa, avtomatik urinishlar oralig'i
const pins = new Map();

tg?.ready();
tg?.expand();

// Atlas ranglari: anor, firuza, za'faron, binafsha, barg. Har odamning rangi doim bir xil.
const SILK = {
  light: ['#b81f45', '#0b8a90', '#b4650a', '#7a3aa3', '#3f7d2c'],
  dark: ['#ff7f9c', '#4fd3d6', '#ffb84d', '#cb97f0', '#93d17c'],
};
const systemDark = matchMedia('(prefers-color-scheme: dark)');
const currentTheme = () => (inTelegram ? tg.colorScheme : systemDark.matches ? 'dark' : 'light');
const mapStyle = () => `https://tiles.openfreemap.org/styles/${theme === 'dark' ? 'dark' : 'positron'}`;
let theme = currentTheme();
document.documentElement.dataset.theme = theme;

const myColor = () => (theme === 'dark' ? '#9fb0ff' : '#2a3fb0');

function silk(id) {
  return SILK[theme][hash(id) % SILK[theme].length];
}

const map = new maplibregl.Map({ container: 'map', style: mapStyle(), center: TASHKENT, zoom: 12.5 });

function applyTheme() {
  if (theme === currentTheme()) return;
  theme = currentTheme();
  document.documentElement.dataset.theme = theme;
  map.setStyle(mapStyle(), { diff: false });
  render();
}
tg?.onEvent('themeChanged', applyTheme);

// Telegram oynani kattalashtirganda xarita eski o'lchamda qolib ketmasligi uchun.
addEventListener('resize', () => map.resize());
tg?.onEvent('viewportChanged', () => map.resize());

// Tayyor qorong'i uslub deyarli qora: uni ilova rangiga moslab, ko'chalarni yoritamiz.
function tintNight() {
  for (const { id, type } of map.getStyle().layers) {
    if (type === 'background') map.setPaintProperty(id, 'background-color', '#10163a');
    else if (type === 'fill') map.setPaintProperty(id, 'fill-color', /water/.test(id) ? '#1b3a66' : /wood|park/.test(id) ? '#16294a' : '#141b43');
    else if (type === 'line') map.setPaintProperty(id, 'line-color', /water/.test(id) ? '#1b3a66' : /casing/.test(id) ? '#10163a' : /major|motorway/.test(id) ? '#3a4684' : '#262f62');
    else if (type === 'symbol') {
      map.setPaintProperty(id, 'text-color', '#a3acd9');
      map.setPaintProperty(id, 'text-halo-color', '#10163a');
    }
  }
}
systemDark.addEventListener('change', applyTheme);

// ---------- yordamchilar ----------
function say(text) { $('status').textContent = text; }

function toast(text) {
  if (inTelegram && tg.isVersionAtLeast('6.2')) tg.showAlert(text); else alert(text);
}

function ask(text) {
  if (inTelegram && tg.isVersionAtLeast('6.2')) return new Promise((ok) => tg.showConfirm(text, ok));
  return Promise.resolve(confirm(text));
}

async function call(method, path, body) {
  let res;
  try {
    res = await fetch('/api/' + path, {
      method,
      headers: { 'Content-Type': body instanceof Blob ? body.type : 'application/json', 'X-Init-Data': tg?.initData || '' },
      body: body instanceof Blob ? body : body && JSON.stringify(body),
    });
  } catch { throw new Error("Internet bilan aloqa yo'q"); }
  if (res.ok && res.headers.get('Content-Type') === 'image/jpeg') return res.blob();
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new Error(typeof data.detail === 'string' ? data.detail : 'Xatolik yuz berdi');
    err.status = res.status;
    throw err;
  }
  return data;
}

// Tugma ishlayotganda ikkinchi marta bosilmaydi, xato foydalanuvchiga ko'rsatiladi.
function onClick(id, fn) {
  $(id).addEventListener('click', async (e) => {
    const b = e.currentTarget;
    b.disabled = true;
    try { await fn(); } catch (err) { toast(err.message); } finally { b.disabled = false; render(); }
  });
}

// ---------- joylashuv ----------
// Qurilma "shu atrofda, xatosi bir necha km" deb ham javob beradi (kompyuter, GPS o'chiq
// telefon). Bunday joy xaritada butunlay boshqa yerni ko'rsatadi, shuning uchun olinmaydi.
const MAX_ERROR_M = 500;
function exact(lat, lon, error) {
  if (error > MAX_ERROR_M) { coarse = true; return null; }
  return { lat, lon, accuracy: error };
}

// Telegram ruxsatni bir marta so'raydi va eslab qoladi.
function telegramLocation() {
  const lm = tg.LocationManager;
  return new Promise((ok) => {
    const get = () => {
      denied = lm.isAccessRequested && !lm.isAccessGranted;
      return lm.isLocationAvailable && !denied && canAsk(lm.isAccessGranted);
    };
    const run = () => (get()
      ? lm.getLocation((l) => ok(l ? exact(l.latitude, l.longitude, l.horizontal_accuracy) : null))
      : ok(null));
    if (lm.isInited) run(); else lm.init(run);
  });
}

// Jonli joylashuv yoqiq bo'lsa, ruxsat oynasi o'z-o'zidan chiqmaydi: joyni bot biladi.
let askedNow = false;
const canAsk = (granted) => granted || askedNow || !me?.live;

function browserLocation() {
  return new Promise((ok) => {
    if (!navigator.geolocation || !canAsk(false)) return ok(null);
    navigator.geolocation.getCurrentPosition(
      (p) => ok(exact(p.coords.latitude, p.coords.longitude, p.coords.accuracy)),
      () => ok(null), { enableHighAccuracy: true, timeout: 10000, maximumAge: 20000 });
  });
}

function setPoint(p, byHand) {
  point = p;
  manual = byHand;
  coarse = denied = needPlace = false;
  if (autoPlace) { autoPlace = false; $('place').hidden = true; }
  nextTry = 0;
  if (!centered) { centered = true; map.jumpTo({ center: [p.lon, p.lat], zoom: 13 }); }
}

// Telegram Desktop so'rovga umuman javob bermasligi mumkin, shuning uchun kutish cheklangan.
function limited(task, ms) {
  let late = false;
  // Ruxsat kech berilsa ham natija yo'qolmaydi.
  task.then((p) => { if (late && p && !manual) { setPoint(p, false); sync(); } }, () => {});
  return Promise.race([task.catch(() => null), new Promise((ok) => setTimeout(() => { late = true; ok(null); }, ms))]);
}

function firstFound(tasks) {
  return new Promise((ok) => {
    let left = tasks.length;
    const done = (p) => { left -= 1; if (p || !left) ok(p); };
    tasks.forEach((task) => task().then(done, () => done(null)));
  });
}

// asked: foydalanuvchi tugmani o'zi bosgan.
async function locate(asked = false) {
  if (!asked && (manual || Date.now() < nextTry)) return point;
  const native = inTelegram && tg.isVersionAtLeast('8.0') && tg.LocationManager;
  const tasks = native ? [telegramLocation, browserLocation] : [browserLocation];
  let p = null;
  askedNow = asked;
  if (isPhone) {
    // Brauzer ruxsatni har kirganda qayta so'raydi, shuning uchun u faqat Telegram o'zi joy bera olmasa ishlaydi.
    if (native) p = await limited(telegramLocation(), 15000);
    if (!p && !(native && tg.LocationManager.isInited && tg.LocationManager.isLocationAvailable)) p = await limited(browserLocation(), 15000);
  } else p = await limited(firstFound(tasks), 6000);
  if (p) { setPoint(p, false); return p; }
  if (!manual) point = null;
  nextTry = Date.now() + 120000;
  if (isPhone && !asked && !me?.live && !reminded) needPlace = reminded = true;
  return point;
}

function askPlace(auto = false) {
  autoPlace = auto;
  $('allow').hidden = !denied;
  $('pick').classList.toggle('primary', !isPhone);
  $('retry').classList.toggle('primary', isPhone && !denied);
  if (denied) {
    $('place-title').textContent = 'Joylashuvga ruxsat berilmagan';
    $('place-help').textContent = "Ruxsatni bir marta oching, keyin qayta so'ralmaydi. So'ng \"Qayta urinish\"ni bosing.";
    return show('place');
  }
  $('place-title').textContent = coarse ? 'Joylashuvingiz aniq emas' : isPhone ? 'Telefonda geolokatsiyani yoqing' : 'Joylashuvingiz topilmadi';
  $('place-help').textContent = coarse
    ? (isPhone
      ? "Telefon joyingizni katta xato bilan beryapti. GPS'ni yoqing, telefon sozlamalarida Telegramga \"Aniq joylashuv\" ruxsatini bering va qayta urining. Yoki joyingizni xaritadan belgilang."
      : "Kompyuter joyingizni katta xato bilan beryapti. Turgan joyingizni xaritadan belgilang yoki ilovani telefonda oching.")
    : isPhone
    ? "Geolokatsiya (GPS) yoqiq bo'lsa, ilovaga har kirganingizda joyingiz o'zi yangilanadi. Uni yoqing, Telegramga ruxsat bering va \"Qayta urinish\"ni bosing."
    : "Kompyuterdagi Telegram joylashuvni bermasligi mumkin. Turgan joyingizni xaritadan belgilang yoki ilovani telefonda oching.";
  show('place');
}

function setPicking(on) {
  picking = on;
  document.body.classList.toggle('picking', on);
  if (on) { show(null); say('Xaritada turgan joyingizni bosing'); }
}

// ---------- xarita ----------
function hash(id) {
  let h = 7;
  for (const ch of id) h = (h * 31 + ch.codePointAt(0)) >>> 0;
  return h;
}

// Notekis hudud. Har odamning shakli doimiy. Chegarasi hech qayerda 500 metrdan
// yaqin emas, shuning uchun odam har doim shu hudud ichida bo'ladi.
function area(c, id, props) {
  const h = hash(id);
  const p1 = (h % 628) / 100, p2 = ((h >>> 9) % 628) / 100, p3 = ((h >>> 18) % 628) / 100;
  const ring = [];
  for (let i = 0; i < 96; i++) {
    const a = (i / 96) * 2 * Math.PI;
    const wave = 0.45 * Math.sin(2 * a + p1) + 0.35 * Math.sin(3 * a + p2) + 0.2 * Math.sin(5 * a + p3);
    const r = radius * (1.16 + 0.16 * wave);
    ring.push([
      c.lon + (r * Math.cos(a)) / (111320 * Math.cos((c.lat * Math.PI) / 180)),
      c.lat + (r * Math.sin(a)) / 111320,
    ]);
  }
  ring.push(ring[0]);
  return { type: 'Feature', properties: props, geometry: { type: 'Polygon', coordinates: [ring] } };
}

// Qidiruv chegarasi: 4 km.
function ringAround(c) {
  const line = [];
  for (let i = 0; i <= 128; i++) {
    const a = (i / 128) * 2 * Math.PI;
    line.push([
      c.lon + (range * Math.cos(a)) / (111320 * Math.cos((c.lat * Math.PI) / 180)),
      c.lat + (range * Math.sin(a)) / 111320,
    ]);
  }
  return { type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: line } };
}

// ---------- profil rasmlari ----------
const photos = new Map(); // rasm ID -> tayyor manzil (yuklanayotganda null)

function loadPhoto(id) {
  if (photos.has(id)) return;
  photos.set(id, null);
  call('GET', 'photo/' + id)
    .then((blob) => { photos.set(id, URL.createObjectURL(blob)); render(); })
    .catch(() => setTimeout(() => photos.delete(id), 30000));
}

function paintAvatar(el, who) {
  if (who.photo) loadPhoto(who.photo);
  const url = who.photo && photos.get(who.photo);
  el.style.setProperty('--c', who === me ? myColor() : silk(who.id));
  el.style.backgroundImage = url ? `url("${url}")` : '';
  el.textContent = url ? '' : ([...(who.name || '')][0] || '?').toUpperCase();
}

function makePin(onOpen) {
  const el = document.createElement('button');
  el.type = 'button';
  el.append(Object.assign(document.createElement('span'), { className: 'avatar' }), document.createElement('b'));
  el.addEventListener('click', (e) => { if (picking) return; e.stopPropagation(); onOpen(); });
  return new maplibregl.Marker({ element: el });
}

function paintPin(marker, who, label, online) {
  const el = marker.getElement();
  el.classList.add('pin');
  el.classList.toggle('online', online);
  el.querySelector('b').textContent = label;
  paintAvatar(el.querySelector('.avatar'), who);
  return el;
}

const mePin = makePin(() => show('me'));

let stats = null; // ochilgan profilning raqamlari

function openPerson(id) {
  if (!people.some((x) => x.id === id)) return;
  selected = id;
  stats = null;
  show('person');
  $('person').scrollTop = 0;
  call('POST', 'person', { id })
    .then((r) => { if (selected === id) { stats = r; render(); } })
    .catch((e) => { if (selected === id) toast(e.message); });
}

const MONTHS = ['yanvar', 'fevral', 'mart', 'aprel', 'may', 'iyun', 'iyul', 'avgust', 'sentabr', 'oktabr', 'noyabr', 'dekabr'];
function since(sec) {
  const d = new Date(sec * 1000);
  const start = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const days = Math.round((today - start) / 86400000) + 1;
  return `Zuno'da ${d.getFullYear()}\u2011yil ${d.getDate()}\u2011${MONTHS[d.getMonth()]}dan beri\nBugun ${days}\u2011kun`;
}

// Birovning ('p') va o'zimning ('my') profilim uchun umumiy qism.
function renderStats(prefix, box, id, data) {
  const h = hash(id);
  box.style.setProperty('--c', SILK.light[h % 5]);
  box.style.setProperty('--c2', SILK.light[(h + 2) % 5]);
  $(prefix + '-friends').textContent = data ? data.friends.toLocaleString('ru') : '…';
  $(prefix + '-views').textContent = data ? data.views.toLocaleString('ru') : '…';
  $(prefix + '-since').textContent = data?.joined_at ? since(data.joined_at) : '';
  const faces = (data?.faces || []).map((photo) => {
    const el = Object.assign(document.createElement('span'), { className: 'avatar' });
    loadPhoto(photo);
    if (photos.get(photo)) el.style.backgroundImage = `url("${photos.get(photo)}")`;
    return el;
  });
  while (faces.length < Math.min(data?.friends ?? 1, 3) || !faces.length) {
    faces.push(Object.assign(document.createElement('span'), { className: 'avatar blank' }));
  }
  $(prefix + '-faces').replaceChildren(...faces);
}

function renderMe() {
  renderStats('my', $('me'), me.id || '', {
    friends: (me.friends || []).length, views: me.views || 0, joined_at: me.joined_at,
    faces: people.filter((p) => p.friend && p.photo).slice(0, 3).map((p) => p.photo),
  });
  paintAvatar($('my-face'), me);
  $('my-face').style.removeProperty('--c');
  $('my-name').textContent = me.name || '';
  $('my-handle').textContent = `ID: ${me.handle || ''}`;
  $('my-handle').setAttribute('aria-label', `Zuno ID: ${me.handle || ''}, o'zgartirish`);
  $('my-note').textContent = me.circle
    ? (me.friends_only ? "Faqat do'stlaringizga ko'rinasiz" : "4 km atrofdagilarga ko'rinasiz")
    : "Joylashuv yo'q, hozir ko'rinmaysiz";
  $('change-photo').replaceChildren(Object.assign(document.createElement('span'), {
    textContent: me.photo ? "Rasmni o'zgartirish" : "Rasm qo'yish",
  }));
  $('photo-del').hidden = !me.photo;
}

function draw() {
  const alive = new Set(people.map((p) => p.id));
  for (const [id, m] of pins) if (!alive.has(id)) { m.remove(); pins.delete(id); }
  for (const p of people) {
    if (!pins.has(p.id)) pins.set(p.id, makePin(() => openPerson(p.id)));
    const m = pins.get(p.id);
    m.setLngLat([p.lon, p.lat]).addTo(map);
    const el = paintPin(m, p, p.updated_min >= 10 ? `${p.name}, ${p.updated_min < 60 ? `${p.updated_min} daq` : `${Math.floor(p.updated_min / 60)} soat`}` : p.name, p.online);
    el.classList.toggle('friend', p.friend);
    el.style.setProperty('--c', silk(p.id));
    el.classList.toggle('selected', p.id === selected);
    el.setAttribute('aria-label', `${p.name}, ${p.online ? 'online' : 'offline'}`);
  }

  // O'z profilim: aniq joyim faqat shu ekranda ko'rinadi.
  const mine = point || me?.spot || me?.circle;
  if (me?.visible && mine) {
    mePin.setLngLat([mine.lon, mine.lat]).addTo(map);
    paintPin(mePin, me, 'Siz', true).setAttribute('aria-label', 'Mening profilim');
  } else mePin.remove();

  const src = map.getSource('areas');
  if (!src) return;
  map.getSource('range').setData({ type: 'FeatureCollection', features: around && me?.visible && mine ? [ringAround(mine)] : [] });
  const areas = people.filter((p) => !p.exact).map((p) => area(p, p.id, { id: p.id, color: silk(p.id), online: p.online }));
  if (me?.circle) areas.push(area(me.circle, me.id, { id: '', color: myColor(), online: true }));
  src.setData({ type: 'FeatureCollection', features: areas });
}

// Uslub almashganda (yorug'/qorong'i) qatlamlar qaytadan qo'shiladi.
map.on('style.load', () => {
  if (theme === 'dark') tintNight();
  const color = ['get', 'color'];
  const src = { source: 'areas' };
  map.addSource('range', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
  map.addLayer({ id: 'range', type: 'line', source: 'range', paint: { 'line-color': myColor(), 'line-width': 2, 'line-opacity': 0.6 } });
  map.addSource('areas', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
  map.addLayer({ id: 'areas', type: 'fill', ...src, paint: { 'fill-color': color, 'fill-opacity': ['case', ['get', 'online'], 0.2, 0.08] } });
  map.addLayer({ id: 'areas-bleed', type: 'line', ...src, filter: ['get', 'online'], paint: { 'line-color': color, 'line-width': 22, 'line-blur': 20, 'line-opacity': 0.55 } });
  map.addLayer({ id: 'areas-line', type: 'line', ...src, filter: ['get', 'online'], paint: { 'line-color': color, 'line-width': 2 } });
  map.addLayer({ id: 'areas-dash', type: 'line', ...src, filter: ['!', ['get', 'online']], paint: { 'line-color': color, 'line-width': 2, 'line-dasharray': [2, 2] } });
  draw();
});
map.on('click', (e) => {
  if (!picking) return;
  e.originalEvent.preventDefault(); // shu bosish profilni ham ochib yubormasin
  setPicking(false);
  setPoint({ lat: e.lngLat.lat, lon: e.lngLat.lng }, true);
  render();
  sync();
});
map.on('click', 'areas', (e) => {
  if (picking || e.originalEvent.defaultPrevented) return;
  const hit = e.features.find((f) => f.properties.id);
  if (hit) openPerson(hit.properties.id);
});

// ---------- ko'rinish ----------
const SHEETS = ['person', 'me', 'photo', 'friends', 'place', 'handle', 'search', 'precise', 'nearby'];
function show(id) {
  for (const s of SHEETS) $(s).hidden = s !== id;
  render();
}

function ago(min) {
  if (min < 1) return 'hozirgina';
  return min < 60 ? `${min} daqiqa oldin` : `${Math.floor(min / 60)} soat oldin`;
}

const RELATION = { friend: "Do'stingiz", sent: 'Taklif yuborilgan', incoming: 'Taklifni qabul qilish', none: "Do'st bo'lish" };

function personLine(p) {
  const el = Object.assign(document.createElement('span'), { className: 'who-line', textContent: p.name });
  if (p.handle) el.append(Object.assign(document.createElement('small'), { textContent: p.handle }));
  return el;
}

function openHandle() {
  $('handle-input').value = me.handle || '';
  $('handle-error').textContent = '';
  show('handle');
}

// ---------- ID orqali qidiruv ----------
let found = [];
let searchTimer = 0;

async function runSearch() {
  const text = $('search-input').value.trim().replace(/^@/, '').toLowerCase();
  if (text.length < 3) { found = []; $('search-note').textContent = ''; renderFound(); return; }
  try {
    const r = await call('POST', 'search', { text });
    if (text !== $('search-input').value.trim().replace(/^@/, '').toLowerCase()) return; // matn o'zgarib ulgurgan
    found = r.people;
    $('search-note').textContent = found.length ? '' : 'Bunday ID topilmadi. Do\'stingizdan ID\'sini aniq so\'rang.';
  } catch (e) {
    if (e.status === 429) { searchTimer = setTimeout(runSearch, 400); return; }
    $('search-note').textContent = e.message;
  }
  renderFound();
}

function renderFound() {
  $('search-list').replaceChildren(...found.map((p) => inviteRow(p, renderFound)));
}

// Ism, ID va do'stlikka taklif tugmasi.
function inviteRow(p, redraw) {
  const li = document.createElement('li');
  const b = Object.assign(document.createElement('button'), { type: 'button', textContent: RELATION[p.relation] || RELATION.none });
  b.disabled = p.busy || p.relation === 'friend' || p.relation === 'sent';
  b.setAttribute('aria-label', `${p.name}: ${b.textContent}`);
  b.addEventListener('click', async () => {
    p.busy = b.disabled = true;
    try { p.relation = await addFriend(p.id); } catch (e) { toast(e.message); }
    p.busy = false;
    redraw();
  });
  li.append(personLine(p), b);
  return li;
}

async function addFriend(id) {
  const { relation } = await call('POST', 'friend', { id });
  if (relation === 'friend') setTimeout(sync, 1100);
  return relation;
}

function renderFriends() {
  const list = me.friends || [];
  document.querySelector(`[name=audience][value=${me.friends_only ? 'friends' : 'all'}]`).checked = true;
  $('audience-note').textContent = me.friends_only
    ? "Sizni faqat do'stlaringiz ko'radi. Siz ham faqat ularni ko'rasiz."
    : "4 km atrofdagilar sizni \"Atrofni ko'rish\" orqali ko'radi. Do'stlar uzoqdan ham ko'radi.";
  const rows = list.map((f) => {
    const li = document.createElement('li');
    const del = Object.assign(document.createElement('button'), { type: 'button', className: 'quiet danger', textContent: 'Chiqarish' });
    del.setAttribute('aria-label', `${f.name}: do'stlikdan chiqarish`);
    del.addEventListener('click', () => removeFriend(f.id, del));
    const p = people.find((x) => x.id === f.id);
    const line = personLine(f);
    line.querySelector('small')?.remove();
    line.append(Object.assign(document.createElement('small'), { textContent: p ? friendFar(p) : "hozir xaritada yo'q" }));
    li.append(line);
    if (p) {
      const go = Object.assign(document.createElement('button'), { type: 'button', textContent: 'Xaritada' });
      go.setAttribute('aria-label', `${f.name}: xaritada ko'rish`);
      go.addEventListener('click', () => { selected = null; show(null); goTo(p); });
      li.append(go);
    }
    li.append(del);
    return li;
  });
  if (!rows.length) rows.push(Object.assign(document.createElement('li'), { textContent: "Hali do'stingiz yo'q. Taklif yuboring." }));
  $('friend-list').replaceChildren(...rows);
}

async function removeFriend(id, button) {
  if (!(await ask("Do'stlikdan chiqarilsinmi?"))) return;
  button.disabled = true;
  try { me = (await call('POST', 'unfriend', { id })).me; setTimeout(sync, 1100); } catch (e) { toast(e.message); }
  button.disabled = false;
  render();
}

function render() {
  if (!me) return;
  // ID tanlanmaguncha boshqa hech narsa ochilmaydi.
  const needHandle = !me.handle && !me.suspended;
  if (needHandle) for (const s of ['person', 'me', 'photo', 'friends', 'place', 'search', 'precise', 'nearby']) $(s).hidden = true;
  if (needHandle && $('handle').hidden) openHandle();
  $('handle-close').hidden = needHandle;
  $('welcome').hidden = me.visible || me.suspended || needHandle;
  $('open-search').hidden = needHandle || me.suspended;
  // Aniq joy do'stlarga odatda ko'rinadi. Eski foydalanuvchiga bu bir marta aytiladi va shunda yoqiladi.
  if (!me.visible || picking) $('precise').hidden = true;
  else if (me.exact === null && !needHandle && SHEETS.every((s) => $(s).hidden)) {
    $('precise').hidden = false;
    setExact(true).catch(() => {});
  }
  if (needPlace && me.visible && !needHandle && !picking && SHEETS.every((s) => $(s).hidden)) { needPlace = false; askPlace(true); }
  $('enable').disabled = !$('adult').checked;
  $('open-settings').hidden = !me.visible || needHandle;
  $('status-box').disabled = picking || !me.visible || Boolean(point || me.live || (me.circle && !coarse));
  $('around').hidden = $('near').hidden = !me.visible || needHandle;
  $('around').textContent = around ? "Faqat do'stlar" : "Atrofni ko'rish";
  $('around').setAttribute('aria-pressed', String(around));

  renderMe();
  renderFriends();
  if (!$('nearby').hidden) renderNearby();

  const p = people.find((x) => x.id === selected);
  if (!p) $('person').hidden = true;
  if (p) {
    $('p-name').textContent = p.name;
    $('p-state').textContent = (p.friend ? "Do'stingiz, " : '') + (p.online ? 'hozir online' : 'offline');
    $('p-unfriend').hidden = !p.friend;
    $('p-handle').hidden = !p.handle;
    $('p-handle').textContent = `ID: ${p.handle}`;
    $('p-befriend').hidden = p.friend;
    $('p-befriend').disabled = p.relation === 'sent';
    $('p-befriend').textContent = RELATION[p.relation] || RELATION.none;
    $('p-info').textContent = `${p.exact ? (p.error_m >= 50 ? `Joylashuv xatosi ${p.error_m} metrgacha.` : 'Aniq joylashuv.') : p.friend ? "Bu taxminiy hudud. Do'stingiz ilovani qayta ochsa, aniq joyi chiqadi." : 'Shu hududning qayeridadir.'} Joylashuv ${ago(p.updated_min)} yangilangan.`;
    renderStats('p', $('person'), p.id, stats);
    $('p-people-box').hidden = !stats?.people?.length;
    $('p-people').replaceChildren(...(stats?.people || []).map((x) => inviteRow(x, render)));
    paintAvatar($('p-face'), p);
    $('p-face').style.removeProperty('--c');
    const w = $('p-write');
    w.disabled = p.request === 'pending' || (p.request === 'accepted' && !p.username);
    w.textContent = p.request === 'accepted'
      ? (p.username ? 'Telegramda yozish' : "Username yo'q, u sizga yozadi")
      : p.request === 'pending' ? 'Javob kutilmoqda' : "Yozish uchun so'rov yuborish";
  }
  draw();
}

// Uzoqdagi do'stlar ham xaritada turadi, shuning uchun atrofdagilar alohida sanaladi.
function nearest() {
  const c = point || me.spot || me.circle;
  if (!c) return [];
  const k = Math.cos((c.lat * Math.PI) / 180);
  return people.map((p) => ({ p, m: Math.hypot(p.lat - c.lat, (p.lon - c.lon) * k) * 111320 }))
    .filter((x) => x.m <= range).sort((a, b) => a.m - b.m);
}
const countNear = () => nearest().length;

// Begonaning joyi taxminiy, shuning uchun masofasi ham taxminiy yoziladi.
function howFar(p, m) {
  if (p.exact) return m < 1000 ? `${Math.max(10, Math.round(m / 10) * 10)} m` : `${(m / 1000).toFixed(1)} km`;
  return m < 750 ? '1 km dan yaqin' : `taxminan ${Math.round(m / 500) / 2} km`;
}

// Do'st dunyoning istalgan joyida bo'lishi mumkin, shuning uchun masofa yer shari bo'yicha hisoblanadi.
function friendFar(p) {
  const c = point || me.spot || me.circle;
  const seen = p.online ? 'online' : ago(p.updated_min);
  if (!c) return seen;
  const m = new maplibregl.LngLat(c.lon, c.lat).distanceTo(new maplibregl.LngLat(p.lon, p.lat));
  return `${m < 100000 ? howFar(p, m) : `${Math.round(m / 1000).toLocaleString('ru')} km`}, ${seen}`;
}

function goTo(p) {
  centered = true; // kech kelgan joylashuv xaritani surib yubormasin
  const to = { center: [p.lon, p.lat], zoom: Math.max(map.getZoom(), 13) };
  // Boshqa shaharga uchib borish juda uzoq cho'ziladi, shuning uchun u yerga darrov o'tamiz.
  if (map.getCenter().distanceTo(new maplibregl.LngLat(p.lon, p.lat)) > 50000) map.jumpTo(to);
  else map.easeTo({ ...to, duration: 500 });
}

function renderNearby() {
  const list = nearest();
  $('nearby-note').textContent = !seenAround ? 'Qidirilmoqda…'
    : list.length ? `${range / 1000} km ichida ${list.length} kishi, eng yaqini birinchi.`
      : `Hozir ${range / 1000} km ichida hech kim yo'q. Do'stlaringizni taklif qiling.`;
  $('nearby-list').replaceChildren(...(seenAround ? list : []).map(({ p, m }) => {
    const li = document.createElement('li');
    const face = Object.assign(document.createElement('span'), { className: 'avatar' });
    paintAvatar(face, p);
    const line = Object.assign(document.createElement('span'), { className: 'who-line', textContent: p.name });
    line.append(Object.assign(document.createElement('small'), { textContent: `${howFar(p, m)}${p.online ? ', online' : ''}` }));
    const b = Object.assign(document.createElement('button'), { type: 'button', textContent: 'Profil' });
    b.setAttribute('aria-label', `${p.name} profili`);
    b.addEventListener('click', () => openPerson(p.id));
    li.append(face, line, b);
    return li;
  }));
}

async function sync() {
  if (syncing) { again = true; return; }
  syncing = true;
  try {
    if (me?.visible) await locate();
    const asked = around;
    const r = await call('POST', 'sync', { point: me?.visible ? point : null, around });
    seenAround = asked;
    me = r.me; people = r.people; radius = r.radius; range = r.range || range;
    if (me.suspended) say("Hisobingiz to'xtatilgan");
    else if (!me.handle) say('Zuno ID tanlang');
    else if (!me.visible) say("Siz ko'rinmaysiz");
    else if (picking) say('Xaritada turgan joyingizni bosing');
    else if (!point && !me.circle) say('Joylashuvni yoqish');
    else if (coarse && !point && !me.live) say('Joylashuvni aniqlash');
    else if (around) say(countNear() ? `${range / 1000} km atrofda ${countNear()} kishi` : `${range / 1000} km atrofda hech kim yo'q`);
    else say(people.length ? `Xaritada ${people.length} do'st` : "Do'stlaringiz xaritada yo'q");
  } catch (e) {
    if (e.status !== 429) say(e.message);
    // Birinchi yuklanish yoki tez takrorlangan so'rov: o'zi qayta urinadi.
    if (e.status === 429 || (!me && e.status !== 401)) setTimeout(sync, e.status === 429 ? 1500 : 5000);
  } finally {
    syncing = false;
    render();
    if (again) { again = false; setTimeout(sync, 1100); }
  }
}

// ---------- tugmalar ----------
$('adult').addEventListener('change', render);
$('open-settings').addEventListener('click', () => show('me'));
$('change-photo').addEventListener('click', () => show('photo'));
$('my-map').addEventListener('click', () => {
  const at = point || me.spot || me.circle;
  show(null);
  if (at) map.easeTo({ center: [at.lon, at.lat], zoom: Math.max(map.getZoom(), 13), duration: 500 });
});
document.querySelectorAll('.close').forEach((b) => b.addEventListener('click', () => {
  selected = null;
  // Ichki oynalar profilga qaytaradi, profil esa xaritaga.
  show(['photo', 'friends', 'handle'].includes(b.parentElement.id) ? 'me' : null);
}));

$('open-friends').addEventListener('click', () => show('friends'));
function openSearch() { show('search'); $('search-input').focus(); }
$('open-search').addEventListener('click', openSearch);
$('friends-search').addEventListener('click', openSearch);
$('search-input').addEventListener('input', () => { clearTimeout(searchTimer); searchTimer = setTimeout(runSearch, 400); });
$('search-form').addEventListener('submit', (e) => { e.preventDefault(); $('search-input').blur(); clearTimeout(searchTimer); searchTimer = setTimeout(runSearch, 300); });
$('my-handle').addEventListener('click', openHandle);
$('handle-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const first = !me.handle;
  $('handle-save').disabled = true;
  $('handle-error').textContent = '';
  try {
    me = (await call('POST', 'handle', { handle: $('handle-input').value })).me;
    $('handle-input').blur();
    show(first ? null : 'me');
    if (first) { say('Yuklanmoqda…'); sync(); }
  } catch (err) { $('handle-error').textContent = err.message; }
  $('handle-save').disabled = false;
});
onClick('p-befriend', async () => {
  const p = people.find((x) => x.id === selected);
  p.relation = await addFriend(p.id);
});
document.querySelectorAll('[name=audience]').forEach((r) => r.addEventListener('change', async () => {
  try { me = (await call('POST', 'audience', { friends_only: r.value === 'friends' })).me; setTimeout(sync, 1100); } catch (e) { toast(e.message); }
  render();
}));
onClick('invite', async () => {
  const { url } = await call('POST', 'invite');
  const text = "Zuno'da do'st bo'lamiz: xaritada bir-birimizni ko'ramiz.";
  const share = `https://t.me/share/url?url=${encodeURIComponent(url)}&text=${encodeURIComponent(text)}`;
  if (inTelegram) tg.openTelegramLink(share); else window.open(share, '_blank', 'noopener');
});
$('p-map').addEventListener('click', () => {
  const p = people.find((x) => x.id === selected);
  show(null);
  if (p) goTo(p);
});
$('p-unfriend').addEventListener('click', (e) => removeFriend(selected, e.currentTarget));

// Xaritani 4 km doiraga to'g'rilaydi. false: ruxsat yoki joy yo'q.
async function lookAround(bottom) {
  if (me.friends_only) {
    if (!(await ask("Atrofni ko'rish uchun siz ham atrofdagilarga ko'rinishingiz kerak. Yoqilsinmi?"))) return false;
    me = (await call('POST', 'audience', { friends_only: false })).me;
  }
  const at = point || me.spot || me.circle || (await locate(true));
  if (!at) { askPlace(); return false; }
  centered = true; // kech kelgan joylashuv xaritani surib yubormasin
  const box = ringAround(at).geometry.coordinates;
  const lon = box.map((c) => c[0]), lat = box.map((c) => c[1]);
  map.fitBounds([[Math.min(...lon), Math.min(...lat)], [Math.max(...lon), Math.max(...lat)]],
    { padding: { top: 16, left: 16, right: 16, bottom }, duration: 600 });
  return true;
}
onClick('around', async () => {
  if (!around && !(await lookAround(16))) return;
  around = !around;
  await sync();
});
onClick('near', async () => {
  if (!(await lookAround(Math.round(innerHeight * 0.45)))) return;
  if (!around) seenAround = false;
  around = true;
  show('nearby');
  await sync();
});
$('allow').addEventListener('click', () => tg.LocationManager.openSettings());

async function setExact(on) {
  me = (await call('POST', 'exact', { on })).me;
  setTimeout(sync, 1100);
}
$('precise-ok').addEventListener('click', () => show(null));

onClick('enable', async () => {
  if (inTelegram && tg.isVersionAtLeast('6.9')) await new Promise((ok) => tg.requestWriteAccess(ok));
  if (me.exact === null) await call('POST', 'exact', { on: true }); // bu haqda shu oynaning o'zida aytilgan
  me = (await call('POST', 'visible', { on: true, adult: true })).me;
  setTimeout(sync, 1100);
});

// Odam GPS yoki ruxsatni endigina yoqqan bo'lishi mumkin: Telegram'dan holatni qayta so'raymiz.
async function recheck() {
  if (!inTelegram || !tg.LocationManager?.isInited) return;
  await new Promise((ok) => {
    const done = () => { tg.offEvent('locationManagerUpdated', done); ok(); };
    tg.onEvent('locationManagerUpdated', done);
    setTimeout(done, 500);
    window.Telegram.WebView.postEvent('web_app_check_location');
  });
}

async function findMe() {
  setPicking(false);
  await recheck();
  const before = $('status').textContent;
  say('Joylashuv qidirilmoqda…');
  if (!(await locate(true))) { say(before); return askPlace(); }
  show(null);
  map.flyTo({ center: [point.lon, point.lat], zoom: 14 });
  sync();
}
onClick('locate', findMe);
onClick('status-box', findMe);
onClick('retry', findMe);
onClick('pick', async () => setPicking(true));

onClick('p-write', async () => {
  const p = people.find((x) => x.id === selected);
  if (p.request === 'accepted') {
    const url = `https://t.me/${p.username}`;
    if (inTelegram) tg.openTelegramLink(url); else window.open(url, '_blank', 'noopener');
    return;
  }
  p.request = (await call('POST', 'request', { id: p.id })).request;
});

async function removePerson(path, question) {
  const id = selected;
  if (!(await ask(question))) return;
  await call('POST', path, { id });
  people = people.filter((x) => x.id !== id);
  selected = null;
}
onClick('p-block', () => removePerson('block', "Bloklansinmi? Bir-biringizni boshqa ko'rmaysiz."));
onClick('p-report', () => removePerson('report', 'Shikoyat yuborilsinmi? Bu odam bloklanadi ham.'));

// Rasm qurilmaning o'zida kvadrat qilib kichraytiriladi, asl fayl yuborilmaydi.
async function shrink(file) {
  let img;
  try { img = await createImageBitmap(file); } catch { throw new Error("Bu rasmni ochib bo'lmadi. JPG yoki PNG tanlang."); }
  const side = Math.min(img.width, img.height);
  const canvas = Object.assign(document.createElement('canvas'), { width: 480, height: 480 });
  canvas.getContext('2d').drawImage(img, (img.width - side) / 2, (img.height - side) / 2, side, side, 0, 0, 480, 480);
  return new Promise((ok) => canvas.toBlob(ok, 'image/jpeg', 0.88));
}
$('photo-pick').addEventListener('click', () => $('photo-file').click());
$('photo-file').addEventListener('change', async (e) => {
  const file = e.target.files[0];
  e.target.value = '';
  if (!file) return;
  $('photo-pick').disabled = true;
  try { me = (await call('POST', 'photo', await shrink(file))).me; } catch (err) { toast(err.message); }
  $('photo-pick').disabled = false;
  render();
});
onClick('photo-tg', async () => { me = (await call('POST', 'photo/telegram')).me; });
onClick('photo-del', async () => {
  if (await ask("Profil rasmingiz o'chirilsinmi?")) me = (await call('DELETE', 'photo')).me;
});

sync().then(() => { if (me?.visible) setTimeout(sync, 1100); });
setInterval(() => { if (!document.hidden && me?.visible) sync(); }, SYNC_MS);
document.addEventListener('visibilitychange', async () => {
  if (document.hidden || !me?.visible) return;
  nextTry = 0; // sozlamalardan qaytgan bo'lishi mumkin
  await recheck();
  sync();
});
