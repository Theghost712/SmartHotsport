// Merchant account form: which details each aggregator needs (backend docs/adr/0002).

export type CredentialField = {
  key: string
  label: string
  hint?: string
  secret?: boolean
  optional?: boolean
}

export const AZAMPAY = 'azampay'

const AZAMPAY_FIELDS: CredentialField[] = [
  { key: 'app_name', label: 'App name', hint: 'Exactly as registered in the AzamPay portal.' },
  { key: 'client_id', label: 'Client ID' },
  { key: 'client_secret', label: 'Client secret', secret: true, hint: 'Stored encrypted. It is never shown again.' },
  { key: 'api_key', label: 'API key (X-API-Key)', secret: true },
  {
    key: 'callback_password',
    label: 'Callback password',
    secret: true,
    optional: true,
    hint: 'Optional. If you set one in the AzamPay portal, enter the same password here.',
  },
]

const GENERIC_FIELDS: CredentialField[] = [
  { key: 'api_key', label: 'API key', optional: true },
  { key: 'api_secret', label: 'API secret', secret: true, optional: true, hint: 'Stored encrypted. It is never shown again.' },
]

export function isAzamPay(provider: string): boolean {
  return provider.trim().toLowerCase() === AZAMPAY
}

/** The aggregator name as the backend expects it (AzamPay is always "azampay"). */
export function providerName(provider: string): string {
  return isAzamPay(provider) ? AZAMPAY : provider.trim()
}

export function credentialFields(provider: string): CredentialField[] {
  return isAzamPay(provider) ? AZAMPAY_FIELDS : GENERIC_FIELDS
}

/** Required details that are still empty, by label. */
export function missingFields(provider: string, values: Record<string, string>): string[] {
  return credentialFields(provider)
    .filter((field) => !field.optional && !(values[field.key] ?? '').trim())
    .map((field) => field.label)
}

/** The credentials object sent to the API: trimmed, without empty optional AzamPay details. */
export function buildCredentials(provider: string, values: Record<string, string>): Record<string, string> {
  const credentials: Record<string, string> = {}
  for (const field of credentialFields(provider)) {
    const value = (values[field.key] ?? '').trim()
    if (isAzamPay(provider) && field.optional && !value) continue
    credentials[field.key] = value
  }
  return credentials
}
