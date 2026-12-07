"use client";

import { useQueryClient } from "@tanstack/react-query";
import { usePathname, useRouter } from "next/navigation";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { PrahariApiClient } from "@/lib/api/client";
import { createSupabaseBrowserClient } from "@/lib/supabase/client";
import { MeResponseSchema, type MeResponse } from "@/types/api/contracts";

interface AuthContextValue {
  me: MeResponse | null;
  accessToken: string | null;
  tenantCode: string | null;
  loading: boolean;
  error: string | null;
  apiClient: PrahariApiClient;
  signOut: () => Promise<void>;
  switchTenant: (nextTenantCode: string) => Promise<void>;
  refreshSession: () => Promise<void>;
  establishCookieSession: (token: string, tenantCode?: string) => Promise<MeResponse>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const queryClient = useQueryClient();

  const [me, setMe] = useState<MeResponse | null>(null);
  const [accessToken, setAccessToken] = useState<string | null>(null);
  const [tenantCode, setTenantCode] = useState<string | null>(null);
  const [useCookieProxy, setUseCookieProxy] = useState<boolean>(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const handleUnauthorized = useCallback(() => {
    setAccessToken(null);
    setUseCookieProxy(false);
    setMe(null);
    queryClient.clear();
    if (pathname?.startsWith("/dashboard")) {
      const next = encodeURIComponent(pathname);
      router.replace(`/signin?reason=session_expired&next=${next}`);
    }
  }, [pathname, queryClient, router]);

  const apiClient = useMemo(
    () =>
      new PrahariApiClient({
        baseUrl: useCookieProxy ? "/api/proxy" : undefined,
        useCookieProxy,
        getToken: () => (useCookieProxy ? null : accessToken),
        getTenantCode: () => tenantCode,
        onUnauthorized: handleUnauthorized,
      }),
    [useCookieProxy, accessToken, tenantCode, handleUnauthorized],
  );

  const hydrate = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const supabase = createSupabaseBrowserClient();
      if (supabase) {
        const { data } = await supabase.auth.getSession();
        if (data.session?.access_token) {
          const tok = data.session.access_token;
          setAccessToken(tok);
          const tempClient = new PrahariApiClient({
            getToken: () => tok,
            getTenantCode: () => tenantCode,
          });
          const profile = await tempClient.get<MeResponse>("/v1/me", { schema: MeResponseSchema });
          setMe(profile);
          setTenantCode(profile.tenant_code);
          setLoading(false);
          return;
        }
      }

      const cookieRes = await fetch("/api/auth/session", { cache: "no-store" });
      if (cookieRes.ok) {
        const json = (await cookieRes.json()) as {
          authenticated: boolean;
          tenant_code?: string;
          me?: MeResponse;
        };
        if (json.authenticated && json.me) {
          setUseCookieProxy(true);
          setAccessToken(null);
          setTenantCode(json.tenant_code ?? json.me.tenant_code);
          setMe(json.me);
          setLoading(false);
          return;
        }
      }

      setUseCookieProxy(false);
      setAccessToken(null);
      setMe(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load user session");
      setAccessToken(null);
      setMe(null);
    } finally {
      setLoading(false);
    }
  }, [tenantCode]);

  useEffect(() => {
    const t = setTimeout(() => {
      void hydrate();
    }, 0);
    const supabase = createSupabaseBrowserClient();
    if (!supabase) return () => clearTimeout(t);
    const { data: sub } = supabase.auth.onAuthStateChange((_event, session) => {
      if (!session) {
        setAccessToken(null);
        setMe(null);
      } else {
        setAccessToken(session.access_token);
      }
    });
    return () => {
      clearTimeout(t);
      sub.subscription.unsubscribe();
    };
  }, [hydrate]);

  const establishCookieSession = useCallback(
    async (token: string, nextTenant?: string): Promise<MeResponse> => {
      const res = await fetch("/api/auth/session", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          access_token: token,
          tenant_code: nextTenant || undefined,
        }),
      });
      const json = await res.json();
      if (!res.ok) {
        throw new Error(json.detail || "Authentication failed");
      }
      setUseCookieProxy(true);
      setAccessToken(null);
      setTenantCode(json.tenant_code);
      setMe(json.me);
      queryClient.clear();
      return json.me as MeResponse;
    },
    [queryClient],
  );

  const switchTenant = useCallback(
    async (nextTenantCode: string) => {
      const upper = nextTenantCode.trim().toUpperCase();
      if (!upper) return;
      const supabase = createSupabaseBrowserClient();
      if (supabase && accessToken) {
        const tempClient = new PrahariApiClient({
          getToken: () => accessToken,
          getTenantCode: () => upper,
        });
        const profile = await tempClient.get<MeResponse>("/v1/me", { schema: MeResponseSchema });
        setTenantCode(profile.tenant_code);
        setMe(profile);
        queryClient.clear();
        return;
      }

      const res = await fetch("/api/auth/session", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ tenant_code: upper }),
      });
      const json = await res.json();
      if (!res.ok) {
        throw new Error(json.detail || "Unable to switch institution context");
      }
      setTenantCode(json.tenant_code);
      setMe(json.me);
      queryClient.clear();
    },
    [accessToken, queryClient],
  );

  const signOut = useCallback(async () => {
    const supabase = createSupabaseBrowserClient();
    if (supabase) {
      await supabase.auth.signOut();
    }
    await fetch("/api/auth/session", { method: "DELETE" });
    setUseCookieProxy(false);
    setAccessToken(null);
    setTenantCode(null);
    setMe(null);
    queryClient.clear();
    router.replace("/signin");
  }, [queryClient, router]);

  const value: AuthContextValue = {
    me,
    accessToken,
    tenantCode,
    loading,
    error,
    apiClient,
    signOut,
    switchTenant,
    refreshSession: hydrate,
    establishCookieSession,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return ctx;
}

export function useApiClient(): PrahariApiClient {
  return useAuth().apiClient;
}
