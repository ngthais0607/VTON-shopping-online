"use client";
import { useSyncExternalStore } from 'react';
import useSWR from 'swr';
import { getSessionGeneration, subscribeSession } from '@/lib/session';
import { swrFetcher } from '@/lib/swr-config';
import { Order, Page } from '@/lib/types';
import { PageParams, pageOffset } from '@/lib/pagination';

export function useOrders(params: PageParams = {}) {
  const page = params.page ?? 1, limit = params.pageSize ?? 10;
  const query = new URLSearchParams({limit: String(limit), offset: String(pageOffset(page, limit))});
  if (params.search) query.set('search', params.search);
  const {data, error, isLoading, mutate} = useSWR<Page<Order>>(`/orders?${query}`, swrFetcher);
  return {orders: data?.items ?? [], total: data?.total ?? 0, page, limit, isLoading, isError: !!error, error, mutate};
}

export function useUserOrders(userId: number | null | undefined, params: PageParams = {}) {
  const generation = useSyncExternalStore(subscribeSession, getSessionGeneration, () => 0);
  const page = params.page ?? 1, limit = params.pageSize ?? 10;
  const query = new URLSearchParams({limit: String(limit), offset: String(pageOffset(page, limit))});
  const url = userId ? `/orders/user/${userId}?${query}` : null;
  const { data, error, isLoading, isValidating, mutate } = useSWR(
    url ? [url, generation] as const : null,
    ([path]) => swrFetcher<Page<Order> | Order[]>(path),
    { shouldRetryOnError: false },
  );
  const orders = Array.isArray(data) ? data : data?.items ?? [];
  const total = Array.isArray(data) ? data.length : data?.total ?? orders.length;
  return { orders, total, page, limit, isLoading, isValidating, isError: !!error, error, mutate };
}
