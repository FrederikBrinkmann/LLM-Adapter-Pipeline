import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { ApiError, appUrl, get, post, session, setSessionHandlers, type AuthConfig, type Me, type Role, type Tenant } from "./api";

interface AuthState {
  me: Me | null;
  config: AuthConfig | null;
  loading: boolean;
  tenant: Tenant | null;
  /** Nur im Passwort-Modus (lokale Entwicklung) */
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  acceptTerms: () => Promise<void>;
  selectTenant: (slug: string | null) => Promise<void>;
  reload: () => Promise<void>;
  can: (role: Role) => boolean;
}

const AuthContext = createContext<AuthState | null>(null);
const RANK: Record<Role, number> = { reviewer: 1, admin: 2, superadmin: 3 };

/** Adresse, unter der die Anmeldung bei Keycloak beginnt. `next` ist ein Pfad innerhalb der App. */
export function loginUrl(provider: "kunden" | "staff", next = "/", google = false): string {
  const params = new URLSearchParams({ next });
  if (google) params.set("idp", "google");
  return appUrl(`api/auth/oidc/${provider}/start?${params.toString()}`);
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [config, setConfig] = useState<AuthConfig | null>(null);
  const [loading, setLoading] = useState(true);

  const reload = useCallback(async () => {
    try {
      let data = await get<Me>("/auth/me");
      // Gemerkter Mandant gilt nicht mehr: vergessen, den Standard nehmen
      if (session.tenant && data.current_tenant && data.current_tenant.slug !== session.tenant) {
        session.tenant = data.current_tenant.slug;
      }
      // Superadmin ohne gewählten Mandanten: den ersten nehmen, damit die Seiten etwas zeigen
      if (data.user.is_superadmin && !data.current_tenant && data.tenants.length) {
        session.tenant = data.tenants[0].slug;
        data = await get<Me>("/auth/me");
      }
      setMe(data);
    } catch (e) {
      if (!(e instanceof ApiError) || e.status === 401) setMe(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setSessionHandlers(
      () => setMe(null),
      (code) => {
        if (code === "tenant_forbidden") session.tenant = null;
        void reload();
      },
    );
    get<AuthConfig>("/auth/config").then(setConfig).catch(() => setConfig(null));
    void reload();
  }, [reload]);

  const login = async (email: string, password: string) => {
    await post("/auth/login", { email, password });
    session.tenant = null;
    await reload();
  };

  const logout = async () => {
    let target = appUrl("/");
    try {
      const result = await post<{ redirect: string }>("/auth/logout");
      target = result.redirect || target;
    } catch {
      // Cookie ist ohnehin kurzlebig; zur Startseite
    }
    session.tenant = null;
    setMe(null);
    window.location.assign(target);
  };

  const acceptTerms = async () => {
    const data = await post<Me>("/auth/accept-terms", { version: me?.terms.version ?? config?.terms_version });
    if (data.current_tenant) session.tenant = data.current_tenant.slug;
    setMe(data);
  };

  const selectTenant = async (slug: string | null) => {
    session.tenant = slug;
    await reload();
  };

  const can = (role: Role) => !!me?.current_role && RANK[me.current_role] >= RANK[role];

  return (
    <AuthContext.Provider value={{ me, config, loading, tenant: me?.current_tenant ?? null, login, logout, acceptTerms, selectTenant, reload, can }}>
      {children}
    </AuthContext.Provider>
  );
}

/** Wie useAuth, aber null außerhalb des Providers (für Seiten, die auch einzeln getestet werden). */
export function useOptionalAuth(): AuthState | null {
  return useContext(AuthContext);
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth außerhalb von AuthProvider");
  return ctx;
}
