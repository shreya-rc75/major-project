import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import api, { setAccessToken, setOnAuthLost } from "../services/api.js";

const AuthContext = createContext(null);
const IDLE_MS = 15 * 60 * 1000; // auto-logout after 15 minutes without activity

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState("");
  const idleTimer = useRef(null);

  const clearSession = useCallback((message = "") => {
    setAccessToken(null);
    setUser(null);
    setNotice(message);
  }, []);

  // Restore session from the httpOnly refresh cookie on first load.
  useEffect(() => {
    setOnAuthLost(() => clearSession("Your session has expired. Please log in again."));
    api
      .refresh()
      .then((data) => setUser(data.user))
      .catch(() => setUser(null))
      .finally(() => setLoading(false));
  }, [clearSession]);

  const completeLogin = useCallback((data) => {
    setAccessToken(data.access_token);
    setUser(data.user);
    setNotice("");
  }, []);

  /** Returns {requires2fa, tempToken} or logs in directly. */
  const login = useCallback(
    async (email, password) => {
      const data = await api.login(email, password);
      if (data.requires_2fa) return { requires2fa: true, tempToken: data.temp_token };
      completeLogin(data);
      return { requires2fa: false };
    },
    [completeLogin]
  );

  const verify2fa = useCallback(
    async (tempToken, code) => completeLogin(await api.verify2fa(tempToken, code)),
    [completeLogin]
  );

  const logout = useCallback(
    async (message = "") => {
      try {
        await api.logout();
      } catch {
        /* ignore */
      }
      clearSession(message);
    },
    [clearSession]
  );

  const refreshUser = useCallback(async () => setUser(await api.me()), []);

  // Idle timeout
  useEffect(() => {
    if (!user) return undefined;
    const reset = () => {
      clearTimeout(idleTimer.current);
      idleTimer.current = setTimeout(() => logout("You were logged out after 15 minutes of inactivity."), IDLE_MS);
    };
    const events = ["mousemove", "keydown", "click", "scroll", "touchstart"];
    events.forEach((e) => window.addEventListener(e, reset, { passive: true }));
    reset();
    return () => {
      clearTimeout(idleTimer.current);
      events.forEach((e) => window.removeEventListener(e, reset));
    };
  }, [user, logout]);

  const value = useMemo(
    () => ({ user, loading, notice, setNotice, login, verify2fa, logout, refreshUser }),
    [user, loading, notice, login, verify2fa, logout, refreshUser]
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}

// eslint-disable-next-line react-refresh/only-export-components
export const ROLE_PERMS = {
  writePatients: ["admin", "clinician", "technician"],
  review: ["admin", "clinician"],
  admin: ["admin"],
};

// eslint-disable-next-line react-refresh/only-export-components
export function can(user, perm) {
  return !!user && ROLE_PERMS[perm].includes(user.role);
}
