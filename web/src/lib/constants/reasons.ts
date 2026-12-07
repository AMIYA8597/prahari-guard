export interface ReasonMeta {
  title: string;
  explanation: string;
  dimension: "Payer" | "Beneficiary" | "Policy" | "Graph";
}

const REASON_CATALOG: Record<string, ReasonMeta> = {
  ON_ACTIVE_CALL: {
    title: "Active Phone Call During Payment",
    explanation: "Session telemetry indicates the payer was on an active voice call while initiating the transfer, a common indicator of social-engineering coaching.",
    dimension: "Payer",
  },
  SCREEN_SHARE_ACTIVE: {
    title: "Screen Sharing Detected",
    explanation: "Active screen-sharing or remote-access session signal was present during initiation.",
    dimension: "Payer",
  },
  REMOTE_ACCESS_APP: {
    title: "Remote Access App Present",
    explanation: "A remote administration application was detected on the payer session context.",
    dimension: "Payer",
  },
  LIQUIDITY_EVENT_72H: {
    title: "Recent Liquidity Liquidation (72h)",
    explanation: "The payer broke an FD/RD or drew a loan/overdraft top-up within the preceding 72 hours.",
    dimension: "Payer",
  },
  AMOUNT_SPIKE: {
    title: "Unusual Amount Spike",
    explanation: "Transaction amount is elevated relative to the payer's historical spending baseline.",
    dimension: "Payer",
  },
  FIRST_TIME_PAYEE: {
    title: "First-Time Beneficiary",
    explanation: "No prior settled payment history exists between this payer account and beneficiary identifier.",
    dimension: "Payer",
  },
  NEW_DEVICE: {
    title: "New Device Signal",
    explanation: "Payment was initiated from a newly observed device fingerprint.",
    dimension: "Payer",
  },
  TRUSTED_PERSON_REQUIRED: {
    title: "Trusted Contact Confirmation Policy",
    explanation: "Active policy requires secondary confirmation from an enrolled trusted contact before release.",
    dimension: "Policy",
  },
  RBI_APP_LAG: {
    title: "Cooling / Delay Obligation",
    explanation: "Configured delay window applied to provide pause/cancellation protection.",
    dimension: "Policy",
  },
  PAYEE_CONSORTIUM_CONFIRMED: {
    title: "Consortium Confirmed Mule Signal",
    explanation: "Pseudonymous consortium lookup matched an identifier with confirmed mule reports across participating banks.",
    dimension: "Beneficiary",
  },
  HIGH_PASS_THROUGH: {
    title: "Rapid Pass-Through Outflow",
    explanation: "A high share of incoming funds exited the account shortly after arrival.",
    dimension: "Beneficiary",
  },
  FAN_IN_BURST: {
    title: "High Counterparty Fan-In Burst",
    explanation: "Multiple distinct payers and banks credited this account within a short 24h window.",
    dimension: "Graph",
  },
  DORMANT_REACTIVATED: {
    title: "Dormant Account Reactivation",
    explanation: "Previously dormant account experienced a sudden surge in incoming transfers.",
    dimension: "Beneficiary",
  },
  LOW_DWELL_TIME: {
    title: "Short Fund Dwell Time",
    explanation: "Median fund holding time between credits and debits is unusually brief.",
    dimension: "Beneficiary",
  },
};

export function describeReasonCode(code: string): ReasonMeta {
  const normalized = code.trim().toUpperCase();
  return (
    REASON_CATALOG[normalized] ?? {
      title: normalized.replaceAll("_", " "),
      explanation: "Signal contributed to the deterministic policy or model risk evaluation.",
      dimension: "Policy",
    }
  );
}
