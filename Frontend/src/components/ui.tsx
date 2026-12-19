/** Building blocks used by every page. */

import { useEffect, useRef, useState, type MouseEvent, type ReactNode } from 'react'
import { formatLabel } from '../lib/format'
import { useAction, type Query } from '../lib/query'
import { navigate } from '../lib/router'
import { dismissToast, useToasts } from '../lib/toast'

type Tone = 'neutral' | 'good' | 'warning' | 'bad' | 'accent'

export function Link({ to, className, children }: { to: string; className?: string; children: ReactNode }) {
  function onClick(event: MouseEvent) {
    // Let the browser handle "open in new tab" and similar.
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
    event.preventDefault()
    navigate(to)
  }
  return (
    <a className={className} href={to} onClick={onClick}>
      {children}
    </a>
  )
}

interface ButtonProps {
  children: ReactNode
  onClick?: () => void
  variant?: 'primary' | 'secondary' | 'danger' | 'quiet'
  type?: 'button' | 'submit'
  disabled?: boolean
  small?: boolean
  label?: string
}

export function Button({ children, onClick, variant = 'secondary', type = 'button', disabled, small, label }: ButtonProps) {
  return (
    <button
      aria-label={label}
      className={`button ${variant}${small ? ' small' : ''}`}
      disabled={disabled}
      onClick={onClick}
      type={type}
    >
      {children}
    </button>
  )
}

interface PageProps {
  title: string
  subtitle?: ReactNode
  back?: { to: string; label: string }
  actions?: ReactNode
  children: ReactNode
}

export function Page({ title, subtitle, back, actions, children }: PageProps) {
  return (
    <>
      <header className="page-header">
        <div>
          {back && (
            <Link className="back-link" to={back.to}>
              ← {back.label}
            </Link>
          )}
          <h1>{title}</h1>
          {subtitle && <div className="subtitle">{subtitle}</div>}
        </div>
        {actions && <div className="actions">{actions}</div>}
      </header>
      {children}
    </>
  )
}

export function Card({ title, actions, children }: { title?: string; actions?: ReactNode; children: ReactNode }) {
  return (
    <section className="card">
      {(title || actions) && (
        <header className="card-header">
          {title && <h2>{title}</h2>}
          {actions && <div className="actions">{actions}</div>}
        </header>
      )}
      {children}
    </section>
  )
}

export function Badge({ tone = 'neutral', children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`badge ${tone}`}>{children}</span>
}

const STATUS_TONES: Record<string, Tone> = {
  healthy: 'good',
  sent: 'good',
  delivered: 'good',
  received: 'good',
  approved: 'good',
  completed: 'good',
  success: 'good',
  done: 'good',
  connected: 'good',
  online: 'good',
  Hot: 'good',
  at_risk: 'warning',
  pending: 'warning',
  queued: 'warning',
  sending: 'warning',
  awaiting_approval: 'warning',
  high: 'warning',
  Warm: 'warning',
  running: 'accent',
  scheduled: 'accent',
  stalled: 'bad',
  failed: 'bad',
  blocked: 'bad',
  error: 'bad',
  rejected: 'bad',
  undelivered: 'bad',
  offline: 'bad',
  unavailable: 'bad',
}

export function Status({ value }: { value: string | null }) {
  return value ? <Badge tone={STATUS_TONES[value]}>{formatLabel(value)}</Badge> : null
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="empty">{children}</p>
}

export function Loading() {
  return (
    <div className="loading" role="status">
      Loading…
    </div>
  )
}

export function ErrorNotice({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="notice bad" role="alert">
      <span>{message}</span>
      {onRetry && (
        <Button onClick={onRetry} small>
          Try again
        </Button>
      )}
    </div>
  )
}

/** Show loading and error states, and the content once there is data. */
export function Async<T>({ query, children }: { query: Query<T>; children: (data: T) => ReactNode }) {
  if (query.data !== undefined) return <>{children(query.data)}</>
  if (query.error) return <ErrorNotice message={query.error} onRetry={query.reload} />
  return <Loading />
}

interface DialogProps {
  title: string
  onClose: () => void
  children: ReactNode
}

export function Dialog({ title, onClose, children }: DialogProps) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current
    if (dialog && !dialog.open) dialog.showModal()
    return () => dialog?.close()
  }, [])
  return (
    <dialog
      aria-label={title}
      onCancel={(event) => {
        // File inputs inside the dialog send this event too.
        if (event.target !== event.currentTarget) return
        event.preventDefault()
        onClose()
      }}
      ref={ref}
    >
      <header className="dialog-header">
        <h2>{title}</h2>
        <Button label="Close" onClick={onClose} small variant="quiet">
          ✕
        </Button>
      </header>
      {children}
    </dialog>
  )
}

interface ConfirmButtonProps<T> {
  children: ReactNode
  question: string
  action: () => Promise<T>
  done: string | ((result: T) => string)
  onDone?: () => void
  small?: boolean
  label?: string
}

/** A button for destructive actions. It asks first. */
export function ConfirmButton<T>(props: ConfirmButtonProps<T>) {
  const { children, question, action, done, onDone, small, label } = props
  const [open, setOpen] = useState(false)
  const { busy, run } = useAction()

  async function confirm() {
    let succeeded = false
    await run(async () => {
      const result = await action()
      succeeded = true
      return result
    }, done)
    setOpen(false)
    if (succeeded) onDone?.()
  }

  return (
    <>
      <Button label={label} onClick={() => setOpen(true)} small={small} variant="danger">
        {children}
      </Button>
      {open && (
        <Dialog onClose={() => setOpen(false)} title="Are you sure?">
          <p>{question}</p>
          <footer className="dialog-footer">
            <Button onClick={() => setOpen(false)}>Keep</Button>
            <Button disabled={busy} onClick={() => void confirm()} variant="danger">
              {children}
            </Button>
          </footer>
        </Dialog>
      )}
    </>
  )
}

export function Tile({ label, value, detail, to }: { label: string; value: ReactNode; detail?: ReactNode; to?: string }) {
  const content = (
    <>
      <span className="tile-label">{label}</span>
      <strong className="tile-value">{value}</strong>
      {detail && <span className="tile-detail">{detail}</span>}
    </>
  )
  return to ? (
    <Link className="tile" to={to}>
      {content}
    </Link>
  ) : (
    <div className="tile">{content}</div>
  )
}

interface TabsProps<T extends string> {
  label: string
  value: T
  options: { value: T; label: string }[]
  onChange: (value: T) => void
}

export function Tabs<T extends string>({ label, value, options, onChange }: TabsProps<T>) {
  return (
    <div aria-label={label} className="tabs" role="group">
      {options.map((option) => (
        <button
          aria-pressed={option.value === value}
          key={option.value}
          onClick={() => onChange(option.value)}
          type="button"
        >
          {option.label}
        </button>
      ))}
    </div>
  )
}

export function Details({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="details">
      {items.map(([term, value]) => (
        <div key={term}>
          <dt>{term}</dt>
          <dd>{value === null || value === undefined || value === '' ? '–' : value}</dd>
        </div>
      ))}
    </dl>
  )
}

interface Bar {
  label: string
  value: number
  text: string
}

/** Horizontal bars for one measure. Every bar is labeled, so the numbers never depend on color or hover. */
export function Bars({ bars }: { bars: Bar[] }) {
  const largest = Math.max(...bars.map((bar) => bar.value), 0)
  return (
    <ul className="bars">
      {bars.map((bar) => (
        <li key={bar.label} title={`${bar.label}: ${bar.text}`}>
          <span>{bar.label}</span>
          <span className="bar-track">
            <span className="bar-fill" style={{ width: largest > 0 ? `${(bar.value / largest) * 100}%` : 0 }} />
          </span>
          <span className="bar-text">{bar.text}</span>
        </li>
      ))}
    </ul>
  )
}

export function Toaster() {
  const toasts = useToasts()
  const ref = useRef<HTMLDivElement>(null)
  // Reopening the popover puts it above a dialog that opened in the meantime.
  useEffect(() => {
    const popover = ref.current
    if (!popover) return
    if (popover.matches(':popover-open')) popover.hidePopover()
    if (toasts.length > 0) popover.showPopover()
  }, [toasts])
  return (
    <div aria-live="polite" className="toasts" popover="manual" ref={ref}>
      {toasts.map((toast) => (
        <div className={`toast ${toast.tone}`} key={toast.id}>
          <span>{toast.text}</span>
          <Button label="Dismiss" onClick={() => dismissToast(toast.id)} small variant="quiet">
            ✕
          </Button>
        </div>
      ))}
    </div>
  )
}
