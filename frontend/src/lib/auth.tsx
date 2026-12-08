import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import { auth as authApi, onUnauthorized, tokens } from "./api";
import type { Organization, User } from "./types";

interface AuthState {
  user: User | null;
  organization: Organization | null;
  ready: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string, orgName: string) => Promise<void>;
  logout: () => void;
  canWrite: boolean;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [organization, setOrganization] = useState<Organization | null>(null);
  const [ready, setReady] = useState(false);

  const clear = useCallback(() => {
    setUser(null);
    setOrganization(null);
  }, []);

  useEffect(() => onUnauthorized(clear), [clear]);

  useEffect(() => {
    let cancelled = false;
    if (!tokens.access()) {
      setReady(true);
      return;
    }
    authApi
      .me()
      .then((body) => {
        if (cancelled) return;
        setUser(body.user);
        setOrganization(body.organization);
      })
      .catch(() => {
        if (!cancelled) clear();
      })
      .finally(() => {
        if (!cancelled) setReady(true);
      });
    return () => {
      cancelled = true;
    };
  }, [clear]);

  const login = useCallback(async (email: string, password: string) => {
    const pair = await authApi.login(email, password);
    setUser(pair.user);
    const body = await authApi.me();
    setOrganization(body.organization);
  }, []);

  const register = useCallback(async (email: string, password: string, orgName: string) => {
    const pair = await authApi.register(email, password, orgName);
    setUser(pair.user);
    const body = await authApi.me();
    setOrganization(body.organization);
  }, []);

  const logout = useCallback(() => {
    authApi.logout();
    clear();
  }, [clear]);

  const value = useMemo<AuthState>(
    () => ({
      user,
      organization,
      ready,
      login,
      register,
      logout,
      canWrite: user?.role === "admin" || user?.role === "reviewer",
    }),
    [user, organization, ready, login, register, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside AuthProvider");
  return context;
}
