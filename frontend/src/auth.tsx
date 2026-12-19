import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { get, post, session, setUnauthorizedHandler, type Me, type Role, type Tenant } from "./api";

interface AuthState {
  me: Me | null;
  loading: boolean;
  tenant: Tenant | null;
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
  selectTenant: (slug: string | null) => Promise<void>;
  reload: () => Promise<void>;
  can: (role: Role) => boolean;
}

const AuthContext = createContext<AuthState | null>(null);
const RANK: Record<Role, number> = { reviewer: 1, admin: 2, superadmin: 3 };

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState(true);

  const logout = useCallback(() => {
    session.token = null;
    session.tenant = null;
    setMe(null);
  }, []);

  const reload = useCallback(async () => {
    if (!session.token) {
      setMe(null);
      setLoading(false);
      return;
    }
    try {
      let data = await get<Me>("/auth/me");
      // Superadmin ohne gewählten Mandanten: den ersten nehmen, damit die Seiten etwas zeigen
      if (data.user.role === "superadmin" && !data.current_tenant && data.tenants.length) {
        session.tenant = data.tenants[0].slug;
        data = await get<Me>("/auth/me");
      }
      setMe(data);
    } catch {
      logout();
    } finally {
      setLoading(false);
    }
  }, [logout]);

  useEffect(() => {
    setUnauthorizedHandler(logout);
    void reload();
  }, [logout, reload]);

  const login = async (email: string, password: string) => {
    const result = await post<{ access_token: string }>("/auth/login", { email, password });
    session.token = result.access_token;
    session.tenant = null;
    await reload();
  };

  const selectTenant = async (slug: string | null) => {
    session.tenant = slug;
    await reload();
  };

  const can = (role: Role) => !!me && RANK[me.user.role] >= RANK[role];

  return (
    <AuthContext.Provider value={{ me, loading, tenant: me?.current_tenant ?? null, login, logout, selectTenant, reload, can }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth außerhalb von AuthProvider");
  return ctx;
}
