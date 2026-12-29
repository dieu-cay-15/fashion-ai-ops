"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Activity,
  BarChart3,
  Boxes,
  LogOut,
  MessageSquareText,
  Settings,
  Shield,
  Sparkles,
  Users,
  Wifi,
  WifiOff,
} from "lucide-react";
import { useEffect, useState } from "react";
import { AuthUser, clearAuthSession, getStoredUser, useLiveSocket } from "@/lib/api";

const ALL_NAV_ITEMS = [
  { href: "/inbox", label: "Hội thoại Đa Kênh", sub: "FB Pages · Zalo · Round-Robin", icon: MessageSquareText, roles: ["admin", "qa_reviewer", "sale"] },
  { href: "/inventory", label: "Kho Vận & Sàn", sub: "Safety Stock · GHTK · Bot #2", icon: Boxes, roles: ["admin", "warehouse", "qa_reviewer", "sale"] },
  { href: "/analytics", label: "Tổng Hợp Đa Kênh", sub: "P&L · Phí Sàn · BI Bot #3", icon: BarChart3, roles: ["admin"] },
  { href: "/payroll", label: "Chấm Công & Lương", sub: "QA AI · Admin Audit", icon: Users, roles: ["admin", "qa_reviewer", "sale", "warehouse"] },
  { href: "/monitoring", label: "Giám Sát & Telegram", sub: "DLQ · Token Budget · Audit", icon: Activity, roles: ["admin"] },
  { href: "/settings", label: "Cấu Hình & Nhân Sự", sub: "Đa Kênh · Staff CRUD · Bot", icon: Settings, roles: ["admin"] },
];

const ROLE_LABELS: Record<string, string> = {
  admin: "Chủ shop (Admin)",
  qa_reviewer: "QA / Sale",
  sale: "Sale",
  warehouse: "Kho vận GHTK",
};

export default function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const [user, setUser] = useState<AuthUser | null>(null);
  const [ready, setReady] = useState(false);
  const [lastEvent, setLastEvent] = useState<string>("");

  const connected = useLiveSocket((evt) => {
    setLastEvent(evt.type);
    window.dispatchEvent(new CustomEvent("fashion-live-event", { detail: evt }));
  });

  useEffect(() => {
    const syncAuth = () => {
      const u = getStoredUser();
      setUser(u);
      setReady(true);
      if (!u && pathname !== "/login") {
        router.replace("/login");
      }
    };
    syncAuth();
    window.addEventListener("fashion-auth-changed", syncAuth);
    return () => window.removeEventListener("fashion-auth-changed", syncAuth);
  }, [pathname, router]);

  if (pathname === "/login") {
    return <>{children}</>;
  }

  if (!ready || !user) {
    return (
      <div className="flex h-screen w-screen items-center justify-center bg-slate-100 text-sm text-slate-500">
        Đang kiểm tra phiên đăng nhập...
      </div>
    );
  }

  const visibleNav = ALL_NAV_ITEMS.filter((item) => item.roles.includes(user.role));

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-slate-100">
      <aside className="flex w-60 shrink-0 flex-col bg-slate-900 text-slate-200 shadow-xl">
        <div className="flex items-center gap-2.5 border-b border-slate-800 px-4 py-4">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-blue-500 to-indigo-600 text-white shadow">
            <Sparkles className="h-5 w-5" />
          </div>
          <div>
            <div className="text-sm font-bold tracking-tight text-white">Fashion AI-Ops</div>
            <div className="text-[11px] text-slate-400">v3 · Omnichannel · Scale</div>
          </div>
        </div>

        <nav className="flex-1 space-y-1 p-2.5">
          {visibleNav.map((item) => {
            const Icon = item.icon;
            const active = pathname === item.href || (item.href === "/inbox" && pathname === "/");
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`flex items-center gap-3 rounded-xl px-3 py-2.5 transition-all ${
                  active
                    ? "bg-blue-600 text-white shadow-md shadow-blue-900/40"
                    : "text-slate-300 hover:bg-slate-800 hover:text-white"
                }`}
              >
                <Icon className="h-4.5 w-4.5 shrink-0" />
                <div className="min-w-0">
                  <div className="truncate text-sm font-semibold">{item.label}</div>
                  <div className={`truncate text-[11px] ${active ? "text-blue-100" : "text-slate-400"}`}>
                    {item.sub}
                  </div>
                </div>
              </Link>
            );
          })}
        </nav>

        {/* User RBAC badge & Logout */}
        <div className="border-t border-slate-800 p-3 space-y-2 text-xs">
          <div className="rounded-xl bg-slate-800/90 p-2.5">
            <div className="flex items-center justify-between gap-1">
              <span className="truncate font-bold text-white">{user.full_name}</span>
              <button
                onClick={() => {
                  clearAuthSession();
                  router.replace("/login");
                }}
                title="Đăng xuất / Đổi tài khoản"
                className="rounded-md p-1 text-slate-400 hover:bg-slate-700 hover:text-rose-400"
              >
                <LogOut className="h-3.5 w-3.5" />
              </button>
            </div>
            <div className="mt-1 inline-flex items-center gap-1 rounded bg-blue-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-blue-300">
              <Shield className="h-3 w-3" /> {ROLE_LABELS[user.role] || user.role}
            </div>
          </div>

          <div className="flex items-center justify-between rounded-lg bg-slate-800/80 px-3 py-2">
            <div className="flex items-center gap-2">
              {connected ? (
                <>
                  <span className="relative flex h-2.5 w-2.5">
                    <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-75" />
                    <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-emerald-500" />
                  </span>
                  <Wifi className="h-3.5 w-3.5 text-emerald-400" />
                  <span className="font-medium text-emerald-300">Real-time Live</span>
                </>
              ) : (
                <>
                  <WifiOff className="h-3.5 w-3.5 text-amber-400" />
                  <span className="text-amber-300">Kết nối WS...</span>
                </>
              )}
            </div>
            <span className="rounded bg-indigo-500/25 px-1.5 py-0.5 text-[10px] font-semibold text-indigo-300">
              SCALE v3
            </span>
          </div>
          {lastEvent && (
            <div className="truncate px-1 text-[10px] text-slate-400">
              Sự kiện: <span className="text-slate-300">{lastEvent}</span>
            </div>
          )}
        </div>
      </aside>

      <main className="flex-1 overflow-hidden">{children}</main>
    </div>
  );
}
