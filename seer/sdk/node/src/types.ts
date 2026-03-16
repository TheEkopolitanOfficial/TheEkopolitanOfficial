// SEER Node.js SDK — Type Definitions

export type ModelProvider =
  | "openai" | "anthropic" | "mistral" | "cohere"
  | "google" | "meta" | "groq" | "together"
  | "azure_openai" | "bedrock" | "custom";

export type ObservationStatus =
  | "success" | "error" | "timeout" | "rate_limited" | "content_filtered";

export type TaskType =
  | "completion" | "chat" | "embeddings" | "code"
  | "summarisation" | "classification" | "qa"
  | "agent_step" | "tool_call" | "custom";

export type EvalCheck =
  | "quality" | "relevance" | "coherence" | "factuality"
  | "hallucination" | "toxicity" | "prompt_injection"
  | "pii_leakage" | "conciseness" | "code_safety"
  | "context_drift" | "regression";

export type SeerStatus = "healthy" | "degraded" | "anomaly" | "error";
export type EvalStatus = "passed" | "failed" | "warning" | "skipped";

export interface HardwareContext {
  hardware_id: string;
  hardware_type?: string;
  model_name?: string;
  gpu_utilisation_pct?: number;
  memory_used_mb?: number;
  memory_total_mb?: number;
  power_draw_watts?: number;
  temperature_celsius?: number;
  quantisation?: string;
  tokens_per_second?: number;
}

export interface ObserveParams {
  model_provider: ModelProvider | string;
  model_id: string;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  latency_ms: number;
  task_type?: TaskType;
  status?: ObservationStatus;
  prompt?: string;
  completion?: string;
  time_to_first_token_ms?: number;
  estimated_cost_usd?: number;
  error_code?: string;
  agent_id?: string;
  chain_id?: string;
  chain_step?: number;
  hardware?: HardwareContext;
  environment?: string;
  region?: string;
  tags?: Record<string, string>;
  client_request_id?: string;
}

export interface SeerSignal {
  name: string;
  value: unknown;
  unit?: string;
  status: SeerStatus;
  detail?: string;
}

export interface ObserveResponse {
  observation_id: string;
  status: SeerStatus;
  quality_score: number | null;
  anomaly_detected: boolean;
  anomaly_signals: string[] | null;
  prescription: string | null;
  signals: SeerSignal[];
  /** true if status === "healthy" */
  readonly isHealthy: boolean;
  /** true if anomaly_detected */
  readonly isAnomaly: boolean;
}

export interface EvaluateParams {
  prompt: string;
  completion: string;
  checks?: EvalCheck[];
  thresholds?: Partial<Record<EvalCheck, number>>;
  reference_output?: string;
  model_provider?: string;
  model_id?: string;
  observation_id?: string;
}

export interface CheckResult {
  check: EvalCheck;
  status: EvalStatus;
  score: number;
  threshold: number;
  severity?: string;
  detail?: string;
  evidence?: string[];
}

export interface Prescription {
  priority: 1 | 2 | 3;
  action: string;
  detail: string;
  affected_checks: EvalCheck[];
  estimated_impact?: string;
}

export interface EvaluateResponse {
  evaluation_id: string;
  status: SeerStatus;
  overall_score: number;
  overall_status: EvalStatus;
  passed: number;
  failed: number;
  warnings: number;
  results: CheckResult[];
  prescriptions: Prescription[];
  processing_ms: number;
  /** true if all checks passed */
  readonly passedAll: boolean;
  /** top-priority prescription text, or null */
  readonly topPrescription: string | null;
}

export interface SeerClientOptions {
  apiKey: string;
  baseUrl?: string;
  timeout?: number;
  maxRetries?: number;
  environment?: string;
}

export class SeerError extends Error {
  readonly code: string;
  readonly statusCode?: number;

  constructor(code: string, message: string, statusCode?: number) {
    super(`[${code}] ${message}`);
    this.name = "SeerError";
    this.code = code;
    this.statusCode = statusCode;
  }
}
