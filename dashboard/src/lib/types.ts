// Shapes of the API responses the dashboard uses (from the OpenAPI schema, /api/docs/).

export type Role = 'owner' | 'manager' | 'cashier' | 'viewer'

export type User = {
  id: string
  phone: string
  email: string | null
  full_name: string
  platform_role: 'none' | 'super_admin' | 'support'
  phone_verified: boolean
  two_factor_enabled: boolean
}

export type Business = {
  id: string
  name: string
  slug: string
  status: 'pending' | 'active' | 'suspended' | 'deactivated'
  status_reason: string
  phone: string
  email: string | null
  tcra_licence_no: string
  tcra_licence_type: string
  tcra_licence_expiry: string | null
  portal_color: string
  logo_updated_at: string | null
  approved_at: string | null
  created_at: string
  role?: Role
}

export type Location = {
  id: string
  name: string
  address: string
  description: string
  status: 'active' | 'inactive'
  portal_url: string
}

export type Device = {
  id: string
  name: string
  vendor: string
  status: 'pending_setup' | 'online' | 'offline' | 'removed'
  location_id: string
  location_name: string
  tunnel_ip: string
  routeros_version: string
  last_seen_at: string | null
  capabilities: string[]
}

export type DeviceHealth = {
  checked_at: string
  ok: boolean
  latency_ms: number | null
  active_sessions: number | null
  error: string
}

export type Package = {
  id: string
  name: string
  description: string
  price_tzs: number
  usage_seconds: number | null
  time_counting: 'connected' | 'elapsed'
  validity_seconds: number
  activation_deadline_days: number
  data_limit_bytes: number | null
  download_kbps: number
  upload_kbps: number
  device_limit: number
  status: 'active' | 'inactive' | 'archived'
  location_ids: string[]
}

export type Voucher = {
  id: string
  code: string
  status: string
  channel: string | null
  package_id: string
  package_name: string
  price_tzs: number
  batch_id: string | null
  sold_at: string | null
  first_login_at: string | null
  expires_at: string | null
  used_seconds: number
  used_bytes: number
  created_at: string
}

export type VoucherDetail = Voucher & {
  seconds_left: number | null
  bytes_left: number | null
  events: { from_status: string; to_status: string; reason: string; created_at: string }[]
}

export type Batch = {
  id: string
  package_id: string
  package_name: string
  quantity: number
  note: string
  created_at: string
}

export type Payment = {
  id: string
  reference: string
  provider: string
  msisdn: string
  amount_tzs: number
  package_name: string
  location_name: string
  status: string
  failure_reason: string
  voucher_id: string | null
  voucher_code: string | null
  confirmed_at: string | null
  needs_review: boolean
  review_note: string
  created_at: string
  business_name?: string
}

export type Refund = {
  id: string
  amount_tzs: number
  method: 'aggregator' | 'manual'
  status: 'requested' | 'completed' | 'failed'
  reason: string
  last_error: string
  completed_at: string | null
  created_at: string
}

export type PaymentDetail = Payment & {
  refunds: Refund[]
  events: { kind: string; outcome: string; created_at: string }[]
}

export type Session = {
  id: number
  voucher_code: string
  voucher_id: string | null
  device_name: string
  location_name: string
  started_at: string
  updated_at: string | null
  stopped_at: string | null
  seconds: number
  bytes_in: number
  bytes_out: number
  mac_address: string
  ip_address: string
  terminate_cause: string | null
}

export type Customer = {
  id: string
  phone: string | null
  blocked_at: string | null
  block_reason: string
  data_deleted_at: string | null
  last_purchase_at: string | null
  purchases: number
  spent_tzs: number | null
  created_at: string
}

export type Member = { id: string; user: User; role: Role; created_at: string }

export type Merchant = {
  provider: string
  external_merchant_id: string
  status: 'pending' | 'verified' | 'disabled'
  verified_at: string | null
  last_error: string
  /** For aggregators that call back to a per-business URL (AzamPay); null otherwise. */
  callback_url: string | null
}

export type Plan = {
  id: string
  name: string
  price_tzs_month: number
  max_locations: number | null
  max_devices: number | null
  sms_included_month: number
  is_active: boolean
}

export type Subscription = {
  plan: Plan | null
  state: 'active' | 'grace' | 'expired' | 'none'
  period_end?: string
  grace_end?: string
}

export type Overview = {
  today: { day: string; sales: number; net_tzs: number }
  active_sessions: number
  devices: { online: number; offline: number; pending: number }
  sales_7_days: { day: string; sales: number; net_tzs: number }[]
  alerts: { level: 'info' | 'warning' | 'danger'; code: string; text: string }[]
}

export type ReportRow = Record<string, string | number | null> & { key: string; label: string }
export type Report = {
  report: string
  from: string
  to: string
  group_by: string
  rows: ReportRow[]
  totals: Record<string, number>
}

export type ReconciliationItem = {
  id: string
  reference: string
  case: string
  report_amount_tzs: number | null
  our_amount_tzs: number | null
  status: 'open' | 'resolved'
  resolution_note: string
}

export type ReconciliationRun = {
  id: string
  business_id: string
  business_name: string
  day: string
  status: 'open' | 'closed' | 'error'
  matched: number
  flagged: number
  report_total_tzs: number
  our_total_tzs: number
  error: string
  items: ReconciliationItem[]
}

export type AuditEntry = {
  id: string
  created_at: string
  action: string
  actor: string | null
  business: string | null
  object_type: string
  object_id: string
  ip_address: string | null
  details: Record<string, unknown>
}
