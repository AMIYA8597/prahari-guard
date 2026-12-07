export const ACCESS_COOKIE = "prahari_access_token";
export const TENANT_COOKIE = "prahari_tenant_code";

export function backendApiBaseUrl(): string {
  return (
    process.env.PRAHARI_INTERNAL_API_BASE_URL ??
    process.env.PRAHARI_API_URL ??
    process.env.NEXT_PUBLIC_API_BASE_URL ??
    "http://127.0.0.1:8000"
  ).replace(/\/+$/, "");
}
