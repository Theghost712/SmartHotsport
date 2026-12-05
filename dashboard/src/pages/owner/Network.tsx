// Locations, routers and packages: what a business sets up once and changes rarely.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Dialog, ErrorNote, Field, PageHead, QueryState, Status, Table, useDialog } from '../../components/ui'
import { api, ApiError } from '../../lib/api'
import { bytes, duration, tzs, when } from '../../lib/format'
import { useT } from '../../lib/i18n'
import { useBusiness } from '../../lib/session'
import type { Device, DeviceHealth, Location, Package } from '../../lib/types'

export function useLocations() {
  const { base, businessId } = useBusiness()
  return useQuery({ queryKey: ['locations', businessId], queryFn: () => api<Location[]>(`${base}/locations`) })
}

export function usePackages() {
  const { base, businessId } = useBusiness()
  return useQuery({ queryKey: ['packages', businessId], queryFn: () => api<Package[]>(`${base}/packages`) })
}

// --- locations ----------------------------------------------------------------------

export function LocationsPage() {
  const t = useT()
  const { base, businessId } = useBusiness()
  const client = useQueryClient()
  const locations = useLocations()
  const dialog = useDialog<Location | 'new'>()
  const [form, setForm] = useState({ name: '', address: '', description: '', status: 'active' })
  const save = useMutation({
    mutationFn: () =>
      dialog.value === 'new'
        ? api(`${base}/locations`, { method: 'POST', body: form })
        : api(`${base}/locations/${(dialog.value as Location).id}`, { method: 'PATCH', body: form }),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: ['locations', businessId] })
      dialog.close()
    },
  })
  const open = (loc: Location | 'new') => {
    save.reset()
    setForm(loc === 'new' ? { name: '', address: '', description: '', status: 'active' } : { name: loc.name, address: loc.address, description: loc.description, status: loc.status })
    dialog.open(loc)
  }
  return (
    <>
      <PageHead
        title={t('Locations')}
        intro="Each place where people connect: a bus stand, a café, a hostel. Routers and packages belong to locations."
        actions={<button className="primary" onClick={() => open('new')}>{t('Add location')}</button>}
      />
      <div className="panel">
        <QueryState query={locations} isEmpty={!locations.data?.length} empty="No locations yet. Add the first place where you sell Wi-Fi.">
          <Table
            rows={locations.data ?? []}
            rowKey={(r) => r.id}
            onRowClick={open}
            columns={[
              { label: t('Name'), cell: (r) => <strong>{r.name}</strong> },
              { label: t('Address'), cell: (r) => r.address },
              { label: t('Status'), cell: (r) => <Status value={r.status} /> },
              {
                label: t('Wi-Fi page'),
                cell: (r) => (
                  <a href={r.portal_url} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}>
                    {t('Open')}
                  </a>
                ),
              },
            ]}
          />
        </QueryState>
        <p className="small muted">{t('The Wi-Fi page is what customers see when they join. Buying and connecting work only from inside the hotspot.')}</p>
      </div>
      <Dialog
        open={dialog.isOpen}
        title={dialog.value === 'new' ? t('Add location') : t('Edit')}
        onClose={dialog.close}
        actions={<button className="primary" form="location-form" disabled={save.isPending}>{t('Save')}</button>}
      >
        <form id="location-form" className="form" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
          <ErrorNote error={save.error} />
          <Field label={t('Name')}><input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required /></Field>
          <Field label={t('Address')}><input value={form.address} onChange={(e) => setForm({ ...form, address: e.target.value })} required /></Field>
          <Field label="Notes (optional)"><input value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></Field>
          <Field label={t('Status')} hint="An inactive location stops selling and its routers refuse new logins.">
            <select value={form.status} onChange={(e) => setForm({ ...form, status: e.target.value })}>
              <option value="active">{t('active')}</option>
              <option value="inactive">{t('inactive')}</option>
            </select>
          </Field>
        </form>
      </Dialog>
    </>
  )
}

// --- routers -------------------------------------------------------------------------

type Script = { script: string; fetch_command: string; expires_at: string }

export function DevicesPage() {
  const t = useT()
  const { base, businessId } = useBusiness()
  const client = useQueryClient()
  const devices = useQuery({ queryKey: ['devices', businessId], queryFn: () => api<Device[]>(`${base}/devices`), refetchInterval: 60_000 })
  const locations = useLocations()
  const add = useDialog()
  const detail = useDialog<Device>()
  const [name, setName] = useState('')
  const [locationId, setLocationId] = useState('')
  const [script, setScript] = useState<Script | null>(null)
  const refresh = () => client.invalidateQueries({ queryKey: ['devices', businessId] })

  const create = useMutation({
    mutationFn: async () => {
      const device = await api<Device>(`${base}/devices`, { method: 'POST', body: { name, location_id: locationId } })
      return api<Script>(`${base}/devices/${device.id}/setup-script`, { method: 'POST' })
    },
    onSuccess: (data) => {
      setScript(data)
      refresh()
    },
  })
  const submit = (e: FormEvent) => {
    e.preventDefault()
    create.mutate()
  }
  return (
    <>
      <PageHead
        title={t('Routers')}
        intro="MikroTik routers that sell your Wi-Fi. Each one connects to SmartHotspot through a private tunnel."
        actions={
          <button className="primary" onClick={() => { setScript(null); setName(''); setLocationId(locations.data?.[0]?.id ?? ''); create.reset(); add.open(true) }}>
            {t('Add router')}
          </button>
        }
      />
      <div className="panel">
        <QueryState query={devices} isEmpty={!devices.data?.length} empty="No routers yet. Add one, then paste its set-up script into the router's terminal.">
          <Table
            rows={devices.data ?? []}
            rowKey={(r) => r.id}
            onRowClick={(r) => detail.open(r)}
            columns={[
              { label: t('Name'), cell: (r) => <strong>{r.name}</strong> },
              { label: t('Location'), cell: (r) => r.location_name },
              { label: t('Status'), cell: (r) => <Status value={r.status} /> },
              { label: 'Last seen', cell: (r) => when(r.last_seen_at) },
              { label: 'RouterOS', cell: (r) => r.routeros_version || '—' },
            ]}
          />
        </QueryState>
      </div>

      <Dialog open={add.isOpen} title={script ? 'Set up the router' : t('Add router')} onClose={add.close}
        actions={!script && <button className="primary" form="device-form" disabled={create.isPending}>Create and get script</button>}>
        {!script ? (
          <form id="device-form" className="form" onSubmit={submit}>
            <ErrorNote error={create.error} />
            <Field label={t('Name')} hint="Something you'll recognise, e.g. 'Mwenge hAP ax2'.">
              <input value={name} onChange={(e) => setName(e.target.value)} required />
            </Field>
            <Field label={t('Location')}>
              <select value={locationId} onChange={(e) => setLocationId(e.target.value)} required>
                {locations.data?.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
              </select>
            </Field>
          </form>
        ) : (
          <ScriptSteps script={script} />
        )}
      </Dialog>

      {detail.value && <DeviceDetail device={detail.value} onClose={detail.close} onChanged={refresh} />}
    </>
  )
}

function ScriptSteps({ script }: { script: Script }) {
  return (
    <>
      <ol style={{ paddingLeft: '1.2rem', margin: 0 }}>
        <li>Connect the router to the internet and open its terminal (WinBox or SSH).</li>
        <li>Paste this one line. It downloads and runs the set-up script once.</li>
      </ol>
      <pre className="script">{script.fetch_command}</pre>
      <button onClick={() => navigator.clipboard?.writeText(script.fetch_command)}>Copy command</button>
      <p className="small muted">
        The link works once and expires {when(script.expires_at)}. The script holds the router's secrets, so don't share it.
      </p>
      <details>
        <summary>Show the full script</summary>
        <pre className="script">{script.script}</pre>
      </details>
    </>
  )
}

function DeviceDetail({ device, onClose, onChanged }: { device: Device; onClose: () => void; onChanged: () => void }) {
  const { base } = useBusiness()
  const t = useT()
  const [script, setScript] = useState<Script | null>(null)
  const health = useQuery({ queryKey: ['device-health', device.id], queryFn: () => api<DeviceHealth[]>(`${base}/devices/${device.id}/health`) })
  const rotate = useMutation({ mutationFn: () => api<Script>(`${base}/devices/${device.id}/rotate-secrets`, { method: 'POST' }), onSuccess: setScript })
  const again = useMutation({ mutationFn: () => api<Script>(`${base}/devices/${device.id}/setup-script`, { method: 'POST' }), onSuccess: setScript })
  const remove = useMutation({
    mutationFn: () => api(`${base}/devices/${device.id}`, { method: 'DELETE' }),
    onSuccess: () => { onChanged(); onClose() },
  })
  const rowsHealth = Array.isArray(health.data) ? health.data : ((health.data as unknown as { results?: DeviceHealth[] })?.results ?? [])
  return (
    <Dialog open title={device.name} onClose={onClose}
      actions={
        <>
          <button className="danger" disabled={remove.isPending} onClick={() => confirm(`Remove ${device.name}? It will stop answering logins.`) && remove.mutate()}>{t('Remove')}</button>
        </>
      }>
      <ErrorNote error={rotate.error ?? again.error ?? remove.error} />
      <p><Status value={device.status} /> · {device.location_name} · tunnel {device.tunnel_ip}</p>
      {script ? <ScriptSteps script={script} /> : (
        <div className="row">
          <button onClick={() => again.mutate()} disabled={again.isPending}>New set-up link</button>
          <button onClick={() => confirm('New secrets mean the router must run a new script. Continue?') && rotate.mutate()} disabled={rotate.isPending}>Change secrets</button>
        </div>
      )}
      <h3>Recent checks</h3>
      <QueryState query={health} isEmpty={!rowsHealth.length} empty="No checks yet.">
        <Table
          rows={rowsHealth.slice(0, 8)}
          rowKey={(r) => r.checked_at}
          columns={[
            { label: t('When'), cell: (r) => when(r.checked_at) },
            { label: 'Result', cell: (r) => (r.ok ? <Status value="online" /> : <span className="pill bad">{r.error || 'no answer'}</span>) },
            { label: 'Latency', cell: (r) => (r.latency_ms === null ? '—' : `${r.latency_ms} ms`), numeric: true },
          ]}
        />
      </QueryState>
    </Dialog>
  )
}

// --- packages ------------------------------------------------------------------------

const HOUR = 3600
const DAY = 86400
const blank = {
  name: '', description: '', price_tzs: 1000, usage_hours: 3, time_counting: 'connected', validity_days: 1,
  data_gb: '', download_kbps: 2048, upload_kbps: 1024, device_limit: 1, status: 'active', location_ids: [] as string[],
}

export function PackagesPage() {
  const t = useT()
  const { base, businessId } = useBusiness()
  const client = useQueryClient()
  const packages = usePackages()
  const locations = useLocations()
  const dialog = useDialog<Package | 'new'>()
  const [form, setForm] = useState(blank)
  const payload = () => ({
    name: form.name,
    description: form.description,
    price_tzs: Number(form.price_tzs),
    usage_seconds: Math.round(Number(form.usage_hours) * HOUR),
    time_counting: form.time_counting,
    validity_seconds: Math.round(Number(form.validity_days) * DAY),
    data_limit_bytes: form.data_gb ? Math.round(Number(form.data_gb) * 1024 ** 3) : null,
    download_kbps: Number(form.download_kbps),
    upload_kbps: Number(form.upload_kbps),
    device_limit: Number(form.device_limit),
    status: form.status,
    location_ids: form.location_ids,
  })
  const save = useMutation({
    mutationFn: () =>
      dialog.value === 'new'
        ? api(`${base}/packages`, { method: 'POST', body: payload() })
        : api(`${base}/packages/${(dialog.value as Package).id}`, { method: 'PATCH', body: payload() }),
    onSuccess: async () => { await client.invalidateQueries({ queryKey: ['packages', businessId] }); dialog.close() },
  })
  const archive = useMutation({
    mutationFn: (id: string) => api(`${base}/packages/${id}/archive`, { method: 'POST' }),
    onSuccess: async () => { await client.invalidateQueries({ queryKey: ['packages', businessId] }); dialog.close() },
  })
  const open = (p: Package | 'new') => {
    save.reset()
    setForm(p === 'new' ? { ...blank, location_ids: locations.data?.map((l) => l.id) ?? [] } : {
      name: p.name, description: p.description, price_tzs: p.price_tzs, usage_hours: (p.usage_seconds ?? p.validity_seconds) / HOUR,
      time_counting: p.time_counting, validity_days: p.validity_seconds / DAY,
      data_gb: p.data_limit_bytes ? String(+(p.data_limit_bytes / 1024 ** 3).toFixed(2)) : '',
      download_kbps: p.download_kbps, upload_kbps: p.upload_kbps, device_limit: p.device_limit,
      status: p.status === 'archived' ? 'inactive' : p.status, location_ids: p.location_ids,
    })
    dialog.open(p)
  }
  const fields = save.error instanceof ApiError ? save.error.fieldErrors() : {}
  const set = (key: keyof typeof blank) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setForm({ ...form, [key]: e.target.value })
  const visible = (packages.data ?? []).filter((p) => p.status !== 'archived')
  return (
    <>
      <PageHead title={t('Packages')} intro="What customers can buy: price, time, speed and data. A voucher keeps the terms it was sold with, so changing a package never changes vouchers already made."
        actions={<button className="primary" onClick={() => open('new')}>{t('Add package')}</button>} />
      <div className="panel">
        <QueryState query={packages} isEmpty={!visible.length} empty="No packages yet. Start with one, such as TZS 1,000 for 3 hours.">
          <Table rows={visible} rowKey={(r) => r.id} onRowClick={open} columns={[
            { label: t('Name'), cell: (r) => <strong>{r.name}</strong> },
            { label: t('Price'), cell: (r) => tzs(r.price_tzs), numeric: true },
            { label: 'Time', cell: (r) => `${duration(r.usage_seconds ?? r.validity_seconds)} ${r.time_counting === 'connected' ? 'online' : 'from first login'}` },
            { label: 'Valid for', cell: (r) => duration(r.validity_seconds) },
            { label: 'Data', cell: (r) => bytes(r.data_limit_bytes) },
            { label: 'Speed', cell: (r) => `${r.download_kbps / 1024} / ${r.upload_kbps / 1024} Mbps` },
            { label: t('Status'), cell: (r) => <Status value={r.status} /> },
          ]} />
        </QueryState>
      </div>
      <Dialog open={dialog.isOpen} title={dialog.value === 'new' ? t('Add package') : t('Edit')} onClose={dialog.close}
        actions={<>
          {dialog.value && dialog.value !== 'new' && <button className="danger" onClick={() => archive.mutate((dialog.value as Package).id)}>Archive</button>}
          <button className="primary" form="package-form" disabled={save.isPending}>{t('Save')}</button>
        </>}>
        <form id="package-form" className="form" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
          <ErrorNote error={Object.keys(fields).length ? null : save.error} />
          <div className="form-grid">
            <Field label={t('Name')} error={fields.name}><input value={form.name} onChange={set('name')} required /></Field>
            <Field label="Price (TZS)" error={fields.price_tzs}><input type="number" min={100} step={50} value={form.price_tzs} onChange={set('price_tzs')} required /></Field>
            <Field label="Usage time (hours)" error={fields.usage_seconds}><input type="number" min={0.25} step={0.25} value={form.usage_hours} onChange={set('usage_hours')} required /></Field>
            <Field label="How time counts" hint={form.time_counting === 'connected' ? 'Only while connected; the customer can pause.' : 'Runs from first login, connected or not.'}>
              <select value={form.time_counting} onChange={set('time_counting')}>
                <option value="connected">Only while connected</option>
                <option value="elapsed">From first login</option>
              </select>
            </Field>
            <Field label="Valid for (days)" hint="The voucher stops working after this, even with time left." error={fields.validity_seconds}><input type="number" min={0.04} step="any" value={form.validity_days} onChange={set('validity_days')} required /></Field>
            <Field label="Data limit (GB)" hint="Empty means unlimited." error={fields.data_limit_bytes}><input type="number" min={0} step="any" value={form.data_gb} onChange={set('data_gb')} /></Field>
            <Field label="Download (kbps)" error={fields.download_kbps}><input type="number" min={64} value={form.download_kbps} onChange={set('download_kbps')} required /></Field>
            <Field label="Upload (kbps)" error={fields.upload_kbps}><input type="number" min={64} value={form.upload_kbps} onChange={set('upload_kbps')} required /></Field>
            <Field label="Devices per voucher" error={fields.device_limit}><input type="number" min={1} max={10} value={form.device_limit} onChange={set('device_limit')} /></Field>
            <Field label={t('Status')}>
              <select value={form.status} onChange={set('status')}>
                <option value="active">On sale</option>
                <option value="inactive">Not on sale</option>
              </select>
            </Field>
          </div>
          <fieldset style={{ border: 0, padding: 0 }}>
            <legend style={{ fontWeight: 700, marginBottom: '0.4rem' }}>Sold at</legend>
            {locations.data?.map((l) => (
              <label key={l.id} className="check">
                <input type="checkbox" checked={form.location_ids.includes(l.id)}
                  onChange={(e) => setForm({ ...form, location_ids: e.target.checked ? [...form.location_ids, l.id] : form.location_ids.filter((id) => id !== l.id) })} />
                {l.name}
              </label>
            ))}
            {fields.location_ids && <span className="error small">{fields.location_ids}</span>}
          </fieldset>
        </form>
      </Dialog>
    </>
  )
}
