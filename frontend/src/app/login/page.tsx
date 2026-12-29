"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { KeyRound, Lock, ShieldCheck, Sparkles, User } from "lucide-react";
import { API_BASE, setAuthSession } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [staffCode, setStaffCode] = useState("admin");
  const [password, setPassword] = useState("admin123");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [demoAccounts, setDemoAccounts] = useState<any[]>([]);

  useEffect(() => {
    fetch(`${API_BASE}/api/auth/demo-accounts`)
      .then((r) => r.json())
      .then(setDemoAccounts)
      .catch(() => {});
  }, []);

  const doLogin = async (codeOverride?: string, pwOverride?: string) => {
    setError("");
    setLoading(true);
    try {
      const res = await fetch(`${API_BASE}/api/auth/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          staff_code: (codeOverride ?? staffCode).trim(),
          password: pwOverride ?? password,
        }),
      });
      if (!res.ok) {
        const d = await res.json().catch(() => ({}));
        throw new Error(d.detail || "Sai tài khoản hoặc mật khẩu");
      }
      const data = await res.json();
      setAuthSession(data.access_token, data.user);
      if (data.user.role === "warehouse") {
        router.replace("/inventory");
      } else {
        router.replace("/inbox");
      }
    } catch (e: any) {
      setError(e.message || "Đăng nhập thất bại");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex min-h-screen w-screen items-center justify-center bg-gradient-to-br from-slate-900 via-slate-800 to-indigo-950 p-4">
      <div className="grid w-full max-w-4xl grid-cols-1 overflow-hidden rounded-3xl bg-white shadow-2xl md:grid-cols-2">
        {/* Left Brand & Pilot v2 Roles Showcase */}
        <div className="flex flex-col justify-between bg-slate-900 p-8 text-white">
          <div>
            <div className="inline-flex items-center gap-2 rounded-full bg-blue-500/20 px-3 py-1 text-xs font-semibold text-blue-300">
              <Sparkles className="h-3.5 w-3.5" /> Fashion AI-Ops · Pilot v2
            </div>
            <h1 className="mt-4 text-2xl font-extrabold leading-tight">
              Hệ thống Chatbot LLM Bán Quần Áo FB, Pancake UI & Kho Vận GHTK
            </h1>
            <p className="mt-2 text-xs leading-relaxed text-slate-400">
              Phân quyền bảo mật 3 vai trò (JWT RBAC): tách biệt hoàn toàn Giá vốn, Lợi nhuận ròng P&L, BI Copilot #3 và Bảng lương theo từng vị trí công việc.
            </p>
          </div>

          <div className="mt-6 space-y-2.5">
            <div className="text-[11px] font-bold uppercase tracking-wider text-slate-400">
              Đăng nhập nhanh theo 3 nhóm quyền (Pilot Demo)
            </div>
            {demoAccounts.map((acc) => (
              <button
                key={acc.staff_code}
                onClick={() => {
                  setStaffCode(acc.staff_code);
                  setPassword(acc.password_hint);
                  doLogin(acc.staff_code, acc.password_hint);
                }}
                className="w-full rounded-xl border border-slate-700 bg-slate-800/80 p-3 text-left transition hover:border-blue-500 hover:bg-slate-800"
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-bold text-white">{acc.role_label}</span>
                  <span className="rounded bg-blue-600/30 px-2 py-0.5 font-mono text-[10px] text-blue-300">
                    {acc.staff_code} / {acc.password_hint}
                  </span>
                </div>
                <p className="mt-1 text-[11px] text-slate-400">{acc.scope}</p>
              </button>
            ))}
          </div>
        </div>

        {/* Right Login Form */}
        <div className="flex flex-col justify-center p-8">
          <div className="flex items-center gap-2 text-blue-700">
            <ShieldCheck className="h-6 w-6" />
            <h2 className="text-xl font-bold text-slate-900">Đăng nhập hệ thống</h2>
          </div>
          <p className="mt-1 text-xs text-slate-500">
            Nhập mã nhân viên và mật khẩu được chủ shop cấp để truy cập không gian làm việc.
          </p>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              doLogin();
            }}
            className="mt-6 space-y-4"
          >
            <div>
              <label className="block text-xs font-semibold text-slate-700">Mã nhân viên / Tài khoản</label>
              <div className="relative mt-1">
                <User className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                <input
                  value={staffCode}
                  onChange={(e) => setStaffCode(e.target.value)}
                  placeholder="vd: admin, gia, hang"
                  className="w-full rounded-xl border border-slate-300 py-2 pl-9 pr-3 text-sm focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-500/30"
                />
              </div>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700">Mật khẩu</label>
              <div className="relative mt-1">
                <Lock className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                <input
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="••••••••"
                  className="w-full rounded-xl border border-slate-300 py-2 pl-9 pr-3 text-sm focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-500/30"
                />
              </div>
            </div>

            {error && (
              <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-semibold text-rose-700">
                {error}
              </div>
            )}

            <button
              type="submit"
              disabled={loading}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-blue-600 py-2.5 text-sm font-bold text-white shadow-md hover:bg-blue-700 disabled:opacity-50"
            >
              <KeyRound className="h-4 w-4" />
              {loading ? "Đang xác thực..." : "Đăng nhập vào Fashion AI-Ops"}
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}
