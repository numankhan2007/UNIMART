import { createContext, useContext, useState, useCallback, useEffect } from "react";
import adminApi from "./api/adminApi";

const AdminAuthContext = createContext(null);

// Helper to clear user session
const clearUserSession = () => {
  localStorage.removeItem("unimart_token");
  localStorage.removeItem("unimart_refresh_token");
  localStorage.removeItem("unimart_user");
  window.dispatchEvent(new Event("unimart:user-session-cleared"));
};

export function AdminAuthProvider({ children }) {
  const [admin, setAdmin] = useState(() => {
    try {
      const token = localStorage.getItem("unimart_admin_token");
      const stored = localStorage.getItem("unimart_admin");
      if (!token || !stored) {
        localStorage.removeItem("unimart_admin_token");
        localStorage.removeItem("unimart_admin");
        return null;
      }
      return JSON.parse(stored);
    } catch {
      localStorage.removeItem("unimart_admin_token");
      localStorage.removeItem("unimart_admin");
      return null;
    }
  });

  useEffect(() => {
    const clearSession = () => setAdmin(null);
    const handleStorage = (event) => {
      if (event.key === "unimart_admin_token" && !event.newValue) clearSession();
    };
    window.addEventListener("unimart:admin-session-cleared", clearSession);
    window.addEventListener("storage", handleStorage);
    return () => {
      window.removeEventListener("unimart:admin-session-cleared", clearSession);
      window.removeEventListener("storage", handleStorage);
    };
  }, []);

  const login = useCallback(async (username, password) => {
    const { data } = await adminApi.post("/admin/auth/login", { username, password });

    // Clear user session when admin logs in (mutual exclusivity)
    clearUserSession();

    localStorage.setItem("unimart_admin_token", data.access_token);
    localStorage.setItem("unimart_admin", JSON.stringify({
      username: data.admin_username,
      displayName: data.display_name,
      role: data.role,
    }));
    setAdmin({ username: data.admin_username, displayName: data.display_name, role: data.role });
    return data;
  }, []);

  const logout = useCallback(() => {
    localStorage.removeItem("unimart_admin_token");
    localStorage.removeItem("unimart_admin");
    setAdmin(null);
  }, []);

  return (
    <AdminAuthContext.Provider value={{ admin, login, logout, isAuthenticated: !!admin }}>
      {children}
    </AdminAuthContext.Provider>
  );
}

export function useAdminAuth() {
  const ctx = useContext(AdminAuthContext);
  if (!ctx) throw new Error("useAdminAuth must be used within AdminAuthProvider");
  return ctx;
}
