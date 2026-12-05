import { useCallback, useEffect, useRef, useState } from 'react'
import { Badge, Card, CheckDot, Confidence, EmptyState, StatusBadge } from './ui.jsx'

const api = {
  async list() { const r = await fetch('/api/invoices'); if (!r.ok) throw new Error(await r.text()); return r.json() },
  async upload(file) {
    const fd = new FormData(); fd.append('file', file)
    const r = await fetch('/api/invoices', { method: 'POST', body: fd })
    if (!r.ok) throw new Error(await r.text()); return r.json()
  },
  async orgOverview() { const r = await fetch('/api/organization/overview'); if (!r.ok) throw new Error(await r.text()); return r.json() },
  async listSuppliers() { const r = await fetch('/api/suppliers'); if (!r.ok) throw new Error(await r.text()); return r.json() },
  async getSupplier(id) { const r = await fetch(`/api/suppliers/${id}`); if (!r.ok) throw new Error(await r.text()); return r.json() },
  async listTemplates() { const r = await fetch('/api/templates'); if (!r.ok) throw new Error(await r.text()); return r.json() },
  async getTemplate(id) { const r = await fetch(`/api/templates/${id}`); if (!r.ok) throw new Error(await r.text()); return r.json() },
  async chatHistory(id) { const r = await fetch(`/api/invoices/${id}/chat`); if (!r.ok) throw new Error(await r.text()); return r.json() },
  async clearChat(id) { const r = await fetch(`/api/invoices/${id}/chat`, { method: 'DELETE' }); if (!r.ok) throw new Error(await r.text()); return r.json() },
  async invoiceOrg(id) { const r = await fetch(`/api/invoices/${id}/organization`); if (!r.ok) throw new Error(await r.text()); return r.json() },
  async similarInvoices(id) { const r = await fetch(`/api/invoices/${id}/similar`); if (!r.ok) throw new Error(await r.text()); return r.json() },
  async recomputeOrganization() { const r = await fetch('/api/organization/recompute', { method: 'POST' }); if (!r.ok) throw new Error(await r.text()); return r.json() },
  async assignSupplier(id, body) { const r = await fetch(`/api/invoices/${id}/supplier`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }); if (!r.ok) throw new Error(await r.text()); return r.json() },
  async resolveDuplicate(pairId, action, reason = '') {
    const r = await fetch(`/api/duplicates/${pairId}/resolve`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action, reason }) })
    if (!r.ok) throw new Error(await r.text()); return r.json()
  },
  async compare(leftId, rightId) { const r = await fetch(`/api/compare?left_id=${leftId}&right_id=${rightId}`); if (!r.ok) throw new Error(await r.text()); return r.json() },
  async listBatches() { const r = await fetch('/api/batches'); if (!r.ok) throw new Error(await r.text()); return r.json() },
  async getBatch(id) { const r = await fetch(`/api/batches/${id}`); if (!r.ok) throw new Error(await r.text()); return r.json() },
  async createBatch(files) {
    const fd = new FormData()
    files.forEach((file) => fd.append('files', file))
    const r = await fetch('/api/batches', { method: 'POST', body: fd })
    const body = await r.json().catch(() => ({}))
    if (!r.ok) {
      const err = new Error(body?.detail?.message || 'Batch upload failed.')
      err.errors = body?.detail?.errors || []
      throw err
    }
    return body
  },
  async sample(name = 'clean.pdf') {
    const r = await fetch('/api/invoices/sample', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name }) })
    if (!r.ok) throw new Error(await r.text()); return r.json()
  },
  async health() { try { const r = await fetch('/api/health'); return r.ok ? await r.json() : null } catch { return null } },
  async get(id) { const r = await fetch(`/api/invoices/${id}`); if (!r.ok) throw new Error(await r.text()); return r.json() },
  async reRead(id) { const r = await fetch(`/api/invoices/${id}/re-read`, { method: 'POST' }); if (!r.ok) throw new Error(await r.text()); return r.json() },
  async patch(id, fields) {
    const r = await fetch(`/api/invoices/${id}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ fields }) })
    if (!r.ok) throw new Error(await r.text()); return r.json()
  },
  async decide(id, body) {
    const r = await fetch(`/api/invoices/${id}/decision`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
    if (!r.ok) throw new Error(await r.text()); return r.json()
  },
}

const FIELDS = [
  ['vendor', 'Vendor'], ['invoice_no', 'Invoice no.'], ['invoice_date', 'Invoice date'],
  ['due_date', 'Due date'], ['po_number', 'PO number'], ['subtotal', 'Subtotal'],
  ['vat_amount', 'VAT'], ['total', 'Total'], ['currency', 'Currency'], ['country', 'Country'], ['supplier_vat_no', 'Tax / VAT no.'],
]

const ENGINE_TONE = { gateway: 'green', gemini: 'green', local: 'amber', none: 'red' }

const decisionOf = (r) =>
  r.decision_state || (r.decision ? (r.decision.override ? 'overridden' : r.decision.decision) : 'pending')
const processingOf = (r) =>
  r.processing_state || (r.status === 'processing' ? 'processing' : 'completed')
const validationOf = (r) =>
  r.validation_state || (r.status === 'needs_review' ? 'warning' : r.status)
const displayStateOf = (r) => {
  const decision = decisionOf(r)
  return decision !== 'pending' ? decision : processingOf(r) !== 'completed' ? processingOf(r) : validationOf(r)
}
const THEME_KEY = 'smartdocs-theme'

const CURRENCY_SYMBOL = {
  GBP: '£', USD: '$', EUR: '€', INR: '₹', AUD: 'A$', CAD: 'C$',
  ZAR: 'R', NAD: 'N$', ZMW: 'ZK', JPY: '¥', CHF: 'CHF ',
}

const fmtMoney = (value, currency = 'GBP') => {
  if (value === null || value === undefined || value === '') return '—'
  const n = Number(value)
  if (!Number.isFinite(n)) return '—'
  const code = (currency || 'GBP').toUpperCase()
  const symbol = CURRENCY_SYMBOL[code] || `${code} `
  const amount = Math.abs(n).toLocaleString('en-GB', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })
  return `${n < 0 ? '-' : ''}${symbol}${amount}`
}

function applyTheme(mode) {
  const systemDark = window.matchMedia?.('(prefers-color-scheme: dark)').matches
  document.documentElement.dataset.theme = mode === 'system' ? (systemDark ? 'dark' : 'light') : mode
}

function useTheme() {
  const [mode, setMode] = useState(() => localStorage.getItem(THEME_KEY) || 'system')
  useEffect(() => {
    localStorage.setItem(THEME_KEY, mode)
    applyTheme(mode)
    const media = window.matchMedia?.('(prefers-color-scheme: dark)')
    if (!media) return undefined
    const onChange = () => { if (mode === 'system') applyTheme('system') }
    media.addEventListener('change', onChange)
    return () => media.removeEventListener('change', onChange)
  }, [mode])
  return [mode, setMode]
}

function EnginePill({ engine, note }) {
  if (!engine) return null
  const label = engine === 'local' ? 'Read by local OCR — check carefully' : engine === 'none' ? 'Could not read — enter by hand' : `Read by ${engine}`
  return <span title={note || ''}><Badge tone={ENGINE_TONE[engine] || 'grey'}>{label}</Badge></span>
}

/* ---------------------------------------------------------------- shell */
function IconGrid() {
  return <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="4" y="4" width="7" height="7" rx="1.5" /><rect x="13" y="4" width="7" height="7" rx="1.5" /><rect x="4" y="13" width="7" height="7" rx="1.5" /><rect x="13" y="13" width="7" height="7" rx="1.5" /></svg>
}
function IconOrg() {
  return <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M4 20V7l8-4 8 4v13" /><path d="M8 20v-5h8v5" /><path d="M8 9h.01M12 9h.01M16 9h.01M8 12h.01M12 12h.01M16 12h.01" /></svg>
}
function IconSupplier() {
  return <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M4 9h16l-1.5-5h-13z" /><path d="M5 9v11h14V9" /><path d="M9 20v-6h6v6" /></svg>
}
function IconLayout() {
  return <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="4" y="4" width="16" height="16" rx="2" /><path d="M4 9h16M9 9v11" /></svg>
}
function IconReference() {
  return <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><circle cx="10" cy="10" r="5" /><path d="m14 14 6 6" /><path d="M8 10h4M10 8v4" /></svg>
}
function IconCompare() {
  return <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M7 3h9l3 3v4H7z" /><path d="M5 14h10l4 4-4 4H5z" /><path d="M4 8h2M3 11h3" /><path d="M18 17h2M18 20h3" /></svg>
}
function IconStack() {
  return <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 3 3 7.5 12 12l9-4.5z" /><path d="m3 12 9 4.5 9-4.5" /><path d="m3 16.5 9 4.5 9-4.5" /></svg>
}
function IconPlusStack() {
  return <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 3 3 7.5 12 12l9-4.5z" /><path d="m3 12 9 4.5 9-4.5" /><path d="M18 16v6M15 19h6" /></svg>
}
function IconDoc() {
  return <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M6 3h9l3 3v15H6z" /><path d="M9 9h6M9 13h6M9 17h4" /></svg>
}
function IconPlusDoc() {
  return <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M6 3h9l3 3v15H6z" /><path d="M12 9v6M9 12h6" /></svg>
}
function IconMonitor() {
  return <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="12" rx="2" /><path d="M8 20h8M12 16v4" /></svg>
}
function IconSun() {
  return <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M19.1 4.9l-1.4 1.4M6.3 17.7l-1.4 1.4" /></svg>
}
function IconMoon() {
  return <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 14.5A8.5 8.5 0 1 1 9.5 4a6.8 6.8 0 0 0 10.5 10.5z" /></svg>
}
function IconHome() {
  return <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M4 10.5 12 4l8 6.5" /><path d="M6 9.5V20h12V9.5" /><path d="M10 20v-5h4v5" /></svg>
}
function IconBrand() {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M7 3.5h6.5L19 9v11.5H7z" />
      <path d="M13.5 3.5V9H19" />
      <path d="M10 13h6M10 16h3.5" />
      <path d="M12.5 19.5l1.8 1.8 3-3.2" />
    </svg>
  )
}

function Sidebar({ view, setView, health }) {
  const activeView = { review: 'queue', 'batch-upload': 'batches', 'batch-detail': 'batches', 'supplier-detail': 'suppliers', 'template-detail': 'templates' }[view] || view
  const item = (id, title, sub, icon) => (
    <button type="button" className={`nav-item ${activeView === id ? 'active' : ''}`} onClick={() => setView(id)}>
      <span className="nav-icon-box">{icon}</span>
      <span className="nav-text"><span className="nav-title">{title}</span><span className="nav-sub">{sub}</span></span>
    </button>
  )
  return (
    <aside className="sidebar">
      <div className="sidebar-head">
        <span className="brand-mark">{IconBrand()}</span>
        <span><span className="brand-name">SmartDocs</span><span className="brand-sub">Invoice checker</span></span>
      </div>
      <nav className="nav" aria-label="Main">
        <div className="nav-group-label">Overview</div>
        {item('dashboard', 'Dashboard', 'Volume and health', IconGrid())}
        <div className="nav-group-label">Invoices</div>
        {item('queue', 'My invoices', 'Queue and decisions', IconDoc())}
        {item('upload', 'New invoice', 'Upload and check', IconPlusDoc())}
        {item('compare', 'Invoice comparison', 'Fields and line items', IconCompare())}
        <div className="nav-group-label">Batches</div>
        {item('batches', 'Batches', 'Progress and retries', IconStack())}
        <div className="nav-group-label">Organize</div>
        {item('organization', 'Organization', 'Suppliers and templates', IconOrg())}
        {item('suppliers', 'Suppliers', 'Identity and aliases', IconSupplier())}
        {item('templates', 'Templates', 'Layout fingerprints', IconLayout())}
        {item('similar', 'Reference discovery', 'Find similar invoices', IconReference())}
      </nav>
    </aside>
  )
}

function Topbar({ view, onHome, theme, setTheme }) {
  const crumb = view === 'upload' ? 'New invoice' : view === 'review' ? 'Review invoice' : view === 'dashboard' ? 'Dashboard' : view === 'batches' ? 'Batches' : view === 'batch-upload' ? 'New batch' : view === 'batch-detail' ? 'Batch detail' : view === 'compare' ? 'Invoice comparison' : view === 'organization' ? 'Organization' : view === 'suppliers' ? 'Suppliers' : view === 'supplier-detail' ? 'Supplier' : view === 'templates' ? 'Templates' : view === 'template-detail' ? 'Template' : view === 'similar' ? 'Reference discovery' : 'My invoices'
  return (
    <header className="topbar">
      <button type="button" className="home-btn" onClick={onHome} aria-label="Go to dashboard" title="Dashboard">{IconHome()}</button>
      <nav className="crumbs" aria-label="Breadcrumb"><span>Workspace</span><i>/</i><strong>{crumb}</strong></nav>
      <div className="topbar-actions">
        <div className="segmented theme-switch" role="group" aria-label="Theme">
          {[['system', 'System', IconMonitor], ['light', 'Light', IconSun], ['dark', 'Dark', IconMoon]].map(([mode, label, Icon]) => (
            <button type="button" key={mode} className={`seg ${theme === mode ? 'on' : ''}`} aria-label={`${label} theme`} title={`${label} theme`} aria-pressed={theme === mode} onClick={() => setTheme(mode)}><Icon /></button>
          ))}
        </div>
      </div>
    </header>
  )
}

/* ---------------------------------------------------------------- compare */
function CompareView({ refreshKey, onOpen, initialPair }) {
  const [rows, setRows] = useState([])
  const [leftId, setLeftId] = useState(initialPair?.left ? String(initialPair.left) : '')
  const [rightId, setRightId] = useState(initialPair?.right ? String(initialPair.right) : '')
  const [diff, setDiff] = useState(null)
  const [changedOnly, setChangedOnly] = useState(false)
  const [err, setErr] = useState('')
  const load = useCallback(async () => {
    try {
      const list = await api.list()
      setRows(list)
      setErr('')
      if (list.length >= 2) {
        setLeftId((current) => current || String(list[0].id))
        setRightId((current) => current || String(list[1].id))
      }
    } catch (e) { setErr(String(e.message || e)) }
  }, [])
  useEffect(() => { load() }, [load, refreshKey])
  useEffect(() => {
    if (!leftId || !rightId || leftId === rightId) { setDiff(null); return undefined }
    let alive = true
    api.compare(leftId, rightId)
      .then((d) => { if (alive) { setDiff(d); setErr('') } })
      .catch((e) => { if (alive) setErr(String(e.message || e)) })
    return () => { alive = false }
  }, [leftId, rightId])
  const left = rows.find((r) => String(r.id) === String(leftId))
  const right = rows.find((r) => String(r.id) === String(rightId))
  const leftCurrency = left?.currency || 'GBP'
  const rightCurrency = right?.currency || 'GBP'
  const changedLines = diff ? diff.line_items.filter((row) => row.change !== 'same') : []
  const visibleLines = diff ? (changedOnly ? changedLines : diff.line_items) : []
  const option = (r) => `#${r.id} · ${r.vendor || 'Unread'} · ${r.invoice_no || 'No number'} · ${fmtMoney(r.total, r.currency)}`
  const money = (value, currency) => fmtMoney(value, currency)
  const display = (field, side) => {
    const value = field[side]
    if (field.field === 'is_credit_note') return value ? 'Yes' : 'No'
    if (['subtotal', 'vat_amount', 'total'].includes(field.field)) {
      const currency = (side === 'left' ? left?.currency : right?.currency) || 'GBP'
      return money(value, currency)
    }
    return value === null || value === undefined || value === '' ? '—' : String(value)
  }
  const changeTone = { same: 'grey', changed: 'amber', added: 'green', removed: 'red' }
  if (err) return <div><div className="alert alert-danger">{err}</div></div>
  if (rows.length < 2) {
    return (
      <div>
        <div className="page-head"><div><span className="kicker">Compare</span><h1>Invoice comparison</h1><p className="sub">Compare fields, line items and credit notes between two stored invoices.</p></div></div>
        <div className="empty-state">
          <div className="empty-badge" aria-hidden="true">{IconCompare()}</div>
          <span className="kicker">Need two invoices</span>
          <h3>Upload at least two invoices to compare</h3>
          <p>The comparison needs two processed invoices. Upload another, then come back here.</p>
        </div>
      </div>
    )
  }
  return (
    <div>
      <div className="page-head">
        <div><span className="kicker">Compare</span><h1>Invoice comparison</h1><p className="sub">Field, price, quantity and credit-note differences between two invoices.</p></div>
        {initialPair?.left ? <div className="page-actions"><button type="button" className="btn" onClick={() => onOpen?.(leftId)}>Back to invoice #{leftId}</button></div> : null}
      </div>
      <div className="compare-pickers">
        <label className="compare-pick"><span>Left invoice</span>
          <select className="select" value={leftId} onChange={(e) => setLeftId(e.target.value)}>
            {rows.map((r) => <option key={r.id} value={r.id} disabled={String(r.id) === String(rightId)}>{option(r)}</option>)}
          </select>
        </label>
        <span className="compare-vs">vs</span>
        <label className="compare-pick"><span>Right invoice</span>
          <select className="select" value={rightId} onChange={(e) => setRightId(e.target.value)}>
            {rows.map((r) => <option key={r.id} value={r.id} disabled={String(r.id) === String(leftId)}>{option(r)}</option>)}
          </select>
        </label>
      </div>
      {!diff ? <p className="muted">Choose two different invoices.</p> : (
        <>
          <div className="compare-summary">
            <Badge tone={diff.summary.likely_duplicate ? 'red' : 'grey'}>{diff.summary.likely_duplicate ? 'Same vendor and invoice number' : 'Different document identity'}</Badge>
            <Badge tone={diff.summary.same_vendor ? 'blue' : 'grey'}>{diff.summary.same_vendor ? 'Same vendor' : 'Different vendor'}</Badge>
            <span className="small muted">Total change <strong className="num">{diff.summary.total_delta === null ? '—' : fmtMoney(diff.summary.total_delta, rightCurrency)}</strong></span>
            <button type="button" className="btn btn-sm" onClick={() => onOpen?.(leftId)}>Open left</button>
            <button type="button" className="btn btn-sm" onClick={() => onOpen?.(rightId)}>Open right</button>
          </div>
          <Card title="Field-level differences">
            <table className="tbl compare-fields">
              <thead><tr><th>Field</th><th>Left</th><th>Right</th><th className="right">Delta</th></tr></thead>
              <tbody>
                {diff.fields.map((field) => {
                  const moneyField = ['subtotal', 'vat_amount', 'total'].includes(field.field)
                  return (
                    <tr key={field.field}>
                      <td data-label="Field" className="compare-field-name">{field.label}</td>
                      <td data-label="Left" className={field.same ? '' : 'changed-value'}>{display(field, 'left')}</td>
                      <td data-label="Right" className={field.same ? '' : 'changed-value'}>{display(field, 'right')}</td>
                      <td data-label="Delta" className="right">
                        {field.same ? <span className="faint">—</span>
                          : moneyField && field.delta !== undefined && field.delta !== null
                            ? <span className="num compare-delta">{fmtMoney(field.delta, rightCurrency)}</span>
                            : <Badge tone="amber">Changed</Badge>}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </Card>
          <div className="compare-grid">
            <Card title="Line-item comparison" action={
              <div className="compare-line-tools">
                <span className="small faint">{changedLines.length} changed</span>
                <div className="segmented compare-filter" role="group" aria-label="Line item filter">
                  <button type="button" className={`seg ${changedOnly ? '' : 'on'}`} onClick={() => setChangedOnly(false)}>All items</button>
                  <button type="button" className={`seg ${changedOnly ? 'on' : ''}`} onClick={() => setChangedOnly(true)}>Changed only</button>
                </div>
              </div>
            }>
              <table className="tbl compare-lines">
                <colgroup><col /><col /><col /><col /></colgroup>
                <thead><tr><th>Item</th><th>Left</th><th>Right</th><th>Change</th></tr></thead>
                <tbody>
                  {visibleLines.length ? visibleLines.map((row, i) => (
                    <tr key={i}>
                      <td data-label="Item"><span className="line-name">{row.description || '—'}</span></td>
                      <td data-label="Left">
                        {row.left ? (
                          <><span className="line-amount num">{money(row.left.amount, leftCurrency)}</span><span className="line-sub num">{row.left.qty ?? '—'} × {money(row.left.unit_price, leftCurrency)}</span></>
                        ) : <span className="faint">—</span>}
                      </td>
                      <td data-label="Right">
                        {row.right ? (
                          <><span className="line-amount num">{money(row.right.amount, rightCurrency)}</span><span className="line-sub num">{row.right.qty ?? '—'} × {money(row.right.unit_price, rightCurrency)}</span></>
                        ) : <span className="faint">—</span>}
                      </td>
                      <td data-label="Change">
                        <Badge tone={changeTone[row.change] || 'grey'}>{row.change}</Badge>
                        {row.changed?.length ? (
                          <span className="change-deltas small faint">
                            {row.changed.map((kind) => {
                              if (kind === 'quantity') return `qty ${row.qty_delta > 0 ? '+' : ''}${row.qty_delta}`
                              if (kind === 'price') return `unit ${fmtMoney(row.unit_delta, rightCurrency)}`
                              return `amount ${fmtMoney(row.amount_delta, rightCurrency)}`
                            }).join(' · ')}
                          </span>
                        ) : null}
                      </td>
                    </tr>
                  )) : (
                    <tr><td colSpan={4}><span className="muted small">No line items changed.</span></td></tr>
                  )}
                </tbody>
              </table>
            </Card>
            <div className="stack">
              <Card title="Duplicate line items">
                {diff.duplicate_line_items.left.length === 0 && diff.duplicate_line_items.right.length === 0 ? <p className="muted small">No repeated line descriptions in either invoice.</p> : (
                  <div className="compare-dupes">
                    <div><strong>Left</strong>{diff.duplicate_line_items.left.length ? diff.duplicate_line_items.left.map((d) => <span className="dupe-row" key={d.description}><span>{d.description}</span><span className="num">×{d.count}</span></span>) : <span className="muted small">None</span>}</div>
                    <div><strong>Right</strong>{diff.duplicate_line_items.right.length ? diff.duplicate_line_items.right.map((d) => <span className="dupe-row" key={d.description}><span>{d.description}</span><span className="num">×{d.count}</span></span>) : <span className="muted small">None</span>}</div>
                  </div>
                )}
              </Card>
              <Card title="Credit note matching">
                <div className={`credit-match ${diff.credit_note.matched ? 'ok' : diff.credit_note.applicable ? 'bad' : ''}`}>
                  <strong>{diff.credit_note.matched ? 'Matched' : diff.credit_note.applicable ? 'Not matched' : 'Not applicable'}</strong>
                  <p>{diff.credit_note.reason}</p>
                  {diff.credit_note.credit_total !== undefined ? <p className="small num">Credit {diff.credit_note.credit_total} · Invoice {diff.credit_note.invoice_total}</p> : null}
                </div>
              </Card>
            </div>
          </div>
        </>
      )}
    </div>
  )
}

/* ---------------------------------------------------------------- invoice chat */
function inlineMarkdown(text, keyPrefix = 'i') {
  const nodes = []
  const pattern = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*]+\*|\[[^\]]+\]\([^)]+\))/g
  let last = 0
  let match
  let index = 0
  while ((match = pattern.exec(text)) !== null) {
    if (match.index > last) nodes.push(text.slice(last, match.index))
    const token = match[0]
    if (token.startsWith('**')) nodes.push(<strong key={`${keyPrefix}-b-${index}`}>{token.slice(2, -2)}</strong>)
    else if (token.startsWith('`')) nodes.push(<code key={`${keyPrefix}-c-${index}`}>{token.slice(1, -1)}</code>)
    else if (token.startsWith('*')) nodes.push(<em key={`${keyPrefix}-e-${index}`}>{token.slice(1, -1)}</em>)
    else {
      const link = token.match(/^\[([^\]]+)\]\(([^)]+)\)$/)
      if (link && /^https?:\/\//i.test(link[2])) nodes.push(<a key={`${keyPrefix}-a-${index}`} href={link[2]} target="_blank" rel="noreferrer">{link[1]}</a>)
      else nodes.push(link ? link[1] : token)
    }
    last = match.index + token.length
    index += 1
  }
  if (last < text.length) nodes.push(text.slice(last))
  return nodes
}

function MarkdownText({ text }) {
  const lines = String(text || '').split('\n')
  const nodes = []
  let code = null
  lines.forEach((line, index) => {
    if (line.trim().startsWith('```')) {
      if (code === null) { code = [] }
      else {
        nodes.push(<pre className="md-code" key={`code-${index}`}>{code.join('\n')}</pre>)
        code = null
      }
      return
    }
    if (code !== null) { code.push(line); return }
    if (!line.trim()) return
    const heading = line.match(/^(#{1,3})\s+(.*)$/)
    if (heading) {
      nodes.push(<div className={`md-h md-h${heading[1].length}`} key={`h-${index}`}>{inlineMarkdown(heading[2], `h${index}`)}</div>)
      return
    }
    const bullet = line.match(/^\s*[-*]\s+(.*)$/)
    if (bullet) {
      nodes.push(<div className="md-li" key={`li-${index}`}>{inlineMarkdown(bullet[1], `l${index}`)}</div>)
      return
    }
    const numbered = line.match(/^\s*\d+\.\s+(.*)$/)
    if (numbered) {
      nodes.push(<div className="md-li md-li-number" key={`ol-${index}`}>{inlineMarkdown(numbered[1], `o${index}`)}</div>)
      return
    }
    nodes.push(<p className="md-p" key={`p-${index}`}>{inlineMarkdown(line, `p${index}`)}</p>)
  })
  if (code !== null && code.length) nodes.push(<pre className="md-code" key="code-end">{code.join('\n')}</pre>)
  return <>{nodes}</>
}

function InvoiceChat({ invoiceId }) {
  const [messages, setMessages] = useState([])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [loadingHistory, setLoadingHistory] = useState(true)
  const queue = useRef('')
  const pumping = useRef(false)
  const streamDone = useRef(false)
  const timer = useRef(null)
  const logRef = useRef(null)

  useEffect(() => {
    let alive = true
    setMessages([]); setLoadingHistory(true); setErr('')
    api.chatHistory(invoiceId)
      .then((data) => {
        if (!alive) return
        setMessages((data.messages || []).map((m) => ({ role: m.role, content: m.content })))
      })
      .catch((e) => { if (alive) setErr(String(e.message || e)) })
      .finally(() => { if (alive) setLoadingHistory(false) })
    return () => { alive = false }
  }, [invoiceId])

  useEffect(() => {
    if (logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight
  }, [messages, busy])

  const clear = async () => {
    setErr('')
    try { await api.clearChat(invoiceId); setMessages([]) } catch (e) { setErr(String(e.message || e)) }
  }

  useEffect(() => () => { if (timer.current) clearTimeout(timer.current) }, [])

  const pump = () => {
    if (pumping.current) return
    pumping.current = true
    const step = () => {
      if (!queue.current) {
        pumping.current = false
        if (streamDone.current) { streamDone.current = false; setBusy(false) }
        return
      }
      const take = queue.current.slice(0, 2)
      queue.current = queue.current.slice(2)
      setMessages((prev) => {
        if (!prev.length) return prev
        const next = [...prev]
        next[next.length - 1] = { ...next[next.length - 1], content: next[next.length - 1].content + take }
        return next
      })
      timer.current = setTimeout(step, 12)
    }
    step()
  }

  const send = async (event) => {
    event.preventDefault()
    const text = input.trim()
    if (!text || busy) return
    const history = messages.map(({ role, content }) => ({ role, content })).filter((m) => m.content)
    setMessages((prev) => [...prev, { role: 'user', content: text }, { role: 'assistant', content: '' }])
    setInput(''); setErr(''); setBusy(true)
    queue.current = ''; streamDone.current = false
    try {
      const res = await fetch(`/api/invoices/${invoiceId}/chat`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: text, history }),
      })
      if (!res.ok || !res.body) {
        let message = `AI chat failed (${res.status}).`
        try { const body = await res.json(); message = body.detail || message } catch { /* keep */ }
        throw new Error(message)
      }
      const reader = res.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      while (true) {
        const { value, done } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const events = buffer.split('\n\n')
        buffer = events.pop() || ''
        for (const item of events) {
          const line = item.split('\n').find((row) => row.startsWith('data:'))
          if (!line) continue
          const payload = line.slice(5).trim()
          if (payload === '[DONE]') continue
          try {
            const chunk = JSON.parse(payload)
            if (chunk.error) { setErr(chunk.error); continue }
            if (chunk.delta) { queue.current += chunk.delta; pump() }
          } catch { /* ignore malformed keepalive */ }
        }
      }
      streamDone.current = true
      pump()
      if (!queue.current && !pumping.current) setBusy(false)
    } catch (e) {
      setErr(String(e.message || e)); setBusy(false)
    }
  }

  return (
    <Card title="Ask about this invoice" action={<div className="row"><Badge tone="blue">Claude Haiku</Badge><button type="button" className="btn btn-sm" onClick={clear} disabled={busy || loadingHistory || !messages.length}>Clear</button></div>}>
      <div className="chat-log" ref={logRef}>
        {loadingHistory ? (
          <p className="muted small">Loading conversation…</p>
        ) : messages.length === 0 ? (
          <p className="muted small">Ask about fields, checks, duplicates, supplier identity or layout. Answers stay inside this invoice.</p>
        ) : messages.map((message, index) => (
          <div key={index} className={`chat-msg ${message.role} ${busy && index === messages.length - 1 ? 'typing' : ''}`}>
            {message.role === 'assistant'
              ? (message.content ? <MarkdownText text={message.content} /> : (busy ? '' : 'No answer returned.'))
              : message.content}
          </div>
        ))}
      </div>
      {err ? <div className="alert alert-danger" style={{ marginTop: 8 }}>{err}</div> : null}
      <form className="chat-form" onSubmit={send}>
        <input className="input" value={input} onChange={(e) => setInput(e.target.value)} placeholder="Ask about this invoice…" disabled={busy} aria-label="Ask about this invoice" />
        <button type="submit" className="btn btn-primary" disabled={busy || !input.trim()}>{busy ? 'Thinking…' : 'Send'}</button>
      </form>
      <p className="chat-note">Conversation is saved with this invoice. It stays scoped to this document and never approves or rejects.</p>
    </Card>
  )
}

/* ---------------------------------------------------------------- organization */
function OrganizationOverview({ refreshKey, onOpenSupplier, onOpenTemplate, onOpenInvoice }) {
  const [data, setData] = useState(null); const [err, setErr] = useState(''); const [busy, setBusy] = useState(false)
  const load = useCallback(async () => {
    try { setData(await api.orgOverview()); setErr('') } catch (e) { setErr(String(e.message || e)) }
  }, [])
  useEffect(() => { load() }, [load, refreshKey])
  const recompute = async () => {
    setBusy(true); setErr('')
    try { await api.recomputeOrganization(); await load() } catch (e) { setErr(String(e.message || e)) } finally { setBusy(false) }
  }
  if (err) return <div><div className="alert alert-danger">{err}</div></div>
  if (!data) return <p className="muted">Loading organization…</p>
  const { counts, suppliers, templates, unassigned } = data
  const attention = counts.unassigned + counts.uncertain
  if (!counts.total) {
    return (
      <div>
        <div className="page-head"><div><span className="kicker">Organize</span><h1>Organization</h1><p className="sub">Suppliers, layouts and the invoices that still need attention.</p></div></div>
        <div className="empty-state">
          <div className="empty-badge" aria-hidden="true">{IconOrg()}</div>
          <span className="kicker">Nothing to organize</span>
          <h3>Upload an invoice to start</h3>
          <p>Supplier and layout suggestions appear after an invoice has been read and validated.</p>
        </div>
      </div>
    )
  }
  return (
    <div className="org-page">
      <div className="page-head">
        <div><span className="kicker">Organize</span><h1>Organization</h1><p className="sub">Supplier identity, layout fingerprints and the invoices that still need a human.</p></div>
        <div className="page-actions"><button type="button" className="btn" disabled={busy} onClick={recompute}>{busy ? 'Recomputing…' : 'Recompute organization'}</button></div>
      </div>
      <div className="metric-strip">
        <div className="metric-cell"><span className="metric-label">Invoices</span><span className="metric-value num">{counts.total}</span></div>
        <div className="metric-cell"><span className="metric-label">Suppliers</span><span className="metric-value num">{counts.suppliers}</span></div>
        <div className="metric-cell"><span className="metric-label">Templates</span><span className="metric-value num">{counts.templates}</span></div>
        <div className="metric-cell"><span className="metric-label">Needs attention</span><span className={`metric-value num ${attention ? '' : 'zero'}`}>{attention}</span></div>
      </div>
      <div className="org-grid">
        <Card title="Top suppliers">
          {suppliers.length ? <div className="org-list">{suppliers.map((s) => (
            <button type="button" className="org-row" key={s.id} onClick={() => onOpenSupplier(s.id)}>
              <span className="org-main"><strong>{s.display_name}</strong><span className="small faint">{s.tax_id || 'No tax id'} · {s.template_count || 0} layout(s)</span></span>
              <span className="org-count num">{s.invoice_count}</span>
            </button>
          ))}</div> : <p className="muted small">No suppliers recognized yet.</p>}
        </Card>
        <Card title="Top templates">
          {templates.length ? <div className="org-list">{templates.map((t) => (
            <button type="button" className="org-row" key={t.id} onClick={() => onOpenTemplate(t.id)}>
              <span className="org-main"><strong>{t.label}</strong><span className="small faint">{t.fingerprint} · {t.supplier_count || 0} supplier(s)</span></span>
              <span className="org-count num">{t.invoice_count}</span>
            </button>
          ))}</div> : <p className="muted small">No templates recognized yet.</p>}
        </Card>
        <Card title="Needs attention" action={<span className="small faint">{counts.unassigned} unassigned · {counts.uncertain} unconfirmed</span>}>
          {unassigned.length ? <div className="org-list">{unassigned.map((inv) => (
            <button type="button" className="org-row" key={inv.id} onClick={() => onOpenInvoice(inv.id)}>
              <span className="org-main"><strong>{inv.vendor || 'Unread invoice'}</strong><span className="small faint">{inv.invoice_no || 'No number'} · {inv.filename}</span></span>
              <span className="org-count num">{fmtMoney(inv.total, inv.currency)}</span>
            </button>
          ))}</div> : <p className="muted small">No unassigned invoices.</p>}
        </Card>
        <Card title="Currency mix">
          <div className="org-currency">{counts.currencies.length ? counts.currencies.map((c) => (
            <div className="org-currency-row" key={c.currency}><span>{c.currency}</span><strong className="num">{c.n}</strong></div>
          )) : <p className="muted small">No currency data.</p>}</div>
        </Card>
      </div>
    </div>
  )
}

function SuppliersPage({ refreshKey, onOpen }) {
  const [rows, setRows] = useState([]); const [err, setErr] = useState(''); const [loading, setLoading] = useState(true)
  useEffect(() => { api.listSuppliers().then(setRows).catch((e) => setErr(String(e.message || e))).finally(() => setLoading(false)) }, [refreshKey])
  return (
    <div className="org-page">
      <div className="page-head"><div><span className="kicker">Organize</span><h1>Suppliers</h1><p className="sub">Recognized supplier identities. Name variations are normalized for matching, originals are preserved.</p></div></div>
      {err ? <div className="alert alert-danger">{err}</div> : null}
      {loading ? <p className="muted">Loading…</p> : rows.length === 0 ? <p className="muted">No suppliers recognized yet.</p> : (
        <div className="table-wrap">
          <table className="tbl">
            <thead><tr><th>Supplier</th><th>Tax ID</th><th className="right">Invoices</th><th className="right">Templates</th><th>Status</th></tr></thead>
            <tbody>{rows.map((s) => (
              <tr key={s.id} onClick={() => onOpen(s.id)} style={{ cursor: 'pointer' }}>
                <td data-label="Supplier"><strong>{s.display_name}</strong><span className="small faint" style={{ display: 'block' }}>{s.normalized_name}</span></td>
                <td data-label="Tax ID" className="num">{s.tax_id || '—'}</td>
                <td data-label="Invoices" className="right num">{s.invoice_count}</td>
                <td data-label="Templates" className="right num">{s.template_count}</td>
                <td data-label="Status">{s.confirmed_count ? <Badge tone="green">Manually confirmed</Badge> : <Badge tone="grey">Automatic</Badge>}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function SupplierDetailPage({ id, onBack, onOpenInvoice, refreshKey }) {
  const [data, setData] = useState(null); const [err, setErr] = useState('')
  useEffect(() => { api.getSupplier(id).then(setData).catch((e) => setErr(String(e.message || e))) }, [id, refreshKey])
  if (err) return <div><div className="alert alert-danger">{err}</div><div className="mt-3"><button type="button" className="btn" onClick={onBack}>Back</button></div></div>
  if (!data) return <p className="muted">Loading…</p>
  const { supplier, invoices, templates } = data
  return (
    <div className="org-page">
      <div className="page-head">
        <div><span className="kicker">Supplier</span><h1>{supplier.display_name}</h1><p className="sub">{supplier.tax_id || 'No tax id'} · {invoices.length} invoice(s)</p></div>
        <div className="row"><button type="button" className="btn" onClick={onBack}>All suppliers</button></div>
      </div>
      <div className="org-detail-head">
        <Badge tone="blue">{supplier.normalized_name}</Badge>
        {templates.map((t) => <Badge key={t.id} tone="grey">{t.label}</Badge>)}
      </div>
      <div className="table-wrap" style={{ marginTop: 14 }}>
        <table className="tbl">
          <thead><tr><th>Invoice</th><th>Vendor</th><th>Date</th><th className="right">Amount</th><th>Status</th><th>Organization</th></tr></thead>
          <tbody>{invoices.map((inv) => (
            <tr key={inv.id} onClick={() => onOpenInvoice(inv.id)} style={{ cursor: 'pointer' }}>
              <td data-label="Invoice" className="num">{inv.invoice_no || 'No number'}<span className="small faint" style={{ display: 'block' }}>{inv.filename}</span></td>
              <td data-label="Vendor">{inv.extraction?.vendor || '—'}</td>
              <td data-label="Date" className="num">{inv.extraction?.invoice_date || '—'}</td>
              <td data-label="Amount" className="right num">{fmtMoney(inv.total, inv.currency)}</td>
              <td data-label="Status"><StatusBadge status={displayStateOf(inv)} /></td>
              <td data-label="Organization">{inv.supplier_confirmed ? <Badge tone="green">Confirmed</Badge> : <Badge tone="amber">Suggested</Badge>}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>
    </div>
  )
}

function TemplatesPage({ refreshKey, onOpen }) {
  const [rows, setRows] = useState([]); const [err, setErr] = useState(''); const [loading, setLoading] = useState(true)
  useEffect(() => { api.listTemplates().then(setRows).catch((e) => setErr(String(e.message || e))).finally(() => setLoading(false)) }, [refreshKey])
  return (
    <div className="org-page">
      <div className="page-head"><div><span className="kicker">Organize</span><h1>Templates</h1><p className="sub">Deterministic structural fingerprints. Values, currency and supplier are not part of the layout.</p></div></div>
      {err ? <div className="alert alert-danger">{err}</div> : null}
      {loading ? <p className="muted">Loading…</p> : rows.length === 0 ? <p className="muted">No templates recognized yet.</p> : (
        <div className="table-wrap">
          <table className="tbl">
            <thead><tr><th>Template</th><th>Fingerprint</th><th className="right">Invoices</th><th className="right">Suppliers</th><th>Created</th></tr></thead>
            <tbody>{rows.map((t) => (
              <tr key={t.id} onClick={() => onOpen(t.id)} style={{ cursor: 'pointer' }}>
                <td data-label="Template"><strong>{t.label}</strong></td>
                <td data-label="Fingerprint" className="num">{t.fingerprint}</td>
                <td data-label="Invoices" className="right num">{t.invoice_count}</td>
                <td data-label="Suppliers" className="right num">{t.supplier_count}</td>
                <td data-label="Created" className="small faint">{t.created_at}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function TemplateDetailPage({ id, onBack, onOpenInvoice, refreshKey }) {
  const [data, setData] = useState(null); const [err, setErr] = useState('')
  useEffect(() => { api.getTemplate(id).then(setData).catch((e) => setErr(String(e.message || e))) }, [id, refreshKey])
  if (err) return <div><div className="alert alert-danger">{err}</div><div className="mt-3"><button type="button" className="btn" onClick={onBack}>Back</button></div></div>
  if (!data) return <p className="muted">Loading…</p>
  const { template, invoices, suppliers } = data
  let features = []
  try { features = JSON.parse(template.features_json || '[]') } catch { features = [] }
  return (
    <div className="org-page">
      <div className="page-head">
        <div><span className="kicker">Template</span><h1>{template.label}</h1><p className="sub">{template.fingerprint} · {invoices.length} invoice(s) · {suppliers.length} supplier(s)</p></div>
        <div className="row"><button type="button" className="btn" onClick={onBack}>All templates</button></div>
      </div>
      <Card title="Structural features">
        <div className="org-features">{features.map((f) => <Badge key={f} tone="grey">{f}</Badge>)}</div>
      </Card>
      <Card title="Suppliers sharing this layout">
        {suppliers.length ? <div className="org-list">{suppliers.map((s) => (
          <div className="org-row static" key={s.id}><span className="org-main"><strong>{s.display_name}</strong></span><span className="org-count num">{s.invoice_count}</span></div>
        ))}</div> : <p className="muted small">No supplier data.</p>}
      </Card>
      <div className="table-wrap" style={{ marginTop: 14 }}>
        <table className="tbl">
          <thead><tr><th>Invoice</th><th>Vendor</th><th>Date</th><th className="right">Amount</th><th>Status</th></tr></thead>
          <tbody>{invoices.map((inv) => (
            <tr key={inv.id} onClick={() => onOpenInvoice(inv.id)} style={{ cursor: 'pointer' }}>
              <td data-label="Invoice" className="num">{inv.invoice_no || 'No number'}<span className="small faint" style={{ display: 'block' }}>{inv.filename}</span></td>
              <td data-label="Vendor">{inv.extraction?.vendor || '—'}</td>
              <td data-label="Date" className="num">{inv.extraction?.invoice_date || '—'}</td>
              <td data-label="Amount" className="right num">{fmtMoney(inv.total, inv.currency)}</td>
              <td data-label="Status"><StatusBadge status={displayStateOf(inv)} /></td>
            </tr>
          ))}</tbody>
        </table>
      </div>
    </div>
  )
}

function ReferenceDiscovery({ refreshKey, onOpenInvoice, onCompare }) {
  const [rows, setRows] = useState([]); const [refId, setRefId] = useState(''); const [data, setData] = useState(null)
  const [err, setErr] = useState(''); const [loading, setLoading] = useState(true)
  useEffect(() => {
    api.list().then((list) => {
      setRows(list)
      const first = list.find((r) => r.processing_state === 'completed')
      if (first) setRefId(String(first.id))
    }).catch((e) => setErr(String(e.message || e))).finally(() => setLoading(false))
  }, [refreshKey])
  useEffect(() => {
    if (!refId) { setData(null); return undefined }
    let alive = true
    api.similarInvoices(refId)
      .then((d) => { if (alive) { setData(d); setErr('') } })
      .catch((e) => { if (alive) setErr(String(e.message || e)) })
    return () => { alive = false }
  }, [refId])
  const reference = rows.find((r) => String(r.id) === String(refId))
  const option = (r) => `#${r.id} · ${r.vendor || 'Unread'} · ${r.invoice_no || 'No number'} · ${fmtMoney(r.total, r.currency)}`
  const tone = { high: 'green', medium: 'amber', low: 'grey' }
  if (loading) return <p className="muted">Loading…</p>
  if (!rows.length) return <div className="empty-state"><div className="empty-badge">{IconReference()}</div><span className="kicker">Reference discovery</span><h3>No invoices to compare</h3><p>Upload an invoice first.</p></div>
  return (
    <div className="org-page">
      <div className="page-head"><div><span className="kicker">Organize</span><h1>Reference discovery</h1><p className="sub">Find invoices similar to a reference by supplier, layout, currency and document type. The reference is never changed.</p></div></div>
      <div className="compare-pickers">
        <label className="compare-pick"><span>Reference invoice</span>
          <select className="select" value={refId} onChange={(e) => setRefId(e.target.value)}>
            {rows.filter((r) => r.processing_state === 'completed').map((r) => <option key={r.id} value={r.id}>{option(r)}</option>)}
          </select>
        </label>
        <span className="compare-vs">ref</span>
        <div className="compare-pick"><span>Reference</span><span className="org-reference">{reference ? `${reference.vendor || '—'} · ${reference.invoice_no || '—'}` : '—'}</span></div>
      </div>
      {err ? <div className="alert alert-danger">{err}</div> : null}
      {data?.insufficient_evidence ? <div className="alert alert-warn" style={{ marginBottom: 14 }}>There is not enough supplier or layout evidence on this invoice to rank similar documents confidently.</div> : null}
      {!data || data.results.length === 0 ? <p className="muted">No similar invoices found.</p> : (
        <div className="similar-list">
          {data.results.map((result) => (
            <div className="similar-item" key={result.invoice.id}>
              <div className="similar-main">
                <strong>{result.invoice.vendor || 'Unread invoice'}</strong>
                <span className="small muted">{result.invoice.invoice_no || 'No number'} · {result.invoice.filename} · {fmtMoney(result.invoice.total, result.invoice.currency)}</span>
                <div className="signal-row">{result.signals.map((s) => <Badge key={s} tone="blue">{s}</Badge>)}</div>
                {result.differences.length ? <div className="signal-row differences">{result.differences.map((d) => <span key={d} className="small faint">{d}</span>)}</div> : null}
              </div>
              <div className="similar-actions">
                <Badge tone={tone[result.band]}>{result.band} · {Math.round(result.score * 100)}%</Badge>
                <button type="button" className="btn btn-sm" onClick={() => onOpenInvoice(result.invoice.id)}>Open</button>
                <button type="button" className="btn btn-sm" onClick={() => onCompare?.(reference.id, result.invoice.id)}>Compare</button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

/* ---------------------------------------------------------------- batches */
const fmtBytes = (bytes) => {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

const FILE_TYPES = ['.pdf', '.png', '.jpg', '.jpeg']
const MAX_FILE_BYTES = 10 * 1024 * 1024

function validateBatchFile(file) {
  const suffix = `.${(file.name.split('.').pop() || '').toLowerCase()}`
  if (!FILE_TYPES.includes(suffix)) return 'Unsupported type. Use PDF, PNG or JPG.'
  if (!file.size) return 'File is empty.'
  if (file.size > MAX_FILE_BYTES) return 'File is larger than 10 MB.'
  return null
}

function BatchUpload({ onDone }) {
  const [items, setItems] = useState([])
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [serverErrors, setServerErrors] = useState([])
  const [maxFiles, setMaxFiles] = useState(50)
  const [over, setOver] = useState(false)
  useEffect(() => { api.health().then((h) => h?.max_batch_files && setMaxFiles(h.max_batch_files)) }, [])
  const add = (fileList) => {
    const incoming = Array.from(fileList || [])
    if (!incoming.length) return
    setErr('')
    setServerErrors([])
    setItems((current) => [
      ...current,
      ...incoming.map((file) => ({
        id: `${file.name}-${file.size}-${file.lastModified}-${Math.random()}`,
        file,
        error: validateBatchFile(file),
      })),
    ])
  }
  const remove = (id) => setItems((current) => current.filter((item) => item.id !== id))
  const valid = items.filter((item) => !item.error)
  const tooMany = items.length > maxFiles
  const submit = async () => {
    if (!valid.length || tooMany) return
    setBusy(true); setErr(''); setServerErrors([])
    try {
      const batch = await api.createBatch(valid.map((item) => item.file))
      onDone(batch)
    } catch (e) {
      setErr(String(e.message || e))
      setServerErrors(e.errors || [])
    } finally { setBusy(false) }
  }
  return (
    <div>
      <div className="page-head">
        <div><span className="kicker">Batch intake</span><h1>New batch</h1><p className="sub">Drop a stack of invoices. Every valid file gets its own invoice and job.</p></div>
        <div className="page-actions"><span className="scope-pill"><span className="dot" />Limit {maxFiles} files</span></div>
      </div>
      {err ? <div className="alert alert-danger" style={{ marginBottom: 12 }}>{err}</div> : null}
      {tooMany ? <div className="alert alert-warn" style={{ marginBottom: 12 }}>This batch has {items.length} files. The limit is {maxFiles}. Remove some before uploading.</div> : null}
      <div className="upload-grid">
        <Card>
          <div className={`dropzone ${over ? 'over' : ''}`}
            onClick={() => document.getElementById('batch-files')?.click()}
            onDragOver={(e) => { e.preventDefault(); setOver(true) }}
            onDragLeave={() => setOver(false)}
            onDrop={(e) => { e.preventDefault(); setOver(false); add(e.dataTransfer.files) }}>
            <span className="drop-mark" aria-hidden="true" />
            <strong>{busy ? 'Uploading batch…' : 'Drop invoices here'}</strong>
            <span className="small muted">PDF, PNG or JPG. Up to 10 MB each. Click to browse.</span>
            <input id="batch-files" type="file" accept=".pdf,.png,.jpg,.jpeg" multiple hidden onChange={(e) => { add(e.target.files); e.target.value = '' }} />
          </div>
          {serverErrors.length ? (
            <div className="batch-errors">
              {serverErrors.map((e, i) => <div key={i}><strong>{e.filename}</strong><span>{e.error}</span></div>)}
            </div>
          ) : null}
          <div className="row mt-3">
            <button type="button" className="btn btn-primary" disabled={busy || !valid.length || tooMany} onClick={submit}>
              {busy ? 'Uploading…' : `Upload ${valid.length || ''} file${valid.length === 1 ? '' : 's'}`}
            </button>
            <span className="small faint">{items.length - valid.length ? `${items.length - valid.length} file(s) excluded` : 'Nothing is uploaded until you press upload'}</span>
          </div>
        </Card>
        <Card title={`Selected files (${items.length})`}>
          {items.length === 0 ? <p className="muted small">No files selected yet.</p> : (
            <div className="batch-file-list">
              {items.map((item) => (
                <div className={`batch-file ${item.error ? 'invalid' : ''}`} key={item.id}>
                  <span className="batch-file-icon" aria-hidden="true">{item.error ? '!' : '✓'}</span>
                  <span className="batch-file-main">
                    <strong>{item.file.name}</strong>
                    <span className={`small ${item.error ? 'danger-text' : 'faint'}`}>{item.error || fmtBytes(item.file.size)}</span>
                  </span>
                  <button type="button" className="btn btn-sm" onClick={() => remove(item.id)} aria-label={`Remove ${item.file.name}`}>Remove</button>
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>
    </div>
  )
}

function Batches({ onOpen, onNew, refreshKey }) {
  const [rows, setRows] = useState([]); const [err, setErr] = useState(''); const [loading, setLoading] = useState(true)
  const load = useCallback(async () => {
    try { setRows(await api.listBatches()); setErr('') } catch (e) { setErr(String(e.message || e)) } finally { setLoading(false) }
  }, [])
  useEffect(() => { load() }, [load, refreshKey])
  useEffect(() => { const t = setInterval(load, 5000); return () => clearInterval(t) }, [load])
  return (
    <div>
      <div className="page-head">
        <div><span className="kicker">Batches</span><h1>Batches</h1><p className="sub">Every group of invoices, with progress and failures.</p></div>
        <div className="page-actions"><button type="button" className="btn btn-primary" onClick={onNew}>New batch</button></div>
      </div>
      {err ? <div className="alert alert-danger" style={{ marginBottom: 12 }}>{err}</div> : null}
      {loading ? <p className="muted">Loading…</p> : rows.length === 0 ? (
        <div className="empty-state">
          <div className="empty-badge" aria-hidden="true">{IconStack()}</div>
          <span className="kicker">No batches yet</span>
          <h3>Upload a batch of invoices</h3>
          <p>Each file becomes its own invoice and job. One failure will not stop the batch.</p>
          <div className="empty-actions"><button type="button" className="btn btn-primary" onClick={onNew}>Upload a batch</button></div>
        </div>
      ) : (
        <div className="table-wrap">
          <table className="tbl batch-list">
            <thead><tr><th>Batch</th><th>Created</th><th className="right">Files</th><th className="right">Processing</th><th className="right">Completed</th><th className="right">Failed</th><th className="right">Ready</th><th className="right">Review</th><th className="right">Blocked</th><th aria-label="Open"></th></tr></thead>
            <tbody>
              {rows.map((b) => (
                <tr key={b.id} onClick={() => onOpen(b.id)}>
                  <td data-label="Batch"><strong>#{b.id}</strong></td>
                  <td data-label="Created" className="small muted">{b.created_at}</td>
                  <td data-label="Files" className="right num">{b.document_count}</td>
                  <td data-label="Processing" className="right num">{b.counts.queued + b.counts.processing}</td>
                  <td data-label="Completed" className="right num">{b.counts.completed}</td>
                  <td data-label="Failed" className="right num">{b.counts.failed}</td>
                  <td data-label="Ready" className="right num">{b.counts.ready}</td>
                  <td data-label="Review" className="right num">{b.counts.needs_review}</td>
                  <td data-label="Blocked" className="right num">{b.counts.blocked}</td>
                  <td className="req-chev" aria-hidden="true">→</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function BatchDetail({ id, onBack, onOpenInvoice, refreshKey }) {
  const [batch, setBatch] = useState(null); const [err, setErr] = useState(''); const [retrying, setRetrying] = useState(null)
  const load = useCallback(async () => {
    try { setBatch(await api.getBatch(id)); setErr('') } catch (e) { setErr(String(e.message || e)) }
  }, [id])
  useEffect(() => { load() }, [load, refreshKey])
  const active = batch && (batch.counts.queued || batch.counts.processing)
  useEffect(() => {
    if (!active) return undefined
    const t = setInterval(load, 2500)
    return () => clearInterval(t)
  }, [active, load])
  const retry = async (invoiceId) => {
    setRetrying(invoiceId); setErr('')
    try { await api.reRead(invoiceId); await load() } catch (e) { setErr(String(e.message || e)) } finally { setRetrying(null) }
  }
  if (err && !batch) return <div><div className="alert alert-danger">{err}</div><div className="mt-3"><button type="button" className="btn" onClick={onBack}>Back</button></div></div>
  if (!batch) return <p className="muted">Loading…</p>
  const c = batch.counts
  const cells = [
    ['Files', c.uploaded], ['Queued', c.queued], ['Processing', c.processing], ['Completed', c.completed],
    ['Failed', c.failed], ['Ready', c.ready], ['In review', c.needs_review], ['Blocked', c.blocked],
  ]
  return (
    <div>
      <div className="page-head">
        <div><span className="kicker">Batch</span><h1>Batch #{batch.id}</h1><p className="sub">{batch.document_count} file(s) · created {batch.created_at}{batch.creator ? ` · ${batch.creator}` : ''}</p></div>
        <div className="row"><button type="button" className="btn" onClick={load}>Refresh</button><button type="button" className="btn" onClick={onBack}>All batches</button></div>
      </div>
      {err ? <div className="alert alert-danger" style={{ marginBottom: 12 }}>{err}</div> : null}
      <div className="metric-strip batch-metrics">
        {cells.map(([label, value]) => (
          <div className="metric-cell" key={label}><span className="metric-label">{label}</span><span className={`metric-value num ${value ? '' : 'zero'}`}>{value}</span></div>
        ))}
      </div>
      <div className="table-wrap">
        <table className="tbl batch-docs">
          <thead><tr><th>Document</th><th>Vendor</th><th>Invoice</th><th className="right">Amount</th><th>Processing</th><th>Validation</th><th>Decision</th><th aria-label="Actions"></th></tr></thead>
          <tbody>
            {batch.documents.map((doc) => (
              <tr key={doc.id}>
                <td data-label="Document"><span className="req-vendor">{doc.filename}</span><span className="small faint">{doc.extraction?.country || 'No country'}</span></td>
                <td data-label="Vendor">{doc.vendor || 'Unread invoice'}</td>
                <td data-label="Invoice" className="num">{doc.invoice_no || '—'}</td>
                <td data-label="Amount" className="right num">{fmtMoney(doc.total, doc.currency)}</td>
                <td data-label="Processing"><StatusBadge status={doc.processing_state} /></td>
                <td data-label="Validation"><StatusBadge status={doc.validation_state} /></td>
                <td data-label="Decision"><StatusBadge status={doc.decision_state} /></td>
                <td className="right batch-actions">
                  {doc.processing_state === 'failed' ? <button type="button" className="btn btn-sm" disabled={retrying === doc.id} onClick={() => retry(doc.id)}>{retrying === doc.id ? 'Retrying…' : 'Retry'}</button> : null}
                  <button type="button" className="btn btn-sm" onClick={() => onOpenInvoice(doc.id)}>Open</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

/* ---------------------------------------------------------------- dashboard */
function CountUp({ value, duration = 520 }) {
  const [shown, setShown] = useState(0)
  useEffect(() => {
    if (typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches) {
      setShown(value)
      return undefined
    }
    let frame = 0
    const start = performance.now()
    const tick = (now) => {
      const progress = Math.min(1, (now - start) / duration)
      const eased = 1 - Math.pow(1 - progress, 3)
      setShown(Math.round(value * eased))
      if (progress < 1) frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [value, duration])
  return <>{shown}</>
}

function MetricStrip({ total, inReview, blocked, approved }) {
  const cells = [
    { label: 'Invoices', value: total },
    { label: 'In review', value: inReview },
    { label: 'Blocked', value: blocked },
    { label: 'Approved', value: approved },
  ]
  return (
    <div className="metric-strip">
      {cells.map((cell) => (
        <div className="metric-cell" key={cell.label}>
          <span className="metric-label">{cell.label}</span>
          <span className={`metric-value num ${cell.value ? '' : 'zero'}`}><CountUp value={cell.value} /></span>
        </div>
      ))}
    </div>
  )
}

function OutcomeBar({ approved, rejected }) {
  const decided = approved + rejected
  const approvedPct = decided ? (approved / decided) * 100 : 0
  return (
    <div className="outcome">
      <div className="outcome-track" role="img" aria-label={`${approved} approved, ${rejected} rejected`}>
        {decided ? (
          <>
            <span className="outcome-fill approved" style={{ width: `${approvedPct}%` }} />
            <span className="outcome-fill rejected" style={{ width: `${100 - approvedPct}%` }} />
          </>
        ) : null}
      </div>
      <div className="outcome-legend">
        <span><i className="outcome-dot approved" />Approved <strong className="num"><CountUp value={approved} /></strong></span>
        <span><i className="outcome-dot rejected" />Rejected <strong className="num"><CountUp value={rejected} /></strong></span>
      </div>
      {!decided ? <p className="muted small" style={{ marginTop: 6 }}>No decisions recorded yet.</p> : null}
    </div>
  )
}

function volumeHours(rows, hours = 7) {
  const keys = []
  const end = new Date()
  end.setUTCMinutes(0, 0, 0)
  for (let i = hours - 1; i >= 0; i -= 1) {
    const d = new Date(end)
    d.setUTCHours(d.getUTCHours() - i)
    keys.push(d.toISOString().slice(0, 13))
  }
  const counts = Object.fromEntries(keys.map((k) => [k, 0]))
  rows.forEach((r) => {
    const key = String(r.created_at || '').replace(' ', 'T').slice(0, 13)
    if (key in counts) counts[key] += 1
  })
  return keys.map((key) => {
    const d = new Date(`${key}:00:00Z`)
    return {
      key,
      value: counts[key],
      hour: d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit', timeZone: 'UTC' }),
      label: d.toLocaleString('en-GB', {
        day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', timeZone: 'UTC',
      }),
    }
  })
}

function VolumeChart({ rows }) {
  const [hover, setHover] = useState(null)
  const data = volumeHours(rows)
  const width = 520
  const height = 138
  const padX = 14
  const padY = 16
  const max = Math.max(1, ...data.map((d) => d.value))
  const usable = width - padX * 2
  const band = usable / data.length
  const barWidth = Math.max(5, band * 0.58)
  const baseline = height - padY
  const usableHeight = height - padY * 2
  const bars = data.map((d, i) => {
    const barHeight = d.value ? Math.max(3, (d.value / max) * usableHeight) : 0
    return {
      ...d,
      x: padX + band * i + (band - barWidth) / 2,
      y: baseline - barHeight,
      height: barHeight,
      center: padX + band * i + band / 2,
    }
  })
  const total = data.reduce((n, d) => n + d.value, 0)
  return (
    <div className="volume-wrap">
      <div className="volume-head">
        <span className="volume-total num">{total}</span>
        <span className="volume-caption">in the last 7 hours</span>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} className="volume-chart" role="img" aria-label="Invoices received over the last 7 hours">
        {[0.25, 0.5, 0.75].map((f) => (
          <line key={f} x1={padX} x2={width - padX} y1={padY + usableHeight * f} y2={padY + usableHeight * f} stroke="var(--grid-line)" strokeWidth="1" />
        ))}
        {bars.map((bar, i) => (
          <g key={bar.key}>
            {bar.value ? <rect x={bar.x} y={bar.y} width={barWidth} height={bar.height} rx="3" fill={hover === i ? 'var(--brand-ink)' : 'var(--brand)'} /> : null}
            <rect x={padX + band * i} y={padY} width={band} height={usableHeight} fill="transparent" onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)} />
          </g>
        ))}
      </svg>
      {hover !== null ? (
        <div className="volume-tooltip" style={{ left: `${(bars[hover].center / width) * 100}%`, top: `${(bars[hover].y / height) * 100}%` }}>
          <strong>{bars[hover].value}</strong> invoice{bars[hover].value === 1 ? '' : 's'}
          <span>{bars[hover].label} UTC</span>
        </div>
      ) : null}
      <div className="volume-axis">
        <span>{data[0].hour}</span>
        <span>{data[Math.floor(data.length / 2)].hour}</span>
        <span>{data[data.length - 1].hour}</span>
      </div>
    </div>
  )
}

function Dashboard({ onOpen, onNew, refreshKey }) {
  const [rows, setRows] = useState([]); const [health, setHealth] = useState(null); const [err, setErr] = useState(''); const [loading, setLoading] = useState(true)
  const load = useCallback(async () => {
    try {
      const [list, h] = await Promise.all([api.list(), api.health()])
      setRows(list); setHealth(h); setErr('')
    } catch (e) { setErr(String(e.message || e)) }
    finally { setLoading(false) }
  }, [])
  useEffect(() => { load() }, [load, refreshKey])
  useEffect(() => { const t = setInterval(load, 8000); return () => clearInterval(t) }, [load])
  const edits = rows.reduce((n, r) => n + (r.edits?.length || 0), 0)
  const duplicates = rows.filter((r) => r.duplicate_of).length
  const approved = rows.filter((r) => ['approved', 'overridden'].includes(decisionOf(r))).length
  const rejected = rows.filter((r) => decisionOf(r) === 'rejected').length
  const decisions = approved + rejected
  const inReview = rows.filter((r) => decisionOf(r) === 'pending' && validationOf(r) === 'warning').length
  const blocked = rows.filter((r) => decisionOf(r) === 'pending' && (validationOf(r) === 'blocked' || processingOf(r) === 'failed')).length
  const queue = health?.queue || {}
  if (loading) return <p className="muted">Loading dashboard…</p>
  return (
    <div className="dashboard">
      <div className="page-head">
        <div><span className="kicker">Overview</span><h1>Dashboard</h1><p className="sub">Queue health, reader mix and the human work done so far.</p></div>
        <div className="page-actions"><button type="button" className="btn btn-primary" onClick={onNew}>New invoice</button></div>
      </div>
      {err ? <div className="alert alert-danger" style={{ marginBottom: 12 }}>{err}</div> : null}
      {rows.length === 0 ? (
        <div className="empty-state">
          <div className="empty-badge" aria-hidden="true">{IconGrid()}</div>
          <span className="kicker">Nothing measured yet</span>
          <h3>Upload an invoice to start the dashboard</h3>
          <p>Volume, reader mix, blocked invoices and human corrections will appear here as soon as the first invoice is read.</p>
          <div className="empty-actions"><button type="button" className="btn btn-primary" onClick={onNew}>Upload your first invoice</button></div>
        </div>
      ) : (
        <>
          <MetricStrip total={rows.length} inReview={inReview} blocked={blocked} approved={approved} />
          <div className="mid-grid">
            <Card title="Throughput · Last 7 hours"><VolumeChart rows={rows} /></Card>
            <Card title="Outcomes & engine">
              <OutcomeBar approved={approved} rejected={rejected} />
              <div className="system-rows">
                <div><span>Reader</span><strong>{health?.model || '—'}</strong></div>
                <div><span>Workers</span><strong className="num">{health?.workers ?? '—'}</strong></div>
                <div><span>Queued</span><strong className="num">{queue.queued || 0}</strong></div>
                <div><span>Dead letters</span><strong className={`num ${queue.dead ? 'danger-text' : ''}`}>{queue.dead || 0}</strong></div>
              </div>
            </Card>
          </div>
          <Card title="Recent activity" action={<span className="oversight-pill">{edits} edits · {decisions} decisions · {duplicates} duplicate{duplicates === 1 ? '' : 's'} blocked</span>}>
            <table className="tbl activity-table">
              <thead><tr><th>Invoice</th><th>Vendor</th><th>Decision / audit</th><th className="right">Amount</th></tr></thead>
              <tbody>
                {rows.slice(0, 5).map((r) => (
                  <tr key={r.id} onClick={() => onOpen(r.id)}>
                    <td data-label="Invoice"><span className="act-code num">{r.invoice_no || 'No number'}</span><span className="act-file small faint">{r.filename}</span></td>
                    <td data-label="Vendor"><span className="act-vendor">{r.vendor || 'Unread invoice'}</span><span className="act-meta small faint">{[r.extraction?.country, r.extraction?.invoice_date].filter(Boolean).join(' · ') || 'No date read'}</span></td>
                    <td data-label="Decision / audit"><StatusBadge status={displayStateOf(r)} /><span className="act-audit small faint">{`${r.edits?.length || 0} edits${decisionOf(r) === 'overridden' ? ' · override' : ''}`}</span></td>
                    <td data-label="Amount" className="right act-amount num">{fmtMoney(r.total, r.currency)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        </>
      )}
    </div>
  )
}

/* ---------------------------------------------------------------- upload */
function Upload({ onDone, onBulk, onBatch }) {
  const [busy, setBusy] = useState(false); const [err, setErr] = useState(''); const [over, setOver] = useState(false)
  const [progress, setProgress] = useState({ done: 0, total: 0 })
  const [step, setStep] = useState('read')
  const send = async (fileList) => {
    const files = Array.from(fileList || [])
    if (!files.length) return
    setBusy(true); setErr(''); setProgress({ done: 0, total: files.length })
    const results = []
    let next = 0
    const worker = async () => {
      while (next < files.length) {
        const file = files[next++]
        try { results.push(await api.upload(file)) }
        catch (e) { results.push({ error: String(e.message || e) }) }
        setProgress({ done: results.length, total: files.length })
      }
    }
    await Promise.all(Array.from({ length: Math.min(3, files.length) }, worker))
    setBusy(false)
    const failed = results.filter((r) => r.error)
    if (failed.length) { setErr(`${failed.length} of ${files.length} failed. ${failed[0].error}`); return }
    if (files.length === 1) onDone(results[0].id)
    else onBulk?.()
  }
  const steps = [
    {
      id: 'read', n: '1', title: 'AI reads the page',
      blurb: 'Vendor, number, dates, VAT, totals and line items, each with a confidence score.',
      detail: (
        <>
          <p className="step-lead">The model is a parser. It never decides whether an invoice is safe.</p>
          <ul className="rule-list">
            <li><strong>Primary reader</strong><span>gemini-3.8-flash through the gateway, temperature 0, strict JSON schema.</span></li>
            <li><strong>Pages</strong><span>Up to 5 pages. Digital PDFs use their text; scans and photos are sent as page images.</span></li>
            <li><strong>Missing means missing</strong><span>If a field is not legible, it comes back null. The reader is told never to estimate.</span></li>
            <li><strong>Second opinion</strong><span>qwen3-vl-plus is called only when a required field is missing or confidence is below 75 percent.</span></li>
            <li><strong>Fallback</strong><span>Gateway, then Gemini direct, then local tesseract. The engine is always shown on review.</span></li>
          </ul>
        </>
      ),
    },
    {
      id: 'check', n: '2', title: 'Deterministic checks decide',
      blurb: 'Arithmetic, VAT, dates, required fields and duplicates. No model opinion here.',
      detail: (
        <>
          <p className="step-lead">Plain Python runs after the read. Each rule returns pass, warning or fail with a reason.</p>
          <ul className="rule-list">
            <li><strong>Required fields</strong><span>Vendor, invoice number, invoice date and total must be present, or the invoice is blocked.</span></li>
            <li><strong>Arithmetic</strong><span>qty x unit = line amount, lines sum to subtotal, subtotal + VAT = total. Tolerance is 0.02.</span></li>
            <li><strong>VAT</strong><span>Rate must be 0, 5 or 20 percent. Supplier VAT number must be well formed.</span></li>
            <li><strong>Dates</strong><span>Not in the future, due date not before the invoice date, not older than 12 months.</span></li>
            <li><strong>Duplicates</strong><span>Same file hash or same vendor + number blocks. Same vendor + total within 30 days warns.</span></li>
            <li><strong>Threshold and credit notes</strong><span>Over GBP 10,000 gets a warning. Credit notes are flagged for refund handling.</span></li>
          </ul>
        </>
      ),
    },
    {
      id: 'decide', n: '3', title: 'You approve, correct or block',
      blurb: 'Every edit is logged. A blocked invoice needs an override and a written reason.',
      detail: (
        <>
          <p className="step-lead">The clerk stays in control. The tool makes the decision faster, not automatic.</p>
          <ul className="rule-list">
            <li><strong>Corrections</strong><span>Change any field. Checks re-run on save and the old value is kept in the edit log.</span></li>
            <li><strong>Approve</strong><span>A ready invoice can be approved without a reason. A blocked one needs an explicit override and a reason.</span></li>
            <li><strong>Reject</strong><span>Always needs a reason. The decision is recorded once and cannot be repeated.</span></li>
            <li><strong>No auto-pay</strong><span>Approval records a decision only. Nothing is sent to a payment system.</span></li>
          </ul>
        </>
      ),
    },
  ]
  const active = steps.find((s) => s.id === step) || steps[0]
  return (
    <div>
      <div className="page-head">
        <div><span className="kicker">Intake</span><h1>New invoice</h1><p className="sub">Drop one invoice or a whole batch. Every file is read, checked and queued independently.</p></div>
        <div className="page-actions"><span className="scope-pill"><span className="dot" />Up to 3 read at once</span></div>
      </div>
      <div className="upload-grid">
      <div className="stack">
      <Card>
        <div className={`dropzone ${over ? 'over' : ''}`}
          onClick={() => document.getElementById('invoice-file')?.click()}
          onDragOver={(e) => { e.preventDefault(); setOver(true) }}
          onDragLeave={() => setOver(false)}
          onDrop={(e) => { e.preventDefault(); setOver(false); send(e.dataTransfer.files) }}>
          <span className="drop-mark" aria-hidden="true" />
          <strong>{busy ? `Uploading ${progress.done} of ${progress.total}...` : 'Drop invoices here'}</strong>
          <span className="small muted">PDF, PNG or JPG, up to 10 MB each. Drop several or click to browse.</span>
          <input id="invoice-file" type="file" accept=".pdf,.png,.jpg,.jpeg" multiple hidden onChange={(e) => send(e.target.files)} />
        </div>
        {busy && progress.total ? <div className="upload-progress"><span style={{ width: `${Math.round((progress.done / progress.total) * 100)}%` }} /></div> : null}
        {err ? <div className="alert alert-danger mt-3">{err}</div> : null}
      </Card>
      <div className="batch-cta">
        <span className="batch-cta-icon">{IconPlusStack()}</span>
        <div className="batch-cta-copy"><strong>Uploading many invoices at once?</strong><p>Use batch upload to drop a stack, follow progress and retry only the files that fail.</p></div>
        <button type="button" className="btn btn-primary" onClick={onBatch}>Open batch upload</button>
      </div>
      </div>
      <Card title="How an invoice is judged" action={<span className="scope-pill"><span className="dot" />Click a step</span>}>
        <div className="step-list">
          {steps.map((s) => (
            <button type="button" key={s.id} className={`step-btn ${step === s.id ? 'on' : ''}`} onClick={() => setStep(s.id)} aria-expanded={step === s.id}>
              <span className="step-num">{s.n}</span>
              <span className="step-copy"><strong>{s.title}</strong><span className="step-blurb">{s.blurb}</span></span>
              <span className="step-chev" aria-hidden="true">›</span>
            </button>
          ))}
        </div>
        <div className="step-detail" aria-live="polite">
          <h3>{active.title}</h3>
          {active.detail}
        </div>
      </Card>
      </div>
    </div>
  )
}

/* ---------------------------------------------------------------- review */
function PipelineTracker({ stage = 'extracting' }) {
  const steps = [
    { title: 'Extracting line items & totals', detail: 'The vision model reads the page and returns fields, confidence and rows.' },
    { title: 'Running math, tax & duplicate checks', detail: 'Deterministic rules. No model opinion in this step.' },
    { title: 'Preparing human decision', detail: 'Checks are recorded and the review is assembled for you.' },
  ]
  const order = ['queued', 'extracting', 'checking', 'preparing']
  const index = stage === 'retrying' ? 0 : Math.max(0, order.indexOf(stage))
  const state = (i) => (index > i ? 'done' : index === i ? 'active' : 'pending')
  return (
    <Card title="Reading the invoice" action={<span className="live-pill"><span className="live-dot" />Live</span>}>
      <ol className="pipeline">
        {steps.map((s, i) => {
          const phase = state(i)
          return (
            <li className={`pipe-step ${phase}`} key={s.title}>
              <span className="pipe-node" aria-hidden="true">
                {phase === 'done' ? '✓' : phase === 'active' ? <span className="pipe-ring" /> : i + 1}
              </span>
              <span className="pipe-body">
                <span className="pipe-head">
                  <strong>{s.title}</strong>
                  <span className="pipe-status">{phase === 'done' ? 'Done' : phase === 'active' ? 'In progress' : 'Pending'}</span>
                </span>
                <span className="pipe-detail">{s.detail}</span>
              </span>
            </li>
          )
        })}
      </ol>
      <div className="pipe-skeleton" aria-hidden="true"><span /><span /><span /></div>
      <p className="pipe-note">Fields and checks appear here when the read finishes. You can leave this page open.</p>
    </Card>
  )
}

function DocViewer({ id, filename, pages = 1, processing = false }) {
  const [zoom, setZoom] = useState(100)
  const [page, setPage] = useState(1)
  const scrollRef = useRef(null)
  const isImg = /\.(png|jpe?g)$/i.test(filename || '')
  const totalPages = Math.max(1, Number(pages) || 1)
  const preview = isImg ? `/api/invoices/${id}/file` : `/api/invoices/${id}/preview?page=${page}`
  const open = `/api/invoices/${id}/file`
  useEffect(() => { setPage(1) }, [id])
  useEffect(() => { if (scrollRef.current) scrollRef.current.scrollTop = 0 }, [page])
  return (
    <div className={`doc-pane ${processing ? 'is-processing' : ''}`}>
      <div className="doc-bar">
        <span className="doc-name" title={filename}>{filename || 'Invoice'}</span>
        <div className="doc-tools">
          {!isImg && totalPages > 1 ? (
            <span className="doc-page-nav">
              <button type="button" className="doc-zoom-btn" disabled={page <= 1} onClick={() => setPage((p) => Math.max(1, p - 1))} aria-label="Previous page">‹</button>
              <span className="doc-page-label num">Page {page} / {totalPages}</span>
              <button type="button" className="doc-zoom-btn" disabled={page >= totalPages} onClick={() => setPage((p) => Math.min(totalPages, p + 1))} aria-label="Next page">›</button>
            </span>
          ) : <span className="doc-kind">{isImg ? 'Image' : 'Page 1'}</span>}
          <button type="button" className="doc-zoom-btn" onClick={() => setZoom((z) => Math.max(50, z - 25))} aria-label="Zoom out">−</button>
          <span className="doc-zoom num">{zoom}%</span>
          <button type="button" className="doc-zoom-btn" onClick={() => setZoom((z) => Math.min(200, z + 25))} aria-label="Zoom in">+</button>
          <a className="doc-open" href={open} target="_blank" rel="noreferrer">Open</a>
        </div>
      </div>
      <div className="doc-scroll" ref={scrollRef}>
        <img className="doc-page" key={preview} src={preview} alt={`Invoice preview, page ${page}`} style={{ width: `${zoom}%` }} />
      </div>
      {processing ? (
        <div className="doc-scan" aria-hidden="true">
          <span className="doc-scan-line" />
          <span className="doc-scan-label">Reading page</span>
        </div>
      ) : null}
    </div>
  )
}

function DecisionModal({ open, title, onClose, children }) {
  useEffect(() => {
    if (!open) return undefined
    const onKey = (e) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('keydown', onKey)
    document.body.style.overflow = 'hidden'
    return () => {
      document.removeEventListener('keydown', onKey)
      document.body.style.overflow = ''
    }
  }, [open, onClose])
  if (!open) return null
  return (
    <div className="overlay" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose() }}>
      <div className="modal wide" role="dialog" aria-modal="true" aria-label={title}>
        <div className="modal-head">
          <h2>{title}</h2>
          <button type="button" className="btn btn-sm" onClick={onClose}>Close</button>
        </div>
        <div className="modal-body">{children}</div>
      </div>
    </div>
  )
}

function Review({ id, onBack, onOpen, onCompare }) {
  const [inv, setInv] = useState(null); const [err, setErr] = useState('')
  const [draft, setDraft] = useState({}); const [saving, setSaving] = useState(false)
  const [reason, setReason] = useState(''); const [override, setOverride] = useState(false); const [deciding, setDeciding] = useState(false)
  const [resolving, setResolving] = useState(null)
  const [decisionOpen, setDecisionOpen] = useState(false)
  const [org, setOrg] = useState(null); const [supplierOptions, setSupplierOptions] = useState([])
  const [orgSupplierId, setOrgSupplierId] = useState(''); const [orgReason, setOrgReason] = useState(''); const [orgBusy, setOrgBusy] = useState(false)
  const keepScrollAt = useRef(null)
  const scrollUpAfterDecision = useRef(false)
  const load = useCallback(async () => {
    try { const d = await api.get(id); setInv(d); setDraft({}) } catch (e) { setErr(String(e.message || e)) }
  }, [id])
  useEffect(() => { load() }, [load])
  useEffect(() => {
    if (!inv || !['queued', 'processing'].includes(processingOf(inv))) return undefined
    const timer = setInterval(load, 1500)
    return () => clearInterval(timer)
  }, [inv?.processing_state, inv?.status, load])
  useEffect(() => {
    if (!inv || inv.processing_state !== 'completed') return undefined
    let alive = true
    Promise.all([api.invoiceOrg(id), api.listSuppliers()])
      .then(([data, list]) => {
        if (!alive) return
        setOrg(data); setSupplierOptions(list); setOrgSupplierId(data.supplier?.id ? String(data.supplier.id) : '')
      })
      .catch(() => {})
    return () => { alive = false }
  }, [id, inv?.processing_state, inv?.supplier_id, inv?.template_id])
  useEffect(() => {
    if (keepScrollAt.current == null) return
    const target = keepScrollAt.current
    keepScrollAt.current = null
    requestAnimationFrame(() => window.scrollTo(0, target))
  }, [inv?.edits])
  useEffect(() => {
    if (!inv?.decision || !scrollUpAfterDecision.current) return
    scrollUpAfterDecision.current = false
    const smooth = typeof matchMedia === 'function' && !matchMedia('(prefers-reduced-motion: reduce)').matches
    requestAnimationFrame(() => window.scrollTo({ top: 0, behavior: smooth ? 'smooth' : 'auto' }))
  }, [inv?.decision])
  if (err) return <div><div className="alert alert-danger">{err}</div><div className="mt-3"><button type="button" className="btn" onClick={onBack}>Back</button></div></div>
  if (!inv) return <p className="muted">Loading…</p>
  const invProcessing = processingOf(inv)
  const invValidation = validationOf(inv)
  const invDecision = decisionOf(inv)
  if (['queued', 'processing'].includes(invProcessing) && invDecision === 'pending') {
    return (
      <div>
        <div className="page-head">
          <div><span className="kicker">Review</span><h1>{inv.filename}</h1><p className="sub">Queued for reading. This page updates itself.</p></div>
          <div className="row"><StatusBadge status={invProcessing} /><button type="button" className="btn" onClick={onBack}>Back to queue</button></div>
        </div>
        <div className="review-split">
          <DocViewer id={id} filename={inv.filename} pages={inv.extraction?.page_count || 1} processing />
          <PipelineTracker stage={inv.job?.stage} />
        </div>
      </div>
    )
  }
  const ex = inv.extraction || {}
  const conf = ex.field_confidences || {}
  const editedKeys = new Set((inv.edits || []).flatMap((e) => Object.keys(e.fields || {})))
  const checks = inv.checks || []
  const blocked = invValidation === 'blocked' || checks.some((c) => c.level === 'fail')
  const validationWarning = invValidation === 'warning'
  const warns = checks.filter((c) => c.level === 'warn').length
  const passes = checks.filter((c) => c.level === 'pass').length
  const fails = checks.filter((c) => c.level === 'fail').length
  const rank = { fail: 0, warn: 1, pass: 2 }
  const orderedChecks = [...checks].sort((a, b) => rank[a.level] - rank[b.level])
  const arithmeticPassed = checks.some((c) => c.id === 'arithmetic' && c.level === 'pass')
  const failedChecks = checks.filter((c) => c.level === 'fail')
  const warnedChecks = checks.filter((c) => c.level === 'warn')
  const decidingChecks = blocked ? failedChecks : warnedChecks
  const decideReason = decidingChecks.slice(0, 2).map((c) => c.message).join(' ')
  const moreReasons = decidingChecks.length > 2 ? ` +${decidingChecks.length - 2} more` : ''
  const duplicateId = ex.duplicate_of || inv.duplicate_of
  const decided = invDecision === 'pending' ? null : invDecision
  const openPairs = (inv.duplicate_pairs || []).filter((p) => p.status === 'open')
  const markedPair = (inv.duplicate_pairs || []).find(
    (p) => ['resolved_keep_a', 'resolved_keep_b'].includes(p.status) && p.canonical_id !== inv.id
  )
  const duplicateCheck = checks.find((c) => c.id === 'duplicates' && c.matched_id)
  const duplicateOtherId = ex.duplicate_of || inv.duplicate_of || duplicateCheck?.matched_id
  const compareTargetId = openPairs[0]?.other?.id || markedPair?.canonical_id || duplicateOtherId
  const reopenablePairs = (inv.duplicate_pairs || []).filter(
    (p) => ['resolved_keep_a', 'resolved_keep_b'].includes(p.status)
      && p.canonical_id === inv.id
      && invDecision === 'rejected'
  )
  const dirty = Object.keys(draft).length > 0
  const save = async () => {
    keepScrollAt.current = window.scrollY
    setSaving(true)
    try { const d = await api.patch(id, draft); setInv(d); setDraft({}) } catch (e) { setErr(String(e.message || e)) }
    finally { setSaving(false) }
  }
  const reRead = async () => {
    setErr('')
    try { const d = await api.reRead(id); setInv(d) } catch (e) { setErr(String(e.message || e)) }
  }
  const resolvePair = async (pair, action) => {
    setResolving(pair.id); setErr('')
    try {
      await api.resolveDuplicate(pair.id, action, reason.trim() || 'Canonical invoice selected by clerk')
      await load()
    } catch (e) { setErr(String(e.message || e)) } finally { setResolving(null) }
  }
  const assignSupplier = async (body) => {
    setOrgBusy(true); setErr('')
    try {
      const data = await api.assignSupplier(id, body)
      setOrg(data); setOrgSupplierId(data.supplier?.id ? String(data.supplier.id) : '')
      setOrgReason(''); await load()
    } catch (e) { setErr(String(e.message || e)) } finally { setOrgBusy(false) }
  }
  const decide = async (decision) => {
    scrollUpAfterDecision.current = true
    setDeciding(true); setErr('')
    try { const d = await api.decide(id, { decision, reason: reason || undefined, override }); setInv(d); setReason(''); setOverride(false) }
    catch (e) { setErr(String(e.message || e)) } finally { setDeciding(false) }
  }
  const tone = decided === 'approved' ? 'alert-success' : decided === 'rejected' ? 'alert-danger' : blocked ? 'alert-danger' : warns ? 'alert-warn' : 'alert-success'
  return (
    <div>
      <div className="page-head">
        <div>
          <span className="kicker">Review</span>
          <h1>{ex.vendor || inv.filename}</h1>
          <p className="sub">{ex.invoice_no || 'No number'} · <span className="money">{fmtMoney(ex.total, ex.currency)}</span> · uploaded {inv.created_at}</p>
        </div>
        <div className="row">
          <StatusBadge status={decided || (invProcessing !== 'completed' ? invProcessing : invValidation)} />
          {compareTargetId ? <button type="button" className="btn" onClick={() => onCompare?.(inv.id, compareTargetId)}>Compare with #{compareTargetId}</button> : null}
          <button type="button" className="btn btn-primary" onClick={() => setDecisionOpen(true)}>{decided ? 'View decision' : 'Review decision'}</button>
          {!decided ? <button type="button" className="btn" onClick={reRead}>Re-read document</button> : null}
          <button type="button" className="btn" onClick={onBack}>Back to queue</button>
        </div>
      </div>
      {err ? <div className="alert alert-danger" style={{ marginBottom: 12 }}>{err}</div> : null}
      <div className={`alert ${tone} banner`} style={{ marginBottom: 14 }}>
        <div className="banner-copy">
          <strong>{decided === 'approved' ? 'Approved and recorded.' : decided === 'overridden' ? 'Overridden and recorded.' : decided === 'rejected' ? 'Rejected and recorded.' : blocked ? 'Blocked. A human must resolve this before it can be paid.' : warns ? 'In review. No blocking failure, but these checks need a human look.' : 'Ready to approve. Every deterministic check passed.'}</strong>
          {decided ? (inv.decision?.reason ? <p>{inv.decision.reason}</p> : null) : (decideReason ? <p>{decideReason}{moreReasons}</p> : null)}
          {!decided && blocked && duplicateId ? (
            <button type="button" className="btn btn-sm banner-action" onClick={() => onOpen?.(duplicateId)}>Open invoice #{duplicateId}</button>
          ) : null}
        </div>
        <EnginePill engine={ex.engine} note={ex.engine_note} />
      </div>
      <div className="review-split">
        <div className="stack review-doc-column">
          <DocViewer id={id} filename={inv.filename} pages={ex.page_count || 1} />
          <InvoiceChat invoiceId={id} />
        </div>
        <div className="stack">
          <Card title="Checks" action={<StatusBadge status={blocked ? 'blocked' : validationWarning ? 'warning' : 'ready'} />}>
            <p className="check-summary small muted">{passes} passed · {warns} warning{warns === 1 ? '' : 's'} · {fails} failed</p>
            {checks.length ? orderedChecks.map((c) => (
              <div className="check-row" key={c.id}><CheckDot level={c.level} /><span><strong className="check-label">{c.id.replace(/-/g, ' ')}</strong>{c.message}</span></div>
            )) : <p className="muted small">No checks reported.</p>}
          </Card>
          <Card title="Extracted fields" action={dirty ? <button type="button" className="btn btn-primary btn-sm" disabled={saving} onClick={save}>{saving ? 'Saving…' : 'Save edits'}</button> : null}>
            <div className="field-grid">
              {FIELDS.map(([k, label]) => (
                <div className="field" key={k}>
                  <label htmlFor={`f-${k}`}>{label}<Confidence value={conf[k]} />{editedKeys.has(k) || k in draft ? <span className="edited-tag">edited</span> : null}</label>
                  <input id={`f-${k}`} className={`input ${k in draft ? 'edited' : ''}`} value={draft[k] ?? ex[k] ?? ''}
                    onChange={(e) => setDraft((d) => ({ ...d, [k]: e.target.value }))} />
                </div>
              ))}
            </div>
          </Card>
          <Card title="Line items">
            {(ex.line_items || []).length ? (
              <div className="table-wrap flush"><table className="tbl dense"><thead><tr><th>Description</th><th className="right">Qty</th><th className="right">Unit</th><th className="right">Discount</th><th className="right">Amount</th><th></th></tr></thead>
                <tbody>{ex.line_items.map((li, i) => {
                  const qty = Number(li.qty || 0)
                  const amount = li.amount == null ? null : Number(li.amount)
                  const unit = li.unit_price == null ? null : Number(li.unit_price)
                  const tax = li.tax_amount == null ? null : Number(li.tax_amount)
                  const discount = li.discount == null ? 0 : Number(li.discount)
                  const taxable = li.taxable_value == null ? null : Number(li.taxable_value)
                  let ok = null
                  if (unit != null && amount != null) {
                    const base = qty * unit + discount
                    ok = Math.abs(base - amount) <= 0.02 || (tax != null && Math.abs(base + tax - amount) <= 0.02)
                    if (ok === false && arithmeticPassed && tax == null && taxable != null && Math.abs(taxable - base) <= 0.02) {
                      ok = true
                    }
                  } else if (taxable != null && tax != null && amount != null) {
                    ok = Math.abs(taxable + tax - amount) <= 0.02
                  }
                  return <tr key={i}><td data-label="Description">{li.description}</td><td data-label="Qty" className="right num">{li.qty}</td>
                    <td data-label="Unit" className="right num">{fmtMoney(li.unit_price, ex.currency)}</td><td data-label="Discount" className="right num">{fmtMoney(li.discount || 0, ex.currency)}</td><td data-label="Amount" className="right num">{fmtMoney(li.amount, ex.currency)}</td>
                    <td className="right">{ok === true ? <span className="tick-ok" title="qty x unit + tax = amount">✓</span> : ok === false ? <span className="tick-bad" title="row maths does not add up">✗</span> : <span className="tick-na" title="Row maths cannot be checked without a unit price or a tax split">–</span>}</td></tr>
                })}</tbody></table></div>
            ) : <p className="muted small">No line items extracted. The subtotal check still runs.</p>}
          </Card>
          <Card title="Organization" action={org?.confirmed ? <Badge tone="green">Confirmed</Badge> : org?.supplier ? <Badge tone="amber">Suggestion</Badge> : <Badge tone="grey">Unassigned</Badge>}>
            <div className="org-review">
              <div className="org-review-row"><span>Supplier</span><strong>{org?.supplier?.display_name || 'Unassigned'}</strong></div>
              <div className="org-review-row"><span>Template</span><strong>{org?.template?.label || 'No layout evidence'}</strong></div>
              <div className="small faint">
                {org?.match_method ? `${org.match_method.replace(/_/g, ' ')} · ${Math.round((org.confidence || 0) * 100)}% confidence` : 'No supplier evidence'}
              </div>
            </div>
            <div className="org-review-controls">
              <select className="select select-sm" value={orgSupplierId} onChange={(e) => setOrgSupplierId(e.target.value)} aria-label="Supplier">
                <option value="">Choose supplier</option>
                {supplierOptions.map((supplier) => <option key={supplier.id} value={supplier.id}>{supplier.display_name}{supplier.tax_id ? ` · ${supplier.tax_id}` : ''}</option>)}
              </select>
              <button type="button" className="btn btn-sm" disabled={orgBusy || !orgSupplierId || String(org?.supplier?.id || '') === String(orgSupplierId)} onClick={() => assignSupplier({ supplier_id: Number(orgSupplierId), reason: orgReason || 'Supplier corrected in review' })}>Assign</button>
              {org?.supplier && !org.confirmed ? <button type="button" className="btn btn-sm" disabled={orgBusy} onClick={() => assignSupplier({ supplier_id: org.supplier.id, reason: orgReason || 'Supplier confirmed in review' })}>Confirm</button> : null}
              {ex.vendor ? <button type="button" className="btn btn-sm" disabled={orgBusy} onClick={() => assignSupplier({ vendor_name: ex.vendor, reason: orgReason || 'Supplier created from extracted vendor' })}>Create from vendor</button> : null}
            </div>
            <input className="input select-sm" style={{ width: '100%', marginTop: 7 }} value={orgReason} onChange={(e) => setOrgReason(e.target.value)} placeholder="Reason for correction (optional)" aria-label="Organization correction reason" />
            {org?.events?.length ? <p className="small faint" style={{ marginTop: 7 }}>Last change: {org.events[0].event.replace(/_/g, ' ')}{org.events[0].reason ? ` · ${org.events[0].reason}` : ''}</p> : null}
          </Card>
          <DecisionModal open={decisionOpen} onClose={() => setDecisionOpen(false)} title={decided ? 'Recorded decision' : 'Review decision'}>
            {err ? <div className="alert alert-danger" style={{ marginBottom: 12 }}>{err}</div> : null}

            <div className="field"><label htmlFor="decision-reason">Reason {(blocked || validationWarning || openPairs.length) ? '(required)' : decided ? '' : '(optional)'}</label>
              <textarea id="decision-reason" className="textarea" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Why is this being approved, rejected or overridden?" /></div>
            {!openPairs.length && !markedPair && duplicateOtherId ? (
              <div className="duplicate-panel">
                <strong className="duplicate-panel-title">Duplicate found</strong>
                <p className="small muted">This invoice matches <strong>#{duplicateOtherId}</strong>. Compare the two before deciding.</p>
                <div className="row">
                  <button type="button" className="btn btn-sm" onClick={() => onCompare?.(inv.id, duplicateOtherId)}>Compare with #{duplicateOtherId}</button>
                  <button type="button" className="btn btn-sm" onClick={() => onOpen?.(duplicateOtherId)}>Open #{duplicateOtherId}</button>
                </div>
              </div>
            ) : null}
            {markedPair ? (
              <div className="alert alert-danger" style={{ marginBottom: 12 }}>
                <span>This invoice is marked as a duplicate of invoice #{markedPair.canonical_id} by an explicit resolution.</span>
                <div className="row banner-actions">
                  <button type="button" className="btn btn-sm" onClick={() => onCompare?.(inv.id, markedPair.canonical_id)}>Compare with #{markedPair.canonical_id}</button>
                  <button type="button" className="btn btn-sm" disabled={resolving === markedPair.id || !reason.trim()} onClick={() => resolvePair(markedPair, 'reopen')}>Reopen pair</button>
                </div>
              </div>
            ) : null}
            {reopenablePairs.length ? (
              <div className="duplicate-panel">
                <strong className="duplicate-panel-title">Canonical invoice rejected</strong>
                {reopenablePairs.map((pair) => (
                  <div className="duplicate-pair" key={pair.id}>
                    <p className="small muted">Pair #{pair.id} with #{pair.other?.id}. Reopen it to choose the other invoice or reject both.</p>
                    <button type="button" className="btn btn-sm" disabled={resolving === pair.id || !reason.trim()} onClick={() => resolvePair(pair, 'reopen')}>Reopen pair #{pair.id}</button>
                  </div>
                ))}
                <p className="small faint">A reason is required.</p>
              </div>
            ) : null}
            {openPairs.length ? (
              <div className="duplicate-panel">
                <strong className="duplicate-panel-title">Duplicate resolution required</strong>
                {openPairs.map((pair) => {
                  const other = pair.other
                  const keepThis = pair.invoice_a_id === inv.id ? 'keep_a' : 'keep_b'
                  const keepOther = keepThis === 'keep_a' ? 'keep_b' : 'keep_a'
                  const otherDecided = other?.decision_state && other.decision_state !== 'pending' && other.decision_state !== 'rejected'
                  const thisDecided = invDecision !== 'pending' && invDecision !== 'rejected'
                  return (
                    <div className="duplicate-pair" key={pair.id}>
                      <div className="duplicate-pair-head">
                        <span className={`badge badge-${pair.kind === 'hard' ? 'red' : 'amber'}`}>{pair.kind === 'hard' ? 'Hard duplicate' : 'Possible duplicate'}</span>
                        <span className="small muted">pair #{pair.id} with <strong>#{other?.id}</strong> {other?.vendor || ''} {other?.invoice_no || ''}</span>
                      </div>
                      <p className="small muted">{pair.reason}</p>
                      {otherDecided ? (
                        <p className="duplicate-hint">#{other?.id} is already decided. If these are separate invoices, use <strong>Not a duplicate</strong> with a reason, then approve this one.</p>
                      ) : null}
                      <div className="row">
                        <button type="button" className="btn btn-sm" disabled={resolving === pair.id || otherDecided} onClick={() => resolvePair(pair, keepThis)}>Keep this invoice</button>
                        <button type="button" className="btn btn-sm" disabled={resolving === pair.id || thisDecided} onClick={() => resolvePair(pair, keepOther)}>Keep #{other?.id}</button>
                        <button type="button" className="btn btn-sm btn-danger" disabled={resolving === pair.id || !reason.trim()} onClick={() => resolvePair(pair, 'reject_both')}>Reject both</button>
                        {invDecision !== 'pending' && other?.decision_state !== 'pending' ? <button type="button" className="btn btn-sm" disabled={resolving === pair.id || !reason.trim()} onClick={() => resolvePair(pair, 'close')}>Close pair</button> : null}
                        <button type="button" className="btn btn-sm" disabled={resolving === pair.id || !reason.trim()} onClick={() => resolvePair(pair, 'supersede')}>Not a duplicate</button>
                        <button type="button" className="btn btn-sm" onClick={() => onCompare?.(inv.id, other?.id)}>Compare with #{other?.id}</button>
                        <button type="button" className="btn btn-sm" onClick={() => onOpen?.(other?.id)}>Open #{other?.id}</button>
                      </div>
                    </div>
                  )
                })}
                {!reason.trim() ? <p className="duplicate-hint">Add a reason above to enable Not a duplicate and Reject both.</p> : null}
                <p className="small faint">Resolve before either invoice can be approved. Both decisions are audited.</p>
              </div>
            ) : null}
            {blocked ? <label className="row small" style={{ marginBottom: 10 }}><input type="checkbox" checked={override} onChange={(e) => setOverride(e.target.checked)} /> Override the blocking checks — this is logged</label> : null}
            <div className="row">
              <button type="button" className="btn btn-primary" disabled={deciding || !!decided || invProcessing !== 'completed' || openPairs.length > 0 || !!markedPair || (blocked && !(override && reason.trim())) || (validationWarning && !reason.trim())} onClick={() => decide('approved')}>Approve</button>
              <button type="button" className="btn btn-danger" disabled={deciding || !!decided || invProcessing !== 'completed' || !reason.trim()} onClick={() => decide('rejected')}>Reject</button>
            </div>
            {decided ? (
              <div className={`decision-result ${decided === 'rejected' ? 'bad' : 'ok'}`}>
                <span className="decision-result-icon" aria-hidden="true">{decided === 'rejected' ? '×' : '✓'}</span>
                <span><strong>{decided === 'rejected' ? 'Rejected and recorded' : decided === 'overridden' ? 'Overridden and recorded' : 'Approved and recorded'}</strong><span>{inv.decision?.reason || (decided === 'approved' ? 'No reason was needed.' : '')}</span></span>
              </div>
            ) : blocked && !(override && reason.trim()) ? <p className="small faint mt-2">Approve is disabled while a check fails. Tick override and write a reason to proceed.</p>
              : <p className="small faint mt-2">Rejecting always needs a reason. Approving a clean invoice does not.</p>}
          </DecisionModal>
          {inv.edits?.length ? (
            <Card title="Edit history">
              {inv.edits.map((e, i) => (
                <div className="edit-row small" key={i}>
                  {e.field
                    ? <div><span className="faint">{e.field}</span> changed to <strong>{String(e.to)}</strong>{e.note ? <span className="faint"> · {e.note}</span> : null}</div>
                    : Object.keys(e.fields || {}).map((k) => <div key={k}><span className="faint">{k}</span> changed to <strong>{String(e.fields[k])}</strong></div>)}
                </div>
              ))}
            </Card>
          ) : null}
        </div>
      </div>
    </div>
  )
}

/* ---------------------------------------------------------------- queue */
const FILTERS = [['all', 'All'], ['ready', 'Ready'], ['warning', 'In review'], ['blocked', 'Blocked'], ['failed', 'Failed'], ['approved', 'Approved'], ['overridden', 'Overridden'], ['rejected', 'Rejected']]

function EmptyQueue({ onNew, onSample }) {
  return (
    <div className="empty-state">
      <div className="empty-badge" aria-hidden="true">
        <svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
          <path d="M4 7.5 12 11l8-3.5" />
          <path d="M4 7.5 12 4l8 3.5v9L12 20l-8-3.5z" />
          <path d="M12 11v9" />
        </svg>
      </div>
      <span className="kicker">Start here</span>
      <h3>No invoices in the queue yet</h3>
      <p>Upload your first supplier invoice. SmartDocs reads it, runs the checks and tells you what is safe to approve.</p>
      <div className="empty-actions">
        <button type="button" className="btn btn-primary" onClick={onNew}>Upload your first invoice</button>
        <button type="button" className="btn" onClick={onSample}>Try a sample</button>
      </div>
      <div className="empty-hints">
        <span>PDF</span><span>PNG</span><span>JPG</span><span className="faint">up to 10 MB each</span>
      </div>
    </div>
  )
}

function Queue({ onOpen, onNew, refreshKey }) {
  const [rows, setRows] = useState([]); const [err, setErr] = useState(''); const [loading, setLoading] = useState(true)
  const [filter, setFilter] = useState('all'); const [q, setQ] = useState('')
  const [page, setPage] = useState(1); const [size, setSize] = useState(10)
  useEffect(() => {
    setLoading(true)
    api.list().then(setRows).catch((e) => setErr(String(e.message || e))).finally(() => setLoading(false))
  }, [refreshKey])
  useEffect(() => {
    if (!rows.some((r) => ['queued', 'processing'].includes(processingOf(r)) && decisionOf(r) === 'pending')) return undefined
    const timer = setInterval(() => {
      api.list().then(setRows).catch(() => {})
    }, 2000)
    return () => clearInterval(timer)
  }, [rows])
  const shown = rows.filter((r) => {
    const status = displayStateOf(r)
    if (filter !== 'all' && status !== filter) return false
    if (!q.trim()) return true
    const hay = `${r.vendor || ''} ${r.invoice_no || ''} ${r.filename || ''}`.toLowerCase()
    return hay.includes(q.trim().toLowerCase())
  })
  const counts = rows.reduce((acc, r) => { const s = displayStateOf(r); acc[s] = (acc[s] || 0) + 1; return acc }, {})
  const totalPages = Math.max(1, Math.ceil(shown.length / size))
  const currentPage = Math.min(page, totalPages)
  const start = (currentPage - 1) * size
  const paged = shown.slice(start, start + size)
  const trySample = async () => {
    setErr('')
    try { const inv = await api.sample('clean.pdf'); onOpen(inv.id) }
    catch (e) { setErr(String(e.message || e)) }
  }
  return (
    <div className="queue-view">
      <div className="page-head">
        <div>
          <span className="kicker">Invoice queue</span>
          <h1>My invoices</h1>
          <p className="sub">Every invoice you have uploaded, wherever it has reached.</p>
        </div>
        <div className="page-actions">
          <button type="button" className="btn btn-primary" onClick={onNew}>New invoice</button>
        </div>
      </div>
      {err ? <div className="alert alert-danger" style={{ marginBottom: 12 }}>{err}</div> : null}
      {!loading && rows.length === 0 ? <EmptyQueue onNew={onNew} onSample={trySample} /> : (
        <>
          <div className="filter-bar">
            <input id="queue-search" className="input queue-search" value={q} onChange={(e) => { setQ(e.target.value); setPage(1) }} placeholder="Search vendor, number or file" aria-label="Search the queue" />
            <div className="segmented filter-track" role="tablist" aria-label="Filter invoices">
              {FILTERS.filter(([k]) => k === 'all' || counts[k] || filter === k).map(([k, label]) => (
                <button type="button" role="tab" aria-selected={filter === k} key={k} className={`seg ${filter === k ? 'on' : ''}`} onClick={() => { setFilter(k); setPage(1) }}>
                  {label}{counts[k] ? <span className="seg-count">{counts[k]}</span> : null}
                </button>
              ))}
            </div>
          </div>
          <div className="queue-card">
            <div className="queue-body">
            <table className="tbl req-table">
              <thead><tr><th>Invoice</th><th>Vendor / document</th><th className="right">Amount</th><th>Status</th><th aria-label="Open"></th></tr></thead>
              <tbody>
                {loading ? <tr><td colSpan={5}>Loading…</td></tr>
                  : paged.length ? paged.map((r) => (
                    <tr key={r.id} onClick={() => onOpen(r.id)} style={{ cursor: 'pointer' }}>
                      <td data-label="Invoice">
                        <span className="req-code num">{r.invoice_no || 'No number'}</span>
                        <span className="req-file small faint">{r.filename}</span>
                      </td>
                      <td data-label="Vendor / document">
                        <span className="req-vendor">{r.vendor || 'Unread invoice'}</span>
                        <span className="req-meta small muted">
                          {[r.extraction?.invoice_date, r.extraction?.country, r.extraction?.po_number].filter(Boolean).join(' · ') || 'No date read'}
                          {r.duplicate_of ? <> · <button type="button" className="link-btn dup-inline" onClick={(e) => { e.stopPropagation(); onOpen(r.duplicate_of) }}>Duplicate of #{r.duplicate_of}</button></> : null}
                        </span>
                      </td>
                      <td data-label="Amount" className="right money req-amount">{fmtMoney(r.total, r.currency)}</td>
                      <td data-label="Status"><StatusBadge status={displayStateOf(r)} /></td>
                      <td className="req-chev" aria-hidden="true">→</td>
                    </tr>
                  )) : (
                    <tr><td colSpan={5}>
                      <div className="empty-compact">
                        <strong>No invoice matches this view</strong>
                        <span className="muted small">Try another filter or clear the search.</span>
                        <button type="button" className="btn btn-sm" onClick={() => { setQ(''); setFilter('all') }}>Clear filters</button>
                      </div>
                    </td></tr>
                  )}
              </tbody>
            </table>
            </div>
            <div className="pagination queue-pagination">
              <div className="pagination-inner">
                <span className="showing">Showing {shown.length ? start + 1 : 0}–{Math.min(start + size, shown.length)} of {shown.length}</span>
                <div className="controls">
                  <label className="page-size">Rows
                    <select className="select select-sm" value={size} onChange={(e) => { setSize(Number(e.target.value)); setPage(1) }} aria-label="Rows per page">
                      {[10, 25, 50, 100].map((n) => <option key={n} value={n}>{n}</option>)}
                    </select>
                  </label>
                  <button type="button" className="btn btn-sm" disabled={currentPage <= 1} onClick={() => setPage(currentPage - 1)}>Previous</button>
                  <span className="page-count num">{currentPage} / {totalPages}</span>
                  <button type="button" className="btn btn-sm" disabled={currentPage >= totalPages} onClick={() => setPage(currentPage + 1)}>Next</button>
                </div>
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  )
}

/* ---------------------------------------------------------------- app */
const ROUTE_PATHS = {
  dashboard: 'dashboard', queue: 'invoices', upload: 'upload', compare: 'compare',
  batches: 'batches', 'batch-upload': 'batches/new', organization: 'organization',
  suppliers: 'suppliers', templates: 'templates', similar: 'reference',
}

function parseRoute() {
  const fallback = { view: 'dashboard', selected: null, selectedBatch: null, comparePair: null, selectedSupplier: null, selectedTemplate: null }
  const parts = window.location.hash.replace(/^#\/?/, '').split('/').filter(Boolean)
  if (!parts.length) return fallback
  const [section, rawId] = parts
  const id = rawId && /^\d+$/.test(rawId) ? Number(rawId) : null
  if (section === 'invoices') return { ...fallback, view: id ? 'review' : 'queue', selected: id }
  if (section === 'batches') {
    if (rawId === 'new') return { ...fallback, view: 'batch-upload' }
    return { ...fallback, view: id ? 'batch-detail' : 'batches', selectedBatch: id }
  }
  if (section === 'suppliers') return { ...fallback, view: id ? 'supplier-detail' : 'suppliers', selectedSupplier: id }
  if (section === 'templates') return { ...fallback, view: id ? 'template-detail' : 'templates', selectedTemplate: id }
  const view = Object.entries(ROUTE_PATHS).find(([, path]) => path === section)?.[0]
  return view ? { ...fallback, view } : fallback
}

function pathForRoute(route) {
  if (route.view === 'review') return route.selected ? `#/invoices/${route.selected}` : '#/invoices'
  if (route.view === 'batch-detail') return route.selectedBatch ? `#/batches/${route.selectedBatch}` : '#/batches'
  if (route.view === 'supplier-detail') return route.selectedSupplier ? `#/suppliers/${route.selectedSupplier}` : '#/suppliers'
  if (route.view === 'template-detail') return route.selectedTemplate ? `#/templates/${route.selectedTemplate}` : '#/templates'
  return `#/${ROUTE_PATHS[route.view] || 'dashboard'}`
}

export default function App() {
  const [initialRoute] = useState(parseRoute)
  const [view, setView] = useState(initialRoute.view)
  const [selected, setSelected] = useState(initialRoute.selected)
  const [selectedBatch, setSelectedBatch] = useState(initialRoute.selectedBatch)
  const [comparePair, setComparePair] = useState(initialRoute.comparePair)
  const [selectedSupplier, setSelectedSupplier] = useState(initialRoute.selectedSupplier)
  const [selectedTemplate, setSelectedTemplate] = useState(initialRoute.selectedTemplate)
  const [refreshKey, setRefreshKey] = useState(0)
  const [health, setHealth] = useState(null)
  const [theme, setTheme] = useTheme()
  const applyRoute = (route) => {
    setView(route.view)
    setSelected(route.selected ?? null)
    setSelectedBatch(route.selectedBatch ?? null)
    setComparePair(route.comparePair ?? null)
    setSelectedSupplier(route.selectedSupplier ?? null)
    setSelectedTemplate(route.selectedTemplate ?? null)
  }
  const go = (next, { replace = false } = {}) => {
    const route = { view, selected, selectedBatch, comparePair, selectedSupplier, selectedTemplate, ...next }
    applyRoute(route)
    window.history[replace ? 'replaceState' : 'pushState'](route, '', pathForRoute(route))
    if (['queue', 'batches', 'batch-detail'].includes(route.view)) setRefreshKey((k) => k + 1)
  }
  useEffect(() => { api.health().then(setHealth) }, [view])
  const open = (id) => go({ view: 'review', selected: id })
  const goSearch = () => {
    go({ view: 'queue' })
    setTimeout(() => document.getElementById('queue-search')?.focus(), 60)
  }
  useEffect(() => {
    window.history.replaceState(initialRoute, '', pathForRoute(initialRoute))
    if (initialRoute.view === 'dashboard') {
      window.history.pushState(initialRoute, '', pathForRoute(initialRoute))
    }
    const onPop = (event) => {
      const route = event.state?.view ? event.state : parseRoute()
      applyRoute(route)
      setRefreshKey((k) => k + 1)
    }
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])
  useEffect(() => {
    const onKey = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); goSearch() }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [view])
  return (
    <div className="shell">
      <Sidebar view={view} health={health} setView={(v) => {
        if (v === view) { setRefreshKey((k) => k + 1); return }
        go({ view: v, comparePair: v === 'compare' ? null : comparePair })
      }} />
      <div className="main">
        <Topbar view={view} theme={theme} setTheme={setTheme} onHome={() => go({ view: 'dashboard' })} />
        <main className="page page-anim" key={`${view}-${selected ?? 'none'}-${selectedBatch ?? 'none'}-${selectedSupplier ?? 'none'}-${selectedTemplate ?? 'none'}`}>
          {view === 'dashboard' && <Dashboard onOpen={open} onNew={() => go({ view: 'upload' })} refreshKey={refreshKey} />}
          {view === 'upload' && <Upload onDone={(id) => go({ view: 'review', selected: id })} onBulk={() => go({ view: 'queue' })} onBatch={() => go({ view: 'batch-upload' })} />}
          {view === 'queue' && <Queue onOpen={open} onNew={() => go({ view: 'upload' })} refreshKey={refreshKey} />}
          {view === 'review' && <Review id={selected} onBack={() => go({ view: 'queue', selected: null })} onOpen={(next) => go({ view: 'review', selected: next })} onCompare={(left, right) => go({ view: 'compare', comparePair: { left, right } })} />}
          {view === 'batches' && <Batches onOpen={(id) => go({ view: 'batch-detail', selectedBatch: id })} onNew={() => go({ view: 'batch-upload' })} refreshKey={refreshKey} />}
          {view === 'batch-upload' && <BatchUpload onDone={(batch) => go({ view: 'batch-detail', selectedBatch: batch.id })} />}
          {view === 'batch-detail' && <BatchDetail id={selectedBatch} onBack={() => go({ view: 'batches', selectedBatch: null })} onOpenInvoice={open} refreshKey={refreshKey} />}
          {view === 'compare' && <CompareView refreshKey={refreshKey} initialPair={comparePair} onOpen={open} />}
          {view === 'organization' && <OrganizationOverview refreshKey={refreshKey} onOpenSupplier={(id) => go({ view: 'supplier-detail', selectedSupplier: id })} onOpenTemplate={(id) => go({ view: 'template-detail', selectedTemplate: id })} onOpenInvoice={open} />}
          {view === 'suppliers' && <SuppliersPage refreshKey={refreshKey} onOpen={(id) => go({ view: 'supplier-detail', selectedSupplier: id })} />}
          {view === 'supplier-detail' && <SupplierDetailPage id={selectedSupplier} onBack={() => go({ view: 'suppliers', selectedSupplier: null })} onOpenInvoice={open} refreshKey={refreshKey} />}
          {view === 'templates' && <TemplatesPage refreshKey={refreshKey} onOpen={(id) => go({ view: 'template-detail', selectedTemplate: id })} />}
          {view === 'template-detail' && <TemplateDetailPage id={selectedTemplate} onBack={() => go({ view: 'templates', selectedTemplate: null })} onOpenInvoice={open} refreshKey={refreshKey} />}
          {view === 'similar' && <ReferenceDiscovery refreshKey={refreshKey} onOpenInvoice={open} onCompare={(left, right) => go({ view: 'compare', comparePair: { left, right } })} />}
        </main>
      </div>
    </div>
  )
}
