import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Code, Dialog, ErrorNote, Field, LoadMore, PageHead, QueryState, Status, Table, useDialog } from '../../components/ui'
import { api, query } from '../../lib/api'
import { bytes, code as formatCode, count, duration, tzs, when } from '../../lib/format'
import { useT } from '../../lib/i18n'
import { usePaged } from '../../lib/paged'
import { allowed, useBusiness } from '../../lib/session'
import type { Batch, Voucher, VoucherDetail } from '../../lib/types'
import { usePackages } from './Network'

export function VouchersPage() {
  const t = useT()
  const { base, businessId, role } = useBusiness()
  const client = useQueryClient()
  const [tab, setTab] = useState<'vouchers' | 'batches'>('vouchers')
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const [applied, setApplied] = useState({ code: '', status: '' })
  const vouchers = usePaged<Voucher>(['vouchers', businessId, applied], `${base}/vouchers${query(applied)}`)
  const batches = usePaged<Batch>(['batches', businessId], `${base}/voucher-batches`, tab === 'batches')
  const packages = usePackages()
  const make = useDialog<'single' | 'batch'>()
  const detail = useDialog<string>()
  const [made, setMade] = useState<Voucher | Batch | null>(null)
  const [packageId, setPackageId] = useState('')
  const [quantity, setQuantity] = useState(24)
  const [note, setNote] = useState('')
  const create = useMutation({
    mutationFn: (): Promise<Voucher | Batch> =>
      make.value === 'single'
        ? api<Voucher>(`${base}/vouchers`, { method: 'POST', body: { package_id: packageId } })
        : api<Batch>(`${base}/voucher-batches`, { method: 'POST', body: { package_id: packageId, quantity, note } }),
    onSuccess: async (result) => {
      setMade(result)
      await client.invalidateQueries({ queryKey: ['vouchers', businessId] })
      await client.invalidateQueries({ queryKey: ['batches', businessId] })
    },
  })
  const onSale = (packages.data ?? []).filter((p) => p.status === 'active')
  const openMake = (kind: 'single' | 'batch') => {
    setMade(null)
    create.reset()
    setPackageId(onSale[0]?.id ?? '')
    make.open(kind)
  }
  const canMake = allowed(role, 'makeVouchers')
  return (
    <>
      <PageHead
        title={t('Vouchers')}
        intro="Every code that gives internet access. Printed vouchers count as sold at their first login."
        actions={canMake && (
          <>
            <button onClick={() => openMake('single')}>One voucher</button>
            <button className="primary" onClick={() => openMake('batch')}>{t('Print vouchers')}</button>
          </>
        )}
      />
      <div className="tabs" role="tablist">
        <button role="tab" aria-selected={tab === 'vouchers'} onClick={() => setTab('vouchers')}>{t('Vouchers')}</button>
        <button role="tab" aria-selected={tab === 'batches'} onClick={() => setTab('batches')}>Printed batches</button>
      </div>

      {tab === 'vouchers' ? (
        <div className="panel stack">
          <form className="row" onSubmit={(e) => { e.preventDefault(); setApplied({ code: search, status }) }}>
            <Field label={t('Code')}>
              <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="ABCDE FGHJK" />
            </Field>
            <Field label={t('Status')}>
              <select value={status} onChange={(e) => setStatus(e.target.value)}>
                <option value="">Any</option>
                {['available', 'sold', 'active', 'used', 'expired', 'suspended', 'refunded'].map((s) => <option key={s} value={s}>{t(s)}</option>)}
              </select>
            </Field>
            <button>{t('Search')}</button>
          </form>
          <QueryState query={vouchers} isEmpty={!vouchers.rows.length} empty="No vouchers match.">
            <Table rows={vouchers.rows} rowKey={(r) => r.id} onRowClick={(r) => detail.open(r.id)} columns={[
              { label: t('Code'), cell: (r) => <Code value={r.code} /> },
              { label: t('Package'), cell: (r) => r.package_name },
              { label: t('Status'), cell: (r) => <Status value={r.status} /> },
              { label: 'Sold', cell: (r) => (r.channel ? `${r.channel}, ${when(r.sold_at)}` : '—') },
              { label: 'Used', cell: (r) => `${duration(r.used_seconds)} · ${bytes(r.used_bytes)}` },
            ]} />
            <LoadMore next={vouchers.next} onClick={() => vouchers.fetchNextPage()} busy={vouchers.isFetchingNextPage} />
          </QueryState>
        </div>
      ) : (
        <div className="panel">
          <QueryState query={batches} isEmpty={!batches.rows.length} empty="No printed batches yet.">
            <Table rows={batches.rows} rowKey={(r) => r.id} columns={[
              { label: 'Made', cell: (r) => when(r.created_at) },
              { label: t('Package'), cell: (r) => r.package_name },
              { label: 'Vouchers', cell: (r) => r.quantity, numeric: true },
              { label: 'Note', cell: (r) => r.note || '—' },
              { label: 'PDF', cell: (r) => <a href={`${base}/voucher-batches/${r.id}/pdf`}>Download</a> },
            ]} />
            <LoadMore next={batches.next} onClick={() => batches.fetchNextPage()} busy={batches.isFetchingNextPage} />
          </QueryState>
        </div>
      )}

      <Dialog open={make.isOpen} title={make.value === 'single' ? 'Make one voucher' : t('Print vouchers')} onClose={make.close}
        actions={!made && <button className="primary" form="make-form" disabled={create.isPending || !packageId}>{make.value === 'single' ? 'Make voucher' : 'Make batch'}</button>}>
        {!made ? (
          <form id="make-form" className="form" onSubmit={(e) => { e.preventDefault(); create.mutate() }}>
            <ErrorNote error={create.error} />
            {!onSale.length && <div className="notice warning">No package is on sale. Add or switch on a package first.</div>}
            <Field label={t('Package')}>
              <select value={packageId} onChange={(e) => setPackageId(e.target.value)}>
                {onSale.map((p) => <option key={p.id} value={p.id}>{p.name} · {tzs(p.price_tzs)}</option>)}
              </select>
            </Field>
            {make.value === 'batch' && (
              <>
                <Field label="How many" hint="24 fit on one A4 page. Up to 5,000 at a time.">
                  <input type="number" min={1} max={5000} value={quantity} onChange={(e) => setQuantity(Number(e.target.value))} />
                </Field>
                <Field label="Note (optional)" hint="For example, who the batch is for.">
                  <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={120} />
                </Field>
              </>
            )}
          </form>
        ) : 'code' in made ? (
          <div style={{ textAlign: 'center' }}>
            <p>Give this code to the customer:</p>
            <div className="voucher-ticket">{formatCode(made.code)}</div>
            <p className="small muted" style={{ marginTop: '0.75rem' }}>It counts as sold at its first login.</p>
          </div>
        ) : (
          <div>
            <p>{count(made.quantity, 'voucher is', 'vouchers are')} ready to print.</p>
            <a className="button primary" href={`${base}/voucher-batches/${made.id}/pdf`}>Download PDF</a>
          </div>
        )}
      </Dialog>

      {detail.value && <VoucherDialog id={detail.value} onClose={detail.close} />}
    </>
  )
}

function VoucherDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const { base, businessId, role } = useBusiness()
  const client = useQueryClient()
  const t = useT()
  const [reason, setReason] = useState('')
  const voucher = useQuery({ queryKey: ['voucher', id], queryFn: () => api<VoucherDetail>(`${base}/vouchers/${id}`) })
  const change = useMutation({
    mutationFn: (action: 'suspend' | 'restore') =>
      api(`${base}/vouchers/${id}/${action}`, { method: 'POST', body: action === 'suspend' ? { reason } : {} }),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: ['voucher', id] })
      await client.invalidateQueries({ queryKey: ['vouchers', businessId] })
    },
  })
  const v = voucher.data
  const manager = allowed(role, 'refund')
  return (
    <Dialog open title="Voucher" onClose={onClose}>
      <QueryState query={voucher}>
        {v && (
          <>
            <div><span className="voucher-ticket">{formatCode(v.code)}</span></div>
            <ErrorNote error={change.error} />
            <ul className="facts">
              <li><Status value={v.status} /></li>
              <li>{v.package_name}, {tzs(v.price_tzs)}</li>
              <li>Left: <b>{duration(v.seconds_left)}</b>, {bytes(v.bytes_left)}</li>
              <li>Expires: {when(v.expires_at)}</li>
            </ul>
            {manager && v.status !== 'suspended' && ['available', 'sold', 'active'].includes(v.status) && (
              <form className="row" onSubmit={(e) => { e.preventDefault(); change.mutate('suspend') }}>
                <Field label="Reason to suspend"><input value={reason} onChange={(e) => setReason(e.target.value)} required /></Field>
                <button className="danger" disabled={change.isPending}>Suspend</button>
              </form>
            )}
            {manager && v.status === 'suspended' && (
              <button onClick={() => change.mutate('restore')} disabled={change.isPending}>Restore</button>
            )}
            <h3>History</h3>
            <Table rows={v.events} rowKey={(e) => e.created_at + e.to_status} columns={[
              { label: t('When'), cell: (e) => when(e.created_at) },
              { label: 'Change', cell: (e) => `${e.from_status || 'new'} → ${e.to_status}` },
              { label: 'Why', cell: (e) => e.reason.replace(/_/g, ' ') },
            ]} />
          </>
        )}
      </QueryState>
    </Dialog>
  )
}
