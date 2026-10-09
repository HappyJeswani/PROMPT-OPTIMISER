"use client";

import { useCallback, useEffect, useState } from "react";
import { API_BASE, useAccountSession } from "./account-session";

export async function ownerFetch<T>(
  getToken: () => Promise<string>,
  path: string,
  body?: unknown,
): Promise<T> {
  const token = await getToken();
  const response = await fetch(`${API_BASE}/owner${path}`, {
    method: body === undefined ? "GET" : "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: "no-store",
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = payload?.detail;
    throw new Error(
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
          ? detail.map((item: { msg?: string }) => item.msg).join("; ")
          : `Request failed (${response.status})`,
    );
  }
  return payload as T;
}

export function useOwnerApi() {
  const { user } = useAccountSession();
  const call = useCallback(
    <T,>(path: string, body?: unknown) => {
      if (!user) return Promise.reject(new Error("Sign in first."));
      return ownerFetch<T>(() => user.getIdToken(), path, body);
    },
    [user],
  );
  return call;
}

export function useOwnerQuery<T>(path: string) {
  const call = useOwnerApi();
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const [settled, setSettled] = useState("");
  const [tick, setTick] = useState(0);
  const requestKey = `${path}#${tick}`;

  useEffect(() => {
    let active = true;
    call<T>(path)
      .then((result) => {
        if (active) {
          setData(result);
          setError("");
        }
      })
      .catch((caught: unknown) => {
        if (active) setError(caught instanceof Error ? caught.message : "Request failed.");
      })
      .finally(() => {
        if (active) setSettled(requestKey);
      });
    return () => {
      active = false;
    };
  }, [call, path, requestKey]);

  const reload = useCallback(() => setTick((value) => value + 1), []);
  return { data, error, loading: settled !== requestKey, reload };
}

export function formatDate(value: string | null | undefined) {
  return value ? new Date(value).toLocaleString() : "—";
}

export function usd(value: string | null | undefined) {
  const number = Number(value ?? 0);
  return `$${number.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 4 })}`;
}
