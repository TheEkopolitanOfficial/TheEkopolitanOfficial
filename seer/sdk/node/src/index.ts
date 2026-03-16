/**
 * SEER Node.js / TypeScript SDK
 * One import. One API key. Complete AI clarity.
 *
 * Usage:
 *   import Seer from "seer-sdk";
 *
 *   const seer = new Seer({ apiKey: "seer_..." });
 *
 *   // Observe
 *   const result = await seer.observe({
 *     model_provider: "openai",
 *     model_id: "gpt-4o",
 *     prompt_tokens: 120,
 *     completion_tokens: 240,
 *     total_tokens: 360,
 *     latency_ms: 820.5,
 *   });
 *
 *   // Evaluate
 *   const eval = await seer.evaluate({
 *     prompt: "What is the capital of France?",
 *     completion: "The capital of France is Paris.",
 *   });
 */
export { SeerClient } from "./client.js";
export * from "./types.js";

// Default export for convenience
import { SeerClient } from "./client.js";
export default SeerClient;
