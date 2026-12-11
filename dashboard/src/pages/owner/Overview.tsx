import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import { QueryState } from '../../components/ui'
import { api } from '../../lib/api'
import { num, plural, tzs, weekday } from '../../lib/format'
import { useLang, useT } from '../../lib/i18n'
import { useBusiness } from '../../lib/session'
import type { Overview } from '../../lib/types'

export function OverviewPage() {
  const { base, businessId, business } = useBusiness()
  const t = useT()
  const { lang } = useLang()
  const overview = useQuery({
    queryKey: ['overview', businessId],
    queryFn: () => api<Overview>(`${base}/overview`),
    refetchInterval: 60_000,
  })
  const data = overview.data
  const peak = Math.max(1, ...(data?.sales_7_days.map((d) => d.net_tzs) ?? [1]))
  const sentence =
    lang === 'sw'
      ? (n: number, money: string) => (
          <>
            Leo umeuza vocha {num(n)}, jumla <span className="money">{money}</span>.
          </>
        )
      : (n: number, money: string) => (
          <>
            Today {business?.name ?? 'your hotspot'} sold {num(n)} {n === 1 ? 'voucher' : 'vouchers'} for{' '}
            <span className="money">{money}</span>.
          </>
        )
  return (
    <QueryState query={overview}>
      {data && (
        <>
          <section className="today" aria-label={t('Today')}>
            <div className="sentence">{sentence(data.today.sales, tzs(data.today.net_tzs))}</div>
            <ul className="facts sub">
              <li>
                <b>{num(data.active_sessions)}</b> {lang === 'sw' ? 'wanatumia sasa' : `${plural(data.active_sessions, 'person', 'people')} online now`}
              </li>
              <li>
                <b>{num(data.devices.online)}</b> {lang === 'sw' ? 'ruta hewani' : `${plural(data.devices.online, 'router', 'routers')} online`}
                {data.devices.offline > 0 && (
                  <>
                    , <b style={{ color: 'var(--alarm)' }}>{num(data.devices.offline)}</b> {lang === 'sw' ? 'hazipo' : 'offline'}
                  </>
                )}
              </li>
            </ul>
          </section>

          <div className="grid-2">
            <section className="panel">
              <h2 style={{ marginBottom: '1rem' }}>{t('Last 7 days')}</h2>
              <div className="week" role="img" aria-label={data.sales_7_days.map((d) => `${weekday(d.day)} ${tzs(d.net_tzs)}`).join(', ')}>
                {data.sales_7_days.map((d, i) => (
                  <div key={d.day} className={`bar${i === 6 ? ' today' : ''}`} title={`${d.day}: ${tzs(d.net_tzs)}, ${d.sales} sales`}>
                    <span className="fill" style={{ height: `${(d.net_tzs / peak) * 100}%` }} />
                    <small>{weekday(d.day)}</small>
                  </div>
                ))}
              </div>
              <p className="small muted" style={{ marginTop: '0.75rem' }}>
                Net sales after refunds. <Link to={`/b/${businessId}/reports`}>Open reports</Link>
              </p>
            </section>

            <section className="panel">
              <h2 style={{ marginBottom: '0.75rem' }}>{lang === 'sw' ? 'Yanayohitaji kuangaliwa' : 'Needs your attention'}</h2>
              {data.alerts.length === 0 ? (
                <p className="muted">{lang === 'sw' ? 'Hakuna tatizo kwa sasa.' : 'Nothing needs you right now.'}</p>
              ) : (
                <ul style={{ paddingLeft: '1.1rem', margin: 0 }}>
                  {data.alerts.map((a) => (
                    <li key={a.code + a.text} style={{ marginBottom: '0.4rem' }}>
                      <AlertLink code={a.code} businessId={businessId}>
                        {a.text}
                      </AlertLink>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        </>
      )}
    </QueryState>
  )
}

function AlertLink({ code, businessId, children }: { code: string; businessId: string; children: string }) {
  const target: Record<string, string> = {
    device_offline: 'devices',
    payments_review: 'payments?needs_review=1',
    merchant_not_verified: 'merchant',
    subscription_grace: 'subscription',
    subscription_expired: 'subscription',
  }
  const to = target[code]
  return to ? <Link to={`/b/${businessId}/${to}`}>{children}</Link> : <span>{children}</span>
}
