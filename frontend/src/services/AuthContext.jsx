import { createContext, useContext, useEffect, useState } from "react";
import { api, authStorage } from "./api";

const AuthContext = createContext(null);
export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(Boolean(authStorage.token()));
  useEffect(() => {
    const token = authStorage.token();
    if (!token) return;
    api.get("/auth/me").then(setUser).catch(() => { authStorage.clear(); setUser(null); }).finally(() => setLoading(false));
    const expired = () => { setUser(null); setLoading(false); };
    window.addEventListener("feedsense:unauthorized", expired);
    return () => window.removeEventListener("feedsense:unauthorized", expired);
  }, []);
  const login = async credentials => {
    const result = await api.post("/auth/login", credentials);
    authStorage.setToken(result.access_token);
    setUser(result.user || await api.get("/auth/me"));
    return result;
  };
  const register = async account => {
    await api.post("/auth/register", account);
    return login({ email: account.email, password: account.password });
  };
  const logout = async () => {
    try { if (authStorage.token()) await api.post("/auth/logout", {}); } finally { authStorage.clear(); setUser(null); }
  };
  return <AuthContext.Provider value={{ user, loading, login, register, logout, setUser }}>{children}</AuthContext.Provider>;
}
export function useAuth() { return useContext(AuthContext); }
