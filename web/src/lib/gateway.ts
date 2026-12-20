import 'server-only';

const base = (): string => (process.env.GATEWAY_URL ?? '').replace(/\/+$/, '');

export const gatewayConfigured = (): boolean => base() !== '' && (process.env.GATEWAY_KEY ?? '') !== '';

// 서버에서만 부른다. 키 헤더를 붙여 gateway로 요청하고, 시간 초과는 AbortError로 던진다.
export const gatewayFetch = (path: string, init: RequestInit, timeoutMs: number, clientIp?: string) => {
  const headers = new Headers(init.headers);
  headers.set('X-Gateway-Key', process.env.GATEWAY_KEY ?? '');
  if (clientIp) {
    headers.set('X-Client-IP', clientIp);
  }
  return fetch(`${base()}${path}`, {
    ...init, headers, cache: 'no-store', signal: AbortSignal.timeout(timeoutMs),
  });
};

export const NO_STORE = { 'Cache-Control': 'no-store' };
