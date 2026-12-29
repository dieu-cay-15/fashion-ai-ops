"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CalendarDays,
  CheckCircle2,
  Download,
  Scale,
  ShieldCheck,
  Sparkles,
  Wallet,
} from "lucide-react";
import { apiFetch, downloadWithAuth, formatVND, getStoredUser } from "@/lib/api";

const SLOTS = ["06:00-07:00", "07:00-08:00", "08:00-09:00", "09:00-10:00", "10:00-11:00", "14:00-15:00", "15:00-16:00"];

export default function PayrollPage() {
  const user = getStoredUser();
  const isAdmin = user?.role === "admin";
  const canQA = user?.role === "admin" || user?.role === "qa_reviewer" || user?.role === "sale";

  const [tab, setTab] = useState<"payroll" | "qa_queue" | "audit" | "shifts">("payroll");
  const [month, setMonth] = useState("");
  const [data, setData] = useState<any>(null);
  const [selectedStaffId, setSelectedStaffId] = useState<number>(user?.id || 2);
  const [shiftDate, setShiftDate] = useState(new Date().toISOString().slice(0, 10));
  const [dayType, setDayType] = useState<"normal" | "weekend" | "holiday_tet">("normal");
  const [toast, setToast] = useState("");

  const notify = (m: string) => {
    setToast(m);
    setTimeout(() => setToast(""), 4000);
  };

  const loadData = useCallback(async () => {
    const q = month ? `?month=${encodeURIComponent(month)}` : "";
    const res = await apiFetch(`/api/payroll/dashboard${q}`);
    setData(res);
    if (!month && res.selected_month) setMonth(res.selected_month);
  }, [month]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  useEffect(() => {
    const handler = () => loadData();
    window.addEventListener("fashion-live-event", handler);
    return () => window.removeEventListener("fashion-live-event", handler);
  }, [loadData]);

  const handleToggleSlot = async (slot: string) => {
    const res = await apiFetch<any>("/api/payroll/shifts/toggle", {
      method: "POST",
      body: JSON.stringify({
        staff_id: isAdmin ? selectedStaffId : undefined,
        work_date: shiftDate,
        slot_label: slot,
        hours: dayType === "holiday_tet" ? 5.0 : 1.0,
        day_type: dayType,
        note: dayType === "holiday_tet" ? "Làm Tết (hệ số x3)" : "Chấm công ca trực QA AI",
      }),
    });
    notify(res.action === "added" ? `Đã chấm công khung ${slot} (${shiftDate})` : `Đã bỏ chấm công khung ${slot}`);
    await loadData();
  };

  const handleReviewFromQueue = async (msgId: number, verdict: "accurate" | "critical_error") => {
    await apiFetch("/api/payroll/qa-review", {
      method: "POST",
      body: JSON.stringify({
        message_id: msgId,
        reviewer_staff_id: isAdmin ? selectedStaffId : undefined,
        verdict,
        error_category: verdict === "critical_error" ? "hallucination" : "none",
        notes: "Chấm từ hàng đợi AI QA Hub",
      }),
    });
    notify(verdict === "accurate" ? "✓ Xác nhận AI chính xác (+500đ QA)" : "⚠ Ghi nhận lỗi AI nghiêm trọng (+2.000đ QA)");
    await loadData();
  };

  const handleAdminAudit = async (reviewId: number, auditStatus: "passed" | "missed_error") => {
    const res = await apiFetch<any>("/api/payroll/qa-audit", {
      method: "POST",
      body: JSON.stringify({
        review_id: reviewId,
        audit_status: auditStatus,
        audit_note: auditStatus === "passed" ? "Admin Audit xác nhận đạt" : "Admin Audit phát hiện QA bấm ẩu bỏ sót lỗi",
      }),
    });
    notify(
      auditStatus === "passed"
        ? "✓ Admin Audit: Đạt chuẩn (0đ trừ thưởng)"
        : `⚠ Admin Audit: Bỏ sót lỗi → Trừ thưởng -${formatVND(res.audit_penalty_vnd)} vào bảng lương QA!`
    );
    await loadData();
  };

  const handleExportCSV = async () => {
    await downloadWithAuth(`/api/payroll/export-csv${month ? `?month=${month}` : ""}`, `bang_luong_qa_${month || "latest"}.csv`);
    notify("📥 Đã tải xuống Bảng Lương QA (.csv chuẩn UTF-8 Excel)!");
  };

  const summary = data?.summary || {};
  const cfg = data?.config || {};

  const checkedSlots = new Set(
    (data?.shift_logs || [])
      .filter((s: any) => s.staff_id === (isAdmin ? selectedStaffId : user?.id) && s.work_date === shiftDate)
      .map((s: any) => s.slot_label)
  );

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-white px-5 py-3 shadow-sm">
        <div>
          <h1 className="text-base font-bold text-slate-900">
            {isAdmin ? "Chấm Công, Rà Soát AI, Admin Audit & Bảng Lương Toàn Shop" : "Chấm Công & Bảng Lương Cá Nhân"}
          </h1>
          <p className="text-xs text-slate-500">
            Lương giờ theo ca (1h/slot + Lễ/Tết) + Thưởng QA AI − Trừ thưởng Admin Audit nếu bỏ sót lỗi
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {toast && (
            <div className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white shadow">
              {toast}
            </div>
          )}
          <select
            value={month}
            onChange={(e) => setMonth(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-semibold"
          >
            {(data?.available_months || []).map((m: string) => (
              <option key={m} value={m}>
                Tháng {m}
              </option>
            ))}
          </select>
          {isAdmin && (
            <button
              onClick={handleExportCSV}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-bold text-white shadow hover:bg-emerald-700"
            >
              <Download className="h-3.5 w-3.5" /> Xuất Bảng Lương CSV
            </button>
          )}
        </div>
      </header>

      {/* Top KPI Cards */}
      <div className="grid grid-cols-2 gap-3 bg-slate-50 px-5 py-3 md:grid-cols-4 border-b border-slate-200">
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <div className="flex items-center justify-between text-[11px] font-medium text-slate-500">
            <span>{isAdmin ? "Tổng quỹ lương tháng" : "Lương cá nhân tháng này"}</span>
            <Wallet className="h-4 w-4 text-blue-600" />
          </div>
          <div className="mt-1 text-xl font-bold text-blue-700">{formatVND(summary.total_payroll_vnd)}</div>
          <div className="text-[11px] text-slate-500">{isAdmin ? `${summary.total_staff || 0} nhân sự` : "Chế độ bảo mật lương cá nhân"}</div>
        </div>

        <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3.5">
          <div className="flex items-center justify-between text-[11px] font-semibold text-emerald-800">
            <span>Độ chính xác AI (Hybrid Gate)</span>
            <ShieldCheck className="h-4 w-4 text-emerald-600" />
          </div>
          <div className="mt-1 text-xl font-bold text-emerald-700">{summary.ai_accuracy_pct ?? 0}%</div>
          <div className="text-[11px] text-emerald-700">
            {summary.hybrid_auto_unlocked
              ? `✅ Đạt ≥${cfg.hybrid_unlock_accuracy || 92}%: Mở Auto-pilot tư vấn`
              : `🔒 Dưới ${cfg.hybrid_unlock_accuracy || 92}%: Đang giữ Co-pilot duyệt`}
          </div>
        </div>

        <div className="rounded-xl border border-purple-200 bg-purple-50 p-3.5">
          <div className="flex items-center justify-between text-[11px] font-semibold text-purple-800">
            <span>Hàng đợi chờ QA rà soát</span>
            <Sparkles className="h-4 w-4 text-purple-600" />
          </div>
          <div className="mt-1 text-xl font-bold text-purple-700">{summary.pending_qa_count || 0} câu</div>
          <div className="text-[11px] text-purple-700">Thưởng {formatVND(cfg.qa_review_bonus)}/câu · Chặn lỗi {formatVND(cfg.critical_bug_bonus)}</div>
        </div>

        <div className="rounded-xl border border-rose-200 bg-rose-50 p-3.5">
          <div className="flex items-center justify-between text-[11px] font-semibold text-rose-800">
            <span>Admin Audit kiểm tra chéo</span>
            <Scale className="h-4 w-4 text-rose-600" />
          </div>
          <div className="mt-1 text-xl font-bold text-rose-700">
            {summary.audit_passed_total || 0} đạt / {summary.audit_missed_total || 0} bỏ sót
          </div>
          <div className="text-[11px] text-rose-700">Trừ {formatVND(cfg.audit_penalty_amount || 5000)} / lần QA bấm ẩu</div>
        </div>
      </div>

      {/* Sub-navigation Tabs */}
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 bg-white px-5 py-2 text-xs font-semibold">
        {[
          ["payroll", isAdmin ? "1. Bảng Tính Lương Toàn Shop" : "1. Bảng Lương Cá Nhân"],
          ...(canQA ? [["qa_queue", `2. Hàng đợi Rà soát AI (${summary.pending_qa_count || 0})`]] : []),
          ...(isAdmin ? [["audit", `3. Admin Audit Chéo QA (${(data?.audit_queue || []).length})`]] : []),
          ["shifts", "Chấm công Ca Trực (1h/slot)"],
        ].map(([id, lbl]) => (
          <button
            key={id}
            onClick={() => setTab(id as any)}
            className={`rounded-lg px-3 py-1.5 transition ${
              tab === id ? "bg-blue-600 text-white shadow-sm" : "text-slate-600 hover:bg-slate-100"
            }`}
          >
            {lbl}
          </button>
        ))}
      </div>

      <div className="flex-1 overflow-y-auto p-4">
        {/* Tab 1: Payroll Table */}
        {tab === "payroll" && (
          <div className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-100 text-slate-700 border-b border-slate-200">
                <tr>
                  <th className="px-3 py-2.5">Nhân viên</th>
                  <th className="px-3 py-2.5 text-right">Đơn giá/h</th>
                  <th className="px-3 py-2.5 text-right">Thường / CT / Tết</th>
                  <th className="px-3 py-2.5 text-right">Lương giờ</th>
                  <th className="px-3 py-2.5 text-right">QA / Lỗi chặn</th>
                  <th className="px-3 py-2.5 text-right text-purple-700">Thưởng QA</th>
                  <th className="px-3 py-2.5 text-right text-rose-700">Trừ Audit</th>
                  <th className="px-3 py-2.5 text-right">Hoa hồng</th>
                  <th className="px-3 py-2.5 text-right font-bold text-blue-800">TỔNG LƯƠNG</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {(data?.payroll_rows || []).map((r: any) => (
                  <tr key={r.staff_id} className="hover:bg-slate-50">
                    <td className="px-3 py-2.5">
                      <div className="font-bold text-slate-900">{r.full_name}</div>
                      <div className="text-[10px] text-slate-400">
                        {r.staff_code} · {r.role}
                      </div>
                    </td>
                    <td className="px-3 py-2.5 text-right">{formatVND(r.hourly_rate)}</td>
                    <td className="px-3 py-2.5 text-right">
                      {r.normal_hours}h / <span className="text-blue-600">{r.weekend_hours}h</span> /{" "}
                      <span className="font-bold text-rose-600">{r.holiday_tet_hours}h</span>
                    </td>
                    <td className="px-3 py-2.5 text-right font-semibold">{formatVND(r.base_pay)}</td>
                    <td className="px-3 py-2.5 text-right">
                      <span className="font-semibold text-purple-700">{r.qa_review_count}</span> /{" "}
                      <span className="font-semibold text-amber-700">{r.critical_bugs_caught}</span>
                    </td>
                    <td className="px-3 py-2.5 text-right font-semibold text-purple-700">+{formatVND(r.qa_bonus)}</td>
                    <td className="px-3 py-2.5 text-right font-semibold text-rose-700">
                      {r.audit_penalty > 0 ? `-${formatVND(r.audit_penalty)} (${r.audit_missed_count})` : "0đ"}
                    </td>
                    <td className="px-3 py-2.5 text-right text-emerald-700">
                      +{formatVND(r.manual_commission)} ({r.manual_orders_count})
                    </td>
                    <td className="px-3 py-2.5 text-right text-sm font-bold text-blue-700">{formatVND(r.total_salary)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Tab 2: QA Queue */}
        {tab === "qa_queue" && canQA && (
          <div className="space-y-3">
            {(data?.qa_queue || []).length === 0 ? (
              <div className="rounded-xl border border-dashed border-emerald-300 bg-emerald-50 p-8 text-center text-sm font-semibold text-emerald-700">
                🎉 Không còn câu trả lời AI nào tồn đọng cần rà soát.
              </div>
            ) : (
              (data?.qa_queue || []).map((q: any) => (
                <div key={q.message_id} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                    <div className="flex items-center gap-2">
                      <span className="font-bold text-slate-900">Khách: {q.customer_name}</span>
                      <span className="rounded bg-indigo-100 px-2 py-0.5 font-semibold text-indigo-700">{q.sender_type}</span>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        onClick={() => handleReviewFromQueue(q.message_id, "accurate")}
                        className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" /> Chính xác (+{formatVND(cfg.qa_review_bonus)})
                      </button>
                      <button
                        onClick={() => handleReviewFromQueue(q.message_id, "critical_error")}
                        className="inline-flex items-center gap-1 rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-700"
                      >
                        <AlertTriangle className="h-3.5 w-3.5" /> Sai nghiêm trọng (+{formatVND(cfg.critical_bug_bonus)})
                      </button>
                    </div>
                  </div>
                  <div className="whitespace-pre-line rounded-lg bg-slate-50 p-3 text-xs text-slate-800 border border-slate-200">
                    {q.content}
                  </div>
                </div>
              ))
            )}
          </div>
        )}

        {/* Tab 3: Admin Cross-Check QA Audit (Anti-gaming) */}
        {tab === "audit" && isAdmin && (
          <div className="space-y-3">
            <div className="rounded-xl border border-indigo-200 bg-indigo-50 p-3 text-xs text-indigo-900">
              <b>Cơ chế Admin Audit (Kiểm tra chéo 10%):</b> Chủ shop rà soát ngẫu nhiên các câu nhân viên QA đã chấm. Nếu QA bấm "Chính xác" nhưng bỏ sót lỗi sai giá/tồn kho, bấm <b>Bỏ sót lỗi</b> để tự động trừ <b>{formatVND(cfg.audit_penalty_amount)}</b> vào lương thưởng QA và điều chỉnh lại tỷ lệ AI Accuracy thực.
            </div>
            {(data?.audit_queue || []).map((a: any) => (
              <div key={a.review_id} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-2 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-bold text-slate-900">NV QA: {a.reviewer_name}</span>
                    <span className="rounded bg-slate-100 px-2 py-0.5 font-semibold text-slate-700">
                      QA chấm: {a.qa_verdict}
                    </span>
                    <span
                      className={`rounded px-2 py-0.5 font-bold ${
                        a.audit_status === "passed"
                          ? "bg-emerald-100 text-emerald-700"
                          : a.audit_status === "missed_error"
                          ? "bg-rose-100 text-rose-700"
                          : "bg-amber-100 text-amber-800"
                      }`}
                    >
                      Audit: {a.audit_status}
                      {a.audit_penalty_vnd > 0 ? ` (-${formatVND(a.audit_penalty_vnd)})` : ""}
                    </span>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <button
                      onClick={() => handleAdminAudit(a.review_id, "passed")}
                      className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" /> Audit Đạt
                    </button>
                    <button
                      onClick={() => handleAdminAudit(a.review_id, "missed_error")}
                      className="inline-flex items-center gap-1 rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-700"
                    >
                      <AlertTriangle className="h-3.5 w-3.5" /> Bỏ sót lỗi (-{formatVND(cfg.audit_penalty_amount)})
                    </button>
                  </div>
                </div>
                <div className="whitespace-pre-line rounded-lg bg-slate-50 p-3 text-slate-800 border border-slate-200">
                  {a.ai_content}
                </div>
                {a.tool_calls?.length > 0 && (
                  <div className="rounded-lg bg-slate-900 p-2 text-[10px] font-mono text-emerald-300 overflow-x-auto">
                    Tools đối chiếu: {JSON.stringify(a.tool_calls)}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}

        {/* Tab 4: Shift Grid */}
        {tab === "shifts" && (
          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
            <div className="flex flex-wrap items-center gap-3 text-xs">
              <div className="flex items-center gap-1.5 font-bold text-slate-800">
                <CalendarDays className="h-4 w-4 text-blue-600" /> Chấm công theo khung 1 giờ
              </div>
              {isAdmin && (
                <select
                  value={selectedStaffId}
                  onChange={(e) => setSelectedStaffId(Number(e.target.value))}
                  className="rounded-lg border border-slate-300 px-3 py-1.5 font-semibold"
                >
                  {(data?.payroll_rows || []).map((r: any) => (
                    <option key={r.staff_id} value={r.staff_id}>
                      {r.full_name}
                    </option>
                  ))}
                </select>
              )}
              <input type="date" value={shiftDate} onChange={(e) => setShiftDate(e.target.value)} className="rounded-lg border border-slate-300 px-3 py-1.5" />
              <select value={dayType} onChange={(e) => setDayType(e.target.value as any)} className="rounded-lg border border-slate-300 px-3 py-1.5 font-semibold">
                <option value="normal">Ngày thường (x1.0)</option>
                <option value="weekend">Cuối tuần (x{cfg.weekend_multiplier})</option>
                <option value="holiday_tet">Làm Lễ / Tết (x{cfg.holiday_tet_multiplier})</option>
              </select>
            </div>

            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 md:grid-cols-7">
              {SLOTS.map((slot) => {
                const checked = checkedSlots.has(slot);
                return (
                  <button
                    key={slot}
                    onClick={() => handleToggleSlot(slot)}
                    className={`rounded-xl border-2 p-3 text-center transition ${
                      checked ? "border-emerald-500 bg-emerald-50 text-emerald-800 shadow-sm" : "border-slate-200 bg-slate-50 text-slate-600 hover:border-blue-300"
                    }`}
                  >
                    <div className="text-xs font-bold">{slot}</div>
                    <div className="mt-1 text-lg font-extrabold">{checked ? "X" : "—"}</div>
                    <div className="text-[10px]">{checked ? "Đã chấm" : "Bấm chấm"}</div>
                  </button>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
