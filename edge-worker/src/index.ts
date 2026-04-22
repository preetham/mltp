import { createRemoteJWKSet, jwtVerify } from "jose";

export interface Env {
  CLEARINGHOUSE_URL: string;
  DEMO_PUBLISHER_URL: string;
}

interface MltpMeta {
  content_hash: string;
  token_count: number;
  canonical_url: string;
  publisher: { id: string };
}

interface MltpPayload {
  meta: MltpMeta;
  [key: string]: unknown;
}

// Keyed by clearinghouse URL so a single worker instance reuses the JWKS cache.
const jwksCache = new Map<string, ReturnType<typeof createRemoteJWKSet>>();

function getJWKS(clearinghouseUrl: string) {
  if (!jwksCache.has(clearinghouseUrl)) {
    jwksCache.set(
      clearinghouseUrl,
      createRemoteJWKSet(new URL(`${clearinghouseUrl}/.well-known/jwks.json`))
    );
  }
  return jwksCache.get(clearinghouseUrl)!;
}

function jsonError(message: string, status: number): Response {
  return Response.json({ error: message }, { status });
}

export default {
  async fetch(request: Request, env: Env, ctx: ExecutionContext): Promise<Response> {
    const url = new URL(request.url);

    if (url.pathname === "/health") {
      return Response.json({ status: "ok", service: "mltp-edge" });
    }

    if (url.pathname !== "/fetch") {
      return jsonError("not_found", 404);
    }

    const targetUrl = url.searchParams.get("url");
    if (!targetUrl) {
      return jsonError("url parameter required", 400);
    }

    // ── JWT verification ────────────────────────────────────────────────────
    const authHeader = request.headers.get("Authorization") ?? "";
    if (!authHeader.startsWith("Bearer ")) {
      return jsonError("missing_jwt", 401);
    }
    const token = authHeader.slice(7).trim();

    let clientId: string;
    try {
      const JWKS = getJWKS(env.CLEARINGHOUSE_URL);
      const { payload } = await jwtVerify(token, JWKS, { algorithms: ["ES256"] });
      clientId = payload.sub ?? "";
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      return jsonError(`invalid_jwt: ${msg}`, 401);
    }

    // ── Forward to demo-publisher ───────────────────────────────────────────
    const publisherUrl = new URL(`${env.DEMO_PUBLISHER_URL}/fetch`);
    publisherUrl.searchParams.set("url", targetUrl);

    let publisherRes: Response;
    try {
      publisherRes = await fetch(publisherUrl.toString(), {
        headers: {
          Accept: "application/mltp+json",
          Authorization: `Bearer ${token}`,
        },
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      return jsonError(`upstream_fetch_failed: ${msg}`, 502);
    }

    if (!publisherRes.ok) {
      const body = await publisherRes.text();
      return new Response(body, {
        status: publisherRes.status,
        headers: { "Content-Type": "application/json" },
      });
    }

    const mltpData = (await publisherRes.json()) as MltpPayload;

    // ── Async settlement (fire-and-forget) ──────────────────────────────────
    const contentHash = mltpData.meta?.content_hash ?? "";
    const tokenCount = mltpData.meta?.token_count ?? 0;
    const publisherId = mltpData.meta?.publisher?.id ?? env.DEMO_PUBLISHER_URL;

    if (contentHash.startsWith("sha256:") && clientId) {
      ctx.waitUntil(
        fetch(`${env.CLEARINGHOUSE_URL}/settle`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            logs: [
              {
                timestamp: new Date().toISOString(),
                client_id: clientId,
                publisher_id: publisherId,
                content_hash: contentHash,
                token_count: tokenCount,
              },
            ],
          }),
        }).catch((err) =>
          console.error("[edge] settle failed:", err instanceof Error ? err.message : err)
        )
      );
    }

    // ── Return MLTP response, forwarding publisher headers ──────────────────
    const responseHeaders = new Headers({
      "Content-Type": "application/mltp+json",
    });
    for (const h of ["X-MLTP-Version", "X-MLTP-HTML-Bytes", "X-MLTP-MLTP-Bytes", "X-MLTP-Size-Reduction"]) {
      const v = publisherRes.headers.get(h);
      if (v) responseHeaders.set(h, v);
    }

    return Response.json(mltpData, { headers: responseHeaders });
  },
};
