import { NextResponse } from 'next/server';
import { gatewayConfigured, gatewayFetch, NO_STORE } from '../../../lib/gateway';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

const down = () => NextResponse.json({ error: 'gateway_down' }, { status: 503, headers: NO_STORE });

export const GET = async () => {
  if (!gatewayConfigured()) {
    return down();
  }
  try {
    const response = await gatewayFetch('/healthz', { method: 'GET' }, 3000);
    if (!response.ok) {
      return down();
    }
    const body = await response.json() as Record<string, unknown>;
    return NextResponse.json({
      ok: body.ok, busy: body.busy, ready: body.ready, commit: body.commit,
    }, { headers: NO_STORE });
  } catch {
    return down();
  }
};
