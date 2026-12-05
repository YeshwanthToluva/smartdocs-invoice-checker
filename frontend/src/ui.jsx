export function Badge({ tone = 'grey', children }) {
  return <span className={`badge badge-${tone}`}>{children}</span>
}

const STATUS_TONE = {
  ready: 'green',
  warning: 'amber',
  queued: 'blue',
  completed: 'green',
  pending: 'grey',
  failed: 'red',
  overridden: 'blue',
  pass: 'green',
  processing: 'blue',
  needs_review: 'amber',
  warn: 'amber',
  blocked: 'red',
  fail: 'red',
  approved: 'green',
  rejected: 'red',
}

const STATUS_LABEL = {
  ready: 'Ready',
  warning: 'In review',
  queued: 'Queued',
  completed: 'Completed',
  pending: 'Pending',
  failed: 'Failed',
  overridden: 'Overridden',
  processing: 'Processing',
  needs_review: 'In review',
  blocked: 'Blocked',
  approved: 'Approved',
  rejected: 'Rejected',
  pass: 'Pass',
  warn: 'Warning',
  fail: 'Fail',
}

export function StatusBadge({ status }) {
  const label = STATUS_LABEL[status] || (status || '—').replace(/_/g, ' ')
  return <Badge tone={STATUS_TONE[status] || 'grey'}>{label}</Badge>
}

export function Confidence({ value }) {
  if (value === undefined || value === null) return null
  const pct = Math.round(value * 100)
  const tone = pct >= 80 ? 'high' : pct >= 60 ? '' : 'low'
  return (
    <span className={`confidence ${tone}`} title="Extraction confidence, always verify">
      {pct}%
    </span>
  )
}

export function Card({ title, action, children }) {
  return (
    <section className="card">
      {title ? (
        <header className="card-head">
          <h2>{title}</h2>
          {action}
        </header>
      ) : null}
      <div className="card-body">{children}</div>
    </section>
  )
}

export function EmptyState({ title, message, action }) {
  return (
    <div className="empty">
      <h3>{title}</h3>
      <p>{message}</p>
      {action}
    </div>
  )
}

export function CheckDot({ level }) {
  const tone = level === 'fail' ? 'red' : level === 'warn' ? 'amber' : 'green'
  return <span className={`check-dot check-${tone}`} aria-hidden="true" />
}
