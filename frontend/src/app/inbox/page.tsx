"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Edit3,
  EyeOff,
  ImagePlus,
  Megaphone,
  PackagePlus,
  PauseCircle,
  PlayCircle,
  Search,
  Send,
  ShieldCheck,
  Sparkles,
  Tag,
  Truck,
  UserCheck,
  XCircle,
  Zap,
} from "lucide-react";
import { apiFetch, formatVND, getStoredUser, ORDER_STATUS_META } from "@/lib/api";
import RichMessageText from "@/components/RichMessageText";

export default function InboxPage() {
  const [conversations, setConversations] = useState<any[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [detail, setDetail] = useState<any>(null);
  const [filterStatus, setFilterStatus] = useState("all");
  const [filterSalesChannel, setFilterSalesChannel] = useState("all");
  const [search, setSearch] = useState("");
  const [channels, setChannels] = useState<any[]>([]);
  const [quickReplies, setQuickReplies] = useState<any[]>([]);
  const [adMappings, setAdMappings] = useState<any[]>([]);
  const [products, setProducts] = useState<any[]>([]);
  const [staffReplyText, setStaffReplyText] = useState("");
  const [showQuickReplies, setShowQuickReplies] = useState(false);
  const [expandedTools, setExpandedTools] = useState<Record<number, boolean>>({});
  const [toast, setToast] = useState<string>("");

  // Simulator state (supports Multi-FB Pages, Zalo OA, Comment Auto-hide, FB Ad Referral & Vision Image)
  const [simOpen, setSimOpen] = useState(false);
  const [simChannel, setSimChannel] = useState<"web_simulator" | "fb_comment" | "zalo_oa">("web_simulator");
  const [simSalesChannelId, setSimSalesChannelId] = useState<string>("");
  const [simAdId, setSimAdId] = useState("");
  const [simImageHint, setSimImageHint] = useState("");
  const [simName, setSimName] = useState("Khách FB Test");
  const [simContent, setSimContent] = useState("");
  const [simTargetCurrent, setSimTargetCurrent] = useState(true);
  const [simSending, setSimSending] = useState(false);

  // QA edit modal
  const [qaEditMsg, setQaEditMsg] = useState<any>(null);
  const [qaCorrected, setQaCorrected] = useState("");
  const [qaErrCat, setQaErrCat] = useState("wrong_size");
  const [qaAddKb, setQaAddKb] = useState(true);

  // Inline Order Builder (supports reserved_stock draft + extra carriers GHTK/GHN/VNPost)
  const [orderForm, setOrderForm] = useState({
    product_id: 1,
    color: "Đen",
    size: "31",
    qty: 2,
    recipient_name: "",
    recipient_phone: "",
    recipient_address: "",
    province: "Hà Nội",
    order_type: "normal",
    carrier: "ghtk",
    external_tracking_code: "",
    note: "",
  });
  const [quotePreview, setQuotePreview] = useState<any>(null);
  const [creatingOrder, setCreatingOrder] = useState(false);

  const notify = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(""), 4200);
  };

  const loadConversations = useCallback(async () => {
    const params = new URLSearchParams();
    if (filterStatus !== "all") params.set("status", filterStatus);
    if (filterSalesChannel !== "all") params.set("sales_channel_id", filterSalesChannel);
    if (search.trim()) params.set("search", search.trim());
    const data = await apiFetch<any[]>(`/api/inbox/conversations?${params.toString()}`);
    setConversations(data);
    if (!selectedId && data.length > 0) setSelectedId(data[0].id);
  }, [filterStatus, filterSalesChannel, search, selectedId]);

  const loadDetail = useCallback(async (id: number) => {
    const d = await apiFetch<any>(`/api/inbox/conversations/${id}`);
    setDetail(d);
    if (d?.customer) {
      setOrderForm((prev) => ({
        ...prev,
        recipient_name: d.customer.full_name || prev.recipient_name,
        recipient_phone: d.customer.phone || prev.recipient_phone,
        recipient_address: d.customer.default_address || prev.recipient_address,
        province: d.customer.province || prev.province || "Hà Nội",
      }));
    }
  }, []);

  useEffect(() => {
    loadConversations();
    apiFetch<any[]>("/api/channels").then(setChannels).catch(() => {});
    apiFetch<any[]>("/api/inbox/quick-replies").then(setQuickReplies).catch(() => {});
    apiFetch<any[]>("/api/inbox/ad-mappings").then(setAdMappings).catch(() => {});
    apiFetch<any>("/api/inventory/matrix")
      .then((res) => {
        const uniq: Record<number, any> = {};
        for (const r of res.matrix || []) {
          if (!uniq[r.product_id]) uniq[r.product_id] = r;
        }
        const list = Object.values(uniq);
        setProducts(list);
        if (list.length > 0) setOrderForm((p) => ({ ...p, product_id: list[0].product_id }));
      })
      .catch(() => {});
  }, [loadConversations]);

  useEffect(() => {
    if (selectedId) loadDetail(selectedId);
  }, [selectedId, loadDetail]);

  useEffect(() => {
    const handler = () => {
      loadConversations();
      if (selectedId) loadDetail(selectedId);
    };
    window.addEventListener("fashion-live-event", handler);
    return () => window.removeEventListener("fashion-live-event", handler);
  }, [loadConversations, loadDetail, selectedId]);

  useEffect(() => {
    if (!orderForm.product_id) return;
    apiFetch("/api/orders/quote", {
      method: "POST",
      body: JSON.stringify({
        items: [{ product_id: Number(orderForm.product_id), color: orderForm.color, size: orderForm.size, qty: Number(orderForm.qty) }],
        province: orderForm.province,
      }),
    })
      .then(setQuotePreview)
      .catch(() => {});
  }, [orderForm.product_id, orderForm.qty, orderForm.province]);

  const handleStaffSend = async () => {
    if (!selectedId || !staffReplyText.trim()) return;
    await apiFetch(`/api/inbox/conversations/${selectedId}/staff-reply`, {
      method: "POST",
      body: JSON.stringify({ content: staffReplyText.trim(), pause_ai_minutes: 30 }),
    });
    setStaffReplyText("");
    notify("Đã gửi tin nhắn & tự động tạm dừng AI 30 phút (chuẩn Pancake)");
    await loadDetail(selectedId);
    await loadConversations();
  };

  const handleChangeAiMode = async (mode: string) => {
    if (!selectedId) return;
    await apiFetch(`/api/inbox/conversations/${selectedId}`, {
      method: "PATCH",
      body: JSON.stringify({ ai_mode: mode }),
    });
    notify(`Đã chuyển chế độ Bot sang: ${mode}`);
    await loadDetail(selectedId);
    await loadConversations();
  };

  const handleQuickQA = async (msg: any, verdict: "accurate" | "critical_error") => {
    await apiFetch("/api/payroll/qa-review", {
      method: "POST",
      body: JSON.stringify({
        message_id: msg.id,
        verdict,
        error_category: verdict === "critical_error" ? "wrong_price" : "none",
        notes: verdict === "accurate" ? "QA xác nhận chính xác từ Livechat" : "QA đánh dấu lỗi nghiêm trọng",
      }),
    });
    notify(
      verdict === "accurate"
        ? "✓ Đã chấm AI Chính xác (+500đ thưởng QA)"
        : "⚠ Đã gắn cờ lỗi nghiêm trọng (+2.000đ thưởng chặn lỗi QA)"
    );
    if (selectedId) await loadDetail(selectedId);
    await loadConversations();
  };

  const handleSaveQAEdit = async () => {
    if (!qaEditMsg) return;
    await apiFetch("/api/payroll/qa-review", {
      method: "POST",
      body: JSON.stringify({
        message_id: qaEditMsg.id,
        verdict: "minor_edit",
        error_category: qaErrCat,
        corrected_reply: qaCorrected,
        add_to_kb: qaAddKb,
        notes: "Đã sửa mẫu & cập nhật kho tri thức",
      }),
    });
    setQaEditMsg(null);
    notify("Đã lưu câu sửa QA & nạp vào Kho tri thức RAG để AI học lại!");
    if (selectedId) await loadDetail(selectedId);
  };

  const handleApproveDraft = async (msg: any) => {
    await apiFetch(`/api/inbox/messages/${msg.id}/approve`, {
      method: "POST",
      body: JSON.stringify({}),
    });
    notify("Đã duyệt 1-click & gửi tin nhắn tới khách hàng Facebook!");
    if (selectedId) await loadDetail(selectedId);
  };

  const handleImageFileUpload = (file: File | undefined) => {
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === "string") {
        setSimImageHint(reader.result);
        notify(`📷 Đã đính kèm ảnh "${file.name}" cho OpenAI gpt-4o-mini Vision`);
      }
    };
    reader.readAsDataURL(file);
  };

  const handleSimulateCustomer = async (
    presetText?: string,
    presetChannel?: "web_simulator" | "fb_comment" | "zalo_oa",
    presetAdId?: string,
    presetImage?: string,
    forceNewThread?: boolean
  ) => {
    const content = (presetText ?? simContent).trim();
    const channel = presetChannel ?? simChannel;
    const adId = presetAdId ?? simAdId;
    const img = presetImage ?? simImageHint;
    if (!content && !img) return;
    setSimSending(true);
    try {
      const res = await apiFetch<any>("/api/inbox/simulator/send", {
        method: "POST",
        body: JSON.stringify({
          conversation_id: !forceNewThread && simTargetCurrent && selectedId ? selectedId : null,
          customer_name: channel === "zalo_oa" && forceNewThread ? "Khách Zalo OA Mới" : simName,
          channel,
          sales_channel_id: simSalesChannelId ? Number(simSalesChannelId) : null,
          fb_ad_id: adId,
          post_title: channel === "fb_comment" ? "Livestream Quần Bò QJ003 Thêu Sale Combo 600k" : "",
          content: content || "Cái mẫu trong ảnh này bao tiền vậy shop?",
          attachments: img ? [img] : [],
        }),
      });
      setSimContent("");
      setSimImageHint("");
      setSelectedId(res.conversation_id);
      if (res.suggested_order) {
        setOrderForm((prev) => ({
          ...prev,
          product_id: res.suggested_order.product_id || prev.product_id,
          color: res.suggested_order.color || prev.color,
          size: res.suggested_order.size || prev.size,
          qty: res.suggested_order.qty || prev.qty,
          recipient_phone: res.suggested_order.phone || prev.recipient_phone,
          province: res.suggested_order.province || prev.province,
          recipient_address: res.suggested_order.address || prev.recipient_address,
        }));
      }
      notify(
        res.is_hidden_comment
          ? "🛡 Phát hiện SĐT trong comment → Đã TỰ ĐỘNG ẨN & AI tạo phản hồi!"
          : res.hybrid_gate_reason
          ? `🤖 ${res.hybrid_gate_reason}`
          : "🤖 AI đã phản hồi!"
      );
      await loadConversations();
      await loadDetail(res.conversation_id);
    } finally {
      setSimSending(false);
    }
  };

  const handleCreateOrder = async (dispatchNow: boolean) => {
    setCreatingOrder(true);
    const u = getStoredUser();
    try {
      const res = await apiFetch<any>("/api/orders", {
        method: "POST",
        body: JSON.stringify({
          recipient_name: orderForm.recipient_name || "Khách FB",
          recipient_phone: orderForm.recipient_phone || "0988111222",
          recipient_address: orderForm.recipient_address || orderForm.province,
          province: orderForm.province,
          items: [{ product_id: Number(orderForm.product_id), color: orderForm.color, size: orderForm.size, qty: Number(orderForm.qty) }],
          conversation_id: selectedId,
          customer_id: detail?.customer?.id,
          staff_code_raw: u?.staff_code || "QA",
          source: "hybrid",
          order_type: orderForm.order_type,
          carrier: orderForm.carrier,
          external_tracking_code: orderForm.external_tracking_code,
          note: orderForm.note,
          push_ghtk_now: dispatchNow,
        }),
      });
      notify(
        dispatchNow
          ? orderForm.carrier === "ghtk"
            ? `🚚 Đã tạo đơn ${res.order_code} & đẩy GHTK (${res.shipment?.ghtk_label}) — Đã trừ tồn thực!`
            : `📦 Đã tạo đơn gửi ngoài ${orderForm.carrier.toUpperCase()} (${res.external_tracking_code}) — Đã trừ tồn thực!`
          : `🔒 Đã lưu đơn nháp ${res.order_code} & GIỮ CHỖ TẠM tồn kho (tránh bán âm)!`
      );
      if (selectedId) await loadDetail(selectedId);
    } catch (e: any) {
      notify(`Lỗi tạo đơn: ${e.message}`);
    } finally {
      setCreatingOrder(false);
    }
  };

  const handlePushExistingDraft = async (orderId: number) => {
    const res = await apiFetch<any>(`/api/orders/${orderId}/push-ghtk`, { method: "POST" });
    notify(`🚚 Đã giải phóng giữ chỗ & đẩy GHTK (${res.ghtk_label})!`);
    if (selectedId) await loadDetail(selectedId);
  };

  const handleCancelOrder = async (orderId: number) => {
    const res = await apiFetch<any>(`/api/orders/${orderId}/cancel`, { method: "POST" });
    notify(`Đã hủy đơn ${res.order_code} và nhả lại +${res.released_qty} tồn kho giữ chỗ!`);
    if (selectedId) await loadDetail(selectedId);
  };

  return (
    <div className="flex h-full flex-col">
      <header className="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-2.5 shadow-sm">
        <div className="flex items-center gap-3">
          <h1 className="text-base font-bold text-slate-900">Hội thoại Fanpage & Rà soát AI (Pancake UI)</h1>
          <span className="rounded-full bg-indigo-50 px-2.5 py-0.5 text-xs font-semibold text-indigo-700">
            OpenAI gpt-4o-mini · Vision · Hybrid Gate ≥92%
          </span>
        </div>
        <div className="flex items-center gap-2">
          {toast && (
            <div className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white shadow">
              {toast}
            </div>
          )}
          <button
            onClick={() => setSimOpen(!simOpen)}
            className="flex items-center gap-1.5 rounded-lg bg-gradient-to-r from-indigo-600 to-blue-600 px-3 py-1.5 text-xs font-semibold text-white shadow hover:opacity-95"
          >
            <Zap className="h-3.5 w-3.5" />
            {simOpen ? "Đóng Giả lập Khách FB" : "Mở Giả lập Khách FB (Vision + Ads)"}
          </button>
        </div>
      </header>

      {/* Simulator Strip (with FB Ad Referral & Image Vision test) */}
      {simOpen && (
        <div className="border-b border-indigo-200 bg-indigo-50/90 px-4 py-3 space-y-2">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="font-bold text-indigo-900">🎭 Đóng vai Khách FB:</span>
            <select
              value={simChannel}
              onChange={(e) => setSimChannel(e.target.value as any)}
              className="rounded-md border border-indigo-300 bg-white px-2 py-1 text-xs"
            >
              <option value="web_simulator">FB Messenger</option>
              <option value="fb_comment">FB Comment (Ẩn SĐT)</option>
              <option value="zalo_oa">Zalo OA</option>
            </select>
            <select
              value={simSalesChannelId}
              onChange={(e) => setSimSalesChannelId(e.target.value)}
              className="rounded-md border border-indigo-300 bg-white px-2 py-1 text-xs"
            >
              <option value="">Kênh mặc định</option>
              {channels
                .filter((ch) => ch.platform === "facebook" || ch.platform === "zalo_oa")
                .map((ch) => (
                  <option key={ch.id} value={String(ch.id)}>
                    {ch.name}
                  </option>
                ))}
            </select>
            <select
              value={simAdId}
              onChange={(e) => setSimAdId(e.target.value)}
              className="rounded-md border border-indigo-300 bg-white px-2 py-1 text-xs"
            >
              <option value="">Không kèm Ad Referral</option>
              {adMappings.map((a) => (
                <option key={a.id} value={a.ad_or_post_id}>
                  📢 {a.ad_or_post_id} → {a.product_name}
                </option>
              ))}
            </select>
            <label className="inline-flex cursor-pointer items-center gap-1 rounded-md border border-indigo-300 bg-white px-2 py-1 text-xs font-semibold text-indigo-700 hover:bg-indigo-100">
              <ImagePlus className="h-3.5 w-3.5" />
              {simImageHint ? "✓ Đã chọn ảnh Vision" : "Gửi ảnh mẫu"}
              <input type="file" accept="image/*" className="hidden" onChange={(e) => handleImageFileUpload(e.target.files?.[0])} />
            </label>
            <label className="flex items-center gap-1 text-indigo-800">
              <input type="checkbox" checked={simTargetCurrent} onChange={(e) => setSimTargetCurrent(e.target.checked)} />
              Hội thoại đang mở
            </label>
            {!simTargetCurrent && (
              <input
                value={simName}
                onChange={(e) => setSimName(e.target.value)}
                placeholder="Tên khách mới"
                className="w-32 rounded-md border border-indigo-300 bg-white px-2 py-1 text-xs"
              />
            )}
            <div className="flex flex-1 gap-1.5 min-w-[240px]">
              <input
                value={simContent}
                onChange={(e) => setSimContent(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && handleSimulateCustomer()}
                placeholder="Nhập tin nhắn khách..."
                className="flex-1 rounded-md border border-indigo-300 bg-white px-3 py-1.5 text-xs"
              />
              <button
                disabled={simSending}
                onClick={() => handleSimulateCustomer()}
                className="rounded-md bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                {simSending ? "Đang xử lý..." : "Gửi như Khách"}
              </button>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
            <span className="font-medium text-indigo-700">Test nhanh Pilot v2:</span>
            <button
              onClick={() => handleSimulateCustomer("Mẫu này bao nhiêu tiền shop? Mình cao 1m70 nặng 68kg", "web_simulator", "AD_QJ003_THEU_01", "")}
              className="rounded-full bg-white px-2.5 py-0.5 text-indigo-700 border border-indigo-200 hover:bg-indigo-100"
            >
              1. Bấm Quảng cáo FB (`AD_QJ003_THEU_01`) + hỏi size
            </button>
            <button
              onClick={() => handleSimulateCustomer("Cái mẫu trong ảnh chụp màn hình này còn size XL không shop?", "web_simulator", "", "https://demo.shop/images/sip_nam_adidas_den.jpg")}
              className="rounded-full bg-white px-2.5 py-0.5 text-purple-700 border border-purple-200 hover:bg-purple-50"
            >
              2. Gửi ảnh mẫu (Test gpt-4o-mini Vision)
            </button>
            <button
              onClick={() => handleSimulateCustomer("Chốt 2 quần QJ003 thêu size 31 0912345888 gửi Cầu Giấy Hà Nội", "fb_comment", "AD_QJ003_THEU_01", "")}
              className="rounded-full bg-white px-2.5 py-0.5 text-rose-700 border border-rose-200 hover:bg-rose-50"
            >
              3. Comment chốt đơn SĐT (Ẩn + Hybrid chờ duyệt)
            </button>
            <button
              onClick={() => handleSimulateCustomer("Kiểm tra đơn SĐT 0987654007 trên GHTK đến đâu rồi?", "web_simulator", "", "")}
              className="rounded-full bg-white px-2.5 py-0.5 text-emerald-700 border border-emerald-200 hover:bg-emerald-50"
            >
              4. Tra đơn GHTK (Bot #2)
            </button>
            <button
              onClick={() => handleSimulateCustomer("Shop ơi qua Zalo OA mua 2 quần QJ003 size 31 có giá combo 600k không?", "zalo_oa", "", "", true)}
              className="rounded-full bg-white px-2.5 py-0.5 text-sky-700 border border-sky-200 hover:bg-sky-50"
            >
              5. Khách Zalo OA mới (Test Round-Robin)
            </button>
          </div>
        </div>
      )}

      {/* 3-Column Pancake Layout */}
      <div className="flex flex-1 overflow-hidden">
        {/* Column 1: Conversations */}
        <section className="flex w-72 shrink-0 flex-col border-r border-slate-200 bg-white">
          <div className="border-b border-slate-200 p-2.5 space-y-2">
            <div className="relative">
              <Search className="absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Tìm khách, SĐT, nội dung..."
                className="w-full rounded-lg border border-slate-200 bg-slate-50 py-1.5 pl-8 pr-2.5 text-xs focus:bg-white focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
            </div>
            <select
              value={filterSalesChannel}
              onChange={(e) => setFilterSalesChannel(e.target.value)}
              className="w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-semibold text-slate-700"
            >
              <option value="all">🌐 Tất cả Fanpage & Zalo OA</option>
              {channels
                .filter((ch) => ch.platform === "facebook" || ch.platform === "zalo_oa")
                .map((ch) => (
                  <option key={ch.id} value={String(ch.id)}>
                    {ch.platform === "zalo_oa" ? "💬 " : "📘 "}
                    {ch.name}
                  </option>
                ))}
            </select>
            <div className="flex gap-1 overflow-x-auto text-[11px]">
              {[
                ["all", "Tất cả"],
                ["pending_qa", "Cần duyệt/QA"],
                ["handed_off", "Chuyển người"],
                ["open", "Đang mở"],
              ].map(([val, lbl]) => (
                <button
                  key={val}
                  onClick={() => setFilterStatus(val)}
                  className={`shrink-0 rounded-md px-2 py-1 font-medium ${
                    filterStatus === val ? "bg-blue-600 text-white" : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                  }`}
                >
                  {lbl}
                </button>
              ))}
            </div>
          </div>

          <div className="flex-1 overflow-y-auto divide-y divide-slate-100">
            {conversations.map((c) => {
              const active = c.id === selectedId;
              return (
                <button
                  key={c.id}
                  onClick={() => setSelectedId(c.id)}
                  className={`w-full text-left px-3 py-2.5 transition-colors ${
                    active ? "bg-blue-50 border-l-4 border-l-blue-600" : "hover:bg-slate-50"
                  }`}
                >
                  <div className="flex items-center justify-between gap-1">
                    <span className="truncate text-xs font-bold text-slate-900">
                      {c.customer?.full_name || "Khách hàng"}
                    </span>
                    <span className="shrink-0 text-[10px] text-slate-400">
                      {c.channel === "zalo_oa" ? "💙 Zalo" : c.channel === "fb_comment" ? "💬 CMT" : "⚡ FB"}
                    </span>
                  </div>
                  <p className="mt-0.5 line-clamp-2 text-[11px] text-slate-600">{c.last_message_preview}</p>
                  <div className="mt-1.5 flex flex-wrap items-center gap-1">
                    {c.sales_channel_code && (
                      <span className="rounded bg-sky-100 px-1.5 py-0.5 text-[10px] font-semibold text-sky-800">
                        {c.sales_channel_code.replace("FB_PAGE_", "FB ").replace("ZALO_OA_SHOP", "Zalo OA")}
                      </span>
                    )}
                    {c.assigned_staff_name && (
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-700">
                        👤 {c.assigned_staff_name.split(" ")[0]}
                      </span>
                    )}
                    <span
                      className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                        c.ai_mode === "hybrid"
                          ? "bg-indigo-100 text-indigo-700"
                          : c.ai_mode === "auto_pilot"
                          ? "bg-emerald-100 text-emerald-700"
                          : c.ai_mode === "co_pilot"
                          ? "bg-amber-100 text-amber-800"
                          : "bg-rose-100 text-rose-700"
                      }`}
                    >
                      {c.ai_mode === "hybrid" ? "Hybrid" : c.ai_mode === "auto_pilot" ? "Auto" : c.ai_mode === "co_pilot" ? "Co-pilot" : "Nhân viên"}
                    </span>
                    {c.pending_draft_count > 0 && (
                      <span className="rounded bg-amber-200 px-1.5 py-0.5 text-[10px] font-bold text-amber-900">
                        {c.pending_draft_count} Chờ duyệt
                      </span>
                    )}
                    {c.fb_ad_id && (
                      <span className="rounded bg-blue-100 px-1.5 py-0.5 text-[10px] font-semibold text-blue-700">
                        📢 Ads
                      </span>
                    )}
                  </div>
                </button>
              );
            })}
          </div>
        </section>

        {/* Column 2: Chat Stream & QA Controls */}
        <section className="flex flex-1 flex-col bg-slate-50 overflow-hidden">
          {detail ? (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-white px-4 py-2.5">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-bold text-slate-900">{detail.customer?.full_name}</span>
                    <span className="text-xs text-slate-500">{detail.customer?.phone || "Chưa có SĐT"}</span>
                    {detail.sales_channel_name && (
                      <span className="rounded bg-sky-100 px-2 py-0.5 text-[10px] font-bold text-sky-800">
                        {detail.sales_channel_name}
                      </span>
                    )}
                    {detail.assigned_staff_name && (
                      <span className="rounded bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800">
                        Round-Robin: {detail.assigned_staff_name}
                      </span>
                    )}
                    {detail.fb_ad_id && (
                      <span className="inline-flex items-center gap-1 rounded bg-indigo-100 px-2 py-0.5 text-[10px] font-bold text-indigo-700">
                        <Megaphone className="h-3 w-3" /> Ad: {detail.fb_ad_id}
                      </span>
                    )}
                  </div>
                  <div className="mt-1 flex flex-wrap gap-1">
                    {(detail.tags || []).map((t: string) => (
                      <span key={t} className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-medium text-slate-700">
                        <Tag className="h-2.5 w-2.5" /> {t}
                      </span>
                    ))}
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-1 text-xs">
                  {[
                    ["hybrid", "Hybrid ≥92%", Sparkles],
                    ["co_pilot", "Co-pilot", ShieldCheck],
                    ["auto_pilot", "Auto-pilot", PlayCircle],
                    ["paused_by_human", "Tạm dừng AI", PauseCircle],
                  ].map(([mode, lbl, Icon]: any) => (
                    <button
                      key={mode}
                      onClick={() => handleChangeAiMode(mode)}
                      className={`inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[11px] font-semibold transition ${
                        detail.ai_mode === mode ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                      }`}
                    >
                      <Icon className="h-3 w-3" /> {lbl}
                    </button>
                  ))}
                </div>
              </div>

              <div className="flex-1 overflow-y-auto p-4 space-y-4">
                {(detail.messages || []).map((m: any) => {
                  const isCust = m.sender_type === "customer";
                  const isAi = m.sender_type.startsWith("ai_");
                  return (
                    <div key={m.id} className={`flex flex-col ${isCust ? "items-start" : "items-end"}`}>
                      <div className="mb-1 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-500">
                        {isCust ? (
                          <span className="font-semibold text-slate-700">{detail.customer?.full_name}</span>
                        ) : isAi ? (
                          <span className="inline-flex items-center gap-1 font-semibold text-indigo-700">
                            <Bot className="h-3.5 w-3.5" />
                            {m.sender_type === "ai_logistics" ? "Chatbot #2 (GHTK)" : "Chatbot #1 (Sales · gpt-4o-mini)"}
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 font-semibold text-emerald-700">
                            <UserCheck className="h-3.5 w-3.5" /> Nhân viên trực Page
                          </span>
                        )}
                        {m.ai_confidence && (
                          <span
                            className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${
                              m.ai_confidence >= 0.85 ? "bg-emerald-100 text-emerald-700" : "bg-amber-100 text-amber-800"
                            }`}
                          >
                            Độ tự tin {Math.round(m.ai_confidence * 100)}%
                          </span>
                        )}
                        {m.is_hidden_comment && (
                          <span className="inline-flex items-center gap-1 rounded bg-rose-100 px-1.5 py-0.5 text-[10px] font-semibold text-rose-700">
                            <EyeOff className="h-3 w-3" /> Đã ẩn comment chứa SĐT
                          </span>
                        )}
                        {m.draft_status === "pending_approval" && (
                          <span className="rounded bg-amber-200 px-1.5 py-0.5 text-[10px] font-bold text-amber-900">
                            ⏳ Nháp Hybrid/Co-pilot chờ QA duyệt
                          </span>
                        )}
                      </div>

                      <div
                        className={`max-w-[82%] rounded-2xl px-4 py-2.5 text-sm shadow-sm ${
                          isCust
                            ? "bg-white text-slate-800 border border-slate-200 rounded-tl-sm"
                            : isAi
                            ? m.draft_status === "pending_approval"
                              ? "bg-amber-50 text-slate-900 border-2 border-dashed border-amber-400 rounded-tr-sm"
                              : "bg-indigo-600 text-white rounded-tr-sm"
                            : "bg-emerald-600 text-white rounded-tr-sm"
                        }`}
                      >
                        {m.attachments?.length > 0 && (
                          <div className="mb-2 rounded-lg bg-slate-100 px-2.5 py-1.5 text-[11px] font-medium text-indigo-700">
                            📷 Khách đính kèm {m.attachments.length} ảnh sản phẩm (đã phân tích Vision)
                          </div>
                        )}
                        <RichMessageText text={m.content} dark={!isCust && m.draft_status !== "pending_approval"} />
                      </div>

                      {isAi && (
                        <div className="mt-1.5 max-w-[82%] space-y-1.5">
                          <div className="flex flex-wrap items-center justify-end gap-1.5 text-[11px]">
                            {m.tool_calls?.length > 0 && (
                              <button
                                onClick={() => setExpandedTools((p) => ({ ...p, [m.id]: !p[m.id] }))}
                                className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-0.5 text-slate-600 hover:bg-slate-100"
                              >
                                {expandedTools[m.id] ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
                                {m.tool_calls.length} Tool đã gọi
                              </button>
                            )}
                            {m.draft_status === "pending_approval" && (
                              <button
                                onClick={() => handleApproveDraft(m)}
                                className="rounded-md bg-amber-600 px-2.5 py-0.5 font-semibold text-white hover:bg-amber-700"
                              >
                                ✓ Duyệt 1-click & Gửi FB
                              </button>
                            )}
                            {m.qa_review ? (
                              <span className="inline-flex items-center gap-1 rounded-md bg-emerald-50 border border-emerald-200 px-2 py-0.5 font-semibold text-emerald-700">
                                <CheckCircle2 className="h-3 w-3" /> QA: {m.qa_review.verdict}
                                {m.qa_review.audit_status && m.qa_review.audit_status !== "pending" && (
                                  <span className="ml-1 text-[10px]">({m.qa_review.audit_status})</span>
                                )}
                              </span>
                            ) : (
                              <>
                                <button
                                  onClick={() => handleQuickQA(m, "accurate")}
                                  className="inline-flex items-center gap-1 rounded-md bg-emerald-50 border border-emerald-200 px-2 py-0.5 font-medium text-emerald-700 hover:bg-emerald-100"
                                >
                                  <CheckCircle2 className="h-3 w-3" /> QA Đúng
                                </button>
                                <button
                                  onClick={() => {
                                    setQaEditMsg(m);
                                    setQaCorrected(m.content);
                                  }}
                                  className="inline-flex items-center gap-1 rounded-md bg-blue-50 border border-blue-200 px-2 py-0.5 font-medium text-blue-700 hover:bg-blue-100"
                                >
                                  <Edit3 className="h-3 w-3" /> Sửa & Dạy AI
                                </button>
                                <button
                                  onClick={() => handleQuickQA(m, "critical_error")}
                                  className="inline-flex items-center gap-1 rounded-md bg-rose-50 border border-rose-200 px-2 py-0.5 font-medium text-rose-700 hover:bg-rose-100"
                                >
                                  <AlertTriangle className="h-3 w-3" /> Sai giá/tồn
                                </button>
                              </>
                            )}
                          </div>
                          {expandedTools[m.id] && (
                            <div className="rounded-xl border border-slate-200 bg-slate-900 p-2.5 text-[11px] font-mono text-emerald-300 overflow-x-auto">
                              {m.tool_calls.map((tc: any, idx: number) => (
                                <div key={idx} className="mb-1.5 last:mb-0">
                                  <span className="text-sky-400">▶ {tc.tool}</span>({JSON.stringify(tc.args)}) →{" "}
                                  <span className="text-amber-200">{JSON.stringify(tc.result)}</span>
                                </div>
                              ))}
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>

              <div className="relative border-t border-slate-200 bg-white p-3">
                {showQuickReplies && (
                  <div className="absolute bottom-full left-3 right-3 mb-2 rounded-xl border border-slate-200 bg-white p-2 shadow-xl">
                    <div className="mb-1.5 px-2 text-xs font-bold text-slate-600">⚡ Tin nhắn trả lời nhanh</div>
                    <div className="grid grid-cols-1 gap-1 max-h-48 overflow-y-auto">
                      {quickReplies.map((qr) => (
                        <button
                          key={qr.id}
                          onClick={() => {
                            setStaffReplyText(qr.content);
                            setShowQuickReplies(false);
                          }}
                          className="flex items-start gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs hover:bg-blue-50"
                        >
                          <span className="shrink-0 rounded bg-blue-100 px-1.5 py-0.5 font-mono font-bold text-blue-700">
                            {qr.shortcut}
                          </span>
                          <div>
                            <div className="font-semibold text-slate-800">{qr.title}</div>
                            <div className="line-clamp-1 text-slate-500">{qr.content}</div>
                          </div>
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                <div className="flex items-center gap-2">
                  <button
                    onClick={() => setShowQuickReplies(!showQuickReplies)}
                    className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                  >
                    /Mẫu
                  </button>
                  <input
                    value={staffReplyText}
                    onChange={(e) => {
                      setStaffReplyText(e.target.value);
                      if (e.target.value === "/") setShowQuickReplies(true);
                    }}
                    onKeyDown={(e) => e.key === "Enter" && handleStaffSend()}
                    placeholder="Nhắn trực tiếp (tự tạm dừng AI 30 phút giống Pancake)..."
                    className="flex-1 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm focus:bg-white focus:outline-none focus:ring-2 focus:ring-blue-500"
                  />
                  <button
                    onClick={handleStaffSend}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700"
                  >
                    <Send className="h-4 w-4" /> Gửi
                  </button>
                </div>
              </div>
            </>
          ) : (
            <div className="flex flex-1 items-center justify-center text-sm text-slate-400">
              Chọn một hội thoại bên trái để bắt đầu
            </div>
          )}
        </section>

        {/* Column 3: Customer CRM + Order Builder with Reserved Stock & Carrier Picker */}
        <aside className="flex w-80 shrink-0 flex-col border-l border-slate-200 bg-white overflow-y-auto p-3.5 space-y-4">
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
            <div className="flex items-center justify-between">
              <h2 className="text-xs font-bold uppercase tracking-wider text-slate-500">Hồ sơ khách hàng</h2>
              <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-700">
                {detail?.customer?.total_orders || 0} đơn · {detail?.customer?.returned_orders || 0} hoàn
              </span>
            </div>
            <div className="mt-2 text-sm font-bold text-slate-900">{detail?.customer?.full_name || "—"}</div>
            <div className="text-xs text-slate-600">SĐT: {detail?.customer?.phone || "Chưa có"}</div>
            <div className="text-xs text-slate-500">Khu vực: {detail?.customer?.province || "—"}</div>
          </div>

          <div className="rounded-xl border border-blue-200 bg-blue-50/40 p-3 space-y-2.5">
            <div className="flex items-center gap-1.5 text-xs font-bold text-blue-900">
              <PackagePlus className="h-4 w-4 text-blue-600" />
              Tạo đơn (Giữ chỗ tạm) & Đẩy Vận Chuyển
            </div>

            <div className="space-y-2 text-xs">
              <div>
                <label className="block text-[11px] font-medium text-slate-600">Sản phẩm</label>
                <select
                  value={orderForm.product_id}
                  onChange={(e) => setOrderForm({ ...orderForm, product_id: Number(e.target.value) })}
                  className="mt-0.5 w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs"
                >
                  {products.map((p) => (
                    <option key={p.product_id} value={p.product_id}>
                      {p.product_name} ({formatVND(p.retail_price)})
                    </option>
                  ))}
                </select>
              </div>

              <div className="grid grid-cols-3 gap-1.5">
                <div>
                  <label className="block text-[11px] text-slate-600">Màu</label>
                  <input
                    value={orderForm.color}
                    onChange={(e) => setOrderForm({ ...orderForm, color: e.target.value })}
                    className="mt-0.5 w-full rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-slate-600">Size</label>
                  <input
                    value={orderForm.size}
                    onChange={(e) => setOrderForm({ ...orderForm, size: e.target.value })}
                    className="mt-0.5 w-full rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-slate-600">SL</label>
                  <input
                    type="number"
                    min={1}
                    value={orderForm.qty}
                    onChange={(e) => setOrderForm({ ...orderForm, qty: Number(e.target.value) })}
                    className="mt-0.5 w-full rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs"
                  />
                </div>
              </div>

              <div className="grid grid-cols-2 gap-1.5">
                <div>
                  <label className="block text-[11px] text-slate-600">Đơn vị vận chuyển</label>
                  <select
                    value={orderForm.carrier}
                    onChange={(e) => setOrderForm({ ...orderForm, carrier: e.target.value })}
                    className="mt-0.5 w-full rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs font-semibold"
                  >
                    <option value="ghtk">GHTK (Tự động API)</option>
                    <option value="ghn">GHN (Gửi ngoài)</option>
                    <option value="vnpost">Bưu điện (VNPost)</option>
                  </select>
                </div>
                <div>
                  <label className="block text-[11px] text-slate-600">Loại đơn</label>
                  <select
                    value={orderForm.order_type}
                    onChange={(e) => setOrderForm({ ...orderForm, order_type: e.target.value })}
                    className="mt-0.5 w-full rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs"
                  >
                    <option value="normal">Đơn bán mới</option>
                    <option value="exchange">Đơn đổi (COD 30k)</option>
                  </select>
                </div>
              </div>

              <select
                value={orderForm.province}
                onChange={(e) => setOrderForm({ ...orderForm, province: e.target.value })}
                className="w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs"
              >
                {["Hà Nội", "Hồ Chí Minh", "Đà Nẵng", "Hải Phòng", "Đồng Nai", "Bình Dương", "Nghệ An", "Bắc Ninh"].map((pr) => (
                  <option key={pr} value={pr}>
                    Tỉnh/TP: {pr}
                  </option>
                ))}
              </select>

              <input
                value={orderForm.recipient_phone}
                onChange={(e) => setOrderForm({ ...orderForm, recipient_phone: e.target.value })}
                placeholder="SĐT người nhận"
                className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
              />
              <input
                value={orderForm.recipient_address}
                onChange={(e) => setOrderForm({ ...orderForm, recipient_address: e.target.value })}
                placeholder="Địa chỉ giao hàng chi tiết"
                className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
              />

              {quotePreview && (
                <div className="rounded-lg bg-white p-2.5 border border-blue-200 space-y-1">
                  <div className="flex justify-between">
                    <span className="text-slate-500">Tiền hàng:</span>
                    <span className="font-semibold">{formatVND(quotePreview.subtotal)}</span>
                  </div>
                  {quotePreview.items?.[0]?.combo_applied && (
                    <div className="text-[11px] font-semibold text-emerald-600">
                      ✨ {quotePreview.items[0].combo_applied} (Tiết kiệm {formatVND(quotePreview.items[0].savings)})
                    </div>
                  )}
                  <div className="flex justify-between border-t border-slate-100 pt-1 text-sm font-bold text-blue-700">
                    <span>Tổng thu COD:</span>
                    <span>{orderForm.order_type === "exchange" ? "30.000đ" : formatVND(quotePreview.cod_total)}</span>
                  </div>
                </div>
              )}

              <div className="flex gap-1.5 pt-1">
                <button
                  disabled={creatingOrder}
                  onClick={() => handleCreateOrder(true)}
                  className="flex-1 inline-flex items-center justify-center gap-1.5 rounded-lg bg-emerald-600 py-2 text-xs font-bold text-white shadow hover:bg-emerald-700 disabled:opacity-50"
                >
                  <Truck className="h-3.5 w-3.5" /> {orderForm.carrier === "ghtk" ? "Đẩy GHTK ngay" : `Gửi ${orderForm.carrier.toUpperCase()}`}
                </button>
                <button
                  disabled={creatingOrder}
                  onClick={() => handleCreateOrder(false)}
                  className="rounded-lg border border-amber-300 bg-amber-50 px-2.5 py-2 text-xs font-semibold text-amber-900 hover:bg-amber-100"
                  title="Tạo đơn nháp và khóa giữ chỗ tồn kho (reserved_stock)"
                >
                  Giữ chỗ
                </button>
              </div>
            </div>
          </div>

          <div>
            <h3 className="mb-2 text-xs font-bold uppercase tracking-wider text-slate-500">Đơn hàng gần đây</h3>
            <div className="space-y-2">
              {(detail?.orders || []).length === 0 ? (
                <div className="rounded-lg border border-dashed border-slate-200 p-3 text-center text-xs text-slate-400">
                  Chưa có đơn hàng nào
                </div>
              ) : (
                detail.orders.map((o: any) => {
                  const meta = ORDER_STATUS_META[o.status] || { label: o.status, color: "bg-slate-100 text-slate-700" };
                  return (
                    <div key={o.id} className="rounded-lg border border-slate-200 p-2.5 text-xs space-y-1.5">
                      <div className="flex items-center justify-between">
                        <span className="font-bold text-slate-800">{o.order_code}</span>
                        <span className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${meta.color}`}>
                          {meta.label}
                        </span>
                      </div>
                      <div className="text-slate-600">{(o.items || []).join(", ")}</div>
                      <div className="flex justify-between text-[11px]">
                        <span className="font-mono text-indigo-600">
                          [{(o.carrier || "ghtk").toUpperCase()}] {o.ghtk_label || "Chờ đẩy"}
                        </span>
                        <span className="font-bold text-slate-900">{formatVND(o.cod_amount)}</span>
                      </div>
                      {o.status === "draft" && (
                        <div className="flex gap-1.5 pt-1">
                          <button
                            onClick={() => handlePushExistingDraft(o.id)}
                            className="flex-1 rounded bg-emerald-600 py-1 text-[11px] font-bold text-white hover:bg-emerald-700"
                          >
                            Đẩy GHTK
                          </button>
                          <button
                            onClick={() => handleCancelOrder(o.id)}
                            className="inline-flex items-center gap-0.5 rounded bg-rose-50 border border-rose-200 px-2 py-1 text-[11px] font-semibold text-rose-700"
                          >
                            <XCircle className="h-3 w-3" /> Hủy
                          </button>
                        </div>
                      )}
                    </div>
                  );
                })
              )}
            </div>
          </div>
        </aside>
      </div>

      {/* QA Edit Modal */}
      {qaEditMsg && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <div className="w-full max-w-lg rounded-2xl bg-white p-5 shadow-2xl space-y-3">
            <div className="flex items-center gap-2 text-base font-bold text-slate-900">
              <Sparkles className="h-5 w-5 text-blue-600" /> Rà soát QA & Sửa câu trả lời AI
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700">Phân loại lỗi AI</label>
              <select
                value={qaErrCat}
                onChange={(e) => setQaErrCat(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
              >
                <option value="tone">Chỉnh giọng điệu tự nhiên hơn</option>
                <option value="wrong_size">Tư vấn sai size</option>
                <option value="wrong_price">Báo sai giá / thiếu combo</option>
                <option value="wrong_stock">Báo sai tồn kho</option>
                <option value="hallucination">AI bịa thông tin</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700">Câu trả lời chuẩn sau chỉnh sửa</label>
              <textarea
                rows={4}
                value={qaCorrected}
                onChange={(e) => setQaCorrected(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 p-2.5 text-sm"
              />
            </div>
            <label className="flex items-center gap-2 text-xs font-medium text-blue-800">
              <input type="checkbox" checked={qaAddKb} onChange={(e) => setQaAddKb(e.target.checked)} />
              Tự động lưu làm mẫu chuẩn vào Kho tri thức RAG để AI học lại
            </label>
            <div className="flex justify-end gap-2 pt-2">
              <button onClick={() => setQaEditMsg(null)} className="rounded-lg border border-slate-200 px-4 py-2 text-xs font-semibold text-slate-600">
                Hủy
              </button>
              <button onClick={handleSaveQAEdit} className="rounded-lg bg-blue-600 px-4 py-2 text-xs font-semibold text-white hover:bg-blue-700">
                Lưu rà soát QA
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
