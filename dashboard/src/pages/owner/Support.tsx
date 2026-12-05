// Support tickets: the business side (owners and managers).
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Dialog, ErrorNote, Field, LoadMore, PageHead, QueryState, Status, Table, useDialog } from '../../components/ui'
import { api } from '../../lib/api'
import { when } from '../../lib/format'
import { usePaged } from '../../lib/paged'
import { useBusiness } from '../../lib/session'

export type Ticket = { id: string; subject: string; status: string; business_name: string; opened_by_name: string; updated_at: string }
export type TicketDetail = Ticket & { messages: { id: string; author_name: string; from_support: boolean; body: string; created_at: string }[] }

export function Conversation({ path, queryKey, onClose, actions }: { path: string; queryKey: unknown[]; onClose: () => void; actions?: React.ReactNode }) {
  const client = useQueryClient()
  const [body, setBody] = useState('')
  const ticket = useQuery({ queryKey, queryFn: () => api<TicketDetail>(path) })
  const reply = useMutation({
    mutationFn: () => api<TicketDetail>(path, { method: 'POST', body: { body } }),
    onSuccess: (data) => { setBody(''); client.setQueryData(queryKey, data); client.invalidateQueries({ queryKey: [queryKey[0] === 'ticket' ? 'tickets' : 'admin-tickets'] }) },
  })
  const t = ticket.data
  return (
    <Dialog open title={t?.subject ?? 'Ticket'} onClose={onClose} actions={actions}>
      <QueryState query={ticket}>
        {t && (
          <>
            <Status value={t.status} />
            <ol style={{ listStyle: 'none', padding: 0, margin: 0, display: 'grid', gap: '0.75rem' }}>
              {t.messages.map((m) => (
                <li key={m.id} className={m.from_support ? 'notice' : 'panel'} style={{ padding: '0.75rem' }}>
                  <div className="small muted">{m.from_support ? 'SmartHotspot support' : m.author_name} · {when(m.created_at)}</div>
                  <div style={{ whiteSpace: 'pre-wrap' }}>{m.body}</div>
                </li>
              ))}
            </ol>
            <form className="form" onSubmit={(e) => { e.preventDefault(); reply.mutate() }}>
              <ErrorNote error={reply.error} />
              <Field label="Reply"><textarea rows={3} value={body} onChange={(e) => setBody(e.target.value)} required /></Field>
              <div><button className="primary" disabled={reply.isPending}>Send</button></div>
            </form>
          </>
        )}
      </QueryState>
    </Dialog>
  )
}

export function SupportPage() {
  const { base, businessId } = useBusiness()
  const client = useQueryClient()
  const tickets = usePaged<Ticket>(['tickets', businessId], `${base}/tickets`)
  const open = useDialog<string>()
  const [form, setForm] = useState({ subject: '', body: '' })
  const create = useMutation({
    mutationFn: () => api<Ticket>(`${base}/tickets`, { method: 'POST', body: form }),
    onSuccess: (ticket) => { setForm({ subject: '', body: '' }); client.invalidateQueries({ queryKey: ['tickets', businessId] }); open.open(ticket.id) },
  })
  return (
    <>
      <PageHead title="Support" intro="Ask SmartHotspot for help. You get an SMS when support answers. Never send passwords, codes or router set-up commands." />
      <div className="grid-2">
        <div className="panel">
          <QueryState query={tickets} isEmpty={!tickets.rows.length} empty="No questions yet.">
            <Table rows={tickets.rows} rowKey={(r) => r.id} onRowClick={(r) => open.open(r.id)} columns={[
              { label: 'Question', cell: (r) => <strong>{r.subject}</strong> },
              { label: 'Status', cell: (r) => <Status value={r.status === 'open' ? 'pending' : r.status === 'answered' ? 'answered' : 'closed'} /> },
              { label: 'Last change', cell: (r) => when(r.updated_at) },
            ]} />
            <LoadMore next={tickets.next} onClick={() => tickets.fetchNextPage()} busy={tickets.isFetchingNextPage} />
          </QueryState>
        </div>
        <form className="panel form" onSubmit={(e) => { e.preventDefault(); create.mutate() }}>
          <h2>Ask a question</h2>
          <ErrorNote error={create.error} />
          <Field label="Subject"><input value={form.subject} onChange={(e) => setForm({ ...form, subject: e.target.value })} required maxLength={160} /></Field>
          <Field label="What happened" hint="Include the payment reference or voucher code if there is one."><textarea rows={5} value={form.body} onChange={(e) => setForm({ ...form, body: e.target.value })} required /></Field>
          <div><button className="primary" disabled={create.isPending}>Send to support</button></div>
        </form>
      </div>
      {open.value && <Conversation path={`${base}/tickets/${open.value}`} queryKey={['ticket', open.value]} onClose={open.close} />}
    </>
  )
}
