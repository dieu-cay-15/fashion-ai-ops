"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertOctagon,
  BellRing,
  CheckCircle2,
  Cpu,
  FileClock,
  Lock,
  RefreshCw,
  RotateCcw,
  Send,
  ShieldAlert,
} from "lucide-react";
import { apiFetch, AuthUser, getStoredUser } from "@/lib/api";

export default function MonitoringPage() {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [authLoaded, setAuthLoaded] = useState(false);
  const isAdmin = user?.role === "admin";

  useEffect(() => {
    setUser(getStoredUser());
    setAuthLoaded(true);
  }, []);

  const [overview, setOverview] = useState<any>(null);
  const [auditLogs, setAuditLogs] = useState<any[]>([]);
  const [auditFilter, setAuditFilter] = useState("all");
  const [toast, setToast] = useState("");
  const [busy, setBusy] = useState(false);

  const notify = (m: string) => {
    setToast(m);
    setTimeout(() => setToast(""), 4200);
  };

  const loadAll = useCallback(async () => {
    if (!isAdmin) return;
    const [ov, logs] = await Promise.all([
      apiFetch("/api/monitoring/overview"),
      apiFetch<any[]>(`/api/monitoring/audit-logs?action=${encodeURIComponent(auditFilter)}&limit=80`),
    ]);
    setOverview(ov);
    setAuditLogs(logs);
  }, [isAdmin, auditFilter]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  useEffect(() => {
    const h = () => loadAll();
    window.addEventListener("fashion-live-event", h);
    return () => window.removeEventListener("fashion-live-event", h);
  }, [loadAll]);

  if (!authLoaded) return <div className="p-6 text-sm text-slate-500">Đang tải trung tâm giám sát...</div>;

  if (!isAdmin) {
    return (
      <div className="flex h-full flex-col items-center justify-center p-8 text-center">
        <Lock className="h-12 w-12 text-rose-500" />
        <h1 className="mt-3 text-lg font-bold text-slate-900">Chỉ Chủ shop (Admin) mới được xem Trung tâm Giám sát & Audit Log</h1>
      </div>
    );
  }

  const handleRetryDLQ = async (eventId: number) => {
    setBusy(true);
    try {
      const res = await apiFetch<any>(`/api/monitoring/dlq/${eventId}/retry`, { method: "POST" });
      notify(`✓ Đã Retry thành công event ${res.event_uid} (lần #${res.retry_count}) & ghi Audit Log!`);
      await loadAll();
    } finally {
      setBusy(false);
    }
  };

  const handleSimulateDLQ = async () => {
    setBusy(true);
    try {
      const res = await apiFetch<any>("/api/monitoring/dlq/simulate-failure", { method: "POST" });
      notify(`⚠ Đã giả lập lỗi Webhook ${res.event_uid} → đẩy vào DLQ & bắn cảnh báo Telegram!`);
      await loadAll();
    } finally {
      setBusy(false);
    }
  };

  const handleSendDailyTelegram = async () => {
    setBusy(true);
    try {
      const res = await apiFetch<any>("/api/monitoring/telegram/send-daily-pnl?month=all", { method: "POST" });
      notify(`📊 Đã gửi Báo cáo P&L 21:00 qua Telegram Hub (${res.delivery_mode})!`);
      await loadAll();
    } finally {
      setBusy(false);
    }
  };

  const budget = overview?.openai_budget || {};
  const pct = Math.min(100, Number(budget.usage_pct || 0));
  const whSummary = overview?.webhook_summary || {};

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-white px-5 py-3 shadow-sm">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-base font-bold text-slate-900">Trung Tâm Giám Sát v3: Telegram Alerts, DLQ, OpenAI Budget & Audit Log</h1>
            <span className="rounded-full bg-indigo-100 px-2 py-0.5 text-[10px] font-bold text-indigo-700">
              {overview?.worker_mode === "redis_async_worker" ? "Redis Async Worker" : "Async Queue Ready"}
            </span>
          </div>
          <p className="text-xs text-slate-500">
            Kiểm soát chi phí OpenAI theo ngày · Chống mất tin nhắn qua Dead-Letter Queue (Retry 1-click) · Cảnh báo Telegram tức thời & 21:00
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {toast && <div className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white shadow">{toast}</div>}
          <button
            disabled={busy}
            onClick={handleSendDailyTelegram}
            className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-bold text-white shadow hover:bg-sky-700 disabled:opacity-50"
          >
            <Send className="h-3.5 w-3.5" /> Gửi Báo Cáo 21:00 Telegram
          </button>
          <button
            disabled={busy}
            onClick={handleSimulateDLQ}
            className="inline-flex items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs font-bold text-rose-700 hover:bg-rose-100 disabled:opacity-50"
          >
            <AlertOctagon className="h-3.5 w-3.5" /> Giả lập Lỗi Webhook (DLQ)
          </button>
          <button
            onClick={loadAll}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Làm mới
          </button>
        </div>
      </header>

      <div className="flex-1 overflow-y-auto p-5 space-y-5">
        {/* Top Row: OpenAI Token Budget Guardrail + Queue Summary */}
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <div className="lg:col-span-2 rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
                <Cpu className="h-4 w-4 text-indigo-600" /> Hạn Mức Chi Phí OpenAI Trong Ngày (Token Budget Guardrail)
              </div>
              <span
                className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold ${
                  budget.budget_exceeded
                    ? "bg-rose-100 text-rose-700"
                    : budget.warning_80_reached
                    ? "bg-amber-100 text-amber-800"
                    : "bg-emerald-100 text-emerald-700"
                }`}
              >
                {budget.budget_exceeded
                  ? "🚨 Vượt trần 100% — Tự hạ Co-pilot"
                  : budget.warning_80_reached
                  ? "⚠️ Cảnh báo >= 80%"
                  : "✓ An toàn (< 80%)"}
              </span>
            </div>

            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 text-xs">
              <div className="rounded-lg bg-slate-50 p-2.5 border border-slate-200">
                <div className="text-slate-500">Đã tiêu hôm nay</div>
                <div className="mt-0.5 text-base font-bold text-indigo-700">${Number(budget.used_usd || 0).toFixed(4)}</div>
              </div>
              <div className="rounded-lg bg-slate-50 p-2.5 border border-slate-200">
                <div className="text-slate-500">Trần ngân sách/ngày</div>
                <div className="mt-0.5 text-base font-bold text-slate-900">${Number(budget.daily_budget_usd || 5).toFixed(2)}</div>
              </div>
              <div className="rounded-lg bg-slate-50 p-2.5 border border-slate-200">
                <div className="text-slate-500">Tổng Token</div>
                <div className="mt-0.5 text-base font-bold text-slate-900">{(budget.total_tokens || 0).toLocaleString("vi-VN")}</div>
              </div>
              <div className="rounded-lg bg-slate-50 p-2.5 border border-slate-200">
                <div className="text-slate-500">Số lượt gọi AI</div>
                <div className="mt-0.5 text-base font-bold text-slate-900">{budget.calls_count || 0} lượt</div>
              </div>
            </div>

            <div>
              <div className="flex justify-between text-[11px] font-semibold text-slate-600 mb-1">
                <span>Tiến độ sử dụng hạn mức ngày ({budget.date || "Hôm nay"})</span>
                <span>{pct.toFixed(1)}%</span>
              </div>
              <div className="h-3 w-full overflow-hidden rounded-full bg-slate-100 border border-slate-200">
                <div
                  className={`h-full transition-all ${
                    pct >= 100 ? "bg-rose-600" : pct >= 80 ? "bg-amber-500" : "bg-emerald-500"
                  }`}
                  style={{ width: `${Math.max(2, pct)}%` }}
                />
              </div>
              <p className="mt-1.5 text-[11px] text-slate-500">
                Khi chạm 80% hệ thống gửi cảnh báo Telegram; chạm 100% tự động hạ Chatbot về Co-pilot để chống vượt ngân sách.
              </p>
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm flex flex-col justify-between space-y-3">
            <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
              <Activity className="h-4 w-4 text-emerald-600" /> Sức Khỏe Webhook & DLQ
            </div>
            <div className="grid grid-cols-2 gap-2.5 text-xs">
              <div className="rounded-lg bg-emerald-50 border border-emerald-200 p-3">
                <div className="text-emerald-700 font-medium">Đã xử lý OK</div>
                <div className="mt-1 text-2xl font-bold text-emerald-700">{whSummary.processed_count ?? 0}</div>
              </div>
              <div className="rounded-lg bg-rose-50 border border-rose-200 p-3">
                <div className="text-rose-700 font-medium">Lỗi chờ Retry (DLQ)</div>
                <div className="mt-1 text-2xl font-bold text-rose-700">{whSummary.failed_dlq_count ?? 0}</div>
              </div>
            </div>
            <div className="rounded-lg bg-slate-50 border border-slate-200 p-2.5 text-[11px] text-slate-600">
              Mọi webhook từ <b>Facebook, Zalo OA, Shopee, TikTok</b> đều lưu khóa duy nhất <code>event_uid</code> để chống trùng đơn (Idempotency).
            </div>
          </div>
        </div>

        {/* Middle Row: Dead-Letter Queue + Telegram Alert Hub */}
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
                <ShieldAlert className="h-4 w-4 text-rose-600" /> Hàng Đợi Webhook & Dead-Letter Queue ({overview?.webhook_events?.length || 0})
              </div>
            </div>
            <div className="max-h-80 overflow-y-auto">
              <table className="w-full text-left text-xs">
                <thead className="sticky top-0 bg-slate-100 text-slate-700">
                  <tr>
                    <th className="px-2.5 py-2">Event UID / Nguồn</th>
                    <th className="px-2.5 py-2">Trạng thái</th>
                    <th className="px-2.5 py-2">Chi tiết lỗi</th>
                    <th className="px-2.5 py-2 text-right">Thao tác</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {(overview?.webhook_events || []).map((ev: any) => (
                    <tr key={ev.id} className="hover:bg-slate-50">
                      <td className="px-2.5 py-2">
                        <div className="font-mono font-bold text-slate-900">{ev.event_uid}</div>
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-slate-600">
                          {ev.source}
                        </span>
                      </td>
                      <td className="px-2.5 py-2">
                        {ev.status === "failed_dlq" ? (
                          <span className="inline-flex items-center gap-1 rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-bold text-rose-700">
                            DLQ (lần #{ev.retry_count})
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-700">
                            <CheckCircle2 className="h-3 w-3" /> {ev.status}
                          </span>
                        )}
                      </td>
                      <td className="px-2.5 py-2 max-w-[200px] text-[11px] text-slate-600">
                        {ev.last_error || "—"}
                      </td>
                      <td className="px-2.5 py-2 text-right">
                        {ev.status === "failed_dlq" ? (
                          <button
                            disabled={busy}
                            onClick={() => handleRetryDLQ(ev.id)}
                            className="inline-flex items-center gap-1 rounded-lg bg-rose-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-rose-700"
                          >
                            <RotateCcw className="h-3 w-3" /> Retry
                          </button>
                        ) : (
                          <span className="text-[10px] text-slate-400">OK</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-3">
            <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
              <BellRing className="h-4 w-4 text-sky-600" /> Nhật Ký Cảnh Báo Telegram & Báo Cáo 21:00 ({overview?.telegram_alerts?.length || 0})
            </div>
            <div className="max-h-80 overflow-y-auto space-y-2">
              {(overview?.telegram_alerts || []).map((a: any) => (
                <div
                  key={a.id}
                  className={`rounded-xl border p-3 text-xs ${
                    a.severity === "critical"
                      ? "border-rose-200 bg-rose-50/70"
                      : a.severity === "warning"
                      ? "border-amber-200 bg-amber-50/70"
                      : "border-sky-200 bg-sky-50/70"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-bold text-slate-900">{a.title}</span>
                    <span className="shrink-0 rounded bg-white px-1.5 py-0.5 text-[10px] font-semibold text-slate-600 border border-slate-200">
                      {a.alert_type} · {a.delivery_mode}
                    </span>
                  </div>
                  <p className="mt-1 whitespace-pre-line text-slate-700">{a.message}</p>
                </div>
              ))}
            </div>
          </div>
        </div>

        {/* Bottom Row: System Audit Log */}
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
              <FileClock className="h-4 w-4 text-slate-700" /> Nhật Ký Audit Log Toàn Hệ Thống ({auditLogs.length})
            </div>
            <select
              value={auditFilter}
              onChange={(e) => setAuditFilter(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold"
            >
              <option value="all">Tất cả hành động</option>
              <option value="stock_adjust">Nhập/Xuất kho (stock_adjust)</option>
              <option value="channel_sync">Đồng bộ tồn sàn (channel_sync)</option>
              <option value="dlq_retry">Retry DLQ (dlq_retry)</option>
              <option value="settings_update">Sửa cấu hình (settings_update)</option>
              <option value="staff_create">Tạo nhân viên (staff_create)</option>
              <option value="staff_update">Sửa nhân viên (staff_update)</option>
              <option value="qa_audit">Admin Audit QA (qa_audit)</option>
              <option value="order_cancel">Hủy đơn hàng (order_cancel)</option>
              <option value="telegram_report_sent">Gửi báo cáo Telegram</option>
            </select>
          </div>

          <div className="max-h-72 overflow-y-auto">
            <table className="w-full text-left text-xs">
              <thead className="sticky top-0 bg-slate-100 text-slate-700">
                <tr>
                  <th className="px-3 py-2">Thời gian</th>
                  <th className="px-3 py-2">Người thao tác</th>
                  <th className="px-3 py-2">Hành động</th>
                  <th className="px-3 py-2">Đối tượng</th>
                  <th className="px-3 py-2">Chi tiết thay đổi</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {auditLogs.map((l) => (
                  <tr key={l.id} className="hover:bg-slate-50">
                    <td className="px-3 py-2 font-mono text-[11px] text-slate-500">
                      {String(l.created_at).replace("T", " ").slice(0, 19)}
                    </td>
                    <td className="px-3 py-2 font-bold text-slate-900">{l.actor_code}</td>
                    <td className="px-3 py-2">
                      <span className="rounded bg-indigo-50 px-2 py-0.5 font-mono text-[11px] font-semibold text-indigo-700">
                        {l.action}
                      </span>
                    </td>
                    <td className="px-3 py-2 text-slate-700">
                      {l.entity_type} #{l.entity_id}
                    </td>
                    <td className="px-3 py-2 font-mono text-[11px] text-slate-600">
                      {JSON.stringify(l.details)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
}
