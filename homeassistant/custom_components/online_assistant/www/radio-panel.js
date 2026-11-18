/* Сторінка «Радіо» в бічному меню Home Assistant (14.11.2026): каталог станцій для радіо на панелі.
   Власник: «сделай каталог станций и добавь новые: как в проекте радио». Зразок — веб-сторінка ПОТУЖНОГО РАДІО
   (source/yoRadio/web/app.js: «Станції» і «Пошук станцій»): ті самі вільні каталоги radio-browser.info та Icecast,
   ті самі умови пошуку, «послухати», «додати», свій список — переставити, змінити, прибрати, імпорт і експорт у форматі
   playlist.csv радіо. Список зберігає Home Assistant (служби online_assistant.radio_*), панель отримує його одразу.
   Без збирання: один файл, елемент <oa-radio-panel>, який HA вставляє як власну сторінку (panel_custom). */

const RB_HOSTS = ['de1.api.radio-browser.info', 'all.api.radio-browser.info', 'de2.api.radio-browser.info', 'fi1.api.radio-browser.info'];
const PAL = ['#3b6ea5', '#7a4e9c', '#2e8b6f', '#a5673b', '#9c4e6b', '#4e7a9c', '#6b8e23', '#b0563a'];
const FIND = { host: '', countries: null, languages: null, tags: null, langMap: null, xiph: null, xiphP: null, xiphTotal: 0 };
const KEEP = 'oa.radio.find';

const ukRegion = (() => { try { return new Intl.DisplayNames(['uk'], { type: 'region' }); } catch (e) { return null; } })();
const ukLang = (() => { try { return new Intl.DisplayNames(['uk'], { type: 'language' }); } catch (e) { return null; } })();
const capital = s => s ? s[0].toUpperCase() + s.slice(1) : s;
const countryName = (code, fb) => { try { return (code && ukRegion && ukRegion.of(code.toUpperCase())) || fb || code; } catch (e) { return fb || code; } };
const langName = (iso, name) => {
  try { if (iso && ukLang) { const n = ukLang.of(iso.split(',')[0].trim()); if (n && n.toLowerCase() !== iso.toLowerCase()) return capital(n); } } catch (e) { /* назва з каталогу */ }
  return capital(name || iso || '');
};
const plural = (n, a, b, c) => { const m = n % 100, k = n % 10; return m > 10 && m < 20 ? c : k === 1 ? a : k > 1 && k < 5 ? b : c; };
const hostOf = url => { let x = String(url || '').split('://').pop(); if (x.startsWith('www.')) x = x.slice(4); return x.split(/[/:?]/)[0]; };
const initials = name => { const w = String(name || '').replace(/[^0-9A-Za-zА-Яа-яІіЇїЄєҐґ ]+/g, ' ').trim().split(/\s+/).filter(Boolean); return ((w[0] || '?')[0] + ((w[0] || '')[1] || '')).replace(/^./, c => c.toUpperCase()); };
const hash = s => { let x = 0; for (const c of String(s)) x = (x * 31 + c.codePointAt(0)) >>> 0; return x; };
/*  що панель грає сама, а що — через перекодування Home Assistant  */
const isMp3 = codec => /^(mp3|mpeg)$/i.test(String(codec || '').trim());

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  if (attrs) for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
    else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
    else if (k in el && k !== 'list') { try { el[k] = v; } catch (e) { el.setAttribute(k, v); } }
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat(3)) if (kid != null && kid !== false) el.append(kid);
  return el;
}
const ic = name => h('ha-icon', { icon: 'mdi:' + name });
const btn = (text, icon, fn, cls) => h('button', { type: 'button', class: 'btn ' + (cls || ''), onclick: fn }, icon ? ic(icon) : null, text ? h('span', null, text) : null);
const ibtn = (icon, title, fn, cls) => h('button', { type: 'button', class: 'btn ico ' + (cls || ''), title, 'aria-label': title, onclick: fn }, ic(icon));

async function rbGet(path, params) {
  const qs = params ? '?' + new URLSearchParams(params) : '';
  const hosts = FIND.host ? [FIND.host, ...RB_HOSTS.filter(x => x !== FIND.host)] : RB_HOSTS;
  for (const host of hosts) {
    const ac = new AbortController(), t = setTimeout(() => ac.abort(), 9000);
    try {
      const r = await fetch(`https://${host}/json/${path}${qs}`, { signal: ac.signal });
      clearTimeout(t);
      if (r.ok) { FIND.host = host; return await r.json(); }
    } catch (e) { clearTimeout(t); }
  }
  throw new Error('каталог radio-browser.info не відповідає — перевірте інтернет на цьому пристрої');
}

async function findLists() {
  if (FIND.countries) return;
  const [c, l, t] = await Promise.all([
    rbGet('countries', { hidebroken: 'true' }),
    rbGet('languages', { hidebroken: 'true', order: 'stationcount', reverse: 'true', limit: 400 }),
    rbGet('tags', { hidebroken: 'true', order: 'stationcount', reverse: 'true', limit: 400 })]);
  FIND.countries = c.filter(x => x.iso_3166_1 && x.stationcount > 0)
    .map(x => ({ code: x.iso_3166_1.toUpperCase(), name: countryName(x.iso_3166_1, x.name), n: x.stationcount }))
    .sort((a, b) => a.name.localeCompare(b.name, 'uk'));
  FIND.languages = l.filter(x => x.name && x.stationcount > 1)
    .map(x => ({ key: x.name, name: langName(x.iso_639, x.name), n: x.stationcount }))
    .sort((a, b) => a.name.localeCompare(b.name, 'uk'));
  FIND.tags = t.filter(x => x.name && x.stationcount > 4).map(x => x.name);
  FIND.langMap = new Map(FIND.languages.map(x => [x.key, x.name]));
}

/*  Каталог Icecast — один XML на ~9 МБ: вантажимо раз, далі шукаємо в пам'яті.  */
function xiphLoad() {
  if (FIND.xiph) return Promise.resolve(FIND.xiph);
  if (!FIND.xiphP) FIND.xiphP = (async () => {
    const r = await fetch('https://dir.xiph.org/yp.xml');
    if (!r.ok) throw new Error('каталог Icecast не відповідає');
    const doc = new DOMParser().parseFromString(await r.text(), 'text/xml');
    const out = [], seen = new Set();
    const typeCodec = t => /mpeg/.test(t) ? 'MP3' : /aacp/.test(t) ? 'AAC+' : /aac/.test(t) ? 'AAC' : /flac/.test(t) ? 'FLAC' : /ogg/.test(t) ? 'OGG' : (t || '').replace(/^.*\//, '').toUpperCase();
    for (const e of doc.getElementsByTagName('entry')) {
      const g = n => (e.getElementsByTagName(n)[0] || {}).textContent || '';
      const url = g('listen_url').trim();
      if (!/^https?:\/\//.test(url) || seen.has(url)) continue;
      seen.add(url);
      out.push({ name: g('server_name').trim() || url, url, codec: typeCodec(g('server_type')), bitrate: parseInt(g('bitrate')) || 0, tags: g('genre').trim() });
    }
    FIND.xiph = out;
    return out;
  })().catch(e => { FIND.xiphP = null; throw e; });
  return FIND.xiphP;
}

const CSS = `
:host { display: block; height: 100%; background: var(--primary-background-color); color: var(--primary-text-color);
  font-family: var(--paper-font-body1_-_font-family, Roboto, sans-serif); font-size: 15px; -webkit-font-smoothing: antialiased; }
* { box-sizing: border-box; }
.top { position: sticky; top: 0; z-index: 5; display: flex; align-items: center; gap: 8px; height: 56px; padding: 0 12px 0 4px;
  background: var(--app-header-background-color, var(--primary-color)); color: var(--app-header-text-color, #fff); }
.top h1 { font-size: 20px; font-weight: 400; margin: 0 0 0 8px; flex: 1; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.now { display: flex; align-items: center; gap: 8px; min-width: 0; font-size: 13px; opacity: .95; }
.now span { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 46vw; }
.wrap { max-width: 980px; margin: 0 auto; padding: 12px 12px 80px; }
.tabs { display: flex; gap: 6px; margin: 4px 0 12px; }
.tab { flex: 0 0 auto; padding: 9px 16px; border-radius: 999px; border: 1px solid var(--divider-color); background: transparent;
  color: var(--primary-text-color); font: inherit; cursor: pointer; }
.tab.on { background: var(--primary-color); border-color: var(--primary-color); color: var(--text-primary-color, #fff); }
.card { background: var(--card-background-color); border-radius: 12px; border: 1px solid var(--divider-color); padding: 12px; margin-bottom: 12px; }
.lead { color: var(--secondary-text-color); margin: 0 0 12px; line-height: 1.45; }
.note { color: var(--secondary-text-color); font-size: 13px; line-height: 1.45; }
.bar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.sp { flex: 1; }
.btn { display: inline-flex; align-items: center; gap: 6px; height: 38px; padding: 0 14px; border-radius: 10px; border: 1px solid var(--divider-color);
  background: var(--card-background-color); color: var(--primary-text-color); font: inherit; cursor: pointer; white-space: nowrap; }
.btn:hover { border-color: var(--primary-color); }
.btn:disabled { opacity: .5; cursor: default; }
.btn.acc { background: var(--primary-color); border-color: var(--primary-color); color: var(--text-primary-color, #fff); }
.btn.bad { color: var(--error-color); }
.btn.ghost { background: transparent; }
.btn.ico { width: 38px; padding: 0; justify-content: center; }
.btn.top-ico { border: 0; background: transparent; color: inherit; }
.btn ha-icon { --mdc-icon-size: 20px; display: inline-flex; }
input[type=search], input[type=text], input[type=url], input[type=number], select { height: 38px; border-radius: 10px; border: 1px solid var(--divider-color);
  background: var(--card-background-color); color: var(--primary-text-color); font: inherit; padding: 0 10px; min-width: 0; }
input:focus, select:focus { outline: 2px solid var(--primary-color); outline-offset: -1px; }
.search { flex: 1 1 220px; display: flex; }
.search input { flex: 1; }
.ffilters { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 8px; margin-top: 10px; }
.ffld { display: flex; flex-direction: column; gap: 3px; }
.ffld small { color: var(--secondary-text-color); font-size: 12px; }
.seg { display: inline-flex; border: 1px solid var(--divider-color); border-radius: 10px; overflow: hidden; }
.seg button { height: 36px; padding: 0 12px; border: 0; background: transparent; color: var(--primary-text-color); font: inherit; cursor: pointer; }
.seg button.on { background: var(--primary-color); color: var(--text-primary-color, #fff); }
label.sw { display: inline-flex; align-items: center; gap: 8px; cursor: pointer; }
label.sw input { width: 18px; height: 18px; accent-color: var(--primary-color); }
.list { display: flex; flex-direction: column; }
.st { display: flex; align-items: center; gap: 10px; padding: 8px 4px; border-bottom: 1px solid var(--divider-color); min-height: 60px; }
.st:last-child { border-bottom: 0; }
.st.on { background: color-mix(in srgb, var(--primary-color) 12%, transparent); border-radius: 10px; }
.st.off .nm { color: var(--secondary-text-color); }
.no { width: 26px; text-align: right; color: var(--secondary-text-color); font-size: 13px; flex: 0 0 auto; }
.logo { width: 40px; height: 40px; border-radius: 9px; flex: 0 0 auto; display: flex; align-items: center; justify-content: center; color: #fff;
  font-weight: 600; font-size: 15px; overflow: hidden; }
.logo img { width: 100%; height: 100%; object-fit: contain; background: #fff; }
.tx { flex: 1; min-width: 0; cursor: pointer; }
.nm { font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.ur { color: var(--secondary-text-color); font-size: 12.5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; margin-top: 2px; }
.pill { display: inline-block; font-size: 11px; font-weight: 500; padding: 1px 7px; border-radius: 999px; margin-left: 6px; vertical-align: 1px;
  background: color-mix(in srgb, var(--primary-color) 18%, transparent); color: var(--primary-text-color); }
.pill.bad { background: color-mix(in srgb, var(--error-color) 22%, transparent); }
.pill.dim { background: color-mix(in srgb, var(--secondary-text-color) 22%, transparent); }
.act { display: flex; gap: 4px; flex: 0 0 auto; }
.none { padding: 22px 8px; text-align: center; color: var(--secondary-text-color); }
.dirty { padding: 10px 12px; border-radius: 10px; margin-bottom: 10px; background: color-mix(in srgb, var(--warning-color, #f4b400) 18%, transparent); }
.modal { position: fixed; inset: 0; z-index: 20; display: flex; align-items: center; justify-content: center; background: rgba(0,0,0,.5); padding: 12px; }
.dlg { width: min(520px, 100%); max-height: 92vh; overflow: auto; background: var(--card-background-color); border-radius: 14px; padding: 16px; }
.dlg h2 { margin: 0 0 12px; font-size: 18px; font-weight: 500; }
.dlg .fld { display: flex; flex-direction: column; gap: 4px; margin-bottom: 10px; }
.dlg .fld small { color: var(--secondary-text-color); font-size: 12px; }
.dlg .foot { display: flex; gap: 8px; justify-content: flex-end; flex-wrap: wrap; margin-top: 14px; }
.toast { position: fixed; left: 50%; bottom: 20px; transform: translateX(-50%); z-index: 30; max-width: min(560px, 92vw); padding: 10px 16px; border-radius: 10px;
  background: #323232; color: #fff; font-size: 14px; box-shadow: 0 4px 14px rgba(0,0,0,.35); }
.toast.bad { background: #8c2f2f; }
@media (max-width: 640px) {
  .act .hide-s { display: none; }
  .st { gap: 8px; }
  .btn { padding: 0 10px; }
  .now span { max-width: 34vw; }
}
`;

class OaRadioPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    this._tab = 'my';
    this._st = [];
    this._max = 150;
    this._filter = '';
    this._busy = false;
    this._sig = '';
    this._audio = new Audio();
    this._audio.preload = 'none';
    this._playBtn = null;
    this._F = { src: 'rb', name: '', country: 'UA', lang: '', tag: '', codec: '', br: 0, order: 'votes', working: true };
    try { Object.assign(this._F, JSON.parse(localStorage.getItem(KEEP) || '{}')); } catch (e) { /* типові умови */ }
    this._found = { items: [], offset: 0, token: 0, raw: 0 };
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) { this._build(); this._load(); }
    if (this._menu) this._menu.hass = hass;
    this._live();
  }
  set narrow(v) { this._narrow = !!v; if (this._menu) this._menu.narrow = this._narrow; }
  set panel(p) { this._panel = p; }
  set route(r) { this._route = r; }

  disconnectedCallback() { try { this._audio.pause(); this._audio.removeAttribute('src'); } catch (e) { /* нічого */ } }

  /* ------------------------------------------------------------ зв'язок з Home Assistant */
  async _svc(service, data) {
    const r = await this._hass.callWS({ type: 'call_service', domain: 'online_assistant', service, service_data: data || {}, return_response: true });
    return (r && r.response) || {};
  }
  _state(id) { const s = this._hass && this._hass.states[id]; return s ? s.state : null; }
  _playingName() { return this._state('switch.panel_ha_radio') === 'on' ? this._state('sensor.panel_ha_radio_stantsiia') : null; }

  async _load() {
    try {
      const v = await this._svc('radio_stations');
      this._st = v.stations || [];
      this._max = v.max || 150;
      this._err = null;
    } catch (e) {
      this._err = 'Список станцій не прочитано: ' + (e.message || e.code || e) + '. Чи запущена інтеграція «Онлайн-помічник» цієї версії?';
    }
    this._draw();
  }

  _toast(text, bad) {
    clearTimeout(this._toastT);
    this._toastEl.textContent = text;
    this._toastEl.className = 'toast' + (bad ? ' bad' : '');
    this._toastEl.hidden = false;
    this._toastT = setTimeout(() => { this._toastEl.hidden = true; }, bad ? 7000 : 3500);
  }

  /*  одна дія над списком: виклик служби, показ відмови її словами, перечитування списку  */
  async _do(service, data, okText) {
    if (this._busy) return null;
    this._busy = true;
    let r = null;
    try {
      r = await this._svc(service, data);
      if (r.ok === false) this._toast(r.why || 'Не вдалося', true);
      else if (okText) this._toast(typeof okText === 'function' ? okText(r) : okText);
    } catch (e) {
      this._toast('Не вдалося: ' + (e.message || e.code || e), true);
    }
    this._busy = false;
    await this._load();
    return r;
  }

  /* ------------------------------------------------------------ каркас */
  _build() {
    const root = this.shadowRoot;
    root.append(h('style', null, CSS));
    this._menu = h('ha-menu-button');
    this._menu.hass = this._hass;
    this._menu.narrow = this._narrow;
    this._nowTxt = h('span');
    this._stopBtn = ibtn('stop', 'Вимкнути радіо на панелі', () => this._hass.callService('script', 'radio_stop', {}), 'top-ico');
    root.append(h('div', { class: 'top' }, this._menu, h('h1', null, 'Радіо на панелі'), h('div', { class: 'now' }, this._nowTxt, this._stopBtn)));
    this._tabsEl = h('div', { class: 'tabs' });
    this._page = h('div');
    root.append(h('div', { class: 'wrap' }, this._tabsEl, this._page));
    this._toastEl = h('div', { class: 'toast', hidden: true });
    root.append(this._toastEl);
    this._modalHost = h('div');
    root.append(this._modalHost);
  }

  _live() {
    if (!this._nowTxt) return;
    const radio = this._state('sensor.panel_ha_radio');
    const on = this._state('switch.panel_ha_radio') === 'on';
    const panelOk = radio !== null && radio !== 'unavailable' && radio !== 'unknown';
    this._nowTxt.textContent = !panelOk ? 'панель не на зв\'язку' : radio;
    this._stopBtn.hidden = !on;
    const sig = (this._playingName() || '') + '|' + on;
    if (sig !== this._sig) { this._sig = sig; if (this._tab === 'my') this._markPlaying(); }
  }

  _draw() {
    this._tabsEl.textContent = '';
    const tabs = [['my', `Мої станції (${this._st.length})`], ['find', 'Каталог']];
    for (const [id, text] of tabs) this._tabsEl.append(h('button', { type: 'button', class: 'tab' + (this._tab === id ? ' on' : ''), onclick: () => { if (this._tab !== id) { this._tab = id; this._stopListen(); this._draw(); } } }, text));
    this._page.textContent = '';
    if (this._err) { this._page.append(h('div', { class: 'card none' }, this._err)); return; }
    if (this._tab === 'my') this._drawMy(); else this._drawFind();
  }

  /* ------------------------------------------------------------ мої станції */
  _drawMy() {
    const q = h('input', { type: 'search', placeholder: 'Пошук за назвою чи адресою', 'aria-label': 'Пошук у списку', value: this._filter });
    q.addEventListener('input', () => { this._filter = q.value; this._drawRows(); });
    const file = h('input', { type: 'file', accept: '.csv,.txt,text/plain,text/csv', hidden: true });
    file.addEventListener('change', async () => {
      const f = file.files && file.files[0];
      if (!f) return;
      const text = await f.text();
      file.value = '';
      await this._do('radio_stations_set', { csv: text }, r => {
        const a = (r.added || []).length, s = (r.skipped || []).length;
        return a ? `Додано ${a} ${plural(a, 'станцію', 'станції', 'станцій')}` + (s ? `, пропущено ${s} (уже є або без адреси)` : '') : `Нових станцій немає (пропущено ${s})`;
      });
    });
    this._rowsEl = h('div', { class: 'list' });
    this._page.append(
      h('p', { class: 'lead' }, 'Станції, які грає панель: їх видно в меню «Радіо» на самій панелі й чути за назвою голосом. Зміни одразу йдуть на панель. Нові шукайте на вкладці «Каталог» або додайте за адресою.'),
      h('div', { class: 'card' },
        h('div', { class: 'bar' }, h('div', { class: 'search' }, q),
          btn('Додати за адресою', 'plus', () => this._dlgAdd(), 'acc'),
          btn('Імпорт', 'upload', () => file.click(), 'ghost'),
          btn('Експорт', 'download', () => this._export(), 'ghost'),
          btn('Перевірити всі', 'stethoscope', () => this._checkAll(), 'ghost'), file),
        h('p', { class: 'note', style: { margin: '8px 0 0' } }, `У списку ${this._st.length} з ${this._max}. Імпорт і експорт — файл playlist.csv, як у радіо: рядок «назва, табуляція, адреса».`)),
      h('div', { class: 'card', style: { padding: '4px 8px' } }, this._rowsEl));
    this._drawRows();
  }

  _drawRows() {
    const el = this._rowsEl;
    if (!el) return;
    el.textContent = '';
    const f = this._filter.trim().toLowerCase();
    const playing = this._playingName();
    let shown = 0, n = 0;
    this._st.forEach((s, i) => {
      if (!s.hidden) n++;
      if (f && !(s.name.toLowerCase().includes(f) || s.url.toLowerCase().includes(f))) return;
      shown++;
      const isOn = playing && playing === s.name;
      const fmt = [s.codec ? String(s.codec).toUpperCase() : '', s.rate ? (s.rate / 1000).toLocaleString('uk', { maximumFractionDigits: 1 }) + ' кГц' : '', s.kbps ? s.kbps + ' кбіт/с' : ''].filter(Boolean).join(' · ');
      const logo = this._logo(s.name, s.favicon);
      const row = h('div', { class: 'st' + (isOn ? ' on' : '') + (s.hidden ? ' off' : ''), 'data-name': s.name },
        h('span', { class: 'no' }, s.hidden ? '—' : String(n)), logo,
        h('div', { class: 'tx', title: s.url, onclick: () => this._playOnPanel(s) },
          h('div', { class: 'nm' }, s.name,
            s.via === 'ha' ? h('span', { class: 'pill', title: 'Панель сама грає лише MP3; цей потік для неї перекодовує Home Assistant' }, 'через HA') : null,
            s.hidden ? h('span', { class: 'pill dim' }, 'прихована') : null,
            s.ok === false ? h('span', { class: 'pill bad', title: s.note || '' }, 'не відповіла') : null),
          h('div', { class: 'ur' }, [hostOf(s.url), fmt].filter(Boolean).join(' · '))),
        h('div', { class: 'act' },
          ibtn(isOn ? 'stop' : 'play', isOn ? 'Вимкнути радіо на панелі' : 'Грати на панелі', () => isOn ? this._hass.callService('script', 'radio_stop', {}) : this._playOnPanel(s), isOn ? 'acc' : 'ghost'),
          ibtn('arrow-up', 'Вище', () => this._do('radio_station_move', { name: s.name, step: -1 }), 'ghost hide-s'),
          ibtn('arrow-down', 'Нижче', () => this._do('radio_station_move', { name: s.name, step: 1 }), 'ghost hide-s'),
          ibtn('pencil', 'Змінити', () => this._dlgEdit(s), 'ghost'),
          ibtn('delete-outline', 'Прибрати зі списку', () => this._dlgRemove(s), 'ghost bad')));
      el.append(row);
    });
    if (!shown) el.append(h('div', { class: 'none' }, this._st.length ? 'Нічого не знайдено' : 'Список порожній — додайте станції з каталогу'));
  }

  _markPlaying() {
    if (!this._rowsEl) return;
    this._drawRows();
  }

  _logo(name, favicon) {
    const el = h('div', { class: 'logo', style: { background: PAL[hash(name) % PAL.length] } });
    if (favicon && /^https:/.test(favicon)) {
      const im = h('img', { src: favicon, alt: '', loading: 'lazy', referrerPolicy: 'no-referrer' });
      im.onerror = () => { im.remove(); el.textContent = initials(name); };
      el.append(im);
    } else el.textContent = initials(name);
    return el;
  }

  async _playOnPanel(s) {
    const st = this._state('sensor.panel_ha_radio');
    if (st === null || st === 'unavailable') { this._toast('Панель не на зв\'язку з Home Assistant', true); return; }
    try {
      await this._hass.callService('script', 'radio_play', { station: s.name });
      this._toast(`«${s.name}» — на панель`);
    } catch (e) { this._toast('Не вдалося: ' + (e.message || e), true); }
  }

  _export() {
    const text = this._st.map(s => `${s.name}\t${s.url}\t0\n`).join('');
    const a = h('a', { href: URL.createObjectURL(new Blob([text], { type: 'text/csv;charset=utf-8' })), download: 'playlist.csv' });
    this.shadowRoot.append(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 2000);
    this._toast(`Файл playlist.csv: ${this._st.length} ${plural(this._st.length, 'станція', 'станції', 'станцій')}`);
  }

  async _checkAll() {
    this._toast('Перевіряю всі станції — це хвилина-дві…');
    const r = await this._do('radio_check_all', {});
    if (r && r.ok) {
      const bad = r.failed || [];
      this._toast(bad.length ? `Перевірено ${r.checked}; не відповіли ${bad.length}: ${bad.slice(0, 4).map(x => x.name).join(', ')}${bad.length > 4 ? '…' : ''}` : `Перевірено ${r.checked} — відповідають усі`, bad.length > 0);
    }
  }

  /* ------------------------------------------------------------ вікна */
  _modal(title, body, foot) {
    const close = () => { this._modalHost.textContent = ''; };
    const dlg = h('div', { class: 'dlg', onclick: e => e.stopPropagation() }, h('h2', null, title), body, h('div', { class: 'foot' }, foot(close)));
    this._modalHost.textContent = '';
    this._modalHost.append(h('div', { class: 'modal', onclick: close }, dlg));
    return close;
  }

  _probeText(p) {
    if (!p) return '';
    if (!p.ok) return 'Не відповіла як звук: ' + (p.why || p.note || 'причина невідома');
    const fmt = [String(p.codec || '').toUpperCase(), p.rate ? (p.rate / 1000) + ' кГц' : '', p.channels ? (p.channels === 1 ? 'моно' : 'стерео') : '', p.kbps ? p.kbps + ' кбіт/с' : ''].filter(Boolean).join(', ');
    return `Відповідає: ${fmt || 'звук'}. ` + (p.via === 'direct' ? 'Панель гратиме сама.' : 'Панель гратиме через Home Assistant (перекодування).') + (p.note ? ' ' + p.note : '');
  }

  _dlgAdd(preset) {
    const url = h('input', { type: 'url', placeholder: 'http://…', value: (preset && preset.url) || '' });
    const name = h('input', { type: 'text', placeholder: 'як показувати на панелі', maxLength: 48, value: (preset && preset.name) || '' });
    const out = h('p', { class: 'note', style: { margin: 0 } });
    let last = null;
    const check = async () => {
      if (!url.value.trim()) { out.textContent = 'Вкажіть адресу потоку'; return null; }
      out.textContent = 'Перевіряю…';
      try {
        last = await this._svc('radio_probe', { url: url.value.trim() });
        out.textContent = this._probeText(last);
        if (last.ok && !name.value.trim() && last.icy_name) name.value = last.icy_name.slice(0, 48);
      } catch (e) { out.textContent = 'Не вдалося перевірити: ' + (e.message || e); last = null; }
      return last;
    };
    const add = async (close, force) => {
      if (!url.value.trim()) { out.textContent = 'Вкажіть адресу потоку'; return; }
      if (!name.value.trim()) { const p = await check(); if (!name.value.trim()) name.value = (p && p.icy_name) || hostOf(url.value); }
      out.textContent = 'Додаю…';
      let r;
      try { r = await this._svc('radio_station_add', { name: name.value.trim(), url: url.value.trim(), force: !!force }); }
      catch (e) { out.textContent = 'Не вдалося: ' + (e.message || e); return; }
      if (r.ok) { close(); this._toast(`«${r.station.name}» — у списку й на панелі`); await this._load(); return; }
      out.textContent = r.why || 'Не вдалося';
      if (r.code === 'no_answer') forceBtn.hidden = false;
    };
    let forceBtn;
    this._modal('Додати станцію за адресою', h('div', null,
      h('label', { class: 'fld' }, h('small', null, 'Адреса потоку (або плейлиста .pls / .m3u)'), url),
      h('label', { class: 'fld' }, h('small', null, 'Назва (порожньо — візьму ту, що каже сама станція)'), name), out),
      close => [btn('Скасувати', null, close, 'ghost'), btn('Перевірити', 'stethoscope', check, 'ghost'),
        (forceBtn = h('span', { hidden: true }, btn('Додати все одно', null, () => add(close, true), 'bad'))), btn('Додати', 'plus', () => add(close, false), 'acc')]);
    url.focus();
  }

  _dlgEdit(s) {
    const name = h('input', { type: 'text', maxLength: 48, value: s.name });
    const url = h('input', { type: 'url', value: s.url });
    const al = h('input', { type: 'text', placeholder: 'рокс, рок радіо', value: (s.aliases || []).join(', ') });
    const via = h('select', null, [['auto', 'Авто (за перевіркою)'], ['direct', 'Панель грає сама (MP3)'], ['ha', 'Через Home Assistant']].map(([v, t]) => h('option', { value: v }, t)));
    via.value = s.via_lock ? s.via : 'auto';
    const hid = h('input', { type: 'checkbox', checked: !!s.hidden });
    /*  місце в списку — числом: на телефоні стрілок «вище/нижче» в рядку немає, а з кінця на початок ними — 60 натисків  */
    const at = this._st.findIndex(x => x.name === s.name);
    const pos = h('input', { type: 'number', min: 1, max: this._st.length, step: 1, value: String(at + 1), inputMode: 'numeric' });
    const out = h('p', { class: 'note', style: { margin: 0 } }, s.checked ? `Остання перевірка ${s.checked}: ` + this._probeText({ ok: s.ok !== false, codec: s.codec, rate: s.rate, channels: s.channels, kbps: s.kbps, via: s.via, note: s.ok === false ? s.note : '' }) : '');
    const save = async (close, check) => {
      out.textContent = check ? 'Перевіряю…' : 'Зберігаю…';
      let r;
      try { r = await this._svc('radio_station_update', { name: s.name, new_name: name.value.trim(), url: url.value.trim(), aliases: al.value, via: via.value, hidden: hid.checked, check: !!check }); }
      catch (e) { out.textContent = 'Не вдалося: ' + (e.message || e); return; }
      if (!r.ok) { out.textContent = r.why || 'Не вдалося'; return; }
      const want = Math.max(1, Math.min(this._st.length, parseInt(pos.value, 10) || (at + 1)));
      if (want !== at + 1) {
        try { await this._svc('radio_station_move', { name: r.station.name, to: want - 1 }); } catch (e) { /* місце лишилось — список перечитається нижче */ }
      }
      await this._load();
      if (check) { s = r.station; out.textContent = this._probeText(r.probe); return; }
      close();
      this._toast(`«${r.station.name}» — збережено`);
    };
    this._modal('Станція', h('div', null,
      h('label', { class: 'fld' }, h('small', null, 'Назва (її показує панель)'), name),
      h('label', { class: 'fld' }, h('small', null, 'Адреса потоку'), url),
      h('label', { class: 'fld' }, h('small', null, 'Як ще називати голосом (через кому)'), al),
      h('label', { class: 'fld' }, h('small', null, 'Як панель грає'), via),
      h('label', { class: 'fld' }, h('small', null, `Місце в списку (1…${this._st.length})`), pos),
      h('label', { class: 'sw', style: { marginBottom: '10px' } }, hid, h('span', null, 'Не показувати на панелі (лишити в списку)')), out),
      close => [btn('Скасувати', null, close, 'ghost'), btn('Зберегти й перевірити', 'stethoscope', () => save(close, true), 'ghost'), btn('Зберегти', 'check', () => save(close, false), 'acc')]);
  }

  _dlgRemove(s) {
    this._modal('Прибрати станцію?', h('p', { class: 'lead', style: { margin: 0 } }, `«${s.name}» зникне зі списку й з панелі. Повернути можна з каталогу або за адресою: ${s.url}`),
      close => [btn('Лишити', null, close, 'ghost'), btn('Прибрати', 'delete-outline', async () => { close(); await this._do('radio_station_remove', { name: s.name }, `«${s.name}» прибрано`); }, 'bad')]);
  }

  /* ------------------------------------------------------------ каталог */
  _stopListen() {
    try { this._audio.pause(); this._audio.removeAttribute('src'); } catch (e) { /* нічого */ }
    if (this._playBtn) { this._playBtn.replaceChildren(ic('headphones')); this._playBtn = null; }
  }

  _drawFind() {
    const F = this._F, keep = () => { try { localStorage.setItem(KEEP, JSON.stringify(F)); } catch (e) { /* без пам'яті */ } };
    const q = h('input', { type: 'search', placeholder: 'Назва станції — «Промінь», «jazz», «Hit FM»', 'aria-label': 'Назва станції', value: F.name });
    const country = h('select', { 'aria-label': 'Країна' }, h('option', { value: '' }, 'Усі країни'));
    const lang = h('select', { 'aria-label': 'Мова' }, h('option', { value: '' }, 'Усі мови'));
    const tagList = h('datalist', { id: 'oatags' });
    const tag = h('input', { type: 'search', placeholder: 'наприклад: news, rock, christian', 'aria-label': 'Жанр', value: F.tag });
    tag.setAttribute('list', 'oatags');
    const codec = h('select', { 'aria-label': 'Формат' }, [['', 'Будь-який'], ['MP3', 'MP3 — панель грає сама'], ['AAC', 'AAC'], ['AAC+', 'AAC+'], ['FLAC', 'FLAC'], ['OGG', 'OGG']].map(([v, t]) => h('option', { value: v }, t)));
    const br = h('select', { 'aria-label': 'Якість' }, [[0, 'Будь-яка'], [64, 'від 64 кбіт/с'], [128, 'від 128 кбіт/с'], [192, 'від 192 кбіт/с'], [320, '320 кбіт/с']].map(([v, t]) => h('option', { value: v }, t)));
    const order = h('select', { 'aria-label': 'Порядок' });
    const orders = {
      rb: [['votes', 'Найпопулярніші'], ['clickcount', 'Найчастіше слухають'], ['name', 'За назвою'], ['bitrate', 'Найкраща якість'], ['lastchangetime', 'Нові й оновлені']],
      xiph: [['name', 'За назвою'], ['bitrate', 'Найкраща якість']] };
    codec.value = F.codec; br.value = String(F.br);
    const segRb = h('button', { type: 'button' }, 'radio-browser.info'), segX = h('button', { type: 'button' }, 'Icecast (dir.xiph.org)');
    const work = h('input', { type: 'checkbox', checked: !!F.working });
    const workLbl = h('label', { class: 'sw' }, work, h('span', null, 'Лише робочі (перевірені каталогом)'));
    const srcNote = h('p', { class: 'note', style: { margin: '8px 0 0' } });
    const info = h('span', { class: 'note' });
    const list = h('div', { class: 'list' }, h('div', { class: 'none' }, 'Готую каталог…'));
    const more = h('div');
    const fld = (label, el) => h('label', { class: 'ffld' }, h('small', null, label), el);
    const cc = fld('Країна', country), ll = fld('Мова', lang);
    const found = this._found;

    const srcUi = () => {
      const rb = F.src === 'rb';
      segRb.className = rb ? 'on' : ''; segX.className = rb ? '' : 'on';
      cc.hidden = !rb; ll.hidden = !rb; workLbl.hidden = !rb;
      order.textContent = '';
      for (const [v, t] of orders[F.src]) order.append(h('option', { value: v }, t));
      if (!orders[F.src].some(o => o[0] === F.order)) F.order = orders[F.src][0][0];
      order.value = F.order;
      srcNote.textContent = rb
        ? 'radio-browser.info — відкритий каталог, понад 50 000 станцій з усього світу; дані — суспільне надбання.'
        : 'Icecast (dir.xiph.org) — сервери Icecast, що самі записались у каталог: назва, жанр, формат. Країни й мови там немає. Перший пошук вантажить каталог (близько 9 МБ).';
    };

    const have = () => ({ urls: new Set(this._st.map(s => s.url)), names: new Set(this._st.map(s => s.name.toLowerCase())) });

    const rowEl = it => {
      const add = h('button', { type: 'button', class: 'btn acc' });
      const setAdded = hv => {
        const on = hv.urls.has(it.url);
        add.disabled = on;
        add.className = 'btn ' + (on ? 'ghost' : 'acc');
        add.replaceChildren(ic(on ? 'check' : 'plus'), h('span', null, on ? 'У списку' : 'Додати'));
      };
      add.addEventListener('click', async () => {
        if (add.disabled) return;
        add.disabled = true;
        add.replaceChildren(ic('timer-sand'), h('span', null, 'Перевіряю…'));
        const data = { name: it.name.slice(0, 48), url: it.url, favicon: it.favicon || null, homepage: it.homepage || null, country: it.country || null, tags: it.tags || null };
        let r;
        try { r = await this._svc('radio_station_add', data); } catch (e) { r = { ok: false, why: 'Не вдалося: ' + (e.message || e) }; }
        if (!r.ok && r.code === 'dup_name') {          /* у каталозі багато однакових назв — додаємо з вузлом у назві */
          const alt = (it.name.slice(0, 30) + ' · ' + hostOf(it.url)).slice(0, 48);
          try { r = await this._svc('radio_station_add', Object.assign({}, data, { name: alt })); } catch (e) { r = { ok: false, why: 'Не вдалося: ' + (e.message || e) }; }
        }
        if (!r.ok && r.code === 'no_answer') {
          this._modal('Станція не відповіла', h('p', { class: 'lead', style: { margin: 0 } }, `«${it.name}»: ${(r.probe && r.probe.note) || 'не відповіла як звук'}. Каталоги ведуть слухачі — адреса могла застаріти. Додати все одно?`),
            close => [btn('Не додавати', null, close, 'ghost'), btn('Додати все одно', null, async () => {
              close();
              const r2 = await this._do('radio_station_add', Object.assign({}, data, { force: true }), x => `«${x.station.name}» — у списку (не відповіла під час перевірки)`);
              if (r2) setAdded(have());
            }, 'bad')]);
        } else if (!r.ok) this._toast(r.why || 'Не вдалося', true);
        else this._toast(`«${r.station.name}» — у списку й на панелі` + (r.station.via === 'ha' ? ' (гратиме через Home Assistant)' : ''));
        const v = await this._svc('radio_stations').catch(() => null);
        if (v) { this._st = v.stations || []; this._tabsEl.firstChild.textContent = `Мої станції (${this._st.length})`; }
        setAdded(have());
      });
      const pl = ibtn('headphones', 'Послухати тут, у браузері', () => {
        if (this._playBtn === pl) { this._stopListen(); return; }
        this._stopListen();
        this._audio.src = it.url;
        this._audio.play().catch(() => {
          if (this._playBtn === pl) this._stopListen();
          this._toast(location.protocol === 'https:' && it.url.startsWith('http:')
            ? 'Браузер не відкриває цей потік: сторінка HA — https, станція — http. Спробуйте «На панель».'
            : 'Цей потік тут не відкрився — на панелі він усе одно може грати. Спробуйте «На панель».', true);
        });
        pl.replaceChildren(ic('pause')); this._playBtn = pl;
        if (it.uuid) rbGet('url/' + it.uuid).catch(() => {});        /* каталог рахує прослуховування */
      }, 'ghost');
      const onPanel = ibtn('cast-audio', 'Зіграти на панелі (не додаючи)', async () => {
        const st = this._state('sensor.panel_ha_radio');
        if (st === null || st === 'unavailable') { this._toast('Панель не на зв\'язку з Home Assistant', true); return; }
        try {
          await this._hass.callService('script', 'radio_play', { url: it.url, station: it.name.slice(0, 48), via: isMp3(it.codec) ? '' : 'ha' });
          this._toast(`«${it.name}» — на панель` + (isMp3(it.codec) ? '' : ' через Home Assistant'));
        } catch (e) { this._toast('Не вдалося: ' + (e.message || e), true); }
      }, 'ghost');
      const meta = [it.country, it.lang, (it.tags || '').split(',').map(x => x.trim()).filter(Boolean).slice(0, 3).join(', '),
        [it.codec, it.bitrate ? it.bitrate + ' кбіт/с' : ''].filter(Boolean).join(' ')].filter(Boolean).join(' · ');
      const el = h('div', { class: 'st' }, this._logo(it.name, it.favicon),
        h('div', { class: 'tx', title: it.url, onclick: () => pl.click() },
          h('div', { class: 'nm' }, it.name, it.codec && !isMp3(it.codec) ? h('span', { class: 'pill', title: 'Панель сама грає лише MP3; цей потік для неї перекодує Home Assistant' }, 'через HA') : null),
          h('div', { class: 'ur' }, meta || it.url)),
        h('div', { class: 'act' },
          it.homepage && /^https?:/.test(it.homepage) ? h('a', { class: 'btn ico ghost hide-s', href: it.homepage, target: '_blank', rel: 'noopener noreferrer', title: 'Сайт станції' }, ic('web')) : null,
          pl, onPanel, add));
      setAdded(have());
      return el;
    };

    const fetchRb = async off => {
      const p = { limit: 60, offset: off, order: F.order, reverse: F.order === 'name' ? 'false' : 'true', hidebroken: F.working ? 'true' : 'false' };
      if (F.name) p.name = F.name;
      if (F.country) p.countrycode = F.country;
      if (F.lang) { p.language = F.lang; p.languageExact = 'true'; }
      if (F.tag) p.tag = F.tag;
      if (F.codec) { p.codec = F.codec; p.codecExact = 'true'; }
      if (F.br) p.bitrateMin = F.br;
      const got = await rbGet('stations/search', p);
      return { raw: got.length, rows: got.map(x => ({ uuid: x.stationuuid, name: (x.name || '').trim(), url: (x.url_resolved || x.url || '').trim(), favicon: x.favicon, homepage: x.homepage,
        country: x.countrycode ? countryName(x.countrycode, x.country) : x.country,
        lang: (x.language || '').split(',').map(l => l.trim()).filter(Boolean).slice(0, 2).map(l => (FIND.langMap && FIND.langMap.get(l)) || capital(l)).join(' / '),
        tags: x.tags, codec: x.codec, bitrate: x.bitrate })) };
    };
    const fetchXiph = async off => {
      const all = await xiphLoad();
      const n = F.name.toLowerCase(), g = F.tag.toLowerCase();
      let r = all.filter(x => (!n || x.name.toLowerCase().includes(n)) && (!g || x.tags.toLowerCase().includes(g)) && (!F.codec || x.codec === F.codec) && (!F.br || x.bitrate >= F.br));
      r = F.order === 'bitrate' ? r.sort((a, b) => b.bitrate - a.bitrate) : r.sort((a, b) => a.name.localeCompare(b.name, 'uk'));
      FIND.xiphTotal = r.length;
      return { raw: Math.max(0, Math.min(60, r.length - off)), rows: r.slice(off, off + 60) };
    };

    const run = async append => {
      F.name = q.value.trim(); F.tag = tag.value.trim(); F.country = country.value; F.lang = lang.value;
      F.codec = codec.value; F.br = +br.value; F.order = order.value; F.working = work.checked; keep();
      const my = ++found.token;
      if (!append) {
        found.offset = 0; found.items = [];
        this._stopListen();
        list.textContent = ''; more.textContent = '';
        list.append(h('div', { class: 'none' }, F.src === 'xiph' && !FIND.xiph ? 'Вантажу каталог Icecast (близько 9 МБ)…' : 'Шукаю…'));
        info.textContent = '';
      }
      let res;
      try { res = await (F.src === 'rb' ? fetchRb(found.offset) : fetchXiph(found.offset)); }
      catch (e) { if (my !== found.token) return; list.textContent = ''; list.append(h('div', { class: 'none' }, 'Не вдалося: ' + e.message)); return; }
      if (my !== found.token || !list.isConnected) return;
      if (!append) list.textContent = '';
      found.offset += 60;
      const seen = new Set(found.items.map(x => x.url));
      const fresh = res.rows.filter(x => /^https?:\/\//.test(x.url) && new Blob([x.url]).size <= 300 && x.name && !seen.has(x.url));
      found.items.push(...fresh);
      fresh.forEach(it => list.append(rowEl(it)));
      const shown = found.items.length;
      info.textContent = F.src === 'xiph' ? `Знайдено ${FIND.xiphTotal}` : shown ? `Показано ${shown}` : '';
      if (!shown) list.append(h('div', { class: 'none' }, 'Нічого не знайдено. Спробуйте коротшу назву або приберіть частину умов.'));
      more.textContent = '';
      if (res.raw >= 60) more.append(h('div', { class: 'none' }, btn('Показати ще', 'chevron-down', () => { more.textContent = ''; run(true); })));
    };

    segRb.addEventListener('click', () => { if (F.src !== 'rb') { F.src = 'rb'; keep(); srcUi(); run(); } });
    segX.addEventListener('click', () => { if (F.src !== 'xiph') { F.src = 'xiph'; keep(); srcUi(); run(); } });
    q.addEventListener('keydown', e => { if (e.key === 'Enter') run(); });
    tag.addEventListener('keydown', e => { if (e.key === 'Enter') run(); });
    for (const s of [country, lang, codec, br, order, work]) s.addEventListener('change', () => run());

    this._page.append(
      h('p', { class: 'lead' }, 'Пошук радіостанцій у вільних каталогах — за назвою, країною, мовою, жанром і якістю. Послухайте тут або одразу на панелі й додайте у свій список: станція з\'явиться в меню «Радіо» на панелі.'),
      h('div', { class: 'card' },
        h('div', { class: 'bar' }, h('div', { class: 'seg' }, segRb, segX)),
        h('div', { class: 'bar', style: { marginTop: '10px' } }, h('div', { class: 'search' }, q), btn('Шукати', 'magnify', () => run(), 'acc')),
        h('div', { class: 'ffilters' }, cc, ll, fld('Жанр', tag), fld('Формат', codec), fld('Якість', br), fld('Порядок', order)),
        h('div', { class: 'bar', style: { marginTop: '10px' } }, workLbl, h('span', { class: 'sp' }), info),
        srcNote, tagList),
      h('div', { class: 'card', style: { padding: '4px 8px' } }, list), more,
      h('p', { class: 'note' }, 'Каталоги ведуть слухачі й власники станцій: адреса може змінитись чи перестати працювати — тому перед додаванням станція перевіряється. Панель сама грає MP3; решту (AAC, OGG, FLAC, HLS) для неї перекодовує Home Assistant — такі станції грають, лише коли панель бачить HA. «Послухати» грає на цьому пристрої, «На панель» — на панелі.'));

    srcUi();
    (async () => {
      try {
        await findLists();
        const ua = FIND.countries.find(c => c.code === 'UA');
        if (ua) country.append(h('option', { value: 'UA' }, `${ua.name} (${ua.n})`), h('option', { disabled: true }, '──────────'));
        FIND.countries.forEach(c => country.append(h('option', { value: c.code }, `${c.name} (${c.n})`)));
        const uk = FIND.languages.find(l => l.key === 'ukrainian');
        if (uk) lang.append(h('option', { value: uk.key }, `${uk.name} (${uk.n})`), h('option', { disabled: true }, '──────────'));
        FIND.languages.forEach(l => lang.append(h('option', { value: l.key }, `${l.name} (${l.n})`)));
        FIND.tags.forEach(t => tagList.append(h('option', { value: t })));
      } catch (e) { if (F.src === 'rb') { list.textContent = ''; list.append(h('div', { class: 'none' }, 'Не вдалося: ' + e.message)); } }
      country.value = F.country; lang.value = F.lang;
      if (list.isConnected) run();
    })();
  }
}

if (!customElements.get('oa-radio-panel')) customElements.define('oa-radio-panel', OaRadioPanel);
