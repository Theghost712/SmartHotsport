import { useInfiniteQuery } from '@tanstack/react-query'
import { api, nextPath, type Page } from './api'

/** A cursor-paginated list (SDD 8.1) with "load more". */
export function usePaged<T>(key: unknown[], path: string, enabled = true) {
  const query = useInfiniteQuery({
    queryKey: key,
    queryFn: ({ pageParam }) => api<Page<T>>(pageParam ?? path),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => nextPath(last.next),
    enabled,
  })
  const rows = query.data?.pages.flatMap((page) => page.results) ?? []
  return { ...query, rows, next: query.hasNextPage ? 'more' : null }
}
