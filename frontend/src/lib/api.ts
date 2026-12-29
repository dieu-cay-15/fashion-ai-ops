"use client";

import { useEffect, useRef, useState } from "react";

export const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";
export const WS_URL = API_BASE.replace(/^http/, "ws") + "/ws/live";

export interface AuthUser {
  id: number;
  staff_code: string;
  full_name: string;
  role: string;
  role_group: "admin" | "qa_sale" | "warehouse";
  permissions: string[];
}

export function getStoredToken(): string {
  if (typeof window === "undefined") return "";
  return window.localStorage.getItem("fashion_ops_token") || "";
}

export function getStoredUser(): AuthUser | null {
  if (typeof window === "undefined") return null;
  const raw = window.localStorage.getItem("fashion_ops_user");
  if (!raw) return null;
  try {
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

export function setAuthSession(token: string, user: AuthUser): void {
  window.localStorage.setItem("fashion_ops_token", token);
  window.localStorage.setItem("fashion_ops_user", JSON.stringify(user));
  window.dispatchEvent(new Event("fashion-auth-changed"));
}

export function clearAuthSession(): void {
  window.localStorage.removeItem("fashion_ops_token");
  window.localStorage.removeItem("fashion_ops_user");
  window.dispatchEvent(new Event("fashion-auth-changed"));
}

export async function apiFetch<T = any>(path: string, init?: RequestInit): Promise<T> {
  const token = getStoredToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...((init?.headers as Record<string, string>) || {}),
  };
  if (token) headers["Authorization"] = `Bearer ${token}`;

  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
    cache: "no-store",
  });
  if (res.status === 401) {
    clearAuthSession();
    if (typeof window !== "undefined" && window.location.pathname !== "/login") {
      window.location.href = "/login";
    }
    throw new Error("Phiên đăng nhập đã hết hạn, vui lòng đăng nhập lại.");
  }
  if (!res.ok) {
    const txt = await res.text();
    throw new Error(txt || `HTTP ${res.status}`);
  }
  return res.json();
}

export async function apiUpload<T = any>(path: string, file: File): Promise<T> {
  const token = getStoredToken();
  const fd = new FormData();
  fd.append("file", file);
  const res = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    body: fd,
  });
  if (!res.ok) {
    throw new Error((await res.text()) || `HTTP ${res.status}`);
  }
  return res.json();
}

export async function downloadWithAuth(path: string, fallbackName: string): Promise<void> {
  const token = getStoredToken();
  const res = await fetch(`${API_BASE}${path}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) throw new Error(`Tải file thất bại (${res.status})`);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = fallbackName;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export function formatVND(amount: number | null | undefined): string {
  const val = Math.round(Number(amount || 0));
  return `${val.toLocaleString("vi-VN")}đ`;
}

export function formatShortVND(amount: number | null | undefined): string {
  const val = Number(amount || 0);
  if (Math.abs(val) >= 1_000_000_000) return `${(val / 1_000_000_000).toFixed(2)} tỷ`;
  if (Math.abs(val) >= 1_000_000) return `${(val / 1_000_000).toFixed(1)} tr`;
  if (Math.abs(val) >= 1_000) return `${Math.round(val / 1_000)}k`;
  return `${Math.round(val)}đ`;
}

export const ORDER_STATUS_META: Record<string, { label: string; color: string }> = {
  draft: { label: "Đơn nháp (Giữ chỗ)", color: "bg-slate-100 text-slate-700" },
  confirmed: { label: "Đã xác nhận", color: "bg-blue-100 text-blue-700" },
  sent_ghtk: { label: "Đã đẩy GHTK", color: "bg-indigo-100 text-indigo-700" },
  delivering: { label: "Đang giao", color: "bg-sky-100 text-sky-700" },
  delivered: { label: "Giao thành công", color: "bg-emerald-100 text-emerald-700" },
  delayed: { label: "Delay / Chưa giao", color: "bg-amber-100 text-amber-800" },
  returning: { label: "Đang hoàn hàng", color: "bg-orange-100 text-orange-800" },
  returned: { label: "Đã hoàn về kho", color: "bg-rose-100 text-rose-700" },
  cancelled: { label: "Đã hủy", color: "bg-zinc-200 text-zinc-600" },
};

export function useLiveSocket(onEvent: (evt: { type: string; data: any; timestamp: string }) => void) {
  const [connected, setConnected] = useState(false);
  const cbRef = useRef(onEvent);
  cbRef.current = onEvent;

  useEffect(() => {
    let ws: WebSocket | null = null;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let alive = true;

    const connect = () => {
      if (!alive) return;
      try {
        ws = new WebSocket(WS_URL);
        ws.onopen = () => setConnected(true);
        ws.onclose = () => {
          setConnected(false);
          if (alive) timer = setTimeout(connect, 3000);
        };
        ws.onmessage = (e) => {
          try {
            const parsed = JSON.parse(e.data);
            cbRef.current(parsed);
          } catch {
            // ignore
          }
        };
      } catch {
        setConnected(false);
      }
    };
    connect();
    return () => {
      alive = false;
      if (timer) clearTimeout(timer);
      if (ws) ws.close();
    };
  }, []);

  return connected;
}
