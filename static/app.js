'use strict'
const $ = id => document.getElementById(id), v = $('v'), TOKEN = document.querySelector('meta[name=token]').content
const SHAPES = { '16:9': [16, 9], '4:3': [4, 3], '1:1': [1, 1], '4:5': [4, 5], '9:16': [9, 16], '21:9': [21, 9] }, SPEEDS = [1, 2, 4, 8], MIN = 64, SHORTEST = .2
let folder = '', items = [], binned = [], it = null, clip = null, jobs = [], cropping = false, cropped = true, zoom = { k: 1, x: 0, y: 0 }, stopAt = null, playing = null, hq = false, seekTo = null

const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e }
const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x)), even = x => Math.round(x / 2) * 2, r3 = x => Math.round(x * 1000) / 1000
const clock = (t, d = 1) => { const f = 10 ** d; t = Math.round(t * f) / f; const h = Math.floor(t / 3600), m = Math.floor(t % 3600 / 60), s = (t % 60).toFixed(d).padStart(d ? 3 + d : 2, '0'); return (h ? h + ':' + String(m).padStart(2, '0') : m) + ':' + s }
const size = b => b >= 1e9 ? (b / 1e9).toFixed(1) + ' GB' : b >= 1e6 ? Math.round(b / 1e6) + ' MB' : Math.max(1, Math.round(b / 1e3)) + ' KB'
const many = (n, one, more = one + 's') => `${n} ${n === 1 ? one : more}`
let quiet; const say = (text, stay) => { $('status').textContent = text; clearTimeout(quiet); if (!stay) quiet = setTimeout(() => $('status').textContent = '', 5000) }
async function api(url, body, method = body ? 'POST' : 'GET', extra = {}) {
  const r = await fetch(url, { method, headers: { 'X-Token': TOKEN, 'Content-Type': 'application/json' }, body: body && JSON.stringify(body), ...extra }).catch(() => { throw Error('The tool is not running. Start it again, then reload this page.') })
  const j = await r.json().catch(() => ({ error: 'That did not work (' + r.status + ')' }))
  if (!r.ok) throw Error(j.error || r.status)
  return j
}
const tell = e => say(e.message, true)

/* folder */
async function open(path) {
  $('pickerr').textContent = ''; say('Reading the folder…', true)
  try {
    await flush()
    const r = await api('/api/browse', { path })
    folder = r.folder; items = r.items; binned = r.binned; it = null
    if (!items.length && !binned.length) { say(''); $('pickerr').textContent = `No videos found in ${folder}`; return }
    say(r.left_out ? `Showing the first ${items.length}. ${r.left_out} more were left out, so open a smaller folder for those.` : many(items.length, 'video'), r.left_out)
    $('pick').hidden = true; $('review').hidden = false; $('where').hidden = false; $('where').textContent = folder; $('where').title = 'Open another folder'
    drawAll(); const first = shown().find(i => !i.mark && !i.error) || shown()[0]; first ? select(first, false) : blank()
  } catch (e) { say(''); $('pickerr').textContent = e.message; $('pick').hidden = false; $('review').hidden = true }
}
$('where').onclick = () => { v.pause(); $('pick').hidden = false; $('review').hidden = true; $('where').hidden = true }
$('choose').onclick = async () => { say('Choose a folder in the window that opened', true); try { const r = await api('/api/choose', {}); say(''); if (r.folder) open(r.folder) } catch (e) { tell(e) } }
$('browse').onsubmit = e => { e.preventDefault(); if ($('path').value.trim()) open($('path').value) }
api('/api/start').then(r => {
  const add = (text, path) => { const b = el('button', '', text); b.onclick = () => open(path); $('places').append(b) }
  r.cards.forEach(c => add(`Card: ${c.name}`, c.path)); if (r.folder) add(`Last time: ${r.folder.split('/').pop()}`, r.folder)
}).catch(tell)

/* list */
function shown() {
  const f = $('filter').value, by = { old: (a, b) => a.taken - b.taken, recent: (a, b) => b.taken - a.taken, big: (a, b) => b.size - a.size }[$('sort').value]
  return items.filter(i => f === 'all' || (f === 'new' ? !i.mark : i.mark === f)).sort((a, b) => by(a, b) || a.name.localeCompare(b.name))
}
function drawList() {
  const old = new Map([...$('list').children].map(n => [n.dataset.id, n]))
  $('list').replaceChildren(...shown().map(i => {
    let li = old.get(i.id)
    if (!li) {
      li = el('li'); li.dataset.id = i.id; const th = el('div', 'th'), t = el('div')
      if (!i.error) { const img = el('img'); img.loading = 'lazy'; img.alt = ''; img.src = `/still/${i.id}/3`; th.append(img) }
      t.append(el('div', 'nm', i.name), el('small'), el('small')); li.append(th, t); li.title = i.path; li.onclick = () => select(items.find(x => x.id === i.id))
    }
    li.className = (i === it ? 'sel ' : '') + (i.mark ? 'm-' + i.mark : ''); if (i === it) li.setAttribute('aria-current', 'true'); else li.removeAttribute('aria-current')
    const [a, b] = li.querySelectorAll('small'), n = Object.keys(i.saved || {}).length
    a.textContent = i.error ? size(i.size) : `${clock(i.duration, 0)} · ${size(i.size)}`
    b.replaceChildren(el('b', '', i.error ? 'Can’t be read' : { keep: 'Keep', bin: 'For the Bin' }[i.mark] || ''), n ? `${i.mark ? ' · ' : ''}${many(n, 'clip')} saved` : '')
    return li
  }))
}
function drawBin() {
  const m = items.filter(i => i.mark === 'bin'), left = items.filter(i => !i.mark && !i.error).length
  $('binsum').textContent = `${left ? many(left, 'video') + ' left to review' : 'All reviewed'}${m.length ? `. ${m.length} for the Bin, ${size(m.reduce((s, i) => s + i.size, 0))}` : ''}`
  $('binbtn').disabled = !m.length; $('binned').hidden = !binned.length; $('binned').querySelector('summary').textContent = `${many(binned.length, 'video')} moved to the Bin`
  $('binned').querySelector('ul').replaceChildren(...[...binned].reverse().map(b => { const li = el('li', '', b.name), x = el('button', '', 'Put back'); x.onclick = () => putBack(b, x); li.append(x); return li }))
}
const drawAll = () => { drawList(); drawBin() }
$('filter').onchange = $('sort').onchange = () => { drawList(); if (!shown().includes(it)) shown()[0] ? select(shown()[0], false) : blank() }
function blank() { it = clip = null; v.pause(); v.removeAttribute('src'); v.load(); playing = null; $('work').hidden = true; $('empty').hidden = false; $('empty').firstChild.textContent = items.length ? 'Nothing to show with this filter.' : 'No videos left in this folder.' }

/* one video */
function select(i, play = true) {
  if (!i) return
  it = i; clip = i.clips[0]; cropping = false; cropped = true; hq = false; stopAt = null; resetZoom(); drawList()
  $('list').querySelector('.sel')?.scrollIntoView({ block: 'nearest' })
  $('work').hidden = false; $('empty').hidden = true; $('name').textContent = i.name
  $('facts').textContent = i.error ? '' : `${new Date(i.taken * 1000).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })} · ${i.width}×${i.height} · ${Math.round(i.fps)} fps`
  for (const b of $('work').querySelectorAll('button,select')) b.disabled = !!i.error
  $('stills').replaceChildren(...(i.error ? [] : Array.from({ length: 12 }, (_, n) => { const g = el('img'); g.alt = ''; g.src = `/still/${i.id}/${n}`; return g })))
  if (i.error) { v.pause(); v.removeAttribute('src'); v.load(); playing = null; broken(i.error + '. If you don’t need it, remove it in Finder.') } else load(clip.start, play)
  draw()
}
const source = () => hq ? 'original' : it.small ? 'small' : it.camera ? 'camera' : 'original'
function load(t, play) {
  $('broken').hidden = true; seekTo = null; playing = it.id + '/' + source(); v.src = '/video/' + playing; v.playbackRate = v.defaultPlaybackRate; v.currentTime = t; if (play) v.play().catch(() => {})
}
function broken(text, offer) { $('broken').hidden = false; $('broken').replaceChildren(el('span', '', text)); if (offer) { const b = el('button', '', 'Make a small copy to review'); b.onclick = () => { b.disabled = true; api('/api/small/' + it.id, {}).then(poll).catch(tell) }; $('broken').append(b) } }
v.onerror = () => { if (it && !it.error && v.getAttribute('src')) broken('This browser can’t play the file.', source() === 'original') }
function seek(t) { t = clamp(t, 0, Math.max(0, it.duration - .02)); if (v.seeking) seekTo = t; else v.currentTime = t; drawHead(t) }
v.onseeked = () => { if (seekTo != null) { const t = seekTo; seekTo = null; v.currentTime = t } }
const now = () => seekTo ?? v.currentTime ?? 0
v.onplay = v.onpause = () => $('play').firstChild.textContent = v.paused ? 'Play ' : 'Pause '
function tick() {
  if (it && !v.paused) { if (stopAt != null && v.currentTime >= stopAt) { v.pause(); v.currentTime = stopAt; stopAt = null } drawHead() }
  requestAnimationFrame(tick)
}
requestAnimationFrame(tick)

/* picture: what part of the video is on the stage */
const whole = () => ({ x: 0, y: 0, w: it.width, h: it.height }), base = () => cropped && clip.crop && !cropping ? clip.crop : whole()
function visible() { const b = base(), w = b.w / zoom.k, h = b.h / zoom.k; return { x: b.x + zoom.x * (b.w - w), y: b.y + zoom.y * (b.h - h), w, h } }
function resetZoom() { zoom = { k: 1, x: .5, y: .5 } }
function layout() {
  if (!it || it.error) { $('stage').style.cssText = 'width:100%;height:320px'; return }
  const b = base(), s = visible(), room = $('work').clientWidth - 36, tall = Math.max(240, innerHeight - (cropping ? 480 : 420)), w = Math.min(room, tall * b.w / b.h), k = w / s.w
  $('stage').style.cssText = `width:${w}px;height:${w * b.h / b.w}px`; $('stage').className = zoom.k > 1 ? 'zoom' : ''
  $('pic').style.cssText = `width:${it.width * k}px;height:${it.height * k}px;left:${-s.x * k}px;top:${-s.y * k}px`
  $('box').hidden = !cropping
  if (cropping) { const c = clip.crop || whole(); $('box').className = clip.crop?.shape === 'free' ? '' : 'lock'; Object.assign($('box').style, { left: c.x * k + 'px', top: c.y * k + 'px', width: c.w * k + 'px', height: c.h * k + 'px' }) }
  $('zoominfo').textContent = zoom.k > 1 ? `Zoomed ${zoom.k.toFixed(1)}×` : ''; $('tocrop').hidden = $('unzoom').hidden = zoom.k <= 1
}
addEventListener('resize', layout)
$('stage').addEventListener('wheel', e => {
  if (!it || it.error || cropping) return
  e.preventDefault(); const r = $('stage').getBoundingClientRect(), fx = (e.clientX - r.left) / r.width, fy = (e.clientY - r.top) / r.height, b = base(), s = visible(), px = s.x + fx * s.w, py = s.y + fy * s.h
  const step = clamp(e.deltaY * (e.deltaMode ? 16 : 1), -60, 60)
  zoom.k = clamp(zoom.k * Math.exp(-step * (e.ctrlKey ? .01 : .004)), 1, Math.max(1, Math.min(b.w, b.h) / MIN / 2)); if (zoom.k < 1.02) return resetZoom(), layout()
  const w = b.w / zoom.k, h = b.h / zoom.k; zoom.x = clamp((px - fx * w - b.x) / (b.w - w), 0, 1); zoom.y = clamp((py - fy * h - b.y) / (b.h - h), 0, 1); layout()
}, { passive: false })
function drag(e, move, end) {                                  // follows one pointer until it is let go
  const n = e.currentTarget; n.setPointerCapture(e.pointerId); n.onpointermove = move
  n.onpointerup = n.onpointercancel = m => { n.onpointermove = n.onpointerup = n.onpointercancel = null; end?.(m) }
}
$('stage').onpointerdown = e => {
  if (!it || it.error || cropping || e.button || e.target.closest('button')) return
  const x = e.clientX, y = e.clientY, z = { ...zoom }, b = base(), k = $('stage').clientWidth / visible().w, id = it; let moved = false
  drag(e, m => { if (!moved && Math.hypot(m.clientX - x, m.clientY - y) < 4) return; moved = true; if (zoom.k <= 1) return
    zoom.x = clamp(z.x - (m.clientX - x) / k / (b.w - b.w / zoom.k), 0, 1); zoom.y = clamp(z.y - (m.clientY - y) / k / (b.h - b.h / zoom.k), 0, 1); layout()
  }, m => { if (!moved && m.type === 'pointerup' && id === it) act.play() })
}

/* crop */
const ratio = shape => { const s = SHAPES[shape] || (shape === 'original' ? [it.width, it.height] : null); return s && s[0] / s[1] }
function box(x, y, w, h, shape) {                              // the same rules as the server: even pixels, inside the picture
  const W = Math.floor(it.width / 2) * 2, H = Math.floor(it.height / 2) * 2, r = ratio(shape)
  if (r) { w = clamp(w, MIN * Math.max(1, r), Math.min(W, H * r)); h = w / r } else { w = clamp(w, MIN, W); h = clamp(h, MIN, H) }
  w = Math.min(even(w), W); h = Math.min(even(h), H)
  return { x: clamp(even(x), 0, W - w), y: clamp(even(y), 0, H - h), w, h, shape }
}
function setShape(shape) {
  if (!shape) clip.crop = null
  else { const c = clip.crop || whole(), r = ratio(shape) || c.w / c.h, area = clip.crop ? c.w * c.h : c.w * c.h * .64, b = box(0, 0, Math.min(Math.sqrt(area * r), it.width, it.height * r), Math.sqrt(area / r), shape); clip.crop = box(c.x + (c.w - b.w) / 2, c.y + (c.h - b.h) / 2, b.w, b.h, shape) }
  changed()
}
$('box').onpointerdown = e => {
  e.preventDefault(); e.stopPropagation(); if (!clip.crop) return
  const c = { ...clip.crop }, h = e.target.dataset.h, k = it.width / $('stage').clientWidth, X = e.clientX, Y = e.clientY, r = ratio(c.shape), W = it.width, H = it.height
  drag(e, m => {
    const dx = (m.clientX - X) * k, dy = (m.clientY - Y) * k
    if (!h) clip.crop = box(c.x + dx, c.y + dy, c.w, c.h, c.shape)
    else {
      const left = h.includes('w'), up = h.includes('n'), ax = left ? c.x + c.w : c.x, ay = up ? c.y + c.h : c.y, mw = left ? ax : W - ax, mh = up ? ay : H - ay
      let w = /[we]/.test(h) ? clamp(c.w + (left ? -dx : dx), MIN, mw) : c.w, t = /[ns]/.test(h) ? clamp(c.h + (up ? -dy : dy), MIN, mh) : c.h
      if (r) { w = clamp(Math.max(w, t * r), MIN * Math.max(1, r), Math.min(mw, mh * r)); t = w / r }
      const b = box(0, 0, w, t, c.shape); clip.crop = box(left ? ax - b.w : ax, up ? ay - b.h : ay, b.w, b.h, c.shape)
    }
    layout(); drawPanel()
  }, () => changed())
}

/* timeline */
const pct = t => t / it.duration * 100 + '%'
function drawHead(t = now()) { if (!it || it.error) return; $('head').style.left = pct(Math.min(t, it.duration)); $('clock').textContent = `${clock(t)} / ${clock(it.duration)}` }
function drawStrip() {
  if (it.error) return
  $('sl').style.width = $('sel').style.left = pct(clip.start); $('sr').style.width = $('sel').style.right = pct(it.duration - clip.end)
  $('others').replaceChildren(...it.clips.filter(c => c !== clip).map(c => { const i = el('i'); i.style.left = pct(c.start); i.style.width = pct(c.end - c.start); return i }))
}
$('strip').onpointerdown = e => {
  if (!it || it.error || e.button) return
  const r = $('strip').getBoundingClientRect(), edge = e.target.dataset.e, at = m => clamp((m.clientX - r.left) / r.width, 0, 1) * it.duration, off = edge ? at(e) - clip[edge] : 0
  v.pause(); stopAt = null
  const go = m => { if (edge) { trim(edge, at(m) - off); seek(clip[edge]) } else seek(at(m)) }
  if (!edge) go(e); drag(e, go, () => edge && changed())
}
function trim(edge, t) { if (edge === 'start') clip.start = r3(clamp(t, 0, clip.end - SHORTEST)); else clip.end = r3(clamp(t, clip.start + SHORTEST, it.duration)); drawStrip(); drawPanel() }
function setEdge(edge) {                                       // "start here" after the end begins a new stretch, and the other way round
  const t = now()
  if (edge === 'start' && t > clip.end - SHORTEST) clip.end = it.duration
  if (edge === 'end' && t < clip.start + SHORTEST) clip.start = 0
  trim(edge, t); changed()
}

/* clip panel */
function out(full) {
  const c = clip.crop || { w: Math.floor(it.width / 2) * 2, h: Math.floor(it.height / 2) * 2 }, s = Math.min(c.w, c.h)
  return full || s <= 1080 ? [c.w, c.h] : [even(c.w * 1080 / s), even(c.h * 1080 / s)]
}
const same = (a, b) => JSON.stringify(a && [a.x, a.y, a.w, a.h]) === JSON.stringify(b && [b.x, b.y, b.w, b.h])
const isSaved = () => { const s = it.saved[clip.id]; return s && s.recipe.start === clip.start && s.recipe.end === clip.end && same(s.recipe.crop, clip.crop) && s.recipe.full === !!$('size').value }
function drawPanel() {
  if (it.error) return
  $('clips').replaceChildren(...it.clips.map((c, n) => { const b = el('button', '', `Clip ${n + 1} · ${clock(c.end - c.start)}`); b.setAttribute('aria-pressed', c === clip); b.onclick = () => { clip = c; resetZoom(); seek(c.start); draw() }; return b }))
  const add = el('button', '', 'New clip here '); add.append(el('kbd', '', 'N')); add.onclick = () => act.add(); $('clips').append(add)
  if (it.clips.length > 1) { const d = el('button', '', 'Remove this clip'); d.onclick = () => { const n = it.clips.indexOf(clip); it.clips.splice(n, 1); clip = it.clips[Math.max(0, n - 1)]; changed() }; $('clips').append(d) }
  $('trim').textContent = `${clock(clip.start)} to ${clock(clip.end)}`; $('untrim').hidden = !clip.start && clip.end === it.duration
  const full = !!$('size').value, [w, h] = out(full), s = it.saved[clip.id], ok = isSaved(), j = jobs.find(j => j.item === it.id && j.clip === clip.id && /waiting|running/.test(j.state))
  $('outinfo').textContent = `${w}×${h}${full ? ', larger file' : ''}`
  $('savedinfo').className = ok ? 'ok' : s ? 'warn' : ''; $('savedinfo').textContent = j ? 'Saving…' : ok ? `Saved and checked, ${size(s.bytes)}` : s ? 'Changed since you saved it' : ''
  $('finder').hidden = !s; $('save').disabled = !!j || !!ok; $('note').hidden = !it.hdr; $('note').textContent = 'This is HDR footage. Saved clips are standard range, so their colours can look flatter than the original.'
}
function draw() {
  layout(); drawPanel(); if (it.error) return
  drawStrip(); drawHead()
  $('keep').setAttribute('aria-pressed', it.mark === 'keep'); $('bin').setAttribute('aria-pressed', it.mark === 'bin')
  $('cropbtn').setAttribute('aria-pressed', cropping); $('cropbar').hidden = !cropping; $('cropped').hidden = !clip.crop || cropping; $('cropped').setAttribute('aria-pressed', cropped)
  $('hq').hidden = !(it.camera || it.small); $('hq').setAttribute('aria-pressed', hq)
  $('shapes').replaceChildren(...[[null, 'No crop'], ['original', 'Original shape'], ...Object.keys(SHAPES).map(s => [s, s]), ['free', 'Free']].map(([s, t]) => { const b = el('button', '', t); b.setAttribute('aria-pressed', (clip.crop?.shape ?? null) === s); b.onclick = () => setShape(s); return b }))
}

/* saving the review itself: every change goes to the server shortly after it is made */
let timer = null, unsent = new Set(), sending = Promise.resolve()
function changed(i = it) { unsent.add(i); clearTimeout(timer); timer = setTimeout(() => flush().catch(tell), 250); if (i === it) draw() }
function flush() {
  clearTimeout(timer); const todo = [...unsent]; unsent.clear()
  return sending = sending.catch(() => {}).then(async () => { while (todo.length) try { const i = todo[0], r = await api('/api/item/' + i.id, { mark: i.mark, clips: i.clips }, 'PUT', { keepalive: true }); i.saved = r.saved; todo.shift() } catch (e) { todo.forEach(i => unsent.add(i)); throw e } })
}
addEventListener('pagehide', () => { if (unsent.size) flush().catch(() => {}) })
addEventListener('beforeunload', e => { if (unsent.size) { flush().catch(() => {}); if (unsent.size) e.preventDefault() } })

function mark(m) {
  if (!it || it.error) return
  const l = shown(), n = l.indexOf(it), was = it, off = it.mark === m
  it.mark = off ? null : m; changed(); drawAll(); if (off) return
  const next = l.slice(n + 1).find(i => !i.error); if (next) select(next); else { say('That was the last one in this list'); if (!shown().includes(was)) { const x = shown()[0]; x ? select(x, false) : blank() } }
}
const act = {
  play() { stopAt = null; if (v.paused) { if (v.currentTime >= it.duration - .1) v.currentTime = 0; v.play().catch(() => {}) } else v.pause() },
  clip() { v.currentTime = clip.start; stopAt = clip.end; v.play().catch(() => {}) },
  speed() { const s = SPEEDS[(SPEEDS.indexOf(v.playbackRate) + 1) % SPEEDS.length]; v.playbackRate = v.defaultPlaybackRate = s; $('speed').firstChild.textContent = s + '× ' },
  mute() { v.muted = !v.muted; $('mute').setAttribute('aria-pressed', v.muted) },
  crop() { cropping = !cropping; resetZoom(); if (cropping && !clip.crop) setShape('original'); else draw() },
  cropped() { if (clip.crop) { cropped = !cropped; resetZoom(); draw() } },
  hq() { if (!(it.camera || it.small)) return; const p = !v.paused, t = now(); hq = !hq; load(t, p); draw() },
  tocrop() { if (zoom.k <= 1) return; const s = visible(), shape = cropped && clip.crop?.shape || 'original'; clip.crop = box(s.x, s.y, s.w, s.h, shape); cropped = true; resetZoom(); changed() },
  add() { const t = Math.min(now(), it.duration - SHORTEST); clip = { id: Math.max(...it.clips.map(c => c.id), ...Object.keys(it.saved).map(Number)) + 1, start: r3(t), end: r3(Math.min(it.duration, t + 10)), crop: clip.crop && { ...clip.crop } }; it.clips.push(clip); changed() },
  async save() { if ($('save').disabled) return; $('save').disabled = true; const i = it, c = clip; try { await flush(); await api('/api/save/' + i.id, { clip: c.id, full: !!$('size').value }); poll() } catch (e) { tell(e); draw() } },
}
const on = { play: act.play, playclip: act.clip, speed: act.speed, mute: act.mute, cropbtn: act.crop, cropped: act.cropped, hq: act.hq, tocrop: act.tocrop, save: act.save, keep: () => mark('keep'), bin: () => mark('bin'),
  unzoom: () => { resetZoom(); layout() }, setstart: () => setEdge('start'), setend: () => setEdge('end'), untrim: () => { clip.start = 0; clip.end = it.duration; changed() }, finder: () => api('/api/reveal', { path: it.saved[clip.id].file }).catch(tell) }
for (const k in on) $(k).onclick = on[k]
$('size').onchange = drawPanel
document.addEventListener('click', e => { if (e.detail) e.target.closest('button,summary')?.blur() })      // so space plays after a mouse click
document.addEventListener('change', e => { if (e.target.tagName === 'SELECT') e.target.blur() })
addEventListener('keydown', e => {
  if (!it || $('review').hidden || $('ask').open || e.metaKey || e.ctrlKey || e.altKey || /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName)) return
  if (/^( |Enter)$/.test(e.key) && e.target.closest('button,summary')) return
  const go = d => { const l = shown(); select(l[l.indexOf(it) + d]) }, step = d => { v.pause(); stopAt = null; seek(now() + d) }, key = e.key.length === 1 ? e.key.toLowerCase() : e.key
  if (it.error && !/^Arrow(Up|Down)$/.test(key)) return
  const f = { ArrowUp: () => go(-1), ArrowDown: () => go(1), ArrowLeft: () => seek(now() - (e.shiftKey ? 10 : 1)), ArrowRight: () => seek(now() + (e.shiftKey ? 10 : 1)), ',': () => step(-1 / it.fps), '.': () => step(1 / it.fps), ' ': act.play, p: act.clip, f: act.speed, m: act.mute,
    i: on.setstart, o: on.setend, n: act.add, c: act.crop, z: act.cropped, s: act.save, q: act.hq, k: on.keep, x: on.bin, 0: on.unzoom, Escape: () => { if (cropping) act.crop() } }[key]
  if (!f || e.repeat && !/^Arrow|^[,.]$/.test(key)) return
  e.preventDefault(); f()
})

/* saves in the background */
let polling = null, seen = new Set(), hidden = new Set()
async function poll() {
  clearTimeout(polling)
  try { jobs = await api('/api/jobs') } catch (e) { return tell(e) }
  for (const j of jobs) if (/done|failed/.test(j.state) && !seen.has(j.id)) {
    seen.add(j.id); const i = items.find(i => i.id === j.item); if (!i || j.state !== 'done') continue
    if (j.kind === 'small') { i.small = true; if (i === it) { load(now(), false); draw() } } else { unsent.add(i); await flush().catch(tell); say(`Saved a clip from ${i.name}`) }
  }
  const live = jobs.filter(j => !hidden.has(j.id) && j.state !== 'done')
  $('jobs').hidden = !live.length
  $('jobs').replaceChildren(...live.map(j => {
    const d = el('div'), r = el('div', 'row'), b = el('button', '', j.state === 'failed' ? 'OK' : 'Cancel')
    b.onclick = () => { if (j.state === 'failed') { hidden.add(j.id); poll() } else api('/api/cancel', { id: j.id }).then(poll).catch(tell) }
    r.append(el('span', j.state === 'failed' ? 'err' : '', `${j.name}: ${j.state === 'failed' ? j.error : j.state === 'waiting' ? 'waiting' : j.text || (j.kind === 'small' ? 'Making a small copy' : 'Saving')}`), el('span', 'grow'), b); d.append(r)
    if (j.state === 'running') { const p = el('progress'); p.max = 1; p.value = j.progress; d.append(p) } return d
  }))
  drawList(); if (it) drawPanel()
  if (jobs.some(j => /waiting|running/.test(j.state))) polling = setTimeout(poll, 500)
}

/* the Bin */
function ask(title, body, buttons) {
  $('asktitle').textContent = title; $('askbody').replaceChildren(...body); $('askrow').replaceChildren(...buttons.map(([t, f, cls]) => { const b = el('button', cls, t); b.onclick = () => { $('ask').close(); f?.() }; return b })); $('ask').showModal(); $('askrow').firstChild.focus()
}
let planned = false
$('ask').addEventListener('close', () => { if (planned) { planned = false; api('/api/bin/cancel', {}).catch(() => {}) } })
$('binbtn').onclick = async () => {
  try {
    v.pause(); await flush()
    const p = await api('/api/bin/plan', { ids: items.filter(i => i.mark === 'bin').map(i => i.id) }), ul = el('ul')
    p.files.forEach(f => {
      const li = el('li', '', `${f.name}, ${clock(f.duration, 0)}, ${size(f.size)}. `); li.title = f.path
      if (f.unsaved) li.append(el('strong', 'warn', `${many(f.unsaved, 'clip')} you trimmed or cropped ${f.unsaved === 1 ? 'is' : 'are'} not saved. `)); li.append(f.saves ? `${many(f.saves, 'saved clip')} will stay.` : 'Nothing saved from it.')
      if (f.extra.length) li.append(` Its camera files go too: ${f.extra.join(', ')}.`); ul.append(li)
    })
    planned = true
    ask(`Move ${many(p.files.length, 'video')} to the Bin?`, [ul, el('p', '', `You get about ${size(p.frees)} back once you empty the Bin. Until then you can put them back.`)],
      [['Cancel'], [`Move ${many(p.files.length, 'video')} to the Bin`, () => { planned = false; confirmBin(p.id) }, 'danger']])
  } catch (e) { tell(e) }
}
async function confirmBin(id) {
  try {
    say('Moving to the Bin…', true); if (it?.mark === 'bin') { v.removeAttribute('src'); v.load() }
    const l = shown(), at = l.indexOf(it), r = await api('/api/bin/confirm', { id }), gone = new Set(r.done.map(d => d.id))
    items = items.filter(i => !gone.has(i.id)); binned = binned.filter(b => !gone.has(b.id)).concat(r.done); say(`Moved ${many(r.done.length, 'video')} to the Bin`)
    drawAll(); const next = l.slice(Math.max(0, at)).find(i => !gone.has(i.id)) || shown()[0]; next ? select(next, false) : blank()
    if (r.failed.length) ask('Some files were left alone', r.failed.map(f => el('p', '', `${f.name}: ${f.error}`)), [['OK']])
  } catch (e) { tell(e); if (it) select(it, false) }
}
async function putBack(b, button) {
  button.disabled = true
  try { const r = await api('/api/bin/back', { id: b.id }); binned = binned.filter(x => x !== b); items = items.filter(i => i.id !== b.id).concat(r.item); drawAll(); select(items.find(i => i.id === b.id), false); say(`${b.name} is back in its folder`); if (r.notes.length) ask('Its camera files stayed in the Bin', r.notes.map(n => el('p', '', n)), [['OK']]) }
  catch (e) { button.disabled = false; ask('It could not be put back', [el('p', '', e.message)], [['Close'], ['Open the Bin', () => api('/api/open-bin', {}).catch(tell)]]) }
}
