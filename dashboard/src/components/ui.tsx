import { useEffect, useRef, useState, type ReactNode } from 'react'
import { ApiError } from '../lib/api'
import { code as formatCode } from '../lib/format'
import { useT } from '../lib/i18n'

export function PageHead({ title, intro, actions }: { title: string; intro?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="page-head">
      <div>
        <h1>{title}</h1>
        {intro && <p>{intro}</p>}
      </div>
      {actions && <div className="row">{actions}</div>}
    </div>
  )
}

/** Loading, error and empty states for every list (SRS 7.1). */
export function QueryState({
  query,
  empty,
  isEmpty,
  children,
}: {
  query: { isPending: boolean; isError: boolean; error: unknown; refetch: () => unknown }
  empty?: ReactNode
  isEmpty?: boolean
  children: ReactNode
}) {
  const t = useT()
  if (query.isPending) return <div className="state" role="status">{t('Loading')}</div>
  if (query.isError) {
    return (
      <div className="state error" role="alert">
        <p>{errorText(query.error, t('Something went wrong.'))}</p>
        <button onClick={() => query.refetch()}>{t('Try again')}</button>
      </div>
    )
  }
  if (isEmpty) return <div className="state">{empty}</div>
  return <>{children}</>
}

export function errorText(error: unknown, fallback = 'Something went wrong.'): string {
  if (error instanceof ApiError) {
    const fields = Object.values(error.fieldErrors())
    return fields.length && error.code === 'validation_error' ? fields.join(' ') : error.message
  }
  return fallback
}

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null
  return (
    <div className="notice danger" role="alert">
      {errorText(error)}
    </div>
  )
}

export function Field({
  label,
  hint,
  error,
  children,
}: {
  label: string
  hint?: string
  error?: string
  children: ReactNode
}) {
  return (
    <label className="field">
      {label}
      {children}
      {hint && <span className="hint">{hint}</span>}
      {error && <span className="error">{error}</span>}
    </label>
  )
}

const GOOD = new Set(['online', 'active', 'successful', 'verified', 'completed', 'closed', 'sold', 'available', 'resolved'])
const WARN = new Set(['pending', 'pending_setup', 'initiated', 'grace', 'requested', 'suspended', 'open', 'reserved', 'allocated'])
const BAD = new Set(['offline', 'failed', 'expired', 'deactivated', 'error', 'disabled', 'refunded', 'removed', 'cancelled'])

export function Status({ value }: { value: string }) {
  const t = useT()
  const tone = GOOD.has(value) ? 'good' : WARN.has(value) ? 'warn' : BAD.has(value) ? 'bad' : ''
  return <span className={`pill ${tone}`}>{t(value).replace(/_/g, ' ')}</span>
}

export function Code({ value }: { value: string }) {
  return <span className="voucher-code">{formatCode(value)}</span>
}

export type Column<T> = {
  label: string
  cell: (row: T) => ReactNode
  numeric?: boolean
}

export function Table<T>({
  columns,
  rows,
  rowKey,
  onRowClick,
  foot,
}: {
  columns: Column<T>[]
  rows: T[]
  rowKey: (row: T) => string
  onRowClick?: (row: T) => void
  foot?: ReactNode
}) {
  return (
    <div style={{ overflowX: 'auto' }}>
      <table className="data">
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c.label} className={c.numeric ? 'num' : undefined} scope="col">
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr
              key={rowKey(row)}
              className={onRowClick ? 'clickable' : undefined}
              onClick={onRowClick ? () => onRowClick(row) : undefined}
              tabIndex={onRowClick ? 0 : undefined}
              onKeyDown={
                onRowClick
                  ? (e) => {
                      if (e.key === 'Enter') onRowClick(row)
                    }
                  : undefined
              }
            >
              {columns.map((c) => (
                <td key={c.label} data-label={c.label} className={c.numeric ? 'num' : undefined}>
                  {c.cell(row)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
        {foot}
      </table>
    </div>
  )
}

/** A native modal dialog: focus moves in, Escape closes, the page behind is inert. */
export function Dialog({
  open,
  title,
  onClose,
  children,
  actions,
}: {
  open: boolean
  title: string
  onClose: () => void
  children: ReactNode
  actions?: ReactNode
}) {
  const ref = useRef<HTMLDialogElement>(null)
  const t = useT()
  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    if (open && !dialog.open) dialog.showModal()
    if (!open && dialog.open) dialog.close()
  }, [open])
  return (
    <dialog ref={ref} onClose={onClose} aria-labelledby="dialog-title">
      <div className="dialog-body">
        <h2 id="dialog-title">{title}</h2>
        {children}
      </div>
      <div className="dialog-actions">
        {actions}
        <button type="button" onClick={onClose}>
          {t('Close')}
        </button>
      </div>
    </dialog>
  )
}

export function useDialog<T = true>() {
  const [value, setValue] = useState<T | null>(null)
  return { value, open: (v: T) => setValue(v), close: () => setValue(null), isOpen: value !== null }
}

export function LoadMore({ next, onClick, busy }: { next: string | null; onClick: () => void; busy?: boolean }) {
  const t = useT()
  if (!next) return null
  return (
    <div style={{ textAlign: 'center', marginTop: '1rem' }}>
      <button onClick={onClick} disabled={busy}>
        {t('Load more')}
      </button>
    </div>
  )
}
