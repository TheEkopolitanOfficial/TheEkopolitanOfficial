/**
 * SEER Node.js / TypeScript SDK — Client
 */
import crypto from "node:crypto";
import {
  EvaluateParams,
  EvaluateResponse,
  ObserveParams,
  ObserveResponse,
  SeerClientOptions,
  SeerError,
} from "./types.js";

const DEFAULT_BASE_URL = "https://api.seerlabs.xyz/v1";
const DEFAULT_TIMEOUT_MS = 10_000;
const DEFAULT_MAX_RETRIES = 3;

export class SeerClient {
  private readonly apiKey: string;
  private readonly baseUrl: string;
  private readonly timeoutMs: number;
  private readonly maxRetries: number;
  private readonly environment: string;

  constructor(options: SeerClientOptions) {
    if (!options.apiKey || options.apiKey.length < 10) {
      throw new SeerError("INVALID_API_KEY", "A valid SEER API key is required");
    }
    this.apiKey = options.apiKey;
    this.baseUrl = (options.baseUrl ?? DEFAULT_BASE_URL).replace(/\/$/, "");
    this.timeoutMs = options.timeout ?? DEFAULT_TIMEOUT_MS;
    this.maxRetries = options.maxRetries ?? DEFAULT_MAX_RETRIES;
    this.environment = options.environment ?? "production";
  }

  // ── observe ──────────────────────────────────────────────────────────────

  async observe(params: ObserveParams): Promise<ObserveResponse> {
    const payload: Record<string, unknown> = {
      ...params,
      environment: params.environment ?? this.environment,
      client_request_id: params.client_request_id ?? crypto.randomUUID(),
    };

    // Auto-compute prompt hash if prompt provided
    if (params.prompt && !("prompt_hash" in payload)) {
      payload.prompt_hash = crypto
        .createHash("sha256")
        .update(params.prompt)
        .digest("hex");
    }

    const raw = await this.post<Record<string, unknown>>("/observe", payload);
    return this.wrapObserveResponse(raw);
  }

  // ── evaluate ─────────────────────────────────────────────────────────────

  async evaluate(params: EvaluateParams): Promise<EvaluateResponse> {
    const payload: Record<string, unknown> = {
      checks: ["quality", "relevance", "hallucination"],
      ...Object.fromEntries(
        Object.entries(params).filter(([, v]) => v !== undefined)
      ),
    };

    const raw = await this.post<Record<string, unknown>>("/evaluate", payload);
    return this.wrapEvaluateResponse(raw);
  }

  // ── trace helper ──────────────────────────────────────────────────────────

  /**
   * Time a model call and automatically send the observation to SEER.
   *
   * Usage:
   *   const [response, seerResult] = await client.trace(
   *     { model_provider: "openai", model_id: "gpt-4o" },
   *     async () => {
   *       const res = await openai.chat.completions.create({...});
   *       return { result: res, tokens: { prompt: res.usage.prompt_tokens, ... } };
   *     }
   *   );
   */
  async trace<T>(
    params: Omit<ObserveParams, "latency_ms" | "prompt_tokens" | "completion_tokens" | "total_tokens">,
    fn: () => Promise<{ result: T; tokens: { prompt: number; completion: number; total: number }; cost?: number; status?: string }>,
  ): Promise<[T, ObserveResponse | null]> {
    const start = performance.now();
    let seerResult: ObserveResponse | null = null;
    try {
      const { result, tokens, cost, status } = await fn();
      const latencyMs = performance.now() - start;
      try {
        seerResult = await this.observe({
          ...params,
          latency_ms: latencyMs,
          prompt_tokens: tokens.prompt,
          completion_tokens: tokens.completion,
          total_tokens: tokens.total,
          estimated_cost_usd: cost,
          status: (status ?? "success") as ObserveParams["status"],
        });
      } catch {
        // Never let SEER break the caller's application
      }
      return [result, seerResult];
    } catch (err) {
      const latencyMs = performance.now() - start;
      try {
        seerResult = await this.observe({
          ...params,
          latency_ms: latencyMs,
          prompt_tokens: 0,
          completion_tokens: 0,
          total_tokens: 0,
          status: "error",
        });
      } catch {
        // swallow
      }
      throw err;
    }
  }

  // ── Internal ──────────────────────────────────────────────────────────────

  private async post<T>(path: string, body: Record<string, unknown>): Promise<T> {
    const url = `${this.baseUrl}${path}`;
    let lastError: Error | null = null;

    for (let attempt = 0; attempt < this.maxRetries; attempt++) {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), this.timeoutMs);

      try {
        const response = await fetch(url, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-SEER-API-Key": this.apiKey,
            "User-Agent": "seer-node-sdk/1.0.0",
          },
          body: JSON.stringify(body),
          signal: controller.signal,
        });

        clearTimeout(timer);

        if (response.status === 429) {
          const retryAfter = parseInt(response.headers.get("Retry-After") ?? "2", 10);
          await sleep(retryAfter * 1_000);
          continue;
        }

        if (response.status >= 500) {
          await sleep(Math.pow(2, attempt) * 1_000);
          continue;
        }

        const data = (await response.json()) as { ok: boolean; data: T; error?: { code: string; message: string } };

        if (!data.ok) {
          throw new SeerError(
            data.error?.code ?? "API_ERROR",
            data.error?.message ?? "Unknown error",
            response.status,
          );
        }

        return data.data;
      } catch (err) {
        clearTimeout(timer);
        if (err instanceof SeerError) throw err;
        lastError = err as Error;
        await sleep(Math.pow(2, attempt) * 1_000);
      }
    }

    throw new SeerError(
      "CONNECTION_ERROR",
      `Failed to reach SEER API after ${this.maxRetries} retries: ${lastError?.message}`,
    );
  }

  private wrapObserveResponse(raw: Record<string, unknown>): ObserveResponse {
    return {
      ...(raw as ObserveResponse),
      get isHealthy() { return (raw.status as string) === "healthy"; },
      get isAnomaly() { return Boolean(raw.anomaly_detected); },
    };
  }

  private wrapEvaluateResponse(raw: Record<string, unknown>): EvaluateResponse {
    const prescriptions = (raw.prescriptions as Array<Record<string, unknown>>) ?? [];
    return {
      ...(raw as EvaluateResponse),
      get passedAll() { return (raw.overall_status as string) === "passed"; },
      get topPrescription(): string | null {
        if (!prescriptions.length) return null;
        const sorted = [...prescriptions].sort(
          (a, b) => (a.priority as number) - (b.priority as number)
        );
        return (sorted[0]?.detail as string) ?? null;
      },
    };
  }
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}
