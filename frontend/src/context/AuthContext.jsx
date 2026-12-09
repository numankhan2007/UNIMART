import { createContext, useContext, useState, useEffect } from 'react';
import api from '../services/api';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [token, setToken] = useState(localStorage.getItem('unimart_token'));
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const clearStoredSession = () => {
      localStorage.removeItem('unimart_token');
      localStorage.removeItem('unimart_refresh_token');
      localStorage.removeItem('unimart_user');
      setUser(null);
      setToken(null);
    };

    if (token) {
      const savedUser = localStorage.getItem('unimart_user');
      if (savedUser) {
        try {
          setUser(JSON.parse(savedUser));
        } catch {
          clearStoredSession();
        }
      } else {
        clearStoredSession();
      }
    } else {
      localStorage.removeItem('unimart_user');
      localStorage.removeItem('unimart_refresh_token');
      setUser(null);
    }
    setLoading(false);
  }, [token]);

  useEffect(() => {
    const clearSession = () => {
      setToken(null);
      setUser(null);
    };
    const handleStorage = (event) => {
      if (event.key === 'unimart_token' && !event.newValue) clearSession();
    };
    window.addEventListener('unimart:user-session-cleared', clearSession);
    window.addEventListener('storage', handleStorage);
    return () => {
      window.removeEventListener('unimart:user-session-cleared', clearSession);
      window.removeEventListener('storage', handleStorage);
    };
  }, []);

  // Helper to clear admin session
  const clearAdminSession = () => {
    localStorage.removeItem('unimart_admin_token');
    localStorage.removeItem('unimart_admin');
    window.dispatchEvent(new Event('unimart:admin-session-cleared'));
  };

  // Login via backend API
  const login = async (identifier, password) => {
    try {
      const { data } = await api.post('/auth/login', {
        studentId: identifier,
        password: password,
      });

      // Clear admin session when user logs in (mutual exclusivity)
      clearAdminSession();

      const authToken = data.token;
      const userData = data.user;
      const refreshToken = data.refresh_token;

      localStorage.setItem('unimart_token', authToken);
      if (refreshToken) {
        localStorage.setItem('unimart_refresh_token', refreshToken);
      } else {
        localStorage.removeItem('unimart_refresh_token');
      }
      localStorage.setItem('unimart_user', JSON.stringify(userData));
      setToken(authToken);
      setUser(userData);
      return userData;
    } catch (err) {
      // Preserve Axios response/status metadata for the calling page.
      throw err;
    }
  };

  // Register via backend API
  const register = async (data) => {
    try {
      const { data: res } = await api.post('/auth/register', {
        register_number: data.studentId,
        username: data.username,
        password: data.password,
        personal_mail_id: data.email,
        phone_number: data.phone || null,
      });

      // Clear admin session when user registers (mutual exclusivity)
      clearAdminSession();

      const authToken = res.token;
      const userData = res.user;
      const refreshToken = res.refresh_token;

      localStorage.setItem('unimart_token', authToken);
      if (refreshToken) {
        localStorage.setItem('unimart_refresh_token', refreshToken);
      } else {
        localStorage.removeItem('unimart_refresh_token');
      }
      localStorage.setItem('unimart_user', JSON.stringify(userData));
      setToken(authToken);
      setUser(userData);
      return userData;
    } catch (err) {
      throw err;
    }
  };

  const logout = () => {
    localStorage.removeItem('unimart_token');
    localStorage.removeItem('unimart_refresh_token');
    localStorage.removeItem('unimart_user');
    setToken(null);
    setUser(null);
  };

  const updateProfile = async (updates) => {
    try {
      const { data } = await api.put('/auth/profile', updates);
      const updatedUser = { ...user, ...data };
      localStorage.setItem('unimart_user', JSON.stringify(updatedUser));
      setUser(updatedUser);
      return updatedUser;
    } catch (err) {
      throw err;
    }
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        token,
        loading,
        isAuthenticated: !!user && !!token,
        login,
        register,
        logout,
        updateProfile,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}

export default AuthContext;
