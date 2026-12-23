import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import {
  api,
  MembershipItem,
  TenantRole,
  TenantSummary,
  UserSummary,
} from "../api/client";

interface AuthState {
  identityToken: string | null;
  tenantToken: string | null;
  user: UserSummary | null;
  memberships: MembershipItem[];
  tenant: TenantSummary | null;
  role: TenantRole | null;
  sessionNotice: string | null;
}

interface AuthContextValue extends AuthState {
  restoring: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (payload: {
    email: string;
    displayName: string;
    password: string;
    tenantName: string;
  }) => Promise<void>;
  chooseTenant: (tenantSlug: string) => Promise<void>;
  logout: (notice?: string) => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

const INITIAL_STATE: AuthState = {
  identityToken: null,
  tenantToken: null,
  user: null,
  memberships: [],
  tenant: null,
  role: null,
  sessionNotice: null,
};

export function AuthProvider({ children }: { children: React.ReactNode }) {
  // Tokens remain in React memory + HttpOnly SameSite=Lax cookies (never localStorage/sessionStorage).
  const [state, setState] = useState<AuthState>(INITIAL_STATE);
  const [restoring, setRestoring] = useState(true);

  useEffect(() => {
    let active = true;
    api
      .restoreSession()
      .then((res) => {
        if (!active || !res?.identity_token || !res?.user) return;
        setState((prev) => {
          if (prev.identityToken) return prev;
          return {
            identityToken: res.identity_token,
            tenantToken: res.tenant_token || null,
            user: res.user,
            memberships: res.memberships || [],
            tenant: res.tenant || null,
            role: res.role || null,
            sessionNotice: null,
          };
        });
      })
      .catch(() => {
        // No active HttpOnly session cookie; stay on LoginScreen.
      })
      .finally(() => {
        if (active) setRestoring(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const logout = useCallback(
    (notice?: string) => {
      const tok = state.tenantToken || state.identityToken;
      if (tok) {
        api.logoutToken(tok).catch(() => {
          // Best-effort server-side JTI revocation and cookie deletion on sign-out.
        });
      }
      setState({ ...INITIAL_STATE, sessionNotice: notice || null });
    },
    [state.identityToken, state.tenantToken],
  );

  const login = useCallback(async (email: string, password: string) => {
    const tokResp = await api.loginToken(email, password);
    const membResp = await api.getMemberships(tokResp.access_token);
    setState({
      identityToken: tokResp.access_token,
      tenantToken: null,
      user: tokResp.user,
      memberships: membResp.items,
      tenant: null,
      role: null,
      sessionNotice: null,
    });
  }, []);

  const register = useCallback(
    async (payload: {
      email: string;
      displayName: string;
      password: string;
      tenantName: string;
    }) => {
      const tokResp = await api.registerWorkspace({
        email: payload.email,
        display_name: payload.displayName,
        password: payload.password,
        tenant_name: payload.tenantName,
      });
      const membResp = await api.getMemberships(tokResp.access_token);
      setState({
        identityToken: tokResp.access_token,
        tenantToken: null,
        user: tokResp.user,
        memberships: membResp.items,
        tenant: null,
        role: null,
        sessionNotice: null,
      });
    },
    [],
  );

  const chooseTenant = useCallback(
    async (tenantSlug: string) => {
      if (!state.identityToken) {
        throw new Error("Missing identity session");
      }
      const res = await api.selectTenant(state.identityToken, tenantSlug, () =>
        logout("Your session expired. Please sign in again."),
      );
      setState((prev) => ({
        ...prev,
        tenantToken: res.access_token,
        tenant: res.tenant,
        role: res.role,
        sessionNotice: null,
      }));
    },
    [state.identityToken, logout],
  );

  return (
    <AuthContext.Provider value={{ ...state, restoring, login, register, chooseTenant, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
