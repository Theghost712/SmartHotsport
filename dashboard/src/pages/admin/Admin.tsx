// Platform administration (SDD 9.3). Every call needs a super admin signed in with two-factor.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Dialog, ErrorNote, Field, LoadMore, PageHead, QueryState, Status, Table, useDialog } from '../../components/ui'
import { api, query } from '../../lib/api'
import { count, daysAgo, day, isoDate, localInputValue, num, plural, tzs, when } from '../../lib/format'
import { useT } from '../../lib/i18n'
import { usePaged } from '../../lib/paged'
import type { AuditEntry, Business, Payment, Plan, ReconciliationRun } from '../../lib/types'
import { Conversation, type Ticket } from '../owner/Support'

export function AdminSummaryPage() {
  const t = useT()
  const [from, setFrom] = useState(() => daysAgo(29))
  const [to, setTo] = useState(() => isoDate(new Date()))
  const summary = useQuery({
    queryKey: ['admin-summary', from, to],
    queryFn: () => api<{ businesses: Record<string, number>; devices: Record<string, number>; online_payments: number; online_payments_tzs: number }>(`/api/v1/admin/reports/summary${query({ from, to })}`),
  })
  const s = summary.data
  return (
    <>
      <PageHead title={t('Platform totals')} />
      <div className="panel stack">
        <div className="row">
          <Field label="From"><input type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></Field>
          <Field label="To"><input type="date" value={to} onChange={(e) => setTo(e.target.value)} /></Field>
        </div>
        <QueryState query={summary}>
          {s && (
            <div className="today" style={{ borderBottom: 0, paddingBottom: 0 }}>
              <div className="sentence">
                {count(s.online_payments, 'online payment', 'online payments')} worth <span className="money">{tzs(s.online_payments_tzs)}</span> went to businesses' own accounts.
              </div>
              <ul className="facts sub">
                {Object.entries(s.businesses).map(([k, v]) => <li key={k}><b>{num(v)}</b> {k} {plural(v, 'business', 'businesses')}</li>)}
                {Object.entries(s.devices).map(([k, v]) => <li key={k}><b>{num(v)}</b> {plural(v, 'router', 'routers')} {k.replace('_', ' ')}</li>)}
              </ul>
            </div>
          )}
        </QueryState>
      </div>
    </>
  )
}

export function AdminBusinessesPage() {
  const t = useT()
  const client = useQueryClient()
  const [status, setStatus] = useState('pending')
  const businesses = usePaged<Business>(['admin-businesses', status], `/api/v1/admin/businesses${query({ status })}`)
  const plans = useQuery({ queryKey: ['plans'], queryFn: () => api<Plan[]>('/api/v1/admin/plans') })
  const dialog = useDialog<Business>()
  const [reason, setReason] = useState('')
  const [planId, setPlanId] = useState('')
  const [paidUntil, setPaidUntil] = useState(() => daysAgo(-30))
  const refresh = () => client.invalidateQueries({ queryKey: ['admin-businesses'] })
  const act = useMutation({
    mutationFn: ({ id, action }: { id: string; action: string }) => api(`/api/v1/admin/businesses/${id}/${action}`, { method: 'POST', body: { reason } }),
    onSuccess: () => { refresh(); dialog.close() },
  })
  const subscribe = useMutation({
    mutationFn: (id: string) => api(`/api/v1/admin/businesses/${id}/subscription`, { method: 'PUT', body: { plan_id: planId, period_end: `${paidUntil}T23:59:59+03:00` } }),
  })
  const b = dialog.value
  return (
    <>
      <PageHead title={t('Businesses')} intro="Approve new businesses after checking their documents; suspend one that breaks the terms." />
      <div className="tabs" role="tablist">
        {['pending', 'active', 'suspended', 'deactivated'].map((s) => (
          <button key={s} role="tab" aria-selected={status === s} onClick={() => setStatus(s)}>{s}</button>
        ))}
      </div>
      <div className="panel">
        <QueryState query={businesses} isEmpty={!businesses.rows.length} empty={status === 'pending' ? 'No businesses are waiting for approval.' : 'None.'}>
          <Table rows={businesses.rows} rowKey={(r) => r.id} onRowClick={(r) => { setReason(''); act.reset(); subscribe.reset(); setPlanId(plans.data?.[0]?.id ?? ''); dialog.open(r) }} columns={[
            { label: t('Name'), cell: (r) => <strong>{r.name}</strong> },
            { label: t('Phone number'), cell: (r) => r.phone },
            { label: 'TCRA licence', cell: (r) => r.tcra_licence_no || '—' },
            { label: 'Registered', cell: (r) => day(r.created_at) },
            { label: t('Status'), cell: (r) => <Status value={r.status} /> },
          ]} />
          <LoadMore next={businesses.next} onClick={() => businesses.fetchNextPage()} busy={businesses.isFetchingNextPage} />
        </QueryState>
      </div>
      {b && (
        <Dialog open title={b.name} onClose={dialog.close}>
          <ErrorNote error={act.error ?? subscribe.error} />
          <ul className="facts">
            <li><Status value={b.status} /></li>
            <li>{b.phone} {b.email}</li>
            <li>TCRA: {b.tcra_licence_no || 'none'} {b.tcra_licence_type} {b.tcra_licence_expiry && `until ${day(b.tcra_licence_expiry)}`}</li>
          </ul>
          <Field label="Reason (needed to suspend or deactivate)"><input value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
          <div className="row">
            {b.status === 'pending' && <button className="primary" onClick={() => act.mutate({ id: b.id, action: 'approve' })}>Approve</button>}
            {b.status === 'suspended' && <button className="primary" onClick={() => act.mutate({ id: b.id, action: 'reactivate' })}>Reactivate</button>}
            {['pending', 'active'].includes(b.status) && <button className="danger" onClick={() => act.mutate({ id: b.id, action: 'suspend' })}>Suspend</button>}
            {b.status !== 'deactivated' && <button className="danger" onClick={() => confirm('Deactivate for good?') && act.mutate({ id: b.id, action: 'deactivate' })}>Deactivate</button>}
          </div>
          <h3>Subscription</h3>
          <div className="row">
            <Field label="Plan">
              <select value={planId} onChange={(e) => setPlanId(e.target.value)}>
                {plans.data?.map((p) => <option key={p.id} value={p.id}>{p.name} · {tzs(p.price_tzs_month)}</option>)}
              </select>
            </Field>
            <Field label="Paid until"><input type="date" value={paidUntil} onChange={(e) => setPaidUntil(e.target.value)} /></Field>
            <button onClick={() => subscribe.mutate(b.id)} disabled={!planId || subscribe.isPending}>Set plan</button>
          </div>
          {subscribe.isSuccess && <div className="notice">Plan set.</div>}
        </Dialog>
      )}
    </>
  )
}

export function AdminTransactionsPage() {
  const t = useT()
  const [status, setStatus] = useState('')
  const rows = usePaged<Payment>(['admin-transactions', status], `/api/v1/admin/transactions${query({ status })}`)
  return (
    <>
      <PageHead title={t('Transactions')} intro="Online payments across every business." />
      <div className="panel stack">
        <Field label={t('Status')}>
          <select value={status} onChange={(e) => setStatus(e.target.value)} style={{ maxWidth: 220 }}>
            <option value="">Any</option>
            {['successful', 'pending', 'failed', 'expired', 'refunded'].map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </Field>
        <QueryState query={rows} isEmpty={!rows.rows.length} empty="No transactions.">
          <Table rows={rows.rows} rowKey={(r) => r.id} columns={[
            { label: t('When'), cell: (r) => when(r.created_at) },
            { label: 'Business', cell: (r) => r.business_name },
            { label: t('Reference'), cell: (r) => <span className="voucher-code">{r.reference}</span> },
            { label: t('Amount'), cell: (r) => tzs(r.amount_tzs), numeric: true },
            { label: t('Status'), cell: (r) => <Status value={r.status} /> },
          ]} />
          <LoadMore next={rows.next} onClick={() => rows.fetchNextPage()} busy={rows.isFetchingNextPage} />
        </QueryState>
      </div>
    </>
  )
}

const CASES: Record<string, string> = {
  recovered: 'Paid at the aggregator but SmartHotspot never heard; the voucher was issued and sent by SMS',
  missing_at_provider: 'SmartHotspot recorded a sale the aggregator did not report',
  amount_mismatch: 'The amounts differ',
  unknown_reference: 'The aggregator reported a reference SmartHotspot does not know',
}

export function AdminReconciliationPage() {
  const t = useT()
  const client = useQueryClient()
  const [date, setDate] = useState(() => daysAgo(1))
  const runs = useQuery({ queryKey: ['reconciliation', date], queryFn: () => api<ReconciliationRun[]>(`/api/v1/admin/reconciliation/${date}`) })
  const refresh = () => client.invalidateQueries({ queryKey: ['reconciliation', date] })
  const rerun = useMutation({ mutationFn: () => api(`/api/v1/admin/reconciliation/${date}`, { method: 'POST' }), onSuccess: refresh })
  const resolve = useMutation({
    mutationFn: ({ id, note }: { id: string; note: string }) => api(`/api/v1/admin/reconciliation/items/${id}/resolve`, { method: 'POST', body: { note } }),
    onSuccess: refresh,
  })
  return (
    <>
      <PageHead title={t('Reconciliation')} intro="Each night at 02:00 every business's payments are compared with the aggregator's report. A day closes when every difference has a decision."
        actions={<button onClick={() => rerun.mutate()} disabled={rerun.isPending}>Run this day again</button>} />
      <div className="panel stack">
        <Field label="Day"><input type="date" value={date} onChange={(e) => setDate(e.target.value)} style={{ maxWidth: 220 }} /></Field>
        <ErrorNote error={rerun.error ?? resolve.error} />
        <QueryState query={runs} isEmpty={!runs.data?.length} empty="No reconciliation for this day yet.">
          {runs.data?.map((run) => (
            <section key={run.id} className="stack" style={{ borderTop: '1px solid var(--line)', paddingTop: '1rem' }}>
              <div className="row" style={{ alignItems: 'center' }}>
                <h3 style={{ flex: 1 }}>{run.business_name}</h3>
                <Status value={run.status} />
                <span className="small muted">{run.matched} matched · report {tzs(run.report_total_tzs)} · ours {tzs(run.our_total_tzs)}</span>
              </div>
              {run.error && <div className="notice danger">{run.error}</div>}
              {run.items.length > 0 && (
                <Table rows={run.items} rowKey={(i) => i.id} columns={[
                  { label: t('Reference'), cell: (i) => <span className="voucher-code">{i.reference}</span> },
                  { label: 'What differs', cell: (i) => CASES[i.case] ?? i.case },
                  { label: 'Aggregator', cell: (i) => (i.report_amount_tzs === null ? '—' : tzs(i.report_amount_tzs)), numeric: true },
                  { label: 'Ours', cell: (i) => (i.our_amount_tzs === null ? '—' : tzs(i.our_amount_tzs)), numeric: true },
                  {
                    label: 'Decision',
                    cell: (i) => i.status === 'resolved' ? <span className="small">{i.resolution_note}</span> : (
                      <button onClick={() => { const note = prompt('What did you decide, and why?'); if (note) resolve.mutate({ id: i.id, note }) }}>Resolve</button>
                    ),
                  },
                ]} />
              )}
            </section>
          ))}
        </QueryState>
      </div>
    </>
  )
}

export function AdminPlansPage() {
  const t = useT()
  const client = useQueryClient()
  const plans = useQuery({ queryKey: ['plans'], queryFn: () => api<Plan[]>('/api/v1/admin/plans') })
  const [form, setForm] = useState({ name: '', price_tzs_month: 30000, max_locations: '', max_devices: '', sms_included_month: 500 })
  const create = useMutation({
    mutationFn: () => api('/api/v1/admin/plans', {
      method: 'POST',
      body: { ...form, max_locations: form.max_locations ? Number(form.max_locations) : null, max_devices: form.max_devices ? Number(form.max_devices) : null },
    }),
    onSuccess: () => client.invalidateQueries({ queryKey: ['plans'] }),
  })
  return (
    <>
      <PageHead title={t('Plans')} intro="Monthly plans for businesses. During the pilot, plans are assigned by hand on each business." />
      <div className="grid-2">
        <div className="panel">
          <QueryState query={plans} isEmpty={!plans.data?.length} empty="No plans yet.">
            <Table rows={plans.data ?? []} rowKey={(p) => p.id} columns={[
              { label: t('Name'), cell: (p) => <strong>{p.name}</strong> },
              { label: 'Per month', cell: (p) => tzs(p.price_tzs_month), numeric: true },
              { label: 'Locations', cell: (p) => p.max_locations ?? 'Unlimited', numeric: true },
              { label: 'Routers', cell: (p) => p.max_devices ?? 'Unlimited', numeric: true },
              { label: 'SMS', cell: (p) => num(p.sms_included_month), numeric: true },
            ]} />
          </QueryState>
        </div>
        <form className="panel form" onSubmit={(e) => { e.preventDefault(); create.mutate() }}>
          <h2>New plan</h2>
          <ErrorNote error={create.error} />
          <Field label={t('Name')}><input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required /></Field>
          <Field label="TZS per month"><input type="number" min={0} value={form.price_tzs_month} onChange={(e) => setForm({ ...form, price_tzs_month: Number(e.target.value) })} /></Field>
          <Field label="Locations" hint="Empty means unlimited."><input type="number" min={1} value={form.max_locations} onChange={(e) => setForm({ ...form, max_locations: e.target.value })} /></Field>
          <Field label="Routers" hint="Empty means unlimited."><input type="number" min={1} value={form.max_devices} onChange={(e) => setForm({ ...form, max_devices: e.target.value })} /></Field>
          <Field label="SMS included per month"><input type="number" min={0} value={form.sms_included_month} onChange={(e) => setForm({ ...form, sms_included_month: Number(e.target.value) })} /></Field>
          <div><button className="primary" disabled={create.isPending}>Create plan</button></div>
        </form>
      </div>
    </>
  )
}

export function AdminAuditPage() {
  const t = useT()
  const [action, setAction] = useState('')
  const [applied, setApplied] = useState('')
  const log = usePaged<AuditEntry>(['audit', applied], `/api/v1/admin/audit-logs${query({ action: applied })}`)
  return (
    <>
      <PageHead title={t('Audit log')} intro="Every sensitive action, who did it and from where. Entries cannot be changed or deleted." />
      <div className="panel stack">
        <form className="row" onSubmit={(e) => { e.preventDefault(); setApplied(action) }}>
          <Field label="Action"><input value={action} onChange={(e) => setAction(e.target.value)} placeholder="refund.completed" /></Field>
          <button>{t('Search')}</button>
        </form>
        <QueryState query={log} isEmpty={!log.rows.length} empty="No entries.">
          <Table rows={log.rows} rowKey={(r) => r.id} columns={[
            { label: t('When'), cell: (r) => when(r.created_at) },
            { label: 'Action', cell: (r) => <strong>{r.action}</strong> },
            { label: 'Who', cell: (r) => String(r.actor ?? 'system') },
            { label: 'IP', cell: (r) => r.ip_address ?? '—' },
            { label: 'Details', cell: (r) => <span className="small">{JSON.stringify(r.details)}</span> },
          ]} />
          <LoadMore next={log.next} onClick={() => log.fetchNextPage()} busy={log.isFetchingNextPage} />
        </QueryState>
      </div>
    </>
  )
}

type Incident = {
  id: string
  title: string
  description: string
  severity: string
  status: string
  personal_data_involved: boolean
  detected_at: string
  commission_notified_at: string | null
  businesses_notified_at: string | null
  business_ids: string[]
}

export function AdminIncidentsPage() {
  const client = useQueryClient()
  const incidents = usePaged<Incident>(['incidents'], '/api/v1/admin/incidents')
  const businesses = usePaged<Business>(['admin-businesses', 'active'], '/api/v1/admin/businesses?status=active')
  const [form, setForm] = useState(() => ({ title: '', description: '', severity: 'medium', personal_data_involved: false, detected_at: localInputValue(new Date()), business_ids: [] as string[] }))
  const refresh = () => client.invalidateQueries({ queryKey: ['incidents'] })
  const create = useMutation({
    mutationFn: () => api('/api/v1/admin/incidents', { method: 'POST', body: { ...form, detected_at: new Date(form.detected_at).toISOString() } }),
    onSuccess: () => { refresh(); setForm({ ...form, title: '', description: '' }) },
  })
  const change = useMutation({ mutationFn: ({ id, body }: { id: string; body: Record<string, unknown> }) => api(`/api/v1/admin/incidents/${id}`, { method: 'PATCH', body }), onSuccess: refresh })
  const notify = useMutation({ mutationFn: ({ id, message }: { id: string; message: string }) => api(`/api/v1/admin/incidents/${id}/notify`, { method: 'POST', body: { message } }), onSuccess: refresh })
  return (
    <>
      <PageHead title="Security incidents" intro="Record any data security incident, contain it, tell the Commission where personal data is involved, and tell the businesses affected (FR-172)." />
      <div className="grid-2">
        <div className="panel">
          <ErrorNote error={change.error ?? notify.error} />
          <QueryState query={incidents} isEmpty={!incidents.rows.length} empty="No incidents recorded.">
            <Table rows={incidents.rows} rowKey={(r) => r.id} columns={[
              { label: 'Detected', cell: (r) => when(r.detected_at) },
              { label: 'Incident', cell: (r) => <><strong>{r.title}</strong><div className="small muted">{r.severity}{r.personal_data_involved ? ', personal data' : ''} · {r.business_ids.length} businesses</div></> },
              { label: 'Status', cell: (r) => <Status value={r.status} /> },
              {
                label: '',
                cell: (r) => (
                  <div className="row">
                    {r.status === 'open' && <button onClick={() => change.mutate({ id: r.id, body: { status: 'contained' } })}>Contained</button>}
                    {r.status !== 'closed' && <button onClick={() => change.mutate({ id: r.id, body: { status: 'closed' } })}>Close</button>}
                    {!r.commission_notified_at && r.personal_data_involved && <button onClick={() => change.mutate({ id: r.id, body: { commission_notified: true } })}>Commission told</button>}
                    {!!r.business_ids.length && <button onClick={() => { const message = prompt('Message to the owners (what happened, what it means for them, what to do):'); if (message) notify.mutate({ id: r.id, message }) }}>{r.businesses_notified_at ? 'Notify again' : 'Notify owners'}</button>}
                  </div>
                ),
              },
            ]} />
          </QueryState>
        </div>
        <form className="panel form" onSubmit={(e) => { e.preventDefault(); create.mutate() }}>
          <h2>Record an incident</h2>
          <ErrorNote error={create.error} />
          <Field label="Title"><input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} required /></Field>
          <Field label="What happened"><textarea rows={4} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} required /></Field>
          <Field label="Severity">
            <select value={form.severity} onChange={(e) => setForm({ ...form, severity: e.target.value })}>
              {['low', 'medium', 'high', 'critical'].map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
          </Field>
          <Field label="Detected"><input type="datetime-local" value={form.detected_at} onChange={(e) => setForm({ ...form, detected_at: e.target.value })} /></Field>
          <label className="check"><input type="checkbox" checked={form.personal_data_involved} onChange={(e) => setForm({ ...form, personal_data_involved: e.target.checked })} /> Personal data involved</label>
          <fieldset style={{ border: 0, padding: 0 }}>
            <legend style={{ fontWeight: 700 }}>Businesses affected</legend>
            {businesses.rows.map((b) => (
              <label key={b.id} className="check">
                <input type="checkbox" checked={form.business_ids.includes(b.id)} onChange={(e) => setForm({ ...form, business_ids: e.target.checked ? [...form.business_ids, b.id] : form.business_ids.filter((x) => x !== b.id) })} />
                {b.name}
              </label>
            ))}
          </fieldset>
          <div><button className="primary" disabled={create.isPending}>Record incident</button></div>
        </form>
      </div>
    </>
  )
}

type AdminUser = { id: string; phone: string; email: string | null; full_name: string; platform_role: string; is_active: boolean; two_factor_enabled: boolean; businesses: number; created_at: string }

export function AdminUsersPage() {
  const client = useQueryClient()
  const [phone, setPhone] = useState('')
  const [applied, setApplied] = useState('')
  const users = usePaged<AdminUser>(['admin-users', applied], `/api/v1/admin/users${query({ phone: applied })}`)
  const change = useMutation({
    mutationFn: ({ id, action, reason }: { id: string; action: string; reason: string }) => api(`/api/v1/admin/users/${id}/${action}`, { method: 'POST', body: { reason } }),
    onSuccess: () => client.invalidateQueries({ queryKey: ['admin-users'] }),
  })
  return (
    <>
      <PageHead title="Users" intro="Every account on the platform. A suspended user is signed out at once and cannot sign in until reactivated (FR-007)." />
      <div className="panel stack">
        <ErrorNote error={change.error} />
        <form className="row" onSubmit={(e) => { e.preventDefault(); setApplied(phone) }}>
          <Field label="Phone number"><input value={phone} onChange={(e) => setPhone(e.target.value)} /></Field>
          <button>Search</button>
        </form>
        <QueryState query={users} isEmpty={!users.rows.length} empty="No users match.">
          <Table rows={users.rows} rowKey={(u) => u.id} columns={[
            { label: 'Name', cell: (u) => <><strong>{u.full_name}</strong><div className="small muted">{u.phone}</div></> },
            { label: 'Role', cell: (u) => (u.platform_role === 'none' ? 'Business user' : u.platform_role.replace('_', ' ')) },
            { label: 'Businesses', cell: (u) => u.businesses, numeric: true },
            { label: 'Two-factor', cell: (u) => (u.two_factor_enabled ? 'On' : 'Off') },
            { label: 'Status', cell: (u) => <Status value={u.is_active ? 'active' : 'suspended'} /> },
            {
              label: '',
              cell: (u) => u.is_active ? (
                <button className="danger" onClick={() => { const reason = prompt(`Why suspend ${u.full_name}?`); if (reason) change.mutate({ id: u.id, action: 'suspend', reason }) }}>Suspend</button>
              ) : (
                <button onClick={() => change.mutate({ id: u.id, action: 'reactivate', reason: '' })}>Reactivate</button>
              ),
            },
          ]} />
          <LoadMore next={users.next} onClick={() => users.fetchNextPage()} busy={users.isFetchingNextPage} />
        </QueryState>
      </div>
    </>
  )
}

export function AdminTicketsPage() {
  const client = useQueryClient()
  const [status, setStatus] = useState('open')
  const tickets = usePaged<Ticket>(['admin-tickets', status], `/api/v1/admin/tickets${query({ status })}`)
  const open = useDialog<string>()
  const close = useMutation({
    mutationFn: (id: string) => api(`/api/v1/admin/tickets/${id}/close`, { method: 'POST' }),
    onSuccess: () => { client.invalidateQueries({ queryKey: ['admin-tickets'] }); open.close() },
  })
  return (
    <>
      <PageHead title="Support tickets" intro="Questions from businesses. The owner gets an SMS and a dashboard notice for every answer." />
      <div className="tabs" role="tablist">
        {['open', 'answered', 'closed'].map((s) => <button key={s} role="tab" aria-selected={status === s} onClick={() => setStatus(s)}>{s}</button>)}
      </div>
      <div className="panel">
        <QueryState query={tickets} isEmpty={!tickets.rows.length} empty="Nothing here.">
          <Table rows={tickets.rows} rowKey={(r) => r.id} onRowClick={(r) => open.open(r.id)} columns={[
            { label: 'Business', cell: (r) => r.business_name },
            { label: 'Question', cell: (r) => <><strong>{r.subject}</strong><div className="small muted">{r.opened_by_name}</div></> },
            { label: 'Last change', cell: (r) => when(r.updated_at) },
          ]} />
          <LoadMore next={tickets.next} onClick={() => tickets.fetchNextPage()} busy={tickets.isFetchingNextPage} />
        </QueryState>
      </div>
      {open.value && (
        <Conversation path={`/api/v1/admin/tickets/${open.value}`} queryKey={['admin-ticket', open.value]} onClose={open.close}
          actions={<button onClick={() => close.mutate(open.value!)}>Close ticket</button>} />
      )}
    </>
  )
}
