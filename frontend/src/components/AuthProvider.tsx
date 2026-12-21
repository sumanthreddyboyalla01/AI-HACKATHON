"use client";

import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { apiFetch } from "@/lib/client-api";
import type { DietType, UserProfile } from "@/lib/types";

interface AuthContextValue {
  profile: UserProfile | null;
  loading: boolean;
  sessionExpired: boolean;
  offline: boolean;
  refreshSession: () => Promise<UserProfile | null>;
  login: (email: string, password: string) => Promise<void>;
  signup: (payload: {
    email: string;
    password: string;
    full_name: string;
    diet: DietType;
    allergens: string[];
    city: string;
    budget?: number | null;
  }) => Promise<void>;
  logout: () => Promise<void>;
  setProfile: React.Dispatch<React.SetStateAction<UserProfile | null>>;
  markSessionExpired: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [loading, setLoading] = useState(true);
  const [sessionExpired, setSessionExpired] = useState(false);
  const [offline, setOffline] = useState(false);

  const refreshSession = useCallback(async () => {
    try {
      const data = await apiFetch<{ authenticated: boolean; profile: UserProfile | null }>(
        "/api/auth/session",
      );
      if (data.authenticated && data.profile) {
        setProfile(data.profile);
        setSessionExpired(false);
        return data.profile;
      }
      setProfile(null);
      return null;
    } catch {
      setProfile(null);
      return null;
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshSession();
    const onOnline = () => setOffline(false);
    const onOffline = () => setOffline(true);
    setOffline(typeof navigator !== "undefined" && !navigator.onLine);
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);
    return () => {
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
    };
  }, [refreshSession]);

  const login = useCallback(
    async (email: string, password: string) => {
      await apiFetch<{ authenticated: boolean }>("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      setSessionExpired(false);
      await refreshSession();
    },
    [refreshSession],
  );

  const signup = useCallback(
    async (payload: {
      email: string;
      password: string;
      full_name: string;
      diet: DietType;
      allergens: string[];
      city: string;
      budget?: number | null;
    }) => {
      await apiFetch<{ authenticated: boolean }>("/api/auth/signup", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      setSessionExpired(false);
      await refreshSession();
    },
    [refreshSession],
  );

  const logout = useCallback(async () => {
    try {
      await apiFetch("/api/auth/logout", { method: "POST" });
    } finally {
      setProfile(null);
      setSessionExpired(false);
    }
  }, []);

  const markSessionExpired = useCallback(() => {
    setProfile(null);
    setSessionExpired(true);
  }, []);

  return (
    <AuthContext.Provider
      value={{
        profile,
        loading,
        sessionExpired,
        offline,
        refreshSession,
        login,
        signup,
        logout,
        setProfile,
        markSessionExpired,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
