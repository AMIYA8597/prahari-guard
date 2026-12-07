export interface FeatureFlags {
  SCENE_3D_NETWORK: boolean;
  AI_CASE_SUMMARY: boolean;
  AI_EVIDENCE_SEARCH: boolean;
  AI_NOTICE_DRAFTING: boolean;
  AI_MULTILINGUAL_DRAFTING: boolean;
  AI_INVESTIGATION_ASSIST: boolean;
  DEV_DEMO_SIMULATOR: boolean;
}

function readBoolEnv(val: string | undefined, defaultVal: boolean): boolean {
  if (val === undefined) return defaultVal;
  return val.toLowerCase() === "true" || val === "1";
}

export function getFeatureFlags(): FeatureFlags {
  return {
    SCENE_3D_NETWORK: readBoolEnv(process.env.NEXT_PUBLIC_FF_3D_NETWORK_SCENE, true),
    AI_CASE_SUMMARY: readBoolEnv(process.env.NEXT_PUBLIC_FF_AI_CASE_SUMMARY, true),
    AI_EVIDENCE_SEARCH: readBoolEnv(process.env.NEXT_PUBLIC_FF_AI_EVIDENCE_SEARCH, true),
    AI_NOTICE_DRAFTING: readBoolEnv(process.env.NEXT_PUBLIC_FF_AI_NOTICE_DRAFTING, true),
    AI_MULTILINGUAL_DRAFTING: readBoolEnv(process.env.NEXT_PUBLIC_FF_AI_MULTILINGUAL_DRAFTING, true),
    AI_INVESTIGATION_ASSIST: readBoolEnv(process.env.NEXT_PUBLIC_FF_AI_INVESTIGATION_ASSIST, true),
    DEV_DEMO_SIMULATOR: readBoolEnv(process.env.NEXT_PUBLIC_FF_DEV_DEMO_SIMULATOR, true),
  };
}
