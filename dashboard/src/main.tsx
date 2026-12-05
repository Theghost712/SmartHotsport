import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router'
import { AdminShell, BusinessShell } from './components/Shell'
import { ApiError } from './lib/api'
import { LanguageProvider, useT } from './lib/i18n'
import { useBusiness, useMe, useMyBusinesses } from './lib/session'
import {
  AdminAuditPage,
  AdminBusinessesPage,
  AdminIncidentsPage,
  AdminPlansPage,
  AdminReconciliationPage,
  AdminSummaryPage,
  AdminTicketsPage,
  AdminTransactionsPage,
  AdminUsersPage,
} from './pages/admin/Admin'
import { LoginPage, RegisterPage, ResetPasswordPage, TwoFactorPage, VerifyPhonePage } from './pages/auth/AuthPages'
import { MerchantPage, SettingsPage, StaffPage, StartPage, SubscriptionPage } from './pages/owner/Business'
import { CustomersPage, PaymentsPage, ReportsPage, SessionsPage } from './pages/owner/Money'
import { DevicesPage, LocationsPage, PackagesPage } from './pages/owner/Network'
import { OverviewPage } from './pages/owner/Overview'
import { SupportPage } from './pages/owner/Support'
import { VouchersPage } from './pages/owner/Vouchers'
import './styles.css'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      // A 4xx will not fix itself; retry only network trouble and server errors, once.
      retry: (count, error) => count < 1 && !(error instanceof ApiError && error.status >= 400 && error.status < 500),
      refetchOnWindowFocus: false,
    },
  },
})

function Loading() {
  const t = useT()
  return <div className="state" role="status">{t('Loading')}</div>
}

function RequireUser({ children, admin = false }: { children: ReactNode; admin?: boolean }) {
  const me = useMe()
  if (me.isPending) return <Loading />
  if (!me.data) return <Navigate to="/login" replace />
  if (admin && me.data.platform_role === 'none') return <Navigate to="/" replace />
  if (admin && !me.data.two_factor_enabled) return <Navigate to="/2fa" replace />
  return <>{children}</>
}

function Home() {
  const me = useMe()
  const businesses = useMyBusinesses(!!me.data)
  if (me.isPending || (me.data && businesses.isPending)) return <Loading />
  if (!me.data) return <Navigate to="/login" replace />
  if (me.data.platform_role !== 'none') {
    const landing = me.data.platform_role === 'support' ? '/admin/tickets' : '/admin/businesses'
    return <Navigate to={me.data.two_factor_enabled ? landing : '/2fa'} replace />
  }
  const first = businesses.data?.[0]
  return <Navigate to={first ? `/b/${first.id}/` : '/start'} replace />
}

function BusinessHome() {
  const { business, isLoading } = useBusiness()
  if (isLoading) return <Loading />
  if (!business) return <Navigate to="/" replace />
  return <Navigate to={business.role === 'cashier' ? 'vouchers' : 'overview'} replace />
}

function NotFound() {
  return (
    <div className="auth">
      <div className="panel">
        <h1>Page not found</h1>
        <p>The link may be old. <a href="/">Go to your dashboard</a>.</p>
      </div>
    </div>
  )
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <LanguageProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/login" element={<LoginPage />} />
            <Route path="/register" element={<RegisterPage />} />
            <Route path="/verify" element={<VerifyPhonePage />} />
            <Route path="/reset" element={<ResetPasswordPage />} />
            <Route path="/2fa" element={<RequireUser><TwoFactorPage /></RequireUser>} />
            <Route path="/start" element={<RequireUser><StartPage /></RequireUser>} />
            <Route path="/b/:businessId" element={<RequireUser><BusinessShell /></RequireUser>}>
              <Route index element={<BusinessHome />} />
              <Route path="overview" element={<OverviewPage />} />
              <Route path="locations" element={<LocationsPage />} />
              <Route path="devices" element={<DevicesPage />} />
              <Route path="packages" element={<PackagesPage />} />
              <Route path="vouchers" element={<VouchersPage />} />
              <Route path="payments" element={<PaymentsPage />} />
              <Route path="sessions" element={<SessionsPage />} />
              <Route path="customers" element={<CustomersPage />} />
              <Route path="reports" element={<ReportsPage />} />
              <Route path="merchant" element={<MerchantPage />} />
              <Route path="staff" element={<StaffPage />} />
              <Route path="subscription" element={<SubscriptionPage />} />
              <Route path="settings" element={<SettingsPage />} />
              <Route path="support" element={<SupportPage />} />
            </Route>
            <Route path="/admin" element={<RequireUser admin><AdminShell /></RequireUser>}>
              <Route index element={<Navigate to="businesses" replace />} />
              <Route path="summary" element={<AdminSummaryPage />} />
              <Route path="businesses" element={<AdminBusinessesPage />} />
              <Route path="transactions" element={<AdminTransactionsPage />} />
              <Route path="reconciliation" element={<AdminReconciliationPage />} />
              <Route path="plans" element={<AdminPlansPage />} />
              <Route path="audit" element={<AdminAuditPage />} />
              <Route path="incidents" element={<AdminIncidentsPage />} />
              <Route path="users" element={<AdminUsersPage />} />
              <Route path="tickets" element={<AdminTicketsPage />} />
            </Route>
            <Route path="*" element={<NotFound />} />
          </Routes>
        </BrowserRouter>
      </LanguageProvider>
    </QueryClientProvider>
  </StrictMode>,
)
