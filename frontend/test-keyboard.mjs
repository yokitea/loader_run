// Runtime test untuk perbaikan keyboard QuickCDLModal (M1/M3/M4) + sanity M7.
// Menjalankan modal sungguhan dari vite dev (127.0.0.1:5173/test-keyboard.html)
// lalu mengirim KeyboardEvent sintetis ke window — tanpa Tauri/backend/DeckLink.
//
// Jalankan:  node test-keyboard.mjs
import puppeteer from 'puppeteer'

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

const browser = await puppeteer.launch({ headless: true })
const page = await browser.newPage()

const pageErrors = []
page.on('pageerror', (e) => pageErrors.push(String(e.message || e).slice(0, 300)))

await page.goto('http://127.0.0.1:5173/test-keyboard.html', { waitUntil: 'domcontentloaded', timeout: 20000 })
// Tunggu modal ter-mount (video element utama) — kalau tidak ada, tetap lanjut agar hasilnya terekam.
await page.waitForFunction(() => !!document.querySelector('video'), { timeout: 20000 }).catch(() => {})
await sleep(800)

const r = await page.evaluate(async () => {
  const sleep = (ms) => new Promise((res) => setTimeout(res, ms))
  const out = {}
  const key = (k, opts = {}) =>
    window.dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true, cancelable: true, ...opts }))
  const kup = (k) => window.dispatchEvent(new KeyboardEvent('keyup', { key: k, bubbles: true }))
  const has = (t) => (document.body.innerText || '').includes(t)
  const rates = () => Array.from(document.querySelectorAll('video')).map((v) => Number(v.playbackRate.toFixed(2)))
  const maxRate = () => Math.max(0, ...rates())

  out.mounted = !!document.querySelector('video')
  out.bodyTextLen = (document.body.innerText || '').length

  // ── M3: Shift+L harus mencapai cabang loop-toggle ──
  // isLooping default true (useState(!isLiveMode)), jadi press pertama → OFF,
  // press kedua → ON. Keduanya harus memunculkan toast loop (pre-fix: tidak ada
  // sama sekali karena Shift+L tertelan cabang plain-L).
  out.m3_preOn = has('Loop: ON')
  await sleep(1300) // bersihkan toast lama
  key('L', { shiftKey: true })
  await sleep(150)
  out.m3_toast1 = { on: has('Loop: ON'), off: has('Loop: OFF') }
  await sleep(1300)
  key('L', { shiftKey: true })
  await sleep(150)
  out.m3_toast2 = { on: has('Loop: ON'), off: has('Loop: OFF') }
  out.m3_loopOn = (out.m3_toast1.on || out.m3_toast1.off) && (out.m3_toast2.on || out.m3_toast2.off)
    && out.m3_toast1.on !== out.m3_toast2.on // toggle arah berbeda = dua kali benar-benar berubah

  // ── M1: auto-repeat <250ms setelah press harus tertelan ──
  key('l') // press 1 → 1x, stamp T0
  await sleep(350)
  key('l') // press 2 → 2x, stamp T1 (membuktikan tangga speed hidup)
  await sleep(80)
  out.m1_rateAfterPress2 = maxRate()
  key('l', { repeat: true }) // repeat di T1+80 → HARUS tertelan
  await sleep(80)
  out.m1_rateAfterRepeat = maxRate()
  out.m1_rates = rates()
  out.m1_pass = out.m1_rateAfterPress2 === 2 && out.m1_rateAfterRepeat === 2
  kup('l')

  // ── M4 kontrol: latch K aktif → J = step frame ──
  await sleep(1300) // biar toast step sebelumnya kedaluwarsa
  key('k')
  await sleep(60)
  key('j')
  await sleep(120)
  out.m4_control_step = has('Step -1 frame')
  kup('k')

  // ── M4: blur harus melepas latch K ──
  await sleep(1300)
  const lines = () =>
    (document.body.innerText || '').split('\n').map((s) => s.trim()).filter(Boolean)
  key('k') // latch ON
  await sleep(60)
  window.dispatchEvent(new Event('blur')) // M4: window blur saat K dipegang
  await sleep(60)
  const beforeJ = new Set(lines())
  key('j') // harus REVERSE, bukan step
  // Sampling line-diff ~1.2s supaya ketahuan toast apa pun yang muncul/tertimpa
  const added = new Set()
  let prev = beforeJ
  for (let i = 0; i < 12; i++) {
    await sleep(100)
    const nowLines = lines()
    for (const l of nowLines) if (!prev.has(l)) added.add(l)
    prev = new Set(nowLines)
  }
  out.m4_addedLines = Array.from(added)
  out.m4_blur_step = out.m4_addedLines.some((l) => l.includes('Step -1 frame'))
  out.m4_blur_reverse = out.m4_addedLines.some((l) => l.includes('Reverse'))
  out.m4_proxy_toast = out.m4_addedLines.some((l) => l.includes('requires a proxy'))
  out.m4_pass = out.m4_control_step === true && out.m4_blur_step === false
  kup('k')

  out.toastHead = (document.body.innerText || '').slice(0, 240)
  out.ratesEnd = rates()
  return out
})

await browser.close()

const checks = [
  ['M7  modal mount tanpa TDZ crash (deps array aman)', r.mounted === true && pageErrors.length === 0],
  ['M3  Shift+L men-toggle loop (bukan dead code lagi)', r.m3_loopOn === true],
  ['M1  repeat <250ms tertelan setelah stamp press baru', r.m1_pass === true],
  ['M4  kontrol: latch K → J = step (mekanisme latch hidup)', r.m4_control_step === true],
  ['M4  blur melepas latch K → J = reverse, bukan step', r.m4_blur_step === false && r.m4_blur_reverse === true],
  ['M4  (diagnostik) tanpa toast "requires a proxy"', r.m4_proxy_toast !== true],
]

console.log('\n=== HASIL MENTAH ===')
console.log(JSON.stringify(r, null, 2))
if (pageErrors.length) {
  console.log('\npageerror:', JSON.stringify(pageErrors, null, 2))
}
console.log('\n=== VERDICT ===')
let fail = 0
for (const [name, ok] of checks) {
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}`)
  if (!ok) fail++
}
console.log(`\n${checks.length - fail}/${checks.length} PASS`)
process.exit(fail ? 1 : 0)
