import { NextResponse } from 'next/server';
import { gatewayConfigured, gatewayFetch, NO_STORE } from '../../../lib/gateway';

export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';

const MAX_BODY = 1024;
const READ_TIMEOUT_MS = 3000;
const PASSTHROUGH = new Set([200, 400, 401, 413, 429]);

const reply = (error: string, status: number) => NextResponse.json({ error }, { status, headers: NO_STORE });
const down = () => reply('gateway_down', 503);

// X-Client-IP는 Vercel 위에서만 x-forwarded-for를 믿는다(Vercel이 값을 덮어쓴다).
// 직접 띄운 Next는 브라우저가 보낸 헤더를 그대로 두므로 위조할 수 있어 "local"만 보낸다.
const clientIp = (request: Request): string => {
  if (process.env.VERCEL !== '1') {
    return 'local';
  }
  const forwarded = request.headers.get('x-forwarded-for')?.split(',')[0]?.trim();
  return forwarded || request.headers.get('x-real-ip') || 'local';
};

type Body = { ok: true; text: string } | { ok: false; status: number; error: string };

// 본문을 읽는 도중 1KB를 넘으면 바로 중단하고, 읽기 전체에 시간 제한을 둔다.
const readBody = async (request: Request): Promise<Body> => {
  const reader = request.body?.getReader();
  if (!reader) {
    return { ok: false, status: 400, error: 'bad_request' };
  }
  const timer = setTimeout(() => reader.cancel().catch(() => undefined), READ_TIMEOUT_MS);
  const chunks: Uint8Array[] = [];
  let size = 0;
  try {
    for (;;) {
      // eslint-disable-next-line no-await-in-loop
      const { done, value } = await reader.read();
      if (done) {
        break;
      }
      size += value.byteLength;
      if (size > MAX_BODY) {
        reader.cancel().catch(() => undefined);
        return { ok: false, status: 413, error: 'too_large' };
      }
      chunks.push(value);
    }
  } catch {
    return { ok: false, status: 408, error: 'timeout' };
  } finally {
    clearTimeout(timer);
  }
  const bytes = new Uint8Array(size);
  let offset = 0;
  chunks.forEach((chunk) => {
    bytes.set(chunk, offset);
    offset += chunk.byteLength;
  });
  // 시간 제한으로 취소된 읽기는 done으로 끝날 수 있어, 모자란 본문은 아래 JSON 검사에서 400이 된다.
  return { ok: true, text: new TextDecoder().decode(bytes) };
};

const parsePassword = (text: string): string | null => {
  try {
    const parsed = JSON.parse(text) as { password?: unknown } | null;
    return typeof parsed?.password === 'string' ? parsed.password : null;
  } catch {
    return null;
  }
};

export const POST = async (request: Request) => {
  const body = await readBody(request);
  if (!body.ok) {
    return reply(body.error, body.status);
  }
  const password = parsePassword(body.text);
  if (password === null) {
    return reply('bad_request', 400);
  }
  if (!gatewayConfigured()) {
    return down();
  }
  try {
    const response = await gatewayFetch('/api/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ password }),
    }, 5000, clientIp(request));
    if (!PASSTHROUGH.has(response.status)) {
      return down();
    }
    const headers = new Headers(NO_STORE);
    const type = response.headers.get('Content-Type');
    if (type) {
      headers.set('Content-Type', type);
    }
    return new Response(await response.text(), { status: response.status, headers });
  } catch {
    return down();
  }
};
