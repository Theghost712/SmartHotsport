import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { Link, NavLink, Outlet, useNavigate } from 'react-router'
import { api } from '../lib/api'
import { when } from '../lib/format'
import { useLang, useT } from '../lib/i18n'
import { allowed, can, useBusiness, useMe, useMyBusinesses } from '../lib/session'

export function Logo() {
  return (
    <svg viewBox="0 0 32 32" aria-hidden="true">
      <rect width="32" height="32" rx="7" fill="var(--brand)" />
      <path d="M8 13a11 11 0 0 1 16 0M11 17a6.5 6.5 0 0 1 10 0" stroke="var(--paper)" strokeWidth="2.6" fill="none" strokeLinecap="round" />
      <circle cx="16" cy="22" r="2.4" fill="var(--signal)" />
    </svg>
  )
}

function useTheme() {
  const [theme, setTheme] = useState<string>(() => {
    try {
      return localStorage.getItem('sh-theme') || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light')
    } catch {
      return 'light'
    }
  })
  useEffect(() => {
    document.documentElement.dataset.theme = theme
    try {
      localStorage.setItem('sh-theme', theme)
    } catch {
      /* the choice still applies to this visit */
    }
  }, [theme])
  return { theme, toggle: () => setTheme(theme === 'dark' ? 'light' : 'dark') }
}

export function TopControls() {
  const { lang, setLang } = useLang()
  const { theme, toggle } = useTheme()
  return (
    <>
      <button onClick={() => setLang(lang === 'en' ? 'sw' : 'en')} aria-label="Change language">
        {lang === 'en' ? 'Kiswahili' : 'English'}
      </button>
      <button onClick={toggle} aria-label="Switch light or dark theme">
        {theme === 'dark' ? 'Light' : 'Dark'}
      </button>
    </>
  )
}

/** True on phone-width screens, where the account controls move into the menu. */
function useNarrow(query = '(max-width: 860px)') {
  const [narrow, setNarrow] = useState(() => {
    try {
      return matchMedia(query).matches
    } catch {
      return false
    }
  })
  useEffect(() => {
    const media = matchMedia(query)
    const update = () => setNarrow(media.matches)
    media.addEventListener('change', update)
    return () => media.removeEventListener('change', update)
  }, [query])
  return narrow
}

/** Language, theme, name and log out: in the top bar on wide screens, at the foot of the menu on phones. */
function AccountControls({ inMenu }: { inMenu: boolean }) {
  return (
    <div className={inMenu ? 'rail-account' : 'account'}>
      <TopControls />
      <UserMenu />
    </div>
  )
}

function UserMenu() {
  const me = useMe()
  const t = useT()
  const client = useQueryClient()
  const navigate = useNavigate()
  const logout = async () => {
    await api('/api/v1/auth/logout', { method: 'POST' }).catch(() => undefined)
    client.clear()
    navigate('/login')
  }
  return (
    <>
      <span className="small muted who">{me.data?.full_name}</span>
      <button onClick={logout}>{t('Log out')}</button>
    </>
  )
}

type Notice = { id: number; level: string; code: string; text: string; link: string; created_at: string; read_at: string | null }

/** In-app notices (FR-123): router events, payments to review, subscription, security. */
function Notices({ businessId }: { businessId: string }) {
  const client = useQueryClient()
  const [open, setOpen] = useState(false)
  const base = `/api/v1/businesses/${businessId}/notices`
  const notices = useQuery({ queryKey: ['notices', businessId], queryFn: () => api<{ unread: number; notices: Notice[] }>(base), refetchInterval: 60_000 })
  const read = useMutation({ mutationFn: () => api(`${base}/read`, { method: 'POST' }), onSuccess: () => client.invalidateQueries({ queryKey: ['notices', businessId] }) })
  const unread = notices.data?.unread ?? 0
  return (
    <div style={{ position: 'relative' }}>
      <button onClick={() => setOpen(!open)} aria-expanded={open} aria-label={`Notices, ${unread} unread`}>
        Notices{unread > 0 && <span className="pill warn" style={{ marginLeft: '0.35rem' }}>{unread}</span>}
      </button>
      {open && (
        <div className="panel" style={{ position: 'absolute', right: 0, top: '110%', width: 'min(360px, 90vw)', zIndex: 30, maxHeight: 420, overflow: 'auto' }}>
          {!notices.data?.notices.length ? (
            <p className="muted">No notices yet.</p>
          ) : (
            <ul style={{ listStyle: 'none', padding: 0, margin: 0 }}>
              {notices.data.notices.map((n) => (
                <li key={n.id} style={{ padding: '0.5rem 0', borderBottom: '1px solid var(--line)', fontWeight: n.read_at ? 400 : 700 }}>
                  <span className={`pill ${n.level === 'danger' ? 'bad' : n.level === 'warning' ? 'warn' : 'good'}`} />{' '}
                  {n.link ? <Link to={`/b/${businessId}/${n.link}`} onClick={() => setOpen(false)}>{n.text}</Link> : n.text}
                  <div className="small muted">{when(n.created_at)}</div>
                </li>
              ))}
            </ul>
          )}
          {unread > 0 && <button style={{ marginTop: '0.75rem' }} onClick={() => read.mutate()}>Mark all read</button>}
        </div>
      )}
    </div>
  )
}

export function BusinessShell() {
  const t = useT()
  const { businessId, business, role } = useBusiness()
  const businesses = useMyBusinesses()
  const me = useMe()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const narrow = useNarrow()
  const link = (to: string, label: string, what: keyof typeof can) =>
    allowed(role, what) && (
      <NavLink to={`/b/${businessId}/${to}`}>{t(label)}</NavLink>
    )
  return (
    <div className="shell">
      <nav className={`rail${open ? ' open' : ''}`} aria-label="Main" onClick={(e) => (e.target as HTMLElement).closest('a') && setOpen(false)}>
        <div className="brandmark">
          <Logo /> SmartHotspot
        </div>
        {link('overview', 'Overview', 'overview')}
        {link('vouchers', 'Vouchers', 'vouchers')}
        {link('payments', 'Payments', 'payments')}
        {link('sessions', 'Active sessions', 'sessions')}
        {link('customers', 'Customers', 'customers')}
        {link('reports', 'Reports', 'reports')}
        {allowed(role, 'locations') && <div className="group">{t('Settings')}</div>}
        {link('locations', 'Locations', 'locations')}
        {link('devices', 'Routers', 'devices')}
        {link('packages', 'Packages', 'packages')}
        {link('merchant', 'Merchant account', 'owner')}
        {link('staff', 'Staff', 'owner')}
        {link('subscription', 'Subscription', 'owner')}
        {link('settings', 'Settings', 'owner')}
        {link('support', 'Support', 'locations')}
        {me.data?.platform_role === 'super_admin' && (
          <>
            <div className="group">Platform</div>
            <NavLink to="/admin/businesses">{t('Businesses')}</NavLink>
          </>
        )}
        {narrow && <AccountControls inMenu />}
      </nav>
      <div className="main">
        <header className="topbar">
          <button className="menu-button" onClick={() => setOpen(!open)} aria-expanded={open}>
            Menu
          </button>
          <label className="visually-hidden" htmlFor="business-switch">Business</label>
          <select
            id="business-switch"
            value={businessId}
            onChange={(e) => (e.target.value === 'new' ? navigate('/start') : navigate(`/b/${e.target.value}/`))}
          >
            {businesses.data?.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
            <option value="new">+ Register another business</option>
          </select>
          {business && business.status !== 'active' && (
            <span className="pill warn">{business.status === 'pending' ? 'Waiting for approval' : business.status}</span>
          )}
          <span className="spacer" />
          {allowed(role, 'overview') && <Notices businessId={businessId} />}
          {!narrow && <AccountControls inMenu={false} />}
        </header>
        <main className="content" id="content">
          <Outlet />
        </main>
      </div>
    </div>
  )
}

export function AdminShell() {
  const t = useT()
  const me = useMe()
  const superAdmin = me.data?.platform_role === 'super_admin'
  const businesses = useMyBusinesses()
  const [open, setOpen] = useState(false)
  const narrow = useNarrow()
  return (
    <div className="shell">
      <nav className={`rail${open ? ' open' : ''}`} aria-label="Platform" onClick={(e) => (e.target as HTMLElement).closest('a') && setOpen(false)}>
        <div className="brandmark">
          <Logo /> SmartHotspot
        </div>
        <NavLink to="/admin/tickets">Support tickets</NavLink>
        {superAdmin && (
          <>
            <NavLink to="/admin/summary">{t('Platform totals')}</NavLink>
            <NavLink to="/admin/businesses">{t('Businesses')}</NavLink>
            <NavLink to="/admin/users">Users</NavLink>
            <NavLink to="/admin/transactions">{t('Transactions')}</NavLink>
            <NavLink to="/admin/reconciliation">{t('Reconciliation')}</NavLink>
            <NavLink to="/admin/plans">{t('Plans')}</NavLink>
            <NavLink to="/admin/audit">{t('Audit log')}</NavLink>
            <NavLink to="/admin/incidents">Security incidents</NavLink>
          </>
        )}
        {!!businesses.data?.length && (
          <>
            <div className="group">My businesses</div>
            {businesses.data.map((b) => (
              <NavLink key={b.id} to={`/b/${b.id}/`}>
                {b.name}
              </NavLink>
            ))}
          </>
        )}
        {narrow && <AccountControls inMenu />}
      </nav>
      <div className="main">
        <header className="topbar">
          <button className="menu-button" onClick={() => setOpen(!open)} aria-expanded={open}>
            Menu
          </button>
          <strong>Platform administration</strong>
          <span className="spacer" />
          {!narrow && <AccountControls inMenu={false} />}
        </header>
        <main className="content">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
