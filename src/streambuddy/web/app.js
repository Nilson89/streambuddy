// StreamBuddy Oberfläche
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
let E = null;            // Einstellungen
let letzteAntwort = 0;

async function api(pfad, daten) {
  const r = await fetch(pfad, daten === undefined ? {} : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(daten) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.fehler || j.detail || r.statusText);
  return j;
}

function meldung(text, fehler = false) {
  const d = document.createElement('div');
  d.className = 'meldung' + (fehler ? ' fehler' : '');
  d.textContent = text;
  document.body.appendChild(d);
  setTimeout(() => d.remove(), fehler ? 8000 : 3500);
}
const sicher = f => async (...a) => { try { await f(...a); } catch (e) { meldung(e.message, true); } };
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

// ------------------------------------------------------------ Tabs
$$('nav button').forEach(b => b.onclick = () => {
  $$('nav button').forEach(x => x.classList.toggle('aktiv', x === b));
  $$('.tab').forEach(t => t.classList.toggle('aktiv', t.id === 'tab-' + b.dataset.tab));
  if (b.dataset.tab === 'shorts') sitzungenLaden();
  if (b.dataset.tab === 'cutter') layoutZeichnen();
});

// ------------------------------------------------------------ Einstellungen (alle Felder mit data-k)
const pfadHolen = (o, k) => k.split('.').reduce((a, x) => a?.[x], o);
function pfadSetzen(o, k, v) { const t = k.split('.'); const l = t.pop(); t.reduce((a, x) => a[x], o)[l] = v; }

function formularFuellen() {
  $$('[data-k]').forEach(el => {
    const v = pfadHolen(E, el.dataset.k);
    if (el.type === 'checkbox') el.checked = !!v;
    else if (el.hasAttribute('data-liste')) el.value = (v || []).join(', ');
    else if (el.tagName === 'SELECT' && v !== undefined && ![...el.options].some(o => o.value == v)) {
      const o = document.createElement('option'); o.value = v; o.textContent = v; el.appendChild(o); el.value = v;
    } else el.value = v ?? '';
  });
}
let speicherTimer = null;
$$('[data-k]').forEach(el => el.addEventListener(el.type === 'range' || el.tagName === 'TEXTAREA' || el.type === 'text' || el.tagName === 'INPUT' ? 'input' : 'change', () => {
  let v = el.type === 'checkbox' ? el.checked : el.value;
  if (el.hasAttribute('data-liste')) v = v.split(',').map(x => x.trim()).filter(Boolean);
  if (el.hasAttribute('data-zahl')) v = Number(v);
  pfadSetzen(E, el.dataset.k, v);
  if (el.dataset.k.startsWith('cutter.stil') || el.dataset.k === 'cutter.layout') layoutZeichnen();
  clearTimeout(speicherTimer);
  speicherTimer = setTimeout(sicher(async () => { E = await api('/api/einstellungen', E); }), 600);
}));

async function einstellungenLaden() {
  E = await api('/api/einstellungen');
  const stimmen = await api('/api/stimmen');
  $('#stimme-wahl').innerHTML = stimmen.map(s => `<option value="${s.id}">${esc(s.name)}${s.da ? '' : ' (wird geladen)'}</option>`).join('');
  await mikrofoneLaden();
  layoutListe();
  formularFuellen();
  $('#overlay-url').value = location.origin + '/overlay';
}

async function mikrofoneLaden() {
  const m = await api('/api/mikrofone');
  $('#mikro-wahl').innerHTML = '<option value="">– kein Mikrofon –</option>'
    + '<option value="netzwerk">Netzwerk: OBS auf einem anderen PC sendet den Ton</option>'
    + m.map(x => `<option>${esc(x)}</option>`).join('');
  if (E) $('#mikro-wahl').value = E.cohost.mikrofon;
  netzHinweis();
}
function netzHinweis() {
  const an = $('#mikro-wahl').value === 'netzwerk';
  $('#netz-hinweis').hidden = !an;
  const h = /^(localhost|127\.|\[::1\])/.test(location.hostname) ? '<IP dieses PCs>' : location.hostname;
  if (an) $('#netz-server').textContent = 'rtmp://' + h + '/live';
}
$('#mikro-wahl').addEventListener('change', netzHinweis);
$('#mikro-neu').onclick = sicher(mikrofoneLaden);
$('#overlay-kopieren').onclick = async () => {
  const feld = $('#overlay-url');
  // Über das Netzwerk (http://IP:7870) gibt es navigator.clipboard nicht, dann der alte Weg
  try { await navigator.clipboard.writeText(feld.value); }
  catch { feld.select(); document.execCommand('copy'); }
  meldung('Overlay-Link kopiert');
};
$('#probe').onclick = sicher(async () => {
  $('#probe').disabled = true; $('#probe').textContent = 'Spricht …';
  try {
    const r = await api('/api/stimmen/probe', { stimme: E.cohost.stimme, name: E.cohost.name, tempo: E.cohost.tempo });
    const a = $('#probe-ton'); a.hidden = false; a.src = r.url; a.play();
  } finally { $('#probe').disabled = false; $('#probe').textContent = 'Probehören'; }
});

// ------------------------------------------------------------ Status, Live-Feeds, Jobs
async function statusHolen() {
  let s;
  try { s = await api('/api/status'); } catch { return; }
  const g = s.gpu;
  if (g.name) $('#gpu-name').textContent = g.name;
  if (g.belegt_gb != null) {
    $('#gpu-mem').style.width = Math.min(100, g.belegt_gb / (g.gesamt_gb || 32) * 100) + '%';
    $('#gpu-mem-txt').textContent = `${g.belegt_gb} / ${g.gesamt_gb ?? '?'} GB`;
    $('#gpu-load-txt').textContent = `${g.auslastung ?? '–'} %`;
  }
  const llm = s.llm.zustand;
  $('#st-llm').className = 'punkt ' + (llm === 'bereit' ? 'gruen' : llm === 'startet' ? 'gelb' : 'rot');
  $('#st-llm-txt').textContent = { bereit: `Gemma bereit (${s.llm.backend})`, startet: 'Gemma lädt …', aus: 'Gemma aus', fehlt: 'Gemma fehlt', fehler: 'Gemma: Fehler' }[llm] || llm;
  if (s.llm.fehler) $('#st-llm-txt').title = s.llm.fehler;
  $('#st-enc').className = 'punkt ' + (s.encoder ? 'gruen' : 'gelb');
  $('#st-enc-txt').textContent = s.encoder ? `Encoder ${s.encoder}` : 'Encoder wird geprüft …';
  const z = s.sitzung;
  $('#stream-aus').hidden = !!z; $('#stream-an').hidden = !z;
  $('#st-cohost').className = 'punkt ' + (z ? 'gruen' : '');
  $('#st-cohost-txt').textContent = z ? 'Co-Host hört mit' : 'Co-Host wartet auf den Stream';
  const ab = s.abgebrochen;
  $('#fortsetzen-zeile').hidden = !ab;
  if (ab) $('#fortsetzen-txt').textContent = `Abgebrochenen Stream${ab.titel ? ' „' + ab.titel + '“' : ''} fortsetzen (Streamzeit ${ab.streamzeit})`;
  if (z) {
    $('#fortgesetzt').hidden = !z.fortgesetzt;
    $('#streamzeit').textContent = z.streamzeit;
    $('#stream-fehler').textContent = z.fehler || '';
    feed('#feed-transkript', z.transkript.map(e => `<div class="z"><small>${e.t ? zeit(e.t) : ''}</small>${esc(e.text)}</div>`));
    feed('#feed-chat', z.chat.map(e => `<div class="z"><b>${esc(e.user)}</b> ${esc(e.msg)}</div>`));
    feed('#feed-antworten', z.antworten.map(e => `<div class="z antwort-z"><div class="frage"><b>${esc(e.user)}</b>: ${esc(e.frage)}</div>${esc(e.antwort)}<div class="frage">${e.sek_ki}s KI · ${e.sek_stimme}s Stimme${e.beleg && e.beleg !== 'keiner' ? ' · Beleg ' + esc(e.beleg) : ''}</div></div>`));
  }
  jobsZeigen(s.jobs);
}
const zeit = t => { t = Math.floor(t); return `${Math.floor(t / 3600)}:${String(Math.floor(t % 3600 / 60)).padStart(2, '0')}:${String(t % 60).padStart(2, '0')}`; };
function feed(sel, zeilen) {
  const el = $(sel), unten = el.scrollTop + el.clientHeight >= el.scrollHeight - 30;
  const html = zeilen.join('');
  if (el.dataset.h === html) return;
  el.dataset.h = html; el.innerHTML = html;
  if (unten) el.scrollTop = el.scrollHeight;
}
let alteJobs = {};
function jobsZeigen(js) {
  const sichtbar = js.filter(j => j.status === 'laeuft' || j.status === 'wartet' || (j.ende && Date.now() / 1000 - j.ende < 20));
  $('#jobs').hidden = !sichtbar.length;
  $('#jobs').innerHTML = sichtbar.map(j => `<div class="job ${j.status === 'fehler' ? 'fehler' : ''}"><span>${esc(j.titel)}</span>
    <div class="fortschritt"><div style="width:${j.fortschritt * 100}%"></div></div>
    <span class="status">${j.status === 'fehler' ? esc(j.fehler) : esc(j.schritt || j.status)}</span><span></span></div>`).join('');
  for (const j of js) {
    if (alteJobs[j.id] && alteJobs[j.id] !== j.status && (j.status === 'fertig' || j.status === 'fehler')) {
      if (j.status === 'fertig') meldung(`${j.titel}: fertig`);
      if (aktiveSitzung && j.sitzung === aktiveSitzung && $('#editor-ansicht').hidden) shortsLaden(aktiveSitzung);
      if (j.art === 'cutter') sitzungenLaden();
    }
    alteJobs[j.id] = j.status;
  }
}
setInterval(statusHolen, 1500);

$('#stream-start').onclick = sicher(async () => {
  const d = { titel: $('#stream-titel').value };
  if ($('#test-datei').value.trim()) { d.test_datei = $('#test-datei').value.trim().replace(/^"|"$/g, ''); d.tempo = Number($('#test-tempo').value); }
  if (!$('#fortsetzen-zeile').hidden) d.fortsetzen = $('#fortsetzen').checked;
  await api('/api/stream/start', d);
  statusHolen();
});
$('#stream-stop').onclick = sicher(async () => {
  const r = await api('/api/stream/stop', { cutter: $('#stop-cutter').checked });
  if (r.hinweis) meldung(r.hinweis, true);
  else if (r.job) meldung('Stream beendet. Der Cutter sucht jetzt die besten Momente.');
  statusHolen();
});
$('#testfrage').onsubmit = sicher(async ev => {
  ev.preventDefault();
  await api('/api/frage', { user: 'Test', text: ev.target.text.value });
  ev.target.text.value = '';
});

// ------------------------------------------------------------ Layout-Editor (Seite Cutter)
const layBild = $('#lay-bild');
let layAktiv = null;   // Kopie der Ebenen des gewählten Layouts
function layoutListe() {
  $('#layout-wahl').innerHTML = Object.entries(E.layouts).map(([k, l]) => `<option value="${k}">${esc(l.name)}</option>`).join('');
  $('#ed-layout').innerHTML = '<option value="">– eigenes –</option>' + $('#layout-wahl').innerHTML;
}
function layoutZeichnen() {
  if (!E) return;
  const l = E.layouts[E.cutter.layout] || Object.values(E.layouts)[0];
  if (!layAktiv || layAktiv.key !== E.cutter.layout) layAktiv = { key: E.cutter.layout, name: l.name, ebenen: JSON.parse(JSON.stringify(l.ebenen)) };
  $('#lay-name').value = layAktiv.name;
  layQuelle.zeichnen(); layZiel.zeichnen(); ebenenListe('#lay-ebenen', layAktiv.ebenen, () => { layQuelle.zeichnen(); layZiel.zeichnen(); });
}
const layQuelle = new Rahmen($('#lay-quelle'), { holen: () => (layAktiv?.ebenen || []).map(e => ({ name: e.name, rect: e.quelle })), setzen: (i, r) => layAktiv.ebenen[i].quelle = r });
const layZiel = new Rahmen($('#lay-ziel'), { holen: () => (layAktiv?.ebenen || []).map(e => ({ name: e.name, rect: e.ziel })), setzen: (i, r) => layAktiv.ebenen[i].ziel = r });
new Vorschau($('#lay-canvas'), layBild, () => layAktiv && E ? { ebenen: layAktiv.ebenen, hintergrund: 'unschaerfe', stil: E.cutter.stil,
  hook: { an: E.cutter.hook, text: 'So sieht der Hook aus' }, captions: { an: E.cutter.captions }, beispieltext: 'SO SIEHT ES AUS' } : null);
$('#standbild-laden').onclick = () => {
  const p = $('#standbild-datei').value.trim().replace(/^"|"$/g, '');
  if (!p) return meldung('Gib den Pfad zu einer Aufnahme an.', true);
  layBild.onerror = () => meldung('Kein Bild: Pfad oder Sekunde prüfen.', true);
  layBild.src = `/api/standbild?datei=${encodeURIComponent(p)}&t=${$('#standbild-zeit').value}`;
};
$('#lay-ebene-neu').onclick = () => { layAktiv.ebenen.push({ name: 'Ebene ' + (layAktiv.ebenen.length + 1), quelle: [0.3, 0.3, 0.4, 0.4], ziel: [0.1, 0.1, 0.8, 0.3] }); layoutZeichnen(); };
$('#layout-neu').onclick = () => {
  const name = prompt('Name des neuen Layouts?'); if (!name) return;
  const key = 'eigen_' + Date.now().toString(36);
  E.layouts[key] = { name, ebenen: JSON.parse(JSON.stringify(layAktiv.ebenen)) };
  E.cutter.layout = key; layAktiv = null; layoutListe(); formularFuellen(); layoutZeichnen();
};
$('#lay-speichern').onclick = sicher(async () => {
  E.layouts[E.cutter.layout] = { name: $('#lay-name').value || layAktiv.name, ebenen: layAktiv.ebenen };
  E = await api('/api/einstellungen', E); layAktiv = null; layoutListe(); formularFuellen(); layoutZeichnen();
  meldung('Layout gespeichert. Neue Shorts nutzen es ab jetzt.');
});

function ebenenListe(sel, ebenen, neu) {
  const el = $(sel);
  el.innerHTML = '';
  ebenen.forEach((e, i) => {
    const z = document.createElement('div'); z.className = 'z';
    z.innerHTML = `<input value="${esc(e.name)}"><button class="zweit" title="nach vorne">▲</button><button class="zweit" title="entfernen">✕</button>`;
    z.querySelector('input').oninput = ev => { e.name = ev.target.value; neu(); };
    const [hoch, weg] = z.querySelectorAll('button');
    hoch.onclick = () => { if (i < ebenen.length - 1) { [ebenen[i], ebenen[i + 1]] = [ebenen[i + 1], ebenen[i]]; ebenenListe(sel, ebenen, neu); neu(); } };
    weg.onclick = () => { if (ebenen.length > 1) { ebenen.splice(i, 1); ebenenListe(sel, ebenen, neu); neu(); } };
    el.appendChild(z);
  });
}

// ------------------------------------------------------------ Shorts
let aktiveSitzung = null;
async function sitzungenLaden() {
  const s = await api('/api/sitzungen');
  $('#sitzungen').innerHTML = s.length ? s.map(x => {
    const d = new Date(x.start * 1000);
    return `<li data-id="${x.id}" class="${x.id === aktiveSitzung ? 'aktiv' : ''}"><span>${esc(x.titel || d.toLocaleDateString('de-DE') + ' ' + d.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' }))}</span><small>${x.shorts} Shorts</small></li>`;
  }).join('') : '<li class="klein">Noch keine Streams</li>';
  $$('#sitzungen li[data-id]').forEach(li => li.onclick = () => { aktiveSitzung = li.dataset.id; sitzungenLaden(); shortsLaden(li.dataset.id); });
}
async function shortsLaden(id) {
  const liste = await api(`/api/sitzungen/${id}/shorts`);
  $('#shorts-leer').hidden = true; $('#editor-ansicht').hidden = true; $('#shorts-ansicht').hidden = false;
  $('#shorts-titel').textContent = `${liste.length} Shorts`;
  $('#shorts-raster').innerHTML = liste.length ? liste.map(s => `<div class="short-karte">
      ${s.video && s.gerendert ? `<video src="${s.video}" controls preload="metadata"></video>` : '<div class="platzhalter">wird gerendert …</div>'}
      <div class="text"><b>${esc(s.titel)}</b><small>${s.dauer} s · ${s.punkte}/10</small><small>${esc(s.grund)}</small></div>
      <div class="zeile"><button data-nr="${s.nr}" class="bearbeiten">Bearbeiten</button>${s.video ? `<a class="knopf zweit" href="${s.video}" download="${esc(s.titel)}.mp4">Download</a>` : ''}</div></div>`).join('')
    : '<div class="leer">Hier entstehen gleich die Shorts. Der Fortschritt steht unten.</div>';
  $$('.bearbeiten').forEach(b => b.onclick = () => editorOeffnen(id, b.dataset.nr));
}
$('#shorts-ordner').onclick = sicher(() => api('/api/ordner', { pfad: `sitzungen/${aktiveSitzung}/shorts` }));
$('#datei-schneiden').onsubmit = sicher(async ev => {
  ev.preventDefault();
  const j = await api('/api/cutter/start', { aufnahme: ev.target.aufnahme.value });
  aktiveSitzung = j.sitzung; meldung('Der Cutter läuft. Die Shorts erscheinen hier, sobald sie fertig sind.');
  sitzungenLaden(); shortsLaden(j.sitzung);
});

// ------------------------------------------------------------ Shorts-Editor
const edVideo = $('#ed-video');
let S = null;   // das Short, das gerade bearbeitet wird
const edQuelle = new Rahmen($('#ed-quelle'), { holen: () => (S?.ebenen || []).map(e => ({ name: e.name, rect: e.quelle })), setzen: (i, r) => S.ebenen[i].quelle = r });
const edZiel = new Rahmen($('#ed-ziel'), { holen: () => (S?.ebenen || []).map(e => ({ name: e.name, rect: e.ziel })), setzen: (i, r) => S.ebenen[i].ziel = r });
new Vorschau($('#ed-canvas'), edVideo, () => S);
const edZeit = new Zeitleiste($('#ed-zeit'), $('#ed-bereich'), $('#ed-kopf'), edVideo, {
  holen: () => S ? [S.start, S.ende] : [0, 1], setzen: (a, e) => { S.start = a; S.ende = e; zeitInfo(); } });
const zeitInfo = () => $('#ed-zeitinfo').textContent = S ? `${S.start.toFixed(1)} s bis ${S.ende.toFixed(1)} s · Länge ${(S.ende - S.start).toFixed(1)} s` : '';
edVideo.addEventListener('timeupdate', () => {
  if (!S) return;
  if (!edVideo.paused && edVideo.currentTime >= S.ende) edVideo.currentTime = S.start;
  $$('#ed-woerter span').forEach(sp => sp.classList.toggle('jetzt', edVideo.currentTime >= +sp.dataset.a && edVideo.currentTime < +sp.dataset.e));
});
edVideo.addEventListener('loadedmetadata', () => { edVideo.currentTime = S.start; edZeit.zeichnen(); });
$('#ed-play').onclick = () => {
  if (edVideo.paused) { if (edVideo.currentTime < S.start || edVideo.currentTime >= S.ende) edVideo.currentTime = S.start; edVideo.play(); }
  else edVideo.pause();
};
edVideo.addEventListener('play', () => $('#ed-play').textContent = '❚❚ Pause');
edVideo.addEventListener('pause', () => $('#ed-play').textContent = '▶ Abspielen');

async function editorOeffnen(sid, nr) {
  S = await api(`/api/shorts/${sid}/${nr}`);
  S._sid = sid; S._nr = nr;
  $('#shorts-ansicht').hidden = true; $('#editor-ansicht').hidden = false;
  $('#ed-titel').textContent = 'Short bearbeiten';
  $('#ed-name').value = S.titel;
  $('#ed-hook-an').checked = S.hook.an; $('#ed-hook').value = S.hook.text;
  $('#ed-cap-an').checked = S.captions.an; $('#ed-hg').value = S.hintergrund || 'unschaerfe';
  $('#ed-layout').value = E.layouts[S.layout] ? S.layout : '';
  edVideo.src = S.clip;
  edQuelle.zeichnen(); edZiel.zeichnen(); edEbenen(); woerterZeigen(); zeitInfo();
}
const edEbenen = () => ebenenListe('#ed-ebenen', S.ebenen, () => { edQuelle.zeichnen(); edZiel.zeichnen(); });
function woerterZeigen() {
  const el = $('#ed-woerter'); el.innerHTML = '';
  S.woerter.forEach(w => {
    const sp = document.createElement('span');
    sp.contentEditable = 'true'; sp.textContent = w.text; sp.dataset.a = w.start; sp.dataset.e = w.ende;
    sp.classList.toggle('aus', w.ende < S.start || w.start > S.ende);
    sp.oninput = () => w.text = sp.textContent.trim();
    sp.onfocus = () => { edVideo.pause(); edVideo.currentTime = w.start; };
    el.appendChild(sp);
  });
}
$('#ed-name').oninput = e => S.titel = e.target.value;
$('#ed-hook').oninput = e => S.hook.text = e.target.value;
$('#ed-hook-an').onchange = e => S.hook.an = e.target.checked;
$('#ed-cap-an').onchange = e => S.captions.an = e.target.checked;
$('#ed-hg').onchange = e => S.hintergrund = e.target.value;
$('#ed-layout').onchange = e => {
  if (!e.target.value) return;
  S.layout = e.target.value; S.ebenen = JSON.parse(JSON.stringify(E.layouts[e.target.value].ebenen));
  edQuelle.zeichnen(); edZiel.zeichnen(); edEbenen();
};
$('#ed-zurueck').onclick = () => { edVideo.pause(); S = null; shortsLaden(aktiveSitzung); };
$('#ed-speichern').onclick = sicher(async () => {
  edVideo.pause();
  const { _sid, _nr } = S;
  await api(`/api/shorts/${_sid}/${_nr}`, { ...S, woerter: S.woerter.filter(w => w.text) });
  meldung('Gespeichert. Das Short wird neu gerendert.');
  S = null; shortsLaden(_sid);
});

einstellungenLaden().then(statusHolen).catch(e => meldung(e.message, true));
