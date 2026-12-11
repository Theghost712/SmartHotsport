// Who is signed in, and which business the screen is about (SDD 10.3: always explicit in the URL).
import { useQuery } from '@tanstack/react-query'
import { useParams } from 'react-router'
import { api, ApiError } from './api'
import type { Business, Role, User } from './types'

export function useMe() {
  return useQuery({
    queryKey: ['me'],
    queryFn: async () => {
      try {
        return await api<User>('/api/v1/auth/me')
      } catch (error) {
        if (error instanceof ApiError && (error.status === 401 || error.status === 403)) return null
        throw error
      }
    },
    staleTime: 60_000,
  })
}

export function useMyBusinesses(enabled = true) {
  return useQuery({
    queryKey: ['my-businesses'],
    queryFn: () => api<Business[]>('/api/v1/businesses'),
    enabled,
  })
}

/** The business in the URL and the signed-in user's role in it. */
export function useBusiness() {
  const { businessId = '' } = useParams()
  const businesses = useMyBusinesses()
  const business = businesses.data?.find((b) => b.id === businessId)
  return {
    businessId,
    business,
    role: business?.role as Role | undefined,
    base: `/api/v1/businesses/${businessId}`,
    isLoading: businesses.isPending,
  }
}

export const can = {
  overview: ['owner', 'manager', 'viewer'],
  locations: ['owner', 'manager'],
  devices: ['owner', 'manager'],
  packages: ['owner', 'manager'],
  vouchers: ['owner', 'manager', 'cashier', 'viewer'],
  makeVouchers: ['owner', 'manager', 'cashier'],
  payments: ['owner', 'manager', 'viewer'],
  refund: ['owner', 'manager'],
  sessions: ['owner', 'manager', 'viewer'],
  endSession: ['owner', 'manager'],
  customers: ['owner', 'manager'],
  customerData: ['owner'],
  reports: ['owner', 'manager', 'cashier', 'viewer'],
  owner: ['owner'],
} satisfies Record<string, Role[]>

export function allowed(role: Role | undefined, what: keyof typeof can): boolean {
  return !!role && (can[what] as Role[]).includes(role)
}
