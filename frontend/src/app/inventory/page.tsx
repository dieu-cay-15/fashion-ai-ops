"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Bot,
  Boxes,
  ClipboardList,
  Download,
  Factory,
  Lock,
  Plus,
  RefreshCw,
  Search,
  Send,
  Truck,
  Upload,
} from "lucide-react";
import { apiFetch, apiUpload, AuthUser, downloadWithAuth, formatVND, getStoredUser, ORDER_STATUS_META } from "@/lib/api";
import RichMessageText from "@/components/RichMessageText";

const SIZE_COLS_NUMERIC = ["28", "29", "30", "31", "32", "34", "36"];
const SIZE_COLS_LETTER = ["S", "M", "L", "XL", "2XL", "3XL", "4XL"];

export default function InventoryPage() {
  const [user, setUser] = useState<AuthUser | null>(null);
  const canEditWarehouse = user?.role === "admin" || user?.role === "warehouse";

  useEffect(() => {
    setUser(getStoredUser());
  }, []);

  const [tab, setTab] = useState<"matrix" | "ghtk" | "ledger">("matrix");
  const [matrixData, setMatrixData] = useState<any>(null);
  const [orders, setOrders] = useState<any[]>([]);
  const [ledger, setLedger] = useState<any[]>([]);
  const [pos, setPos] = useState<any[]>([]);
  const [category, setCategory] = useState("all");
  const [search, setSearch] = useState("");
  const [lowOnly, setLowOnly] = useState(false);
  const [orderStatus, setOrderStatus] = useState("all");
  const [toast, setToast] = useState("");

  const [adjustTarget, setAdjustTarget] = useState<any>(null);
  const [adjInbound, setAdjInbound] = useState(10);
  const [adjOutbound, setAdjOutbound] = useState(0);
  const [adjNote, setAdjNote] = useState("Nhập bổ sung từ xưởng");

  const [logChat, setLogChat] = useState<any[]>([
    {
      role: "bot",
      text: "Xin chào! Mình là **Chatbot #2 (Trợ lý Kho vận & GHTK)**. Bạn có thể hỏi tra cứu mã vận đơn, SĐT khách, lọc đơn Delay/Hoàn hoặc tổng COD chờ đối soát.",
    },
  ]);
  const [logInput, setLogInput] = useState("");
  const [logLoading, setLogLoading] = useState(false);

  const notify = (m: string) => {
    setToast(m);
    setTimeout(() => setToast(""), 4200);
  };

  const loadMatrix = useCallback(async () => {
    const p = new URLSearchParams();
    if (category !== "all") p.set("category", category);
    if (search.trim()) p.set("search", search.trim());
    if (lowOnly) p.set("low_stock_only", "true");
    const res = await apiFetch(`/api/inventory/matrix?${p.toString()}`);
    setMatrixData(res);
  }, [category, search, lowOnly]);

  const loadOrders = useCallback(async () => {
    const p = new URLSearchParams({ limit: "60" });
    if (orderStatus !== "all") p.set("status", orderStatus);
    const res = await apiFetch<any[]>(`/api/orders?${p.toString()}`);
    setOrders(res);
  }, [orderStatus]);

  const loadLedgerAndPO = useCallback(async () => {
    if (!canEditWarehouse) return;
    const [l, poList] = await Promise.all([
      apiFetch<any[]>("/api/inventory/ledger?limit=80"),
      apiFetch<any[]>("/api/inventory/purchase-orders"),
    ]);
    setLedger(l);
    setPos(poList);
  }, [canEditWarehouse]);

  useEffect(() => {
    loadMatrix();
    loadOrders();
    loadLedgerAndPO();
  }, [loadMatrix, loadOrders, loadLedgerAndPO]);

  useEffect(() => {
    const handler = () => {
      loadMatrix();
      loadOrders();
      loadLedgerAndPO();
    };
    window.addEventListener("fashion-live-event", handler);
    return () => window.removeEventListener("fashion-live-event", handler);
  }, [loadMatrix, loadOrders, loadLedgerAndPO]);

  const handleAdjustSave = async () => {
    if (!adjustTarget) return;
    await apiFetch("/api/inventory/adjust", {
      method: "POST",
      body: JSON.stringify({
        variant_id: adjustTarget.variant_id,
        delta_inbound: Number(adjInbound),
        delta_outbound: Number(adjOutbound),
        note: adjNote,
      }),
    });
    setAdjustTarget(null);
    notify("Đã cập nhật tồn kho & ghi sổ Nhập-Xuất-Tồn theo ngày!");
    await loadMatrix();
    await loadLedgerAndPO();
  };

  const handleExportExcel = async () => {
    try {
      await downloadWithAuth("/api/excel/inventory-export", `TON_KHO_${new Date().toISOString().slice(0, 10)}.xlsx`);
      notify("📥 Đã xuất file Excel TỒN KHO (.xlsx) chuẩn cấu trúc đối chiếu!");
    } catch (e: any) {
      notify(e.message);
    }
  };

  const handleImportExcel = async (file: File | undefined) => {
    if (!file) return;
    try {
      const res = await apiUpload<any>("/api/excel/inventory-import", file);
      notify(`📤 Import Excel thành công: cập nhật ${res.updated_variants} biến thể kho!`);
      await loadMatrix();
      await loadLedgerAndPO();
    } catch (e: any) {
      notify(`Lỗi import Excel: ${e.message}`);
    }
  };

  const handleSimulateGHTK = async (label: string, statusId: number) => {
    const res = await apiFetch<any>("/api/ghtk/simulate-status", {
      method: "POST",
      body: JSON.stringify({ ghtk_label: label, status_id: statusId }),
    });
    notify(
      statusId === 21
        ? `↩ Webhook GHTK ${label} → Hoàn kho (status 21). Tự động cộng lại +${res.restocked_qty} sp & cảnh báo Telegram!`
        : `🚚 Đã giả lập GHTK Webhook ${label} → ${res.status_text}`
    );
    await loadOrders();
    await loadMatrix();
  };

  const handleSyncMarketplaces = async () => {
    const res = await apiFetch<any>("/api/channels/sync-marketplace-stock", { method: "POST" });
    notify(`🔄 Đã đồng bộ ${res.pushed_items} SKU lên ${res.channels_synced?.join(", ")} (đã trừ Safety Stock Buffer; ${res.zeroed_by_safety_buffer} SKU khóa tồn = 0 trên sàn)!`);
    await loadMatrix();
  };

  const handleSimulateMarketplaceOrder = async (platform: "shopee" | "tiktok_shop") => {
    const res = await apiFetch<any>(`/api/channels/simulate-marketplace-order?platform=${platform}`, { method: "POST" });
    notify(`🛍 Đơn ${platform.toUpperCase()} ${res.order?.order_code} (${formatVND(res.order?.cod_amount)} · Phí sàn ${formatVND(res.platform_fee_vnd)}) → Đã trừ kho & đồng bộ Safety Stock!`);
    await loadOrders();
    await loadMatrix();
  };

  const sendLogisticsChat = async (preset?: string) => {
    const msg = (preset ?? logInput).trim();
    if (!msg) return;
    setLogInput("");
    setLogChat((prev) => [...prev, { role: "user", text: msg }]);
    setLogLoading(true);
    try {
      const res = await apiFetch<any>("/api/chatbots/logistics", {
        method: "POST",
        body: JSON.stringify({ message: msg, mode: "internal_staff" }),
      });
      setLogChat((prev) => [...prev, { role: "bot", text: res.reply }]);
    } finally {
      setLogLoading(false);
    }
  };

  const summary = matrixData?.summary || {};

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-white px-5 py-3 shadow-sm">
        <div>
          <h1 className="text-base font-bold text-slate-900">Kho Vận, Tồn Kho (Giữ chỗ) & GHTK</h1>
          <p className="text-xs text-slate-500">
            Tồn khả dụng = Tồn thực − Đang giữ chỗ (`reserved_stock`) · Hỗ trợ GHTK + GHN/Bưu điện · Import/Export Excel
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {toast && (
            <div className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white shadow">
              {toast}
            </div>
          )}
          {canEditWarehouse && (
            <>
              <button
                onClick={handleSyncMarketplaces}
                className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-2.5 py-1.5 text-xs font-bold text-white shadow hover:bg-indigo-700"
              >
                <RefreshCw className="h-3.5 w-3.5" /> Đồng bộ Sàn (Safety Stock)
              </button>
              <button
                onClick={() => handleSimulateMarketplaceOrder("shopee")}
                className="inline-flex items-center gap-1 rounded-lg border border-orange-200 bg-orange-50 px-2.5 py-1.5 text-xs font-bold text-orange-700 hover:bg-orange-100"
              >
                + Đơn Shopee
              </button>
              <button
                onClick={() => handleSimulateMarketplaceOrder("tiktok_shop")}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-slate-900 px-2.5 py-1.5 text-xs font-bold text-white hover:bg-slate-800"
              >
                + Đơn TikTok
              </button>
              <button
                onClick={handleExportExcel}
                className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-xs font-bold text-emerald-700 hover:bg-emerald-100"
              >
                <Download className="h-3.5 w-3.5" /> Xuất Excel
              </button>
              <label className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-blue-200 bg-blue-50 px-2.5 py-1.5 text-xs font-bold text-blue-700 hover:bg-blue-100">
                <Upload className="h-3.5 w-3.5" /> Nhập Excel
                <input type="file" accept=".xlsx" className="hidden" onChange={(e) => handleImportExcel(e.target.files?.[0])} />
              </label>
            </>
          )}
          <div className="flex rounded-lg bg-slate-100 p-1 text-xs font-semibold">
            {[
              ["matrix", "Ma trận Tồn kho", Boxes],
              ["ghtk", "Vận đơn GHTK & Bot #2", Truck],
              ...(canEditWarehouse ? [["ledger", "Sổ kho & Toa xưởng", ClipboardList]] : []),
            ].map(([id, lbl, Icon]: any) => (
              <button
                key={id}
                onClick={() => setTab(id)}
                className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 transition ${
                  tab === id ? "bg-white text-blue-700 shadow-sm" : "text-slate-600 hover:text-slate-900"
                }`}
              >
                <Icon className="h-3.5 w-3.5" /> {lbl}
              </button>
            ))}
          </div>
        </div>
      </header>

      {/* Summary KPI strip */}
      <div className="grid grid-cols-2 gap-3 bg-slate-50 px-5 py-3 md:grid-cols-6 border-b border-slate-200">
        <div className="rounded-xl bg-white p-3 border border-slate-200">
          <div className="text-[11px] font-medium text-slate-500">Tổng mã SP</div>
          <div className="mt-0.5 text-lg font-bold text-slate-900">{summary.total_products ?? "—"}</div>
        </div>
        <div className="rounded-xl bg-white p-3 border border-slate-200">
          <div className="text-[11px] font-medium text-slate-500">Tồn thực tế</div>
          <div className="mt-0.5 text-lg font-bold text-slate-900">{(summary.total_units || 0).toLocaleString("vi-VN")} sp</div>
        </div>
        <div className="rounded-xl bg-indigo-50 p-3 border border-indigo-200">
          <div className="flex items-center gap-1 text-[11px] font-semibold text-indigo-800">
            <Lock className="h-3 w-3" /> Đang giữ chỗ
          </div>
          <div className="mt-0.5 text-lg font-bold text-indigo-700">{summary.total_reserved ?? 0} sp</div>
        </div>
        <div className="rounded-xl bg-emerald-50 p-3 border border-emerald-200">
          <div className="text-[11px] font-semibold text-emerald-800">Khả dụng bán</div>
          <div className="mt-0.5 text-lg font-bold text-emerald-700">{(summary.total_available || 0).toLocaleString("vi-VN")} sp</div>
        </div>
        <div className="rounded-xl bg-amber-50 p-3 border border-amber-200">
          <div className="text-[11px] font-medium text-amber-800">Sắp hết (&le; 5)</div>
          <div className="mt-0.5 text-lg font-bold text-amber-700">{summary.low_stock_count ?? 0}</div>
        </div>
        <div className="rounded-xl bg-rose-50 p-3 border border-rose-200">
          <div className="text-[11px] font-medium text-rose-800">Hết sạch (= 0)</div>
          <div className="mt-0.5 text-lg font-bold text-rose-700">{summary.out_of_stock_count ?? 0}</div>
        </div>
      </div>

      {/* Tab 1: Inventory Matrix */}
      {tab === "matrix" && (
        <div className="flex flex-1 flex-col overflow-hidden p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <div className="relative">
                <Search className="absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
                <input
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Tìm mã sản phẩm (QJ003, Adidas, Bò 01...)"
                  className="w-64 rounded-lg border border-slate-300 bg-white py-1.5 pl-8 pr-3 text-xs"
                />
              </div>
              <select
                value={category}
                onChange={(e) => setCategory(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
              >
                <option value="all">Tất cả danh mục</option>
                <option value="jeans">Quần Bò / Jeans</option>
                <option value="sip_nam">Sịp Nam</option>
                <option value="jogger">Quần Jogger</option>
                <option value="short">Quần Short</option>
                <option value="kaki">Quần Kaki</option>
                <option value="ao">Áo Khoác / Cổ Tàu</option>
              </select>
              <label className="flex items-center gap-1.5 rounded-lg border border-amber-200 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-800 cursor-pointer">
                <input type="checkbox" checked={lowOnly} onChange={(e) => setLowOnly(e.target.checked)} />
                <AlertTriangle className="h-3.5 w-3.5" /> Chỉ hiện sắp hết / hết hàng
              </label>
            </div>
            <div className="text-xs text-slate-500">
              {canEditWarehouse
                ? "💡 Bấm vào ô tồn kho để Nhập/Xuất kho · Quyền non-Admin sẽ tự động ẩn Giá vốn"
                : "👁 Chế độ xem tồn kho khả dụng (QA/Sale — đã ẩn Giá vốn theo phân quyền)"}
            </div>
          </div>

          <div className="flex-1 overflow-auto rounded-xl border border-slate-200 bg-white shadow-sm">
            <table className="w-full text-left text-xs border-collapse">
              <thead className="sticky top-0 z-10 bg-slate-100 text-slate-700 border-b border-slate-200">
                <tr>
                  <th className="px-3 py-2.5 font-bold">Mã & Tên sản phẩm</th>
                  <th className="px-3 py-2.5 font-bold">Màu</th>
                  <th className="px-3 py-2.5 font-bold">Giá lẻ / Combo 2</th>
                  <th className="px-2 py-2.5 text-center font-bold">28 / S</th>
                  <th className="px-2 py-2.5 text-center font-bold">29 / M</th>
                  <th className="px-2 py-2.5 text-center font-bold">30 / L</th>
                  <th className="px-2 py-2.5 text-center font-bold">31 / XL</th>
                  <th className="px-2 py-2.5 text-center font-bold">32 / 2XL</th>
                  <th className="px-2 py-2.5 text-center font-bold">34 / 3XL</th>
                  <th className="px-2 py-2.5 text-center font-bold">36 / 4XL</th>
                  <th className="px-3 py-2.5 text-right font-bold">Tổng / Giữ chỗ</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {(matrixData?.matrix || []).map((row: any, i: number) => {
                  const cols = row.size_scale === "numeric" ? SIZE_COLS_NUMERIC : SIZE_COLS_LETTER;
                  return (
                    <tr key={`${row.product_id}-${row.color}-${i}`} className="hover:bg-slate-50">
                      <td className="px-3 py-2">
                        <div className="font-bold text-slate-900">{row.product_name}</div>
                        <div className="text-[10px] text-slate-400">
                          {row.sku_code} · {row.category}
                          {row.cost_price !== null && row.cost_price !== undefined ? ` · Vốn ${formatVND(row.cost_price)}` : ""}
                        </div>
                      </td>
                      <td className="px-3 py-2 font-medium text-slate-700">{row.color}</td>
                      <td className="px-3 py-2">
                        <div className="font-semibold text-slate-800">{formatVND(row.retail_price)}</div>
                        {row.combo_2_price && (
                          <div className="text-[10px] font-semibold text-emerald-600">
                            Combo 2: {formatVND(row.combo_2_price)}
                          </div>
                        )}
                      </td>
                      {cols.map((sz) => {
                        const cell = row.sizes?.[sz];
                        if (!cell) {
                          return (
                            <td key={sz} className="px-2 py-2 text-center text-slate-300">
                              —
                            </td>
                          );
                        }
                        const avail = cell.available ?? cell.stock;
                        const cls =
                          avail <= 0
                            ? "bg-rose-100 text-rose-700 border-rose-200 font-bold"
                            : avail <= cell.threshold
                            ? "bg-amber-100 text-amber-800 border-amber-200 font-bold"
                            : "bg-emerald-50 text-emerald-700 border-emerald-200 font-semibold";
                        return (
                          <td key={sz} className="px-1.5 py-1.5 text-center">
                            <button
                              disabled={!canEditWarehouse}
                              onClick={() =>
                                canEditWarehouse &&
                                setAdjustTarget({ ...cell, product_name: row.product_name, color: row.color, size: sz })
                              }
                              className={`min-w-[44px] rounded-md border px-2 py-1 text-xs transition ${cls} ${
                                canEditWarehouse ? "hover:scale-105 cursor-pointer" : "cursor-default"
                              }`}
                              title={`Tồn thực: ${cell.stock} | Giữ chỗ: ${cell.reserved} | Khả dụng FB/Zalo: ${avail} | Safety Buffer: ${cell.safety_stock_buffer ?? 3} | Đẩy Shopee/TikTok: ${cell.marketplace_qty ?? Math.max(0, avail - 3)}`}
                            >
                              <span className="block text-[9px] opacity-60">{sz}</span>
                              {avail}
                              <span className="block text-[9px] font-medium text-slate-500">
                                Sàn:{cell.marketplace_qty ?? Math.max(0, avail - 3)}
                              </span>
                              {cell.reserved > 0 && (
                                <span className="block text-[9px] font-bold text-indigo-700">🔒{cell.reserved}</span>
                              )}
                            </button>
                          </td>
                        );
                      })}
                      <td className="px-3 py-2 text-right font-bold text-slate-900">
                        {row.row_total}
                        {row.row_reserved > 0 && (
                          <span className="block text-[10px] font-semibold text-indigo-600">Giữ: {row.row_reserved}</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Tab 2: GHTK Shipments & Extra Carriers + Chatbot #2 */}
      {tab === "ghtk" && (
        <div className="flex flex-1 overflow-hidden">
          <div className="flex flex-1 flex-col overflow-hidden p-4 space-y-3">
            <div className="flex items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-1.5 text-xs">
                {[
                  ["all", "Tất cả"],
                  ["draft", "Giữ chỗ (Nháp)"],
                  ["delivering", "Đang giao"],
                  ["delayed", "Delay / Lỗi"],
                  ["returning", "Đang hoàn"],
                  ["returned", "Hoàn kho"],
                  ["delivered", "Thành công"],
                ].map(([val, lbl]) => (
                  <button
                    key={val}
                    onClick={() => setOrderStatus(val)}
                    className={`rounded-lg px-2.5 py-1.5 font-semibold ${
                      orderStatus === val ? "bg-blue-600 text-white" : "bg-white border border-slate-200 text-slate-600"
                    }`}
                  >
                    {lbl}
                  </button>
                ))}
              </div>
              <button
                onClick={loadOrders}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <RefreshCw className="h-3.5 w-3.5" /> Làm mới
              </button>
            </div>

            <div className="flex-1 overflow-auto rounded-xl border border-slate-200 bg-white shadow-sm">
              <table className="w-full text-left text-xs">
                <thead className="sticky top-0 bg-slate-100 text-slate-700 border-b border-slate-200">
                  <tr>
                    <th className="px-3 py-2.5">Mã đơn / Carrier</th>
                    <th className="px-3 py-2.5">Khách & Địa điểm</th>
                    <th className="px-3 py-2.5">Sản phẩm</th>
                    <th className="px-3 py-2.5 text-right">COD / Ship</th>
                    <th className="px-3 py-2.5">Trạng thái</th>
                    {canEditWarehouse && <th className="px-3 py-2.5">Thao tác / Giả lập Webhook</th>}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {orders.map((o) => {
                    const meta = ORDER_STATUS_META[o.status] || { label: o.status, color: "bg-slate-100" };
                    return (
                      <tr key={o.id} className="hover:bg-slate-50">
                        <td className="px-3 py-2">
                          <div className="flex items-center gap-1">
                            <span className="font-bold text-slate-900">{o.order_code}</span>
                            <span className="rounded bg-slate-200 px-1 py-0.5 text-[9px] font-bold uppercase text-slate-700">
                              {o.carrier || "ghtk"}
                            </span>
                          </div>
                          <div className="font-mono text-[11px] text-indigo-600">
                            {o.shipment?.ghtk_label || o.external_tracking_code || "Chưa đẩy"}
                          </div>
                          <div className="text-[10px] text-slate-400">{o.order_date}</div>
                        </td>
                        <td className="px-3 py-2">
                          <div className="font-semibold text-slate-800">{o.recipient_name}</div>
                          <div className="text-[11px] text-slate-500">
                            {o.recipient_phone} · {o.province}
                          </div>
                        </td>
                        <td className="px-3 py-2 max-w-[180px]">
                          <div className="truncate font-medium text-slate-700">
                            {o.items?.map((it: any) => `${it.sku_name_raw} (x${it.qty})`).join(", ")}
                          </div>
                          {o.stock_reserved && (
                            <span className="rounded bg-indigo-100 px-1.5 py-0.5 text-[10px] font-bold text-indigo-700">
                              🔒 Đang giữ chỗ tồn kho
                            </span>
                          )}
                        </td>
                        <td className="px-3 py-2 text-right">
                          <div className="font-bold text-slate-900">{formatVND(o.cod_amount)}</div>
                          <div className="text-[10px] text-slate-500">Ship: {formatVND(o.ship_fee)}</div>
                          {o.platform_fee_vnd > 0 && (
                            <div className="text-[10px] font-semibold text-amber-700">Phí sàn: {formatVND(o.platform_fee_vnd)}</div>
                          )}
                          {o.sales_channel_name && (
                            <div className="text-[10px] text-indigo-600">{o.sales_channel_name}</div>
                          )}
                        </td>
                        <td className="px-3 py-2">
                          <span className={`inline-block whitespace-nowrap rounded-full px-2 py-0.5 text-[10px] font-bold ${meta.color}`}>
                            {o.shipment ? `[${o.shipment.status_id}] ${o.shipment.status_text}` : meta.label}
                          </span>
                          {o.shipment?.delay_reason && (
                            <div className="mt-0.5 text-[10px] text-amber-700">{o.shipment.delay_reason}</div>
                          )}
                        </td>
                        {canEditWarehouse && (
                          <td className="px-3 py-2">
                            {o.shipment ? (
                              <div className="flex flex-wrap gap-1">
                                <button
                                  onClick={() => handleSimulateGHTK(o.shipment.ghtk_label, 4)}
                                  className="rounded bg-sky-50 border border-sky-200 px-1.5 py-0.5 text-[10px] font-semibold text-sky-700"
                                >
                                  Đang giao
                                </button>
                                <button
                                  onClick={() => handleSimulateGHTK(o.shipment.ghtk_label, 6)}
                                  className="rounded bg-emerald-50 border border-emerald-200 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700"
                                >
                                  Đối soát
                                </button>
                                <button
                                  onClick={() => handleSimulateGHTK(o.shipment.ghtk_label, 10)}
                                  className="rounded bg-amber-50 border border-amber-200 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800"
                                >
                                  Delay
                                </button>
                                <button
                                  onClick={() => handleSimulateGHTK(o.shipment.ghtk_label, 21)}
                                  className="rounded bg-rose-50 border border-rose-200 px-1.5 py-0.5 text-[10px] font-semibold text-rose-700"
                                >
                                  Hoàn kho (21)
                                </button>
                              </div>
                            ) : (
                              <span className="text-slate-400">Đơn ngoài / Nháp</span>
                            )}
                          </td>
                        )}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>

          <aside className="flex w-96 shrink-0 flex-col border-l border-slate-200 bg-white">
            <div className="border-b border-slate-200 bg-gradient-to-r from-emerald-600 to-teal-600 px-4 py-3 text-white">
              <div className="flex items-center gap-2 text-sm font-bold">
                <Bot className="h-4.5 w-4.5" /> Chatbot #2: Trợ lý GHTK & Kho vận
              </div>
              <div className="text-[11px] text-emerald-100">Tra mã vận đơn, lọc đơn delay & đối soát COD</div>
            </div>

            <div className="flex flex-wrap gap-1.5 border-b border-slate-100 bg-slate-50 p-2.5 text-[11px]">
              {[
                "Lọc các đơn GHTK đang bị delay hoặc hoàn hôm nay",
                "Tổng tiền COD đã giao chưa đối soát là bao nhiêu?",
                "Kiểm tra đơn SĐT 0987654007",
                "Tính phí ship GHTK đi Hồ Chí Minh",
              ].map((q) => (
                <button
                  key={q}
                  onClick={() => sendLogisticsChat(q)}
                  className="rounded-full border border-emerald-200 bg-white px-2.5 py-1 text-emerald-800 hover:bg-emerald-50 text-left"
                >
                  {q}
                </button>
              ))}
            </div>

            <div className="flex-1 overflow-y-auto p-3 space-y-3">
              {logChat.map((m, idx) => (
                <div key={idx} className={`flex flex-col ${m.role === "user" ? "items-end" : "items-start"}`}>
                  <div
                    className={`max-w-[92%] rounded-2xl px-3.5 py-2.5 text-xs leading-relaxed ${
                      m.role === "user" ? "bg-emerald-600 text-white rounded-tr-sm" : "bg-slate-100 text-slate-800 rounded-tl-sm"
                    }`}
                  >
                    <RichMessageText text={m.text} dark={m.role === "user"} />
                  </div>
                </div>
              ))}
              {logLoading && <div className="text-xs text-slate-400">Đang truy vấn dữ liệu GHTK...</div>}
            </div>

            <div className="border-t border-slate-200 p-2.5 flex gap-1.5">
              <input
                value={logInput}
                onChange={(e) => setLogInput(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && sendLogisticsChat()}
                placeholder="Nhập mã vận đơn, SĐT hoặc câu hỏi GHTK..."
                className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
              />
              <button onClick={() => sendLogisticsChat()} className="rounded-lg bg-emerald-600 px-3 py-1.5 text-white hover:bg-emerald-700">
                <Send className="h-3.5 w-3.5" />
              </button>
            </div>
          </aside>
        </div>
      )}

      {/* Tab 3: Daily Ledger & Purchase Orders */}
      {tab === "ledger" && canEditWarehouse && (
        <div className="grid flex-1 grid-cols-1 gap-4 overflow-auto p-4 lg:grid-cols-3">
          <div className="lg:col-span-2 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <h2 className="mb-3 text-sm font-bold text-slate-900">Nhật ký Nhập – Xuất – Hoàn – Tồn theo ngày</h2>
            <div className="overflow-auto max-h-[600px]">
              <table className="w-full text-left text-xs">
                <thead className="sticky top-0 bg-slate-100 text-slate-700">
                  <tr>
                    <th className="px-2.5 py-2">Ngày</th>
                    <th className="px-2.5 py-2">Sản phẩm</th>
                    <th className="px-2.5 py-2">Màu / Size</th>
                    <th className="px-2.5 py-2 text-right">Đầu kỳ</th>
                    <th className="px-2.5 py-2 text-right text-emerald-700">Nhập</th>
                    <th className="px-2.5 py-2 text-right text-rose-700">Xuất</th>
                    <th className="px-2.5 py-2 text-right text-blue-700">Hoàn</th>
                    <th className="px-2.5 py-2 text-right font-bold">Cuối kỳ</th>
                    <th className="px-2.5 py-2">Ghi chú</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {ledger.map((l) => (
                    <tr key={l.id} className="hover:bg-slate-50">
                      <td className="px-2.5 py-1.5 font-mono text-[11px]">{l.date}</td>
                      <td className="px-2.5 py-1.5 font-semibold">{l.product_name}</td>
                      <td className="px-2.5 py-1.5">
                        {l.color} · <b>{l.size}</b>
                      </td>
                      <td className="px-2.5 py-1.5 text-right">{l.opening_qty}</td>
                      <td className="px-2.5 py-1.5 text-right font-semibold text-emerald-700">+{l.inbound_qty}</td>
                      <td className="px-2.5 py-1.5 text-right font-semibold text-rose-700">-{l.outbound_qty}</td>
                      <td className="px-2.5 py-1.5 text-right font-semibold text-blue-700">+{l.returned_qty}</td>
                      <td className="px-2.5 py-1.5 text-right font-bold text-slate-900">{l.closing_qty}</td>
                      <td className="px-2.5 py-1.5 text-[11px] text-slate-500">{l.note}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-3">
            <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
              <Factory className="h-4 w-4 text-indigo-600" /> Quản lý Toa hàng / Đặt xưởng may
            </div>
            <div className="space-y-3">
              {pos.map((po) => (
                <div key={po.id} className="rounded-xl border border-indigo-100 bg-indigo-50/40 p-3 text-xs space-y-1">
                  <div className="flex items-center justify-between">
                    <span className="font-bold text-indigo-900">{po.po_code}</span>
                    <span className="rounded-full bg-indigo-100 px-2 py-0.5 text-[10px] font-bold text-indigo-700">
                      {po.status}
                    </span>
                  </div>
                  <div className="font-semibold text-slate-800">{po.factory_name}</div>
                  <div className="text-slate-600">
                    Số lượng: <b>{po.total_qty} sp</b>
                    {po.unit_cost !== null && po.unit_cost !== undefined
                      ? ` × ${formatVND(po.unit_cost)} = ${formatVND(po.total_amount)}`
                      : " (Đã ẩn đơn giá vốn theo quyền Kho)"}
                  </div>
                  {po.deposit_amount !== null && po.deposit_amount !== undefined && (
                    <div className="text-slate-600">
                      Đã cọc: <b className="text-emerald-700">{formatVND(po.deposit_amount)}</b> · Còn lại:{" "}
                      <b className="text-rose-700">{formatVND(po.remaining_amount)}</b>
                    </div>
                  )}
                  <p className="text-[11px] text-slate-500 pt-1">{po.note}</p>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Stock Adjustment Modal */}
      {adjustTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <div className="w-full max-w-md rounded-2xl bg-white p-5 shadow-2xl space-y-3 text-xs">
            <div className="text-sm font-bold text-slate-900">
              Điều chỉnh tồn kho: {adjustTarget.product_name} ({adjustTarget.color} - Size {adjustTarget.size})
            </div>
            <div className="text-slate-500">
              Tồn thực: <b>{adjustTarget.stock}</b> · Đang giữ chỗ: <b>{adjustTarget.reserved}</b>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block font-semibold text-emerald-700">Nhập thêm (+)</label>
                <input
                  type="number"
                  min={0}
                  value={adjInbound}
                  onChange={(e) => setAdjInbound(Number(e.target.value))}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5"
                />
              </div>
              <div>
                <label className="block font-semibold text-rose-700">Xuất kho (-)</label>
                <input
                  type="number"
                  min={0}
                  value={adjOutbound}
                  onChange={(e) => setAdjOutbound(Number(e.target.value))}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5"
                />
              </div>
            </div>
            <div>
              <label className="block font-semibold text-slate-700">Ghi chú phiếu kho</label>
              <input value={adjNote} onChange={(e) => setAdjNote(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5" />
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button onClick={() => setAdjustTarget(null)} className="rounded-lg border border-slate-200 px-3 py-1.5 font-semibold text-slate-600">
                Hủy
              </button>
              <button
                onClick={handleAdjustSave}
                className="inline-flex items-center gap-1 rounded-lg bg-blue-600 px-4 py-1.5 font-semibold text-white hover:bg-blue-700"
              >
                <Plus className="h-3.5 w-3.5" /> Lưu phiếu kho
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
