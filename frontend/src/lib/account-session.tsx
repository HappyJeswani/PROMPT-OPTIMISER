"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import {
  onAuthStateChanged,
  signOut,
  type User as FirebaseUser,
} from "@firebase/auth";
import { getFirebaseAuth } from "./firebase";

export type AccountAPIKey = {
  id: number;
  label: string | null;
  is_active: boolean;
  created_at: string;
};

export type Account = {
  id: number;
  email: string;
  max_active_keys: number;
  api_keys: AccountAPIKey[];
};

export const API_BASE =
  process.env.NEXT_PUBLIC_GATEWAY_API_URL?.replace(/\/$/, "") ??
  "http://127.0.0.1:8000";

type AccountSession = {
  user: FirebaseUser | null;
  account: Account | null;
  loading: boolean;
  firebaseConfigured: boolean;
  accountError: string;
  refreshAccount: () => Promise<Account>;
  signOutAccount: () => Promise<void>;
};

const AccountSessionContext = createContext<AccountSession | null>(null);

export function AccountSessionProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<FirebaseUser | null>(null);
  const [account, setAccount] = useState<Account | null>(null);
  const [loading, setLoading] = useState(true);
  const [firebaseConfigured, setFirebaseConfigured] = useState(false);
  const [accountError, setAccountError] = useState("");

  const loadAccount = useCallback(async (currentUser: FirebaseUser) => {
    const token = await currentUser.getIdToken();
    const response = await fetch(`${API_BASE}/account`, {
      headers: { Authorization: `Bearer ${token}` },
      cache: "no-store",
    });
    const payload = await response.json();
    if (!response.ok) {
      throw new Error(
        typeof payload.detail === "string"
          ? payload.detail
          : `Account request failed (${response.status})`,
      );
    }
    return payload as Account;
  }, []);

  const refreshAccount = useCallback(async () => {
    if (!user) throw new Error("Sign in before loading your account.");
    const nextAccount = await loadAccount(user);
    setAccount(nextAccount);
    setAccountError("");
    return nextAccount;
  }, [loadAccount, user]);

  useEffect(() => {
    let active = true;
    let activeUserId: string | null = null;
    let unsubscribe = () => {};
    void Promise.resolve().then(() => {
      if (!active) return;
      try {
        unsubscribe = onAuthStateChanged(getFirebaseAuth(), (nextUser) => {
          if (!active) return;
          activeUserId = nextUser?.uid ?? null;
          setFirebaseConfigured(true);
          setUser(nextUser);
          setAccount(null);
          setAccountError("");
          setLoading(false);
          if (nextUser) {
            void loadAccount(nextUser)
              .then((nextAccount) => {
                if (active && activeUserId === nextUser.uid) setAccount(nextAccount);
              })
              .catch((caught: unknown) => {
                if (active && activeUserId === nextUser.uid) {
                  setAccountError(
                    caught instanceof Error
                      ? caught.message
                      : "Unable to load your account.",
                  );
                }
              });
          }
        });
      } catch (caught) {
        setFirebaseConfigured(false);
        setAccountError(
          caught instanceof Error
            ? caught.message
            : "Firebase sign-in is not configured.",
        );
        setLoading(false);
      }
    });
    return () => {
      active = false;
      unsubscribe();
    };
  }, [loadAccount]);

  const signOutAccount = useCallback(async () => {
    await signOut(getFirebaseAuth());
  }, []);

  const value = useMemo(
    () => ({
      user,
      account,
      loading,
      firebaseConfigured,
      accountError,
      refreshAccount,
      signOutAccount,
    }),
    [
      user,
      account,
      loading,
      firebaseConfigured,
      accountError,
      refreshAccount,
      signOutAccount,
    ],
  );

  return (
    <AccountSessionContext.Provider value={value}>
      {children}
    </AccountSessionContext.Provider>
  );
}

export function useAccountSession() {
  const session = useContext(AccountSessionContext);
  if (!session) {
    throw new Error("useAccountSession must be used within AccountSessionProvider.");
  }
  return session;
}
