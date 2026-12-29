"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  DollarSign,
  Download,
  Lock,
  PackageCheck,
  Plus,
  Send,
  Sparkles,
  TrendingDown,
  TrendingUp,
  Upload,
  Zap,
} from "lucide-react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { apiFetch, apiUpload, AuthUser, downloadWithAuth, formatShortVND, formatVND, getStoredUser } from "@/lib/api";
import RichMessageText from "@/components/RichMessageText";

export default function AnalyticsPage() {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [authLoaded, setAuthLoaded] = useState(false);
  const isAdmin = user?.role === "admin";

  useEffect(() => {
    setUser(getStoredUser());
    setAuthLoaded(true);
  }, []);

  const [month, setMonth] = useState("all");
  const [channelFilter, setChannelFilter] = useState("all");
  const [returnRatePct, setReturnRatePct] = useState(20);
  const [data, setData] = useState<any>(null);
  const [simulating, setSimulating] = useState(false);
  const [toast, setToast] = useState("");

  // Manual Ad Spend modal (CP QC)
  const [adModal, setAdModal] = useState(false);
  const [adDate, setAdDate] = useState(new Date().toISOString().slice(0, 10));
  const [adCost, setAdCost] = useState(500000);
  const [adProductId, setAdProductId] = useState<string>("");

  const [biMessages, setBiMessages] = useState<any[]>([
    {
      role: "bot",
      text: "Chào chủ shop! Mình là **Chatbot #3 (AI Business Analyst Copilot)**. Mình đọc trực tiếp dữ liệu tổng hợp tháng (`dtdk`), chi phí Ads (`CP QC`), tồn kho và GHTK để trả lời chính xác mọi câu hỏi kinh doanh.",
    },
  ]);
  const [biInput, setBiInput] = useState("");
  const [biLoading, setBiLoading] = useState(false);

  const notify = (m: string) => {
    setToast(m);
    setTimeout(() => setToast(""), 4200);
  };

  const loadAnalytics = useCallback(async () => {
    if (!isAdmin) return;
    const p = new URLSearchParams({
      month,
      return_rate_override: (returnRatePct / 100).toFixed(2),
    });
    if (channelFilter !== "all") {
      if (channelFilter.startsWith("plat:")) p.set("platform", channelFilter.slice(5));
      else p.set("sales_channel_id", channelFilter);
    }
    const res = await apiFetch(`/api/analytics/monthly?${p.toString()}`);
    setData(res);
  }, [isAdmin, month, returnRatePct, channelFilter]);

  useEffect(() => {
    loadAnalytics();
  }, [loadAnalytics]);

  useEffect(() => {
    const handler = () => loadAnalytics();
    window.addEventListener("fashion-live-event", handler);
    return () => window.removeEventListener("fashion-live-event", handler);
  }, [loadAnalytics]);

  if (!authLoaded) {
    return <div className="p-6 text-sm text-slate-500">Đang tải dữ liệu tổng hợp...</div>;
  }

  if (!isAdmin) {
    return (
      <div className="flex h-full flex-col items-center justify-center p-8 text-center">
        <Lock className="h-12 w-12 text-rose-500" />
        <h1 className="mt-3 text-lg font-bold text-slate-900">Khu vực giới hạn quyền (Chỉ Chủ shop / Admin)</h1>
        <p className="mt-1 max-w-md text-xs text-slate-500">
          Dashboard Tổng hợp Doanh thu, Giá vốn, Lợi nhuận ròng và Chatbot #3 BI Analyst được bảo vệ theo phân quyền Pilot v2.
        </p>
      </div>
    );
  }

  const handleLiveOrderDemo = async () => {
    setSimulating(true);
    try {
      const res = await apiFetch<any>("/api/analytics/demo-live-event", { method: "POST" });
      notify(`⚡ Phát sinh đơn Live ${res.order_code} (${formatVND(res.cod_amount)}) → Đã đẩy GHTK & trừ kho!`);
      await loadAnalytics();
    } finally {
      setSimulating(false);
    }
  };

  const handleExportExcel = async () => {
    await downloadWithAuth(`/api/excel/monthly-pnl-export?month=${encodeURIComponent(month)}`, `TONG_HOP_THANG_${month}.xlsx`);
    notify("📥 Đã xuất file Excel Tổng hợp Tháng (dtdk + Theo ngày) để đối chiếu Google Sheets!");
  };

  const handleImportAdSpendCSV = async (file: File | undefined) => {
    if (!file) return;
    try {
      const res = await apiUpload<any>("/api/analytics/ad-spend-csv", file);
      notify(`📤 Đã nhập ${res.imported_rows} dòng chi phí quảng cáo (CP QC) từ CSV!`);
      await loadAnalytics();
    } catch (e: any) {
      notify(`Lỗi import CSV Ads: ${e.message}`);
    }
  };

  const handleSaveManualAd = async () => {
    await apiFetch("/api/analytics/ad-spend", {
      method: "POST",
      body: JSON.stringify({
        spend_date: adDate,
        ads_cost_vnd: Number(adCost),
        product_id: adProductId ? Number(adProductId) : null,
        note: "Nhập tay CP QC trên Dashboard",
      }),
    });
    setAdModal(false);
    notify("Đã cập nhật chi phí quảng cáo (CP QC)!");
    await loadAnalytics();
  };

  const askBI = async (preset?: string) => {
    const q = (preset ?? biInput).trim();
    if (!q) return;
    setBiInput("");
    setBiMessages((prev) => [...prev, { role: "user", text: q }]);
    setBiLoading(true);
    try {
      const res = await apiFetch<any>("/api/chatbots/bi-analyst", {
        method: "POST",
        body: JSON.stringify({ question: q, month }),
      });
      setBiMessages((prev) => [...prev, { role: "bot", text: res.reply, table: res.table_data }]);
    } finally {
      setBiLoading(false);
    }
  };

  const kpi = data?.kpi || {};

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-white px-5 py-3 shadow-sm">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-base font-bold text-slate-900">Tổng Hợp Tháng Real-time & BI Copilot (Admin)</h1>
            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-700">
              <Activity className="h-3 w-3" /> WebSocket Live
            </span>
          </div>
          <p className="text-xs text-slate-500">
            Số hóa bảng `dtdk` · Nhập/Import CSV `CP QC` · Xuất Excel đối chiếu Google Sheets 1 chiều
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
            <option value="all">Toàn bộ các tháng</option>
            {(data?.available_months || ["2023-05"]).map((m: string) => (
              <option key={m} value={m}>
                Kỳ {m} {m === "2023-05" ? "(Excel THÁNG 5)" : "(Live Đa Kênh)"}
              </option>
            ))}
          </select>

          <select
            value={channelFilter}
            onChange={(e) => setChannelFilter(e.target.value)}
            className="rounded-lg border border-indigo-300 bg-indigo-50 px-2.5 py-1.5 text-xs font-semibold text-indigo-800"
          >
            <option value="all">Tất cả Kênh (Đa Kênh)</option>
            <option value="plat:facebook">Nền tảng: Facebook</option>
            <option value="plat:zalo_oa">Nền tảng: Zalo OA</option>
            <option value="plat:shopee">Nền tảng: Shopee</option>
            <option value="plat:tiktok_shop">Nền tảng: TikTok Shop</option>
            {(data?.available_channels || []).map((c: any) => (
              <option key={c.id} value={String(c.id)}>
                Kênh: {c.name}
              </option>
            ))}
          </select>

          <button
            onClick={() => setAdModal(true)}
            className="inline-flex items-center gap-1 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-xs font-bold text-amber-800 hover:bg-amber-100"
          >
            <Plus className="h-3.5 w-3.5" /> Nhập CP QC
          </button>

          <label className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-blue-200 bg-blue-50 px-2.5 py-1.5 text-xs font-bold text-blue-700 hover:bg-blue-100">
            <Upload className="h-3.5 w-3.5" /> CSV Ads
            <input type="file" accept=".csv" className="hidden" onChange={(e) => handleImportAdSpendCSV(e.target.files?.[0])} />
          </label>

          <button
            onClick={handleExportExcel}
            className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-xs font-bold text-emerald-700 hover:bg-emerald-100"
          >
            <Download className="h-3.5 w-3.5" /> Xuất Excel
          </button>

          <div className="flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs">
            <span className="text-slate-600">Hoàn:</span>
            <input
              type="range"
              min={5}
              max={30}
              value={returnRatePct}
              onChange={(e) => setReturnRatePct(Number(e.target.value))}
              className="w-16 accent-blue-600"
            />
            <span className="w-7 font-bold text-blue-700">{returnRatePct}%</span>
          </div>

          <button
            disabled={simulating}
            onClick={handleLiveOrderDemo}
            className="inline-flex items-center gap-1 rounded-lg bg-gradient-to-r from-emerald-600 to-teal-600 px-3 py-1.5 text-xs font-bold text-white shadow hover:opacity-95 disabled:opacity-50"
          >
            <Zap className="h-3.5 w-3.5" /> {simulating ? "..." : "Đơn Live"}
          </button>
        </div>
      </header>

      <div className="flex flex-1 overflow-hidden">
        <div className="flex-1 overflow-y-auto p-4 space-y-4">
          <div className="grid grid-cols-2 gap-3 xl:grid-cols-6">
            <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
              <div className="flex items-center justify-between text-[11px] font-medium text-slate-500">
                <span>Tổng đơn / SL</span>
                <PackageCheck className="h-4 w-4 text-blue-500" />
              </div>
              <div className="mt-1 text-xl font-bold text-slate-900">{(kpi.total_orders || 0).toLocaleString("vi-VN")}</div>
              <div className="text-[11px] text-slate-500">{(kpi.total_units || 0).toLocaleString("vi-VN")} sp</div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
              <div className="flex items-center justify-between text-[11px] font-medium text-slate-500">
                <span>Tổng thu (COD)</span>
                <DollarSign className="h-4 w-4 text-indigo-500" />
              </div>
              <div className="mt-1 text-xl font-bold text-indigo-700">{formatShortVND(kpi.gross_cod)}</div>
              <div className="text-[11px] text-slate-500">{formatVND(kpi.gross_cod)}</div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
              <div className="text-[11px] font-medium text-slate-500">Giá vốn + Ship</div>
              <div className="mt-1 text-xl font-bold text-slate-900">
                {formatShortVND((kpi.total_cogs || 0) + (kpi.actual_ship_cost || 0))}
              </div>
              <div className="text-[11px] text-slate-500">
                Vốn {formatShortVND(kpi.total_cogs)} · Ship {formatShortVND(kpi.actual_ship_cost)}
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
              <div className="text-[11px] font-medium text-slate-500">Ads + Phí Sàn</div>
              <div className="mt-1 text-xl font-bold text-amber-700">
                {formatShortVND((kpi.total_ads_cost || 0) + (kpi.total_platform_fee || 0))}
              </div>
              <div className="text-[11px] text-slate-500">
                Ads {formatShortVND(kpi.total_ads_cost)} · Sàn {formatShortVND(kpi.total_platform_fee || 0)}
              </div>
            </div>

            <div className="rounded-xl border border-rose-200 bg-rose-50/70 p-3.5 shadow-sm">
              <div className="flex items-center justify-between text-[11px] font-medium text-rose-800">
                <span>Hoàn (Dự kiến/Thật)</span>
                <TrendingDown className="h-4 w-4 text-rose-600" />
              </div>
              <div className="mt-1 text-xl font-bold text-rose-700">{kpi.actual_return_rate_pct ?? 0}% thật</div>
              <div className="text-[11px] text-rose-700">Dự {returnRatePct}%: {formatShortVND(kpi.estimated_return_loss)}</div>
            </div>

            <div className="rounded-xl border border-emerald-300 bg-emerald-50 p-3.5 shadow-sm">
              <div className="flex items-center justify-between text-[11px] font-bold text-emerald-800">
                <span>Thu về dự kiến</span>
                <TrendingUp className="h-4 w-4 text-emerald-600" />
              </div>
              <div className="mt-1 text-xl font-bold text-emerald-700">{formatShortVND(kpi.estimated_net_profit)}</div>
              <div className="text-[11px] font-semibold text-emerald-700">Thực GHTK: {formatShortVND(kpi.actual_net_profit)}</div>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
            <div className="xl:col-span-2 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
              <h2 className="mb-3 text-sm font-bold text-slate-800">Doanh thu COD & Lợi nhuận dự kiến theo ngày</h2>
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={data?.daily_series || []}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="date" tick={{ fontSize: 10 }} tickFormatter={(v) => String(v).slice(5)} />
                    <YAxis tick={{ fontSize: 10 }} tickFormatter={(v) => formatShortVND(v)} />
                    <Tooltip formatter={(val: any) => formatVND(val)} />
                    <Area type="monotone" dataKey="gross_cod" name="Tổng thu COD" stroke="#4f46e5" fill="#c7d2fe" fillOpacity={0.5} />
                    <Area type="monotone" dataKey="est_net_profit" name="Lãi dự kiến" stroke="#10b981" fill="#a7f3d0" fillOpacity={0.6} />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
              <h2 className="mb-3 text-sm font-bold text-slate-800">Top 6 mã sản phẩm sinh lời</h2>
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={(data?.by_product || []).slice(0, 6)} layout="vertical">
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis type="number" tick={{ fontSize: 10 }} tickFormatter={(v) => formatShortVND(v)} />
                    <YAxis type="category" dataKey="product_name" width={95} tick={{ fontSize: 10 }} />
                    <Tooltip formatter={(val: any) => formatVND(val)} />
                    <Bar dataKey="est_net_profit" name="Lãi dự kiến" fill="#10b981" radius={[0, 6, 6, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>

          {/* v3 Omnichannel P&L Comparison Table */}
          {(data?.by_channel || []).length > 0 && (
            <div className="rounded-xl border border-indigo-200 bg-white p-4 shadow-sm">
              <h2 className="mb-3 text-sm font-bold text-indigo-950">So Sánh Hiệu Quả Kinh Doanh & Phí Sàn Đa Kênh (FB Pages · Zalo OA · Shopee · TikTok)</h2>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-indigo-50 text-indigo-900 border-b border-indigo-100">
                    <tr>
                      <th className="px-3 py-2">Kênh bán hàng</th>
                      <th className="px-3 py-2">Nền tảng</th>
                      <th className="px-3 py-2 text-right">Số đơn</th>
                      <th className="px-3 py-2 text-right">Tổng thu COD</th>
                      <th className="px-3 py-2 text-right">Giá vốn + Ship</th>
                      <th className="px-3 py-2 text-right">Phí sàn</th>
                      <th className="px-3 py-2 text-right font-bold">Lãi ròng dự kiến</th>
                      <th className="px-3 py-2 text-right">Biên lãi</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {(data?.by_channel || []).map((c: any) => (
                      <tr key={c.channel_code} className="hover:bg-slate-50">
                        <td className="px-3 py-2 font-bold text-slate-900">{c.channel_name}</td>
                        <td className="px-3 py-2">
                          <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-bold uppercase text-slate-700">
                            {c.platform}
                          </span>
                        </td>
                        <td className="px-3 py-2 text-right">{c.orders.toLocaleString("vi-VN")}</td>
                        <td className="px-3 py-2 text-right font-semibold text-indigo-700">{formatVND(c.gross_cod)}</td>
                        <td className="px-3 py-2 text-right">{formatVND(c.cogs + c.ship_cost)}</td>
                        <td className="px-3 py-2 text-right font-semibold text-amber-700">{formatVND(c.platform_fee)}</td>
                        <td className={`px-3 py-2 text-right font-bold ${c.est_net_profit >= 0 ? "text-emerald-700" : "text-rose-700"}`}>
                          {formatVND(c.est_net_profit)}
                        </td>
                        <td className="px-3 py-2 text-right font-semibold text-slate-700">{c.profit_margin_pct}%</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <h2 className="mb-3 text-sm font-bold text-slate-900">Bảng Tổng Hợp Theo Mã Hàng (`dtdk`)</h2>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-100 text-slate-700 border-b border-slate-200">
                  <tr>
                    <th className="px-3 py-2">Mã SP</th>
                    <th className="px-3 py-2 text-right">Đơn</th>
                    <th className="px-3 py-2 text-right">SL</th>
                    <th className="px-3 py-2 text-right">Tổng thu</th>
                    <th className="px-3 py-2 text-right">Giá vốn</th>
                    <th className="px-3 py-2 text-right">CP VC</th>
                    <th className="px-3 py-2 text-right">CP QC</th>
                    <th className="px-3 py-2 text-right">Hoàn ({returnRatePct}%/Thật)</th>
                    <th className="px-3 py-2 text-right font-bold">Thu về dự kiến</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {(data?.by_product || []).map((p: any) => (
                    <tr key={p.product_id} className="hover:bg-slate-50">
                      <td className="px-3 py-2 font-bold text-slate-900">{p.product_name}</td>
                      <td className="px-3 py-2 text-right">{p.orders.toLocaleString("vi-VN")}</td>
                      <td className="px-3 py-2 text-right">{p.units.toLocaleString("vi-VN")}</td>
                      <td className="px-3 py-2 text-right font-semibold text-indigo-700">{formatVND(p.gross_cod)}</td>
                      <td className="px-3 py-2 text-right">{formatVND(p.cogs)}</td>
                      <td className="px-3 py-2 text-right">{formatVND(p.ship_cost)}</td>
                      <td className="px-3 py-2 text-right text-amber-700">{formatVND(p.ads_cost)}</td>
                      <td className="px-3 py-2 text-right text-rose-700">
                        {formatShortVND(p.return_provision)} ({p.actual_return_rate_pct}%)
                      </td>
                      <td className={`px-3 py-2 text-right font-bold ${p.est_net_profit >= 0 ? "text-emerald-700" : "text-rose-700"}`}>
                        {formatVND(p.est_net_profit)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>

        {/* Chatbot #3 BI Analyst */}
        <aside className="flex w-[390px] shrink-0 flex-col border-l border-slate-200 bg-white">
          <div className="border-b border-slate-200 bg-gradient-to-r from-indigo-600 to-blue-600 px-4 py-3 text-white">
            <div className="flex items-center gap-2 text-sm font-bold">
              <Sparkles className="h-4.5 w-4.5" /> Chatbot #3: AI Business Analyst
            </div>
            <div className="text-[11px] text-indigo-100">Chỉ dành cho Chủ shop · OpenAI gpt-4o-mini + SQL Grounded</div>
          </div>

          <div className="flex flex-wrap gap-1.5 border-b border-slate-100 bg-slate-50 p-2.5 text-[11px]">
            {[
              "So sánh doanh thu, phí sàn và lãi ròng giữa các kênh FB, Zalo, Shopee, TikTok",
              "Tháng 5 mẫu nào mang lại thu về dự kiến cao nhất?",
              "Nếu tỷ lệ hoàn giảm xuống 12% thì lãi thêm bao nhiêu?",
              "Những mã nào sắp cháy hàng cần đặt toa xưởng ngay?",
              "Báo cáo hiệu suất nhân viên rà soát AI và quỹ lương",
            ].map((q) => (
              <button
                key={q}
                onClick={() => askBI(q)}
                className="rounded-full border border-indigo-200 bg-white px-2.5 py-1 text-indigo-800 hover:bg-indigo-50 text-left"
              >
                {q}
              </button>
            ))}
          </div>

          <div className="flex-1 overflow-y-auto p-3 space-y-3">
            {biMessages.map((m, idx) => (
              <div key={idx} className={`flex flex-col ${m.role === "user" ? "items-end" : "items-start"} space-y-1.5`}>
                <div
                  className={`max-w-[95%] rounded-2xl px-3.5 py-2.5 text-xs leading-relaxed ${
                    m.role === "user" ? "bg-indigo-600 text-white rounded-tr-sm" : "bg-slate-100 text-slate-800 rounded-tl-sm"
                  }`}
                >
                  <RichMessageText text={m.text} dark={m.role === "user"} />
                </div>
                {m.table && m.table.length > 0 && (
                  <div className="w-full overflow-x-auto rounded-lg border border-slate-200 bg-white text-[10px]">
                    <table className="w-full text-left">
                      <thead className="bg-slate-50 font-bold text-slate-600">
                        <tr>
                          {Object.keys(m.table[0]).map((col) => (
                            <th key={col} className="px-2 py-1.5">
                              {col}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {m.table.map((row: any, rIdx: number) => (
                          <tr key={rIdx}>
                            {Object.values(row).map((v: any, cIdx: number) => (
                              <td key={cIdx} className="px-2 py-1">
                                {String(v)}
                              </td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            ))}
            {biLoading && <div className="text-xs text-slate-400">BI Analyst đang tổng hợp...</div>}
          </div>

          <div className="border-t border-slate-200 p-2.5 flex gap-1.5">
            <input
              value={biInput}
              onChange={(e) => setBiInput(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && askBI()}
              placeholder="Hỏi về doanh thu, lãi ròng, hoàn hàng..."
              className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
            />
            <button onClick={() => askBI()} className="rounded-lg bg-indigo-600 px-3 py-1.5 text-white hover:bg-indigo-700">
              <Send className="h-3.5 w-3.5" />
            </button>
          </div>
        </aside>
      </div>

      {/* Manual CP QC Entry Modal */}
      {adModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <div className="w-full max-w-md rounded-2xl bg-white p-5 shadow-2xl space-y-3 text-xs">
            <h3 className="text-sm font-bold text-slate-900">Nhập Chi Phí Quảng Cáo (CP QC)</h3>
            <div>
              <label className="block font-semibold text-slate-700">Ngày chạy Ads</label>
              <input type="date" value={adDate} onChange={(e) => setAdDate(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5" />
            </div>
            <div>
              <label className="block font-semibold text-slate-700">Mã sản phẩm (tùy chọn)</label>
              <select value={adProductId} onChange={(e) => setAdProductId(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5">
                <option value="">Chi phí chung toàn shop</option>
                {(data?.by_product || []).map((p: any) => (
                  <option key={p.product_id} value={p.product_id}>
                    {p.product_name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block font-semibold text-slate-700">Chi phí Ads (VNĐ)</label>
              <input type="number" value={adCost} onChange={(e) => setAdCost(Number(e.target.value))} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5" />
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button onClick={() => setAdModal(false)} className="rounded-lg border border-slate-200 px-3 py-1.5 font-semibold text-slate-600">
                Hủy
              </button>
              <button onClick={handleSaveManualAd} className="rounded-lg bg-blue-600 px-4 py-1.5 font-semibold text-white hover:bg-blue-700">
                Lưu CP QC
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
