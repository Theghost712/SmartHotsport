// Sales, payments, refunds, customers, sessions and reports.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useSearchParams } from 'react-router'
import { Code, Dialog, ErrorNote, Field, LoadMore, PageHead, QueryState, Status, Table, useDialog } from '../../components/ui'
import { api, query } from '../../lib/api'
import { bytes, count, daysAgo, duration, isoDate, num, plural, tzs, when } from '../../lib/format'
import { useT } from '../../lib/i18n'
import { usePaged } from '../../lib/paged'
import { allowed, useBusiness } from '../../lib/session'
import type { Customer, Payment, PaymentDetail, Report, Session } from '../../lib/types'
import { useLocations } from './Network'

// --- payments and refunds --------------------------------------------------------------

export function PaymentsPage() {
  const t = useT()
  const { base, businessId } = useBusiness()
  const [params] = useSearchParams()
  const [filters, setFilters] = useState({ status: '', reference: '', needs_review: params.get('needs_review') ?? '' })
  const [applied, setApplied] = useState(filters)
  const payments = usePaged<Payment>(['payments', businessId, applied], `${base}/payments${query(applied)}`)
  const detail = useDialog<string>()
  return (
    <>
      <PageHead title={t('Payments')} intro="Mobile money payments from the portal. A payment becomes a voucher only when the aggregator confirms it." />
      <div className="panel stack">
        <form className="row" onSubmit={(e) => { e.preventDefault(); setApplied(filters) }}>
          <Field label={t('Reference')}><input value={filters.reference} onChange={(e) => setFilters({ ...filters, reference: e.target.value })} placeholder="SH…" /></Field>
          <Field label={t('Status')}>
            <select value={filters.status} onChange={(e) => setFilters({ ...filters, status: e.target.value })}>
              <option value="">Any</option>
              {['successful', 'pending', 'failed', 'expired', 'refunded'].map((s) => <option key={s} value={s}>{t(s)}</option>)}
            </select>
          </Field>
          <label className="check"><input type="checkbox" checked={filters.needs_review === '1'} onChange={(e) => setFilters({ ...filters, needs_review: e.target.checked ? '1' : '' })} /> Needs review only</label>
          <button>{t('Search')}</button>
        </form>
        <QueryState query={payments} isEmpty={!payments.rows.length} empty="No payments match.">
          <Table rows={payments.rows} rowKey={(r) => r.id} onRowClick={(r) => detail.open(r.id)} columns={[
            { label: t('When'), cell: (r) => when(r.created_at) },
            { label: t('Reference'), cell: (r) => <span className="voucher-code">{r.reference}</span> },
            { label: 'Number', cell: (r) => r.msisdn },
            { label: t('Package'), cell: (r) => r.package_name },
            { label: t('Amount'), cell: (r) => tzs(r.amount_tzs), numeric: true },
            { label: t('Status'), cell: (r) => <>{<Status value={r.status} />}{r.needs_review && <span className="pill warn"> review</span>}</> },
          ]} />
          <LoadMore next={payments.next} onClick={() => payments.fetchNextPage()} busy={payments.isFetchingNextPage} />
        </QueryState>
      </div>
      {detail.value && <PaymentDialog id={detail.value} onClose={detail.close} />}
    </>
  )
}

function PaymentDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const { base, businessId, role } = useBusiness()
  const client = useQueryClient()
  const t = useT()
  const [method, setMethod] = useState<'aggregator' | 'manual'>('aggregator')
  const [reason, setReason] = useState('')
  const [key] = useState(() => crypto.randomUUID())
  const payment = useQuery({ queryKey: ['payment', id], queryFn: () => api<PaymentDetail>(`${base}/payments/${id}`) })
  const refund = useMutation({
    mutationFn: () => api(`${base}/payments/${id}/refunds`, { method: 'POST', body: { method, reason }, headers: { 'Idempotency-Key': key } }),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: ['payment', id] })
      await client.invalidateQueries({ queryKey: ['payments', businessId] })
    },
  })
  const p = payment.data
  return (
    <Dialog open title={p ? `Payment ${p.reference}` : 'Payment'} onClose={onClose}>
      <QueryState query={payment}>
        {p && (
          <>
            <ul className="facts">
              <li><Status value={p.status} /></li>
              <li><b>{tzs(p.amount_tzs)}</b> · {p.package_name} · {p.location_name}</li>
              <li>{p.msisdn}</li>
              <li>{when(p.created_at)}</li>
            </ul>
            {p.voucher_code && <p>Voucher: <Code value={p.voucher_code} /></p>}
            {p.needs_review && <div className="notice warning">{p.review_note || 'Flagged for review.'}</div>}
            {p.refunds.map((r) => (
              <div key={r.id} className={`notice ${r.status === 'failed' ? 'danger' : ''}`}>
                Refund {r.method === 'manual' ? 'paid by hand' : 'through the aggregator'}: <Status value={r.status} /> {r.last_error}
              </div>
            ))}
            {allowed(role, 'refund') && p.status === 'successful' && (
              <form className="form" onSubmit={(e) => { e.preventDefault(); if (confirm(`Refund ${tzs(p.amount_tzs)}? The voucher stops working.`)) refund.mutate() }}>
                <h3>{t('Refund')}</h3>
                <p className="small muted">Only for a voucher that has never been used.</p>
                <ErrorNote error={refund.error} />
                <Field label="How the money goes back">
                  <select value={method} onChange={(e) => setMethod(e.target.value as 'aggregator' | 'manual')}>
                    <option value="aggregator">To the customer's mobile money, through the aggregator</option>
                    <option value="manual">I paid it back myself (cash or transfer)</option>
                  </select>
                </Field>
                <Field label="Reason"><input value={reason} onChange={(e) => setReason(e.target.value)} required maxLength={200} /></Field>
                <button className="danger" disabled={refund.isPending}>{t('Refund')} {tzs(p.amount_tzs)}</button>
              </form>
            )}
            <details>
              <summary>What happened</summary>
              <Table rows={p.events} rowKey={(e) => e.created_at + e.kind} columns={[
                { label: t('When'), cell: (e) => when(e.created_at) },
                { label: 'Step', cell: (e) => e.kind.replace(/_/g, ' ') },
                { label: 'Result', cell: (e) => e.outcome },
              ]} />
            </details>
          </>
        )}
      </QueryState>
    </Dialog>
  )
}

// --- sessions --------------------------------------------------------------------------

export function SessionsPage() {
  const t = useT()
  const { base, businessId, role } = useBusiness()
  const client = useQueryClient()
  const [tab, setTab] = useState<'active' | 'history'>('active')
  const active = useQuery({
    queryKey: ['sessions-active', businessId],
    queryFn: () => api<Session[]>(`${base}/sessions/active`),
    refetchInterval: 30_000,
  })
  const history = usePaged<Session>(['sessions', businessId], `${base}/sessions`, tab === 'history')
  const end = useMutation({
    mutationFn: (id: number) => api(`${base}/sessions/${id}/disconnect`, { method: 'POST' }),
    onSuccess: () => client.invalidateQueries({ queryKey: ['sessions-active', businessId] }),
  })
  const columns = [
    { label: t('Code'), cell: (r: Session) => <Code value={r.voucher_code} /> },
    { label: t('Router'), cell: (r: Session) => `${r.device_name} · ${r.location_name}` },
    { label: 'Started', cell: (r: Session) => when(r.started_at) },
    { label: 'Time', cell: (r: Session) => duration(r.seconds), numeric: true },
    { label: 'Data', cell: (r: Session) => bytes(r.bytes_in + r.bytes_out), numeric: true },
  ]
  return (
    <>
      <PageHead title={t('Active sessions')} intro="Who is connected now. Ending a session disconnects the phone; the voucher keeps any time left." />
      <div className="tabs" role="tablist">
        <button role="tab" aria-selected={tab === 'active'} onClick={() => setTab('active')}>Connected now</button>
        <button role="tab" aria-selected={tab === 'history'} onClick={() => setTab('history')}>{t('Session history')}</button>
      </div>
      <div className="panel">
        <ErrorNote error={end.error} />
        {tab === 'active' ? (
          <QueryState query={active} isEmpty={!active.data?.length} empty="Nobody is connected right now.">
            <Table rows={active.data ?? []} rowKey={(r) => String(r.id)} columns={[
              ...columns,
              ...(allowed(role, 'endSession') ? [{ label: '', cell: (r: Session) => <button className="danger" onClick={() => confirm('Disconnect this phone?') && end.mutate(r.id)}>{t('End session')}</button> }] : []),
            ]} />
          </QueryState>
        ) : (
          <QueryState query={history} isEmpty={!history.rows.length} empty="No sessions yet.">
            <Table rows={history.rows} rowKey={(r) => String(r.id)} columns={[...columns, { label: 'Ended', cell: (r) => (r.stopped_at ? `${when(r.stopped_at)} (${r.terminate_cause ?? ''})` : 'open') }]} />
            <LoadMore next={history.next} onClick={() => history.fetchNextPage()} busy={history.isFetchingNextPage} />
          </QueryState>
        )}
      </div>
    </>
  )
}

// --- customers ---------------------------------------------------------------------------

export function CustomersPage() {
  const t = useT()
  const { base, businessId, role } = useBusiness()
  const client = useQueryClient()
  const [phone, setPhone] = useState('')
  const [applied, setApplied] = useState('')
  const customers = usePaged<Customer>(['customers', businessId, applied], `${base}/customers${query({ phone: applied })}`)
  const refresh = () => client.invalidateQueries({ queryKey: ['customers', businessId] })
  const block = useMutation({
    mutationFn: (c: Customer) => api(`${base}/customers/${c.id}/block`, { method: 'POST', body: { blocked: !c.blocked_at, reason: c.blocked_at ? '' : (prompt('Why block this number?') ?? '') } }),
    onSuccess: refresh,
  })
  const exportData = useMutation({
    mutationFn: async (c: Customer) => {
      const data = await api(`${base}/customers/${c.id}/export`, { method: 'POST' })
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
      const link = document.createElement('a')
      link.href = URL.createObjectURL(blob)
      link.download = `customer-${c.id}.json`
      link.click()
      URL.revokeObjectURL(link.href)
    },
  })
  const erase = useMutation({ mutationFn: (c: Customer) => api(`${base}/customers/${c.id}/personal-data`, { method: 'DELETE' }), onSuccess: refresh })
  const owner = allowed(role, 'customerData')
  const detail = useDialog<string>()
  return (
    <>
      <PageHead title={t('Customers')} intro="Numbers that bought online. Numbers are partly hidden; the owner can export or delete a customer's data on request." />
      <div className="panel stack">
        <ErrorNote error={block.error ?? exportData.error ?? erase.error} />
        <form className="row" onSubmit={(e) => { e.preventDefault(); setApplied(phone) }}>
          <Field label={t('Phone number')}><input inputMode="tel" value={phone} onChange={(e) => setPhone(e.target.value)} /></Field>
          <button>{t('Search')}</button>
        </form>
        <QueryState query={customers} isEmpty={!customers.rows.length} empty="No customers yet. They appear after their first online purchase.">
          <Table rows={customers.rows} rowKey={(r) => r.id} onRowClick={(r) => detail.open(r.id)} columns={[
            { label: t('Phone number'), cell: (r) => r.phone ?? <span className="muted">deleted</span> },
            { label: 'Purchases', cell: (r) => num(r.purchases), numeric: true },
            { label: 'Spent', cell: (r) => tzs(r.spent_tzs), numeric: true },
            { label: 'Last purchase', cell: (r) => when(r.last_purchase_at) },
            { label: t('Status'), cell: (r) => (r.blocked_at ? <span className="pill bad">blocked</span> : <span className="pill good">can buy</span>) },
            {
              label: '',
              cell: (r) => !r.data_deleted_at && (
                <div className="row" onClick={(e) => e.stopPropagation()}>
                  <button onClick={() => block.mutate(r)}>{r.blocked_at ? t('Unblock') : t('Block')}</button>
                  {owner && <button onClick={() => exportData.mutate(r)}>{t('Export')}</button>}
                  {owner && <button className="danger" onClick={() => confirm('Delete this customer\'s phone number everywhere? Sales stay, without the number.') && erase.mutate(r)}>Delete data</button>}
                </div>
              ),
            },
          ]} />
          <LoadMore next={customers.next} onClick={() => customers.fetchNextPage()} busy={customers.isFetchingNextPage} />
        </QueryState>
      </div>
      <BlockedDevices />
      {detail.value && <CustomerDialog id={detail.value} onClose={detail.close} />}
    </>
  )
}

type CustomerDetail = Customer & {
  history: { reference: string; amount_tzs: number; status: string; package: string; created_at: string }[]
  usage: { sessions: number; seconds: number; upload_bytes: number; download_bytes: number }
}

function CustomerDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const { base } = useBusiness()
  const t = useT()
  const customer = useQuery({ queryKey: ['customer', id], queryFn: () => api<CustomerDetail>(`${base}/customers/${id}`) })
  const c = customer.data
  return (
    <Dialog open title={c?.phone ?? 'Customer'} onClose={onClose}>
      <QueryState query={customer}>
        {c && (
          <>
            <ul className="facts">
              <li><b>{num(c.purchases)}</b> {plural(c.purchases, 'purchase', 'purchases')}</li>
              <li><b>{tzs(c.spent_tzs)}</b> spent</li>
              <li>Online <b>{duration(c.usage.seconds)}</b> in {count(c.usage.sessions, 'session', 'sessions')}</li>
              <li>{bytes(c.usage.download_bytes)} down, {bytes(c.usage.upload_bytes)} up</li>
            </ul>
            <Table rows={c.history.slice().reverse()} rowKey={(p) => p.reference} columns={[
              { label: t('When'), cell: (p) => when(p.created_at) },
              { label: t('Package'), cell: (p) => p.package },
              { label: t('Amount'), cell: (p) => tzs(p.amount_tzs), numeric: true },
              { label: t('Status'), cell: (p) => <Status value={p.status} /> },
            ]} />
          </>
        )}
      </QueryState>
    </Dialog>
  )
}

function BlockedDevices() {
  const { base, businessId } = useBusiness()
  const client = useQueryClient()
  const [mac, setMac] = useState('')
  const [reason, setReason] = useState('')
  const devices = useQuery({ queryKey: ['blocked-devices', businessId], queryFn: () => api<{ id: string; mac: string; reason: string; created_at: string }[]>(`${base}/customers/blocked-devices`) })
  const refresh = () => client.invalidateQueries({ queryKey: ['blocked-devices', businessId] })
  const block = useMutation({ mutationFn: () => api(`${base}/customers/blocked-devices`, { method: 'POST', body: { mac, reason } }), onSuccess: () => { setMac(''); setReason(''); refresh() } })
  const unblock = useMutation({ mutationFn: (id: string) => api(`${base}/customers/blocked-devices/${id}`, { method: 'DELETE' }), onSuccess: refresh })
  return (
    <section className="panel stack" style={{ marginTop: '1.25rem' }}>
      <div>
        <h2>Blocked phones</h2>
        <p className="small muted">Block a phone by its MAC address (shown in Active sessions). It is refused at every router of this business, and any session it has now ends.</p>
      </div>
      <ErrorNote error={block.error ?? unblock.error} />
      <form className="row" onSubmit={(e) => { e.preventDefault(); block.mutate() }}>
        <Field label="MAC address"><input value={mac} onChange={(e) => setMac(e.target.value)} placeholder="AA:BB:CC:DD:EE:FF" required /></Field>
        <Field label="Reason"><input value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
        <button className="danger" disabled={block.isPending}>Block phone</button>
      </form>
      <QueryState query={devices} isEmpty={!devices.data?.length} empty="No phones are blocked.">
        <Table rows={devices.data ?? []} rowKey={(d) => d.id} columns={[
          { label: 'MAC address', cell: (d) => <span className="voucher-code">{d.mac}</span> },
          { label: 'Reason', cell: (d) => d.reason || '—' },
          { label: 'Since', cell: (d) => when(d.created_at) },
          { label: '', cell: (d) => <button onClick={() => unblock.mutate(d.id)}>Unblock</button> },
        ]} />
      </QueryState>
    </section>
  )
}

// --- reports -----------------------------------------------------------------------------

const GROUPS: Record<string, string[]> = {
  sales: ['day', 'week', 'month', 'location', 'package', 'method', 'channel'],
  payments: ['day', 'week', 'month', 'location', 'status'],
  usage: ['day', 'week', 'month', 'location', 'device'],
}
const COLUMNS: Record<string, [string, string, 'tzs' | 'num' | 'pct' | 'time' | 'bytes'][]> = {
  sales: [['sales', 'Sales', 'num'], ['gross_tzs', 'Gross', 'tzs'], ['refunds_tzs', 'Refunds', 'tzs'], ['commissions_tzs', 'Commissions', 'tzs'], ['net_tzs', 'Net', 'tzs']],
  payments: [['attempts', 'Attempts', 'num'], ['successful', 'Paid', 'num'], ['failed', 'Failed', 'num'], ['expired', 'Expired', 'num'], ['amount_tzs', 'Amount', 'tzs'], ['success_rate', 'Success', 'pct']],
  usage: [['sessions', 'Sessions', 'num'], ['vouchers', 'Vouchers', 'num'], ['seconds', 'Time', 'time'], ['download_bytes', 'Download', 'bytes'], ['upload_bytes', 'Upload', 'bytes']],
}

function show(value: number | string | null | undefined, kind: string) {
  const n = Number(value ?? 0)
  if (kind === 'tzs') return tzs(n)
  if (kind === 'pct') return `${Math.round(n * 100)}%`
  if (kind === 'time') return duration(n)
  if (kind === 'bytes') return bytes(n)
  return num(n)
}

export function ReportsPage() {
  const t = useT()
  const { base, businessId, role } = useBusiness()
  const locations = useLocations()
  const kinds = role === 'cashier' ? ['sales'] : ['sales', 'payments', 'usage']
  const [form, setForm] = useState(() => ({ kind: 'sales', from: daysAgo(29), to: isoDate(new Date()), group_by: 'day', location_id: '' }))
  const [applied, setApplied] = useState(form)
  const params = query({ from: applied.from, to: applied.to, group_by: applied.group_by, location_id: applied.location_id })
  const report = useQuery({ queryKey: ['report', businessId, applied], queryFn: () => api<Report>(`${base}/reports/${applied.kind}${params}`) })
  const columns = COLUMNS[applied.kind]
  return (
    <>
      <PageHead title={t('Reports')} intro="Calculated from the ledger, so refunds and corrections are always included."
        actions={<>
          <a className="button" href={`${base}/reports/${applied.kind}.csv${params}`}>CSV</a>
          <a className="button" href={`${base}/reports/${applied.kind}.pdf${params}`}>PDF</a>
        </>} />
      <div className="panel stack">
        <form className="row" onSubmit={(e) => { e.preventDefault(); setApplied(form) }}>
          <Field label="Report">
            <select value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value, group_by: 'day' })}>
              {kinds.map((k) => <option key={k} value={k}>{k === 'sales' ? 'Sales' : k === 'payments' ? 'Payments' : 'Usage'}</option>)}
            </select>
          </Field>
          <Field label="From"><input type="date" value={form.from} onChange={(e) => setForm({ ...form, from: e.target.value })} /></Field>
          <Field label="To"><input type="date" value={form.to} onChange={(e) => setForm({ ...form, to: e.target.value })} /></Field>
          <Field label="Group by">
            <select value={form.group_by} onChange={(e) => setForm({ ...form, group_by: e.target.value })}>
              {GROUPS[form.kind].map((g) => <option key={g} value={g}>{g}</option>)}
            </select>
          </Field>
          <Field label={t('Location')}>
            <select value={form.location_id} onChange={(e) => setForm({ ...form, location_id: e.target.value })}>
              <option value="">All</option>
              {locations.data?.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
            </select>
          </Field>
          <button className="primary">Show</button>
        </form>
        <QueryState query={report} isEmpty={!report.data?.rows.length} empty={t('No data for this period.')}>
          {report.data && (
            <Table
              rows={report.data.rows}
              rowKey={(r) => String(r.key ?? r.label)}
              columns={[
                { label: report.data.group_by.charAt(0).toUpperCase() + report.data.group_by.slice(1), cell: (r) => String(r.label ?? '—') },
                ...columns.map(([field, label, kind]) => ({ label, cell: (r: Record<string, unknown>) => show(r[field] as number, kind), numeric: true })),
              ]}
              foot={
                <tfoot>
                  <tr>
                    <td data-label="">Total</td>
                    {columns.map(([field, label, kind]) => <td key={field} data-label={label} className="num">{show(report.data!.totals[field], kind)}</td>)}
                  </tr>
                </tfoot>
              }
            />
          )}
        </QueryState>
      </div>
    </>
  )
}
