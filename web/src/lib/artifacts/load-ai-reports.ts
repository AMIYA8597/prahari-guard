import { readFile } from "node:fs/promises";
import path from "node:path";

export interface LoadedAiArtifacts {
  evaluationSummary: Record<string, unknown> | null;
  driftReport: Record<string, unknown> | null;
  manifests: Array<Record<string, unknown>>;
}

async function safeReadJson(absPath: string): Promise<Record<string, unknown> | null> {
  try {
    const raw = await readFile(absPath, "utf-8");
    return JSON.parse(raw) as Record<string, unknown>;
  } catch {
    return null;
  }
}

/**
 * Reads fixed Part 2 offline evaluation, drift, and manifest artifacts from ../ai/artifacts.
 * Never accepts user-supplied paths.
 */
export async function loadAiArtifacts(): Promise<LoadedAiArtifacts> {
  const aiRoot = path.resolve(process.cwd(), "..", "ai", "artifacts");
  const [evaluationSummary, driftReport, payerMan, muleTabMan, muleHybMan] = await Promise.all([
    safeReadJson(path.join(aiRoot, "reports", "full_evaluation_summary.json")),
    safeReadJson(path.join(aiRoot, "reports", "payer_drift_amount_smurfing.json")),
    safeReadJson(path.join(aiRoot, "manifests", "payer-lgbm-v1.manifest.json")),
    safeReadJson(path.join(aiRoot, "manifests", "mule-xgb-tabular-v1.manifest.json")),
    safeReadJson(path.join(aiRoot, "manifests", "mule-hybrid-v1.manifest.json")),
  ]);

  const manifests = [payerMan, muleTabMan, muleHybMan].filter(
    (m): m is Record<string, unknown> => m !== null,
  );

  return { evaluationSummary, driftReport, manifests };
}
