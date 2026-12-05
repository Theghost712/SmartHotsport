import { useMutation, useQueryClient } from '@tanstack/react-query'
import QRCode from 'qrcode'
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { ErrorNote, Field } from '../../components/ui'
import { Logo, TopControls } from '../../components/Shell'
import { api, ApiError } from '../../lib/api'
import { useT } from '../../lib/i18n'
import type { User } from '../../lib/types'

function AuthFrame({ title, intro, children }: { title: string; intro?: ReactNode; children: ReactNode }) {
  return (
    <div className="auth">
      <div className="panel stack">
        <div className="row" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
          <div className="brandmark" style={{ padding: 0 }}>
            <Logo /> SmartHotspot
          </div>
          <div className="row">
            <TopControls />
          </div>
        </div>
        <div>
          <h1>{title}</h1>
          {intro && <p className="muted">{intro}</p>}
        </div>
        {children}
      </div>
    </div>
  )
}

function useSubmit<T>(fn: () => Promise<T>, onDone: (value: T) => void) {
  return useMutation({ mutationFn: fn, onSuccess: onDone })
}

export function LoginPage() {
  const t = useT()
  const navigate = useNavigate()
  const client = useQueryClient()
  const [phone, setPhone] = useState('')
  const [password, setPassword] = useState('')
  const [totp, setTotp] = useState('')
  const [needCode, setNeedCode] = useState(false)
  const login = useMutation({
    mutationFn: () =>
      api<User>('/api/v1/auth/login', {
        method: 'POST',
        body: { phone, password, ...(needCode ? { totp_code: totp } : {}) },
      }),
    onSuccess: async (user) => {
      client.setQueryData(['me'], user)
      await client.invalidateQueries({ queryKey: ['my-businesses'] })
      navigate('/')
    },
    onError: (error) => {
      if (error instanceof ApiError && error.code === 'totp_required') setNeedCode(true)
    },
  })
  const submit = (e: FormEvent) => {
    e.preventDefault()
    login.mutate()
  }
  const error = login.error instanceof ApiError && login.error.code === 'totp_required' ? null : login.error
  return (
    <AuthFrame title={t('Sign in')} intro="Manage your hotspots, vouchers and sales.">
      <form className="form" onSubmit={submit}>
        <ErrorNote error={error} />
        {!needCode ? (
          <>
            <Field label={t('Phone number')}>
              <input inputMode="tel" autoComplete="username" value={phone} onChange={(e) => setPhone(e.target.value)} required placeholder="0754 123 456" />
            </Field>
            <Field label={t('Password')}>
              <input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
            </Field>
          </>
        ) : (
          <Field label="Code from your authenticator app" hint="Six digits; it changes every 30 seconds.">
            <input inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={totp} onChange={(e) => setTotp(e.target.value)} required autoFocus />
          </Field>
        )}
        <button className="primary" disabled={login.isPending}>
          {t('Sign in')}
        </button>
      </form>
      <p className="small">
        <Link to="/register">Create an account</Link> · <Link to="/reset">Forgot your password?</Link>
      </p>
    </AuthFrame>
  )
}

export function RegisterPage() {
  const navigate = useNavigate()
  const [form, setForm] = useState({ full_name: '', phone: '', email: '', password: '' })
  const register = useSubmit(
    () => api<User>('/api/v1/auth/register', { method: 'POST', body: { ...form, email: form.email || undefined } }),
    (user) => navigate(`/verify?phone=${encodeURIComponent(user.phone)}`),
  )
  const fields = register.error instanceof ApiError ? register.error.fieldErrors() : {}
  const set = (key: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [key]: e.target.value })
  return (
    <AuthFrame title="Create an account" intro="We'll send a code to your phone to check the number.">
      <form className="form" onSubmit={(e) => { e.preventDefault(); register.mutate() }}>
        <ErrorNote error={register.error && !Object.keys(fields).length ? register.error : null} />
        <Field label="Full name" error={fields.full_name}>
          <input value={form.full_name} onChange={set('full_name')} required autoComplete="name" />
        </Field>
        <Field label="Phone number" error={fields.phone}>
          <input inputMode="tel" value={form.phone} onChange={set('phone')} required autoComplete="tel" placeholder="0754 123 456" />
        </Field>
        <Field label="Email (optional)" error={fields.email}>
          <input type="email" value={form.email} onChange={set('email')} autoComplete="email" />
        </Field>
        <Field label="Password" hint="At least 10 characters." error={fields.password}>
          <input type="password" value={form.password} onChange={set('password')} required minLength={10} autoComplete="new-password" />
        </Field>
        <button className="primary" disabled={register.isPending}>Create account</button>
      </form>
      <p className="small">
        Already registered? <Link to="/login">Sign in</Link>
      </p>
    </AuthFrame>
  )
}

export function VerifyPhonePage() {
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const phone = params.get('phone') ?? ''
  const [code, setCode] = useState('')
  const verify = useSubmit(
    () => api('/api/v1/auth/phone/verify', { method: 'POST', body: { phone, code } }),
    () => navigate('/login?verified=1'),
  )
  const resend = useMutation({ mutationFn: () => api('/api/v1/auth/phone/request-code', { method: 'POST', body: { phone } }) })
  return (
    <AuthFrame title="Check your phone" intro={`Enter the six-digit code we sent by SMS to ${phone}.`}>
      <form className="form" onSubmit={(e) => { e.preventDefault(); verify.mutate() }}>
        <ErrorNote error={verify.error ?? resend.error} />
        {resend.isSuccess && <div className="notice">A new code is on its way.</div>}
        <Field label="Code">
          <input inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={code} onChange={(e) => setCode(e.target.value)} required autoFocus />
        </Field>
        <button className="primary" disabled={verify.isPending}>Verify number</button>
        <button type="button" className="link" onClick={() => resend.mutate()} disabled={resend.isPending}>
          Send a new code
        </button>
      </form>
    </AuthFrame>
  )
}

export function ResetPasswordPage() {
  const navigate = useNavigate()
  const [phone, setPhone] = useState('')
  const [code, setCode] = useState('')
  const [password, setPassword] = useState('')
  const request = useMutation({ mutationFn: () => api('/api/v1/auth/password/reset', { method: 'POST', body: { phone } }) })
  const confirm = useSubmit(
    () => api('/api/v1/auth/password/reset/confirm', { method: 'POST', body: { phone, code, new_password: password } }),
    () => navigate('/login'),
  )
  return (
    <AuthFrame title="Reset your password" intro="We'll send a code to the phone number on your account.">
      {!request.isSuccess ? (
        <form className="form" onSubmit={(e) => { e.preventDefault(); request.mutate() }}>
          <ErrorNote error={request.error} />
          <Field label="Phone number">
            <input inputMode="tel" value={phone} onChange={(e) => setPhone(e.target.value)} required />
          </Field>
          <button className="primary" disabled={request.isPending}>Send code</button>
        </form>
      ) : (
        <form className="form" onSubmit={(e) => { e.preventDefault(); confirm.mutate() }}>
          <div className="notice">If the number has an account, a code is on its way.</div>
          <ErrorNote error={confirm.error} />
          <Field label="Code">
            <input inputMode="numeric" maxLength={6} value={code} onChange={(e) => setCode(e.target.value)} required />
          </Field>
          <Field label="New password" hint="At least 10 characters. You will be signed out everywhere else.">
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} minLength={10} required autoComplete="new-password" />
          </Field>
          <button className="primary" disabled={confirm.isPending}>Set new password</button>
        </form>
      )}
      <p className="small"><Link to="/login">Back to sign in</Link></p>
    </AuthFrame>
  )
}

export function TwoFactorPage() {
  const navigate = useNavigate()
  const client = useQueryClient()
  const [qr, setQr] = useState('')
  const [code, setCode] = useState('')
  const setup = useMutation({
    mutationFn: () => api<{ secret: string; otpauth_uri: string }>('/api/v1/auth/2fa/setup', { method: 'POST' }),
  })
  const start = setup.mutate
  // One secret per visit: React's development mode runs effects twice, and two set-ups would
  // leave the QR code showing a secret the server has already replaced.
  const started = useRef(false)
  useEffect(() => {
    if (started.current) return
    started.current = true
    start()
  }, [start])
  useEffect(() => {
    if (setup.data) QRCode.toDataURL(setup.data.otpauth_uri, { margin: 1, width: 220 }).then(setQr)
  }, [setup.data])
  const confirm = useSubmit(
    () => api('/api/v1/auth/2fa/confirm', { method: 'POST', body: { code } }),
    async () => {
      await client.invalidateQueries({ queryKey: ['me'] })
      navigate('/')
    },
  )
  return (
    <AuthFrame
      title="Turn on two-factor sign-in"
      intro="Platform administrators must use an authenticator app (Google Authenticator, Microsoft Authenticator or similar)."
    >
      <ErrorNote error={setup.error} />
      {setup.data && (
        <>
          {qr && <img src={qr} alt="QR code to scan with your authenticator app" width={220} height={220} />}
          <p className="small">
            Can't scan? Enter this key: <span className="voucher-code">{setup.data.secret}</span>
          </p>
          <form className="form" onSubmit={(e) => { e.preventDefault(); confirm.mutate() }}>
            <ErrorNote error={confirm.error} />
            <Field label="Code shown in the app">
              <input inputMode="numeric" maxLength={6} value={code} onChange={(e) => setCode(e.target.value)} required />
            </Field>
            <button className="primary" disabled={confirm.isPending}>Turn on</button>
          </form>
        </>
      )}
    </AuthFrame>
  )
}
