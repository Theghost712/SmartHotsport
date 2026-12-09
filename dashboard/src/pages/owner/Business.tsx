// Owner-only settings: merchant account, staff, subscription, business details; and registering a business.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate } from 'react-router'
import { ErrorNote, Field, PageHead, QueryState, Status, Table } from '../../components/ui'
import { api, ApiError, upload } from '../../lib/api'
import { day, tzs, when } from '../../lib/format'
import { useT } from '../../lib/i18n'
import { buildCredentials, credentialFields, isAzamPay, missingFields, providerName } from '../../lib/merchant'
import { useBusiness, useMe } from '../../lib/session'
import type { Business, Member, Merchant, Role, Subscription } from '../../lib/types'

export function MerchantPage() {
  const t = useT()
  const { base, businessId } = useBusiness()
  const client = useQueryClient()
  const merchant = useQuery({
    queryKey: ['merchant', businessId],
    queryFn: async () => {
      try {
        return await api<Merchant>(`${base}/merchant-account`)
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) return null
        throw error
      }
    },
  })
  const [form, setForm] = useState({ provider: '', external_merchant_id: '' })
  const [details, setDetails] = useState<Record<string, string>>({})
  const fields = credentialFields(form.provider)
  const missing = missingFields(form.provider, details)
  const save = useMutation({
    mutationFn: () => api(`${base}/merchant-account`, {
      method: 'PUT',
      body: {
        provider: providerName(form.provider),
        external_merchant_id: form.external_merchant_id,
        credentials: buildCredentials(form.provider, details),
      },
    }),
    onSuccess: () => client.invalidateQueries({ queryKey: ['merchant', businessId] }),
  })
  const verify = useMutation({
    mutationFn: () => api(`${base}/merchant-account/verify`, { method: 'POST' }),
    onSettled: () => client.invalidateQueries({ queryKey: ['merchant', businessId] }),
  })
  const m = merchant.data
  return (
    <>
      <PageHead title={t('Merchant account')} intro="Customers pay into your own aggregator account; SmartHotspot never holds your money. The portal sells online only after the account is verified." />
      <div className="grid-2">
        <section className="panel stack">
          <h2>Current account</h2>
          <QueryState query={merchant}>
            {m ? (
              <>
                <ul className="facts">
                  <li><Status value={m.status} /></li>
                  <li>{m.provider} · {m.external_merchant_id}</li>
                  {m.verified_at && <li>Verified {when(m.verified_at)}</li>}
                </ul>
                {m.last_error && <div className="notice danger">{m.last_error}</div>}
                {m.callback_url && (
                  <div className="stack">
                    <p className="muted">Register this callback URL for your app in the AzamPay portal, exactly as shown:</p>
                    <code className="voucher-code" style={{ whiteSpace: 'normal', overflowWrap: 'anywhere' }}>{m.callback_url}</code>
                  </div>
                )}
                <ErrorNote error={verify.error} />
                {m.status !== 'verified' && <button className="primary" onClick={() => verify.mutate()} disabled={verify.isPending}>Check with the aggregator</button>}
              </>
            ) : (
              <p className="muted">No account yet. Add the details your aggregator gave you.</p>
            )}
          </QueryState>
        </section>
        <section className="panel">
          <form className="form" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
            <h2>{m ? 'Replace details' : 'Add details'}</h2>
            <ErrorNote error={save.error} />
            <Field label="Aggregator" hint="The short name SmartHotspot support gave you, for example azampay."><input value={form.provider} onChange={(e) => setForm({ ...form, provider: e.target.value })} required /></Field>
            <Field label="Merchant ID" hint={isAzamPay(form.provider) ? 'Your AzamPay merchant or account number, for your records.' : undefined}><input value={form.external_merchant_id} onChange={(e) => setForm({ ...form, external_merchant_id: e.target.value })} required /></Field>
            {fields.map((field) => (
              <Field key={field.key} label={field.optional ? field.label : `${field.label} *`} hint={field.hint}>
                <input
                  type={field.secret ? 'password' : 'text'}
                  value={details[field.key] ?? ''}
                  onChange={(e) => setDetails({ ...details, [field.key]: e.target.value })}
                  autoComplete="off"
                  required={!field.optional}
                />
              </Field>
            ))}
            <button className="primary" disabled={save.isPending || missing.length > 0}>{t('Save')}</button>
            {save.isSuccess && <div className="notice">Saved. Now check it with the aggregator.</div>}
          </form>
        </section>
      </div>
    </>
  )
}

const ROLES: Role[] = ['owner', 'manager', 'cashier', 'viewer']
const ROLE_HELP: Record<Role, string> = {
  owner: 'Everything, including money settings and staff',
  manager: 'Locations, routers, packages, vouchers, refunds, reports',
  cashier: 'Makes and prints vouchers; sees own sales',
  viewer: 'Reads sales and reports',
}

export function StaffPage() {
  const t = useT()
  const { base, businessId } = useBusiness()
  const me = useMe()
  const client = useQueryClient()
  const members = useQuery({ queryKey: ['members', businessId], queryFn: () => api<Member[] | { results: Member[] }>(`${base}/members`) })
  const [phone, setPhone] = useState('')
  const [role, setRole] = useState<Role>('cashier')
  const refresh = () => client.invalidateQueries({ queryKey: ['members', businessId] })
  const add = useMutation({ mutationFn: () => api(`${base}/members`, { method: 'POST', body: { phone, role } }), onSuccess: () => { setPhone(''); refresh() } })
  const change = useMutation({ mutationFn: ({ id, role }: { id: string; role: Role }) => api(`${base}/members/${id}`, { method: 'PATCH', body: { role } }), onSuccess: refresh })
  const remove = useMutation({ mutationFn: (id: string) => api(`${base}/members/${id}`, { method: 'DELETE' }), onSuccess: refresh })
  const list = Array.isArray(members.data) ? members.data : (members.data?.results ?? [])
  return (
    <>
      <PageHead title={t('Staff')} intro="People who can sign in to this business. They need their own SmartHotspot account first." />
      <div className="panel stack">
        <form className="row" onSubmit={(e) => { e.preventDefault(); add.mutate() }}>
          <Field label="Their phone number"><input inputMode="tel" value={phone} onChange={(e) => setPhone(e.target.value)} required /></Field>
          <Field label={t('Role')}>
            <select value={role} onChange={(e) => setRole(e.target.value as Role)}>
              {ROLES.map((r) => <option key={r} value={r}>{t(r)}</option>)}
            </select>
          </Field>
          <button className="primary" disabled={add.isPending}>{t('Add staff')}</button>
        </form>
        <p className="small muted">{ROLE_HELP[role]}.</p>
        <ErrorNote error={add.error ?? change.error ?? remove.error} />
        <QueryState query={members}>
          <Table rows={list} rowKey={(r) => r.id} columns={[
            { label: t('Name'), cell: (r) => <><strong>{r.user.full_name}</strong><div className="small muted">{r.user.phone}</div></> },
            {
              label: t('Role'),
              cell: (r) => (
                <select aria-label={`Role for ${r.user.full_name}`} value={r.role} onChange={(e) => change.mutate({ id: r.id, role: e.target.value as Role })}>
                  {ROLES.map((x) => <option key={x} value={x}>{t(x)}</option>)}
                </select>
              ),
            },
            { label: 'Since', cell: (r) => day(r.created_at) },
            { label: '', cell: (r) => r.user.id !== me.data?.id && <button className="danger" onClick={() => confirm(`Remove ${r.user.full_name}?`) && remove.mutate(r.id)}>{t('Remove')}</button> },
          ]} />
        </QueryState>
      </div>
    </>
  )
}

export function SubscriptionPage() {
  const t = useT()
  const { base, businessId } = useBusiness()
  const sub = useQuery({ queryKey: ['subscription', businessId], queryFn: () => api<Subscription>(`${base}/subscription`) })
  const sms = useQuery({ queryKey: ['sms-usage', businessId], queryFn: () => api<{ months: { month: string; sent: number }[] }>(`${base}/sms-usage`) })
  const s = sub.data
  return (
    <>
      <PageHead title={t('Subscription')} intro="If a subscription ends, the portal keeps selling for 7 days. After that only online sales stop; vouchers and connected customers keep working." />
      <div className="panel">
        <QueryState query={sub}>
          {s && (s.plan ? (
            <ul className="facts">
              <li><Status value={s.state} /></li>
              <li><b>{s.plan.name}</b>, {tzs(s.plan.price_tzs_month)} a month</li>
              <li>Paid until {day(s.period_end)}</li>
              {s.state !== 'active' && <li>Online sales stop {day(s.grace_end)}</li>}
            </ul>
          ) : (
            <p>No plan is set yet. During the pilot SmartHotspot sets plans for you.</p>
          ))}
        </QueryState>
      </div>
      <section className="panel" style={{ marginTop: '1.25rem' }}>
        <h2 style={{ marginBottom: '0.75rem' }}>SMS sent</h2>
        <p className="small muted">Codes, receipts and notices sent to your customers and staff{s?.plan ? `; your plan includes ${s.plan.sms_included_month.toLocaleString('en-US')} a month` : ''}.</p>
        <QueryState query={sms} isEmpty={!sms.data?.months.length} empty="No SMS sent yet.">
          <Table rows={sms.data?.months ?? []} rowKey={(r) => r.month} columns={[
            { label: 'Month', cell: (r) => r.month },
            { label: 'SMS', cell: (r) => r.sent.toLocaleString('en-US'), numeric: true },
          ]} />
        </QueryState>
      </section>
    </>
  )
}

export function SettingsPage() {
  const { base, businessId, business } = useBusiness()
  // The form starts from the business's saved details, so it waits until they have loaded
  // (a reload of this page) and starts again when the owner switches business.
  if (!business) return null
  return <SettingsForm key={business.id} base={base} businessId={businessId} business={business} />
}

function SettingsForm({ base, businessId, business }: { base: string; businessId: string; business: Business }) {
  const t = useT()
  const client = useQueryClient()
  const [form, setForm] = useState(() => ({
    name: business.name ?? '', phone: business.phone ?? '', email: business.email ?? '',
    portal_color: business.portal_color ?? '#0E7C66', tcra_licence_no: business.tcra_licence_no ?? '',
    tcra_licence_type: business.tcra_licence_type ?? '', tcra_licence_expiry: business.tcra_licence_expiry ?? '',
  }))
  const save = useMutation({
    mutationFn: () => api(`${base}/`, { method: 'PATCH', body: { ...form, tcra_licence_expiry: form.tcra_licence_expiry || null } }),
    onSuccess: () => client.invalidateQueries({ queryKey: ['my-businesses'] }),
  })
  const fields = save.error instanceof ApiError ? save.error.fieldErrors() : {}
  const set = (key: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [key]: e.target.value })
  const logo = useMutation({
    mutationFn: (file: File | null) => (file ? upload(`${base}/logo`, 'logo', file) : api(`${base}/logo`, { method: 'DELETE' }).then(() => undefined)),
    onSuccess: () => client.invalidateQueries({ queryKey: ['my-businesses'] }),
  })
  return (
    <>
      <PageHead title={t('Settings')} intro={`Business ID ${businessId}`} />
      <form className="panel form" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
        <ErrorNote error={Object.keys(fields).length ? null : save.error} />
        {save.isSuccess && <div className="notice">{t('Save changes')} ✓</div>}
        <div className="form-grid">
          <Field label={t('Name')} error={fields.name}><input value={form.name} onChange={set('name')} required /></Field>
          <Field label={t('Phone number')} error={fields.phone}><input value={form.phone} onChange={set('phone')} /></Field>
          <Field label="Email" error={fields.email}><input type="email" value={form.email} onChange={set('email')} /></Field>
          <Field label="Portal colour" hint="Customers see it on your Wi-Fi login page." error={fields.portal_color}>
            <input type="color" value={form.portal_color} onChange={set('portal_color')} />
          </Field>
          <Field label="TCRA licence number" error={fields.tcra_licence_no}><input value={form.tcra_licence_no} onChange={set('tcra_licence_no')} /></Field>
          <Field label="TCRA licence type" error={fields.tcra_licence_type}><input value={form.tcra_licence_type} onChange={set('tcra_licence_type')} /></Field>
          <Field label="Licence expiry" error={fields.tcra_licence_expiry}><input type="date" value={form.tcra_licence_expiry ?? ''} onChange={set('tcra_licence_expiry')} /></Field>
        </div>
        <div><button className="primary" disabled={save.isPending}>{t('Save changes')}</button></div>
      </form>
      <section className="panel stack" style={{ marginTop: '1.25rem' }}>
        <h2>Portal logo</h2>
        <p className="small muted">Shown above your business name on the Wi-Fi login page. PNG or JPEG, up to 500 KB; it is resized to fit 480 × 160.</p>
        <ErrorNote error={logo.error} />
        {business.logo_updated_at && <img src={`${base}/logo?v=${business.logo_updated_at}`} alt="Current logo" style={{ maxHeight: 64, maxWidth: 240, objectFit: 'contain' }} />}
        <div className="row">
          <label className="button">
            {business.logo_updated_at ? 'Replace logo' : 'Upload logo'}
            <input type="file" accept="image/png,image/jpeg" className="visually-hidden" onChange={(e) => { const f = e.target.files?.[0]; if (f) logo.mutate(f); e.target.value = '' }} />
          </label>
          {business.logo_updated_at && <button className="danger" onClick={() => logo.mutate(null)} disabled={logo.isPending}>Remove logo</button>}
        </div>
      </section>
    </>
  )
}

/** First run, or another business: register it for approval (FR-008 to FR-013, FR-171). */
export function StartPage() {
  const navigate = useNavigate()
  const client = useQueryClient()
  const me = useMe()
  const [form, setForm] = useState({ name: '', phone: '', email: '', tcra_licence_no: '', accept_dpa: false })
  const create = useMutation({
    mutationFn: () => api<Business>('/api/v1/businesses', { method: 'POST', body: { ...form, email: form.email || undefined } }),
    onSuccess: async (business) => {
      await client.invalidateQueries({ queryKey: ['my-businesses'] })
      navigate(`/b/${business.id}/settings`)
    },
  })
  const fields = create.error instanceof ApiError ? create.error.fieldErrors() : {}
  return (
    <div className="content" style={{ margin: '0 auto', maxWidth: 640 }}>
      <PageHead title="Register your business" intro="SmartHotspot checks each business before it can sell. You can set up locations and packages while you wait." />
      {me.data && !me.data.phone_verified && (
        <div className="notice warning">Verify your phone number first: <a href={`/verify?phone=${encodeURIComponent(me.data.phone)}`}>enter the SMS code</a>.</div>
      )}
      <form className="panel form" onSubmit={(e) => { e.preventDefault(); create.mutate() }}>
        <ErrorNote error={Object.keys(fields).length ? null : create.error} />
        <Field label="Business name" error={fields.name}><input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required /></Field>
        <Field label="Business phone" error={fields.phone}><input inputMode="tel" value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} /></Field>
        <Field label="Email (optional)" error={fields.email}><input type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></Field>
        <Field label="TCRA licence number, if you have one" error={fields.tcra_licence_no}><input value={form.tcra_licence_no} onChange={(e) => setForm({ ...form, tcra_licence_no: e.target.value })} /></Field>
        <label className="check">
          <input type="checkbox" checked={form.accept_dpa} onChange={(e) => setForm({ ...form, accept_dpa: e.target.checked })} required />
          I accept the data processing agreement: my business controls its customers' data and SmartHotspot processes it for us.
        </label>
        <div><button className="primary" disabled={create.isPending}>Register business</button></div>
      </form>
    </div>
  )
}
