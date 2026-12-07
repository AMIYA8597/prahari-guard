const IST_FORMATTER = new Intl.DateTimeFormat("en-IN", {
  timeZone: "Asia/Kolkata",
  year: "numeric",
  month: "short",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});

const IST_SHORT_FORMATTER = new Intl.DateTimeFormat("en-IN", {
  timeZone: "Asia/Kolkata",
  month: "short",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

export function formatIstDateTime(iso: string | null | undefined, short = false): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return `${(short ? IST_SHORT_FORMATTER : IST_FORMATTER).format(d)} IST`;
}

export interface DeadlineInfo {
  label: string;
  overdue: boolean;
  urgent: boolean;
}

export function describeDeadline(iso: string | null | undefined, nowMs = Date.now()): DeadlineInfo {
  if (!iso) {
    return { label: "No deadline", overdue: false, urgent: false };
  }
  const target = new Date(iso).getTime();
  if (Number.isNaN(target)) {
    return { label: "Invalid deadline", overdue: false, urgent: false };
  }
  const diffMs = target - nowMs;
  const absMins = Math.round(Math.abs(diffMs) / 60_000);
  const hours = Math.floor(absMins / 60);
  const mins = absMins % 60;
  const duration = hours >= 24 ? `${Math.floor(hours / 24)}d ${hours % 24}h` : `${hours}h ${mins}m`;

  if (diffMs < 0) {
    return { label: `Overdue by ${duration}`, overdue: true, urgent: true };
  }
  return {
    label: `Due in ${duration}`,
    overdue: false,
    urgent: diffMs <= 6 * 3_600_000,
  };
}
