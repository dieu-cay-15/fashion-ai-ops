"use client";

import { useEffect, useState } from "react";
import {
  BellRing,
  BookOpen,
  Layers,
  Lock,
  Megaphone,
  Plus,
  Save,
  Shield,
  UserPlus,
  Users,
  Zap,
} from "lucide-react";
import { apiFetch, AuthUser, getStoredUser } from "@/lib/api";

export default function SettingsPage() {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [authLoaded, setAuthLoaded] = useState(false);
  const isAdmin = user?.role === "admin";

  useEffect(() => {
    setUser(getStoredUser());
    setAuthLoaded(true);
  }, []);

  const [tab, setTab] = useState<"config" | "channels" | "staff" | "kb">("config");
  const [cfg, setCfg] = useState<any>(null);
  const [kb, setKb] = useState<any[]>([]);
  const [adMaps, setAdMaps] = useState<any[]>([]);
  const [products, setProducts] = useState<any[]>([]);
  const [channels, setChannels] = useState<any[]>([]);
  const [staffList, setStaffList] = useState<any[]>([]);

  const [newKb, setNewKb] = useState({ title: "", keywords: "", content: "" });
  const [newAd, setNewAd] = useState({ ad_or_post_id: "", title: "", product_id: 1, campaign_name: "" });
  const [newCh, setNewCh] = useState({
    channel_code: "",
    name: "",
    platform: "facebook",
    external_id: "",
    default_platform_fee_rate: 0,
    safety_stock_buffer: 0,
  });
  const [newStaff, setNewStaff] = useState({
    staff_code: "",
    full_name: "",
    email: "",
    password: "",
    role: "qa_reviewer",
    hourly_rate: 30000,
  });
  const [toast, setToast] = useState("");

  const notify = (m: string) => {
    setToast(m);
    setTimeout(() => setToast(""), 3800);
  };

  const loadAll = async () => {
    if (!isAdmin) return;
    const [s, k, ads, mat, chs, sts] = await Promise.all([
      apiFetch("/api/settings"),
      apiFetch<any[]>("/api/inbox/knowledge"),
      apiFetch<any[]>("/api/inbox/ad-mappings"),
      apiFetch<any>("/api/inventory/matrix"),
      apiFetch<any[]>("/api/channels"),
      apiFetch<any[]>("/api/admin/staff"),
    ]);
    setCfg(s);
    setKb(k);
    setAdMaps(ads);
    setChannels(chs);
    setStaffList(sts);
    const uniq: Record<number, any> = {};
    for (const r of mat.matrix || []) {
      if (!uniq[r.product_id]) uniq[r.product_id] = r;
    }
    const list = Object.values(uniq);
    setProducts(list);
    if (list.length > 0) setNewAd((p) => ({ ...p, product_id: list[0].product_id }));
  };

  useEffect(() => {
    if (isAdmin) loadAll();
  }, [isAdmin]);

  if (!authLoaded) return <div className="p-6 text-sm text-slate-500">Đang tải cấu hình...</div>;

  if (!isAdmin) {
    return (
      <div className="flex h-full flex-col items-center justify-center p-8 text-center">
        <Lock className="h-12 w-12 text-rose-500" />
        <h1 className="mt-3 text-lg font-bold text-slate-900">Chỉ Chủ shop (Admin) mới được chỉnh Cấu hình & Quản lý Nhân sự</h1>
      </div>
    );
  }

  const saveConfig = async () => {
    await apiFetch("/api/settings", { method: "PATCH", body: JSON.stringify(cfg) });
    notify("✓ Đã lưu cấu hình v3 (Hybrid AI, OpenAI Budget, Telegram & Safety Stock) + ghi Audit Log!");
  };

  const addKnowledge = async () => {
    if (!newKb.title.trim() || !newKb.content.trim()) return;
    await apiFetch("/api/inbox/knowledge", { method: "POST", body: JSON.stringify({ ...newKb, category: "policy" }) });
    setNewKb({ title: "", keywords: "", content: "" });
    notify("Đã thêm bài tri thức vào Kho RAG!");
    await loadAll();
  };

  const addAdMapping = async () => {
    if (!newAd.ad_or_post_id.trim() || !newAd.title.trim()) return;
    await apiFetch("/api/inbox/ad-mappings", { method: "POST", body: JSON.stringify(newAd) });
    setNewAd({ ...newAd, ad_or_post_id: "", title: "", campaign_name: "" });
    notify("Đã thêm map FB Ad Referral → Sản phẩm!");
    await loadAll();
  };

  const handleCreateChannel = async () => {
    if (!newCh.channel_code.trim() || !newCh.name.trim()) return;
    await apiFetch("/api/channels", { method: "POST", body: JSON.stringify(newCh) });
    setNewCh({ channel_code: "", name: "", platform: "facebook", external_id: "", default_platform_fee_rate: 0, safety_stock_buffer: 0 });
    notify("✓ Đã kết nối kênh bán hàng mới!");
    await loadAll();
  };

  const handleToggleChannelStaff = async (channel: any, staffId: number) => {
    const curIds: number[] = (channel.assigned_staff || []).map((s: any) => s.staff_id);
    const nextIds = curIds.includes(staffId) ? curIds.filter((id) => id !== staffId) : [...curIds, staffId];
    await apiFetch(`/api/channels/${channel.id}/assign-staff`, {
      method: "POST",
      body: JSON.stringify({ staff_ids: nextIds }),
    });
    notify(`✓ Đã cập nhật đội ngũ Round-Robin cho kênh ${channel.name}!`);
    await loadAll();
  };

  const handleCreateStaff = async () => {
    if (!newStaff.staff_code.trim() || !newStaff.full_name.trim() || !newStaff.password.trim()) return;
    try {
      await apiFetch("/api/admin/staff", { method: "POST", body: JSON.stringify(newStaff) });
      setNewStaff({ staff_code: "", full_name: "", email: "", password: "", role: "qa_reviewer", hourly_rate: 30000 });
      notify("✓ Đã tạo tài khoản nhân viên mới & ghi Audit Log!");
      await loadAll();
    } catch (e: any) {
      notify(`Lỗi tạo nhân viên: ${e.message}`);
    }
  };

  const handleUpdateStaff = async (staffId: number, patch: any, msg: string) => {
    await apiFetch(`/api/admin/staff/${staffId}`, { method: "PATCH", body: JSON.stringify(patch) });
    notify(msg);
    await loadAll();
  };

  if (!cfg) return <div className="p-6 text-sm text-slate-500">Đang tải cấu hình...</div>;

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-white px-5 py-3 shadow-sm">
        <div>
          <h1 className="text-base font-bold text-slate-900">Cấu Hình v3, Quản Lý Đa Kênh & Tài Khoản Nhân Sự</h1>
          <p className="text-xs text-slate-500">Quản trị Hybrid AI, Ngân sách OpenAI, Telegram Bot, Multi-Fanpage/Zalo/Shopee/TikTok & Nhân viên</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {toast && <div className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white">{toast}</div>}
          <div className="flex rounded-lg bg-slate-100 p-1 text-xs font-semibold">
            {[
              ["config", "Hệ thống & Telegram", Zap],
              ["channels", "Đa Kênh & Round-Robin", Layers],
              ["staff", "Nhân sự (CRUD)", Users],
              ["kb", "FB Ads Map & RAG", BookOpen],
            ].map(([id, lbl, Icon]: any) => (
              <button
                key={id}
                onClick={() => setTab(id)}
                className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1.5 transition ${
                  tab === id ? "bg-white text-blue-700 shadow-sm" : "text-slate-600 hover:text-slate-900"
                }`}
              >
                <Icon className="h-3.5 w-3.5" /> {lbl}
              </button>
            ))}
          </div>
          {tab === "config" && (
            <button
              onClick={saveConfig}
              className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-4 py-2 text-xs font-bold text-white shadow hover:bg-blue-700"
            >
              <Save className="h-3.5 w-3.5" /> Lưu Cấu Hình
            </button>
          )}
        </div>
      </header>

      <div className="flex-1 overflow-y-auto p-5">
        {tab === "config" && (
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-2 text-xs">
            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
              <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
                <Zap className="h-4 w-4 text-blue-600" /> Tự động hóa Facebook (Pancake-style) & OpenAI gpt-4o-mini
              </div>

              <label className="flex items-center justify-between rounded-lg border border-slate-200 p-3">
                <div>
                  <div className="font-bold text-slate-800">Tự động ẩn bình luận chứa Số điện thoại</div>
                  <div className="text-slate-500">Chống đối thủ cướp khách trên bài viết & livestream Facebook</div>
                </div>
                <input
                  type="checkbox"
                  checked={cfg.auto_hide_phone_comment}
                  onChange={(e) => setCfg({ ...cfg, auto_hide_phone_comment: e.target.checked })}
                  className="h-4 w-4 accent-blue-600"
                />
              </label>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block font-semibold text-slate-700">Chế độ AI mặc định</label>
                  <select
                    value={cfg.default_ai_mode}
                    onChange={(e) => setCfg({ ...cfg, default_ai_mode: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-semibold"
                  >
                    <option value="hybrid">Hybrid (≥92% tự gửi tư vấn, chốt đơn duyệt tay)</option>
                    <option value="co_pilot">Co-pilot (100% chờ duyệt 1-click)</option>
                    <option value="auto_pilot">Auto-pilot (Gửi thẳng + QA hậu kiểm)</option>
                  </select>
                </div>
                <div>
                  <label className="block font-semibold text-slate-700">Ngưỡng mở khóa Hybrid (%)</label>
                  <input
                    type="number"
                    min={50}
                    max={100}
                    value={cfg.hybrid_unlock_accuracy}
                    onChange={(e) => setCfg({ ...cfg, hybrid_unlock_accuracy: Number(e.target.value) })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                  />
                </div>
              </div>

              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="block font-semibold text-slate-700">LLM Provider</label>
                  <select
                    value={cfg.llm_provider}
                    onChange={(e) => setCfg({ ...cfg, llm_provider: e.target.value })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-2"
                  >
                    <option value="openai">OpenAI (Vision)</option>
                    <option value="gemini">Gemini</option>
                    <option value="auto">Auto</option>
                  </select>
                </div>
                <div>
                  <label className="block font-semibold text-slate-700">Model</label>
                  <input value={cfg.llm_model} onChange={(e) => setCfg({ ...cfg, llm_model: e.target.value })} className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-2" />
                </div>
                <div>
                  <label className="block font-semibold text-indigo-700">Trần OpenAI/ngày ($)</label>
                  <input
                    type="number"
                    step="0.5"
                    value={cfg.daily_openai_budget_usd ?? 5}
                    onChange={(e) => setCfg({ ...cfg, daily_openai_budget_usd: Number(e.target.value) })}
                    className="mt-1 w-full rounded-lg border border-indigo-300 px-2.5 py-2 font-bold text-indigo-700"
                  />
                </div>
              </div>

              <div className="pt-2 border-t border-slate-200 space-y-3">
                <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
                  <Shield className="h-4 w-4 text-purple-600" /> Hệ số Lương QA & Phạt Admin Audit
                </div>
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                  <div>
                    <label className="block font-semibold text-slate-700">Lương/giờ (đ)</label>
                    <input type="number" value={cfg.default_hourly_rate} onChange={(e) => setCfg({ ...cfg, default_hourly_rate: Number(e.target.value) })} className="mt-1 w-full rounded-lg border border-slate-300 px-2 py-1.5" />
                  </div>
                  <div>
                    <label className="block font-semibold text-slate-700">Thưởng/QA (đ)</label>
                    <input type="number" value={cfg.qa_review_bonus} onChange={(e) => setCfg({ ...cfg, qa_review_bonus: Number(e.target.value) })} className="mt-1 w-full rounded-lg border border-slate-300 px-2 py-1.5" />
                  </div>
                  <div>
                    <label className="block font-semibold text-slate-700">Chặn lỗi (đ)</label>
                    <input type="number" value={cfg.critical_bug_bonus} onChange={(e) => setCfg({ ...cfg, critical_bug_bonus: Number(e.target.value) })} className="mt-1 w-full rounded-lg border border-slate-300 px-2 py-1.5" />
                  </div>
                  <div>
                    <label className="block font-semibold text-rose-700">Trừ Audit (đ)</label>
                    <input type="number" value={cfg.audit_penalty_amount} onChange={(e) => setCfg({ ...cfg, audit_penalty_amount: Number(e.target.value) })} className="mt-1 w-full rounded-lg border border-rose-300 px-2 py-1.5" />
                  </div>
                </div>
              </div>
            </div>

            {/* Telegram & Safety Stock v3 */}
            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
              <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
                <BellRing className="h-4 w-4 text-sky-600" /> Cảnh Báo Telegram Bot & Tồn Đệm Sàn (Safety Stock)
              </div>
              <div className="space-y-3">
                <div>
                  <label className="block font-semibold text-slate-700">Telegram Bot Token (từ @BotFather)</label>
                  <input
                    value={cfg.telegram_bot_token || ""}
                    onChange={(e) => setCfg({ ...cfg, telegram_bot_token: e.target.value })}
                    placeholder="123456:ABC-DEF... (để trống sẽ chạy Demo Log trên /monitoring)"
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono"
                  />
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block font-semibold text-slate-700">Telegram Chat ID / Group ID</label>
                    <input
                      value={cfg.telegram_chat_id || ""}
                      onChange={(e) => setCfg({ ...cfg, telegram_chat_id: e.target.value })}
                      placeholder="-100xxxxxxxxxx"
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono"
                    />
                  </div>
                  <div>
                    <label className="block font-semibold text-slate-700">Giờ gửi Báo cáo P&L tự động</label>
                    <input
                      type="number"
                      min={0}
                      max={23}
                      value={cfg.telegram_daily_report_hour ?? 21}
                      onChange={(e) => setCfg({ ...cfg, telegram_daily_report_hour: Number(e.target.value) })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-bold"
                    />
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block font-semibold text-slate-700">Tồn đệm an toàn mặc định đẩy Sàn (sp)</label>
                    <input
                      type="number"
                      min={0}
                      max={20}
                      value={cfg.default_marketplace_safety_stock ?? 3}
                      onChange={(e) => setCfg({ ...cfg, default_marketplace_safety_stock: Number(e.target.value) })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-bold"
                    />
                  </div>
                  <div>
                    <label className="block font-semibold text-slate-700">Phí ship ước tính mặc định (đ)</label>
                    <input
                      type="number"
                      value={cfg.default_ship_fee}
                      onChange={(e) => setCfg({ ...cfg, default_ship_fee: Number(e.target.value) })}
                      className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2"
                    />
                  </div>
                </div>
                <div className="rounded-xl bg-sky-50 border border-sky-200 p-3 text-slate-700">
                  <b>Quy tắc Safety Stock Buffer:</b> Khi đồng bộ kho lên Shopee & TikTok Shop, hệ thống trừ đi tồn đệm an toàn (3–5 sp) để chống quá bán khi livestream bùng nổ đơn; trong khi Facebook & Zalo OA vẫn bán theo tồn khả dụng thực.
                </div>
              </div>
            </div>
          </div>
        )}

        {/* Tab 2: Omnichannel Channels + Round-Robin Staff Assignment */}
        {tab === "channels" && (
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-3 text-xs">
            <div className="lg:col-span-2 space-y-3">
              {channels.map((ch) => {
                const assignedIds = (ch.assigned_staff || []).map((s: any) => s.staff_id);
                return (
                  <div key={ch.id} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <span className="rounded bg-indigo-100 px-2 py-0.5 font-mono font-bold text-indigo-700">
                          {ch.channel_code}
                        </span>
                        <span className="ml-2 text-sm font-bold text-slate-900">{ch.name}</span>
                      </div>
                      <div className="flex items-center gap-1.5">
                        <span className="rounded-full bg-slate-100 px-2.5 py-0.5 font-bold uppercase text-slate-700">
                          {ch.platform}
                        </span>
                        {ch.default_platform_fee_rate > 0 && (
                          <span className="rounded-full bg-amber-100 px-2 py-0.5 font-bold text-amber-800">
                            Phí sàn {(ch.default_platform_fee_rate * 100).toFixed(1)}%
                          </span>
                        )}
                        {ch.safety_stock_buffer > 0 && (
                          <span className="rounded-full bg-rose-100 px-2 py-0.5 font-bold text-rose-700">
                            Safety Stock -{ch.safety_stock_buffer}
                          </span>
                        )}
                      </div>
                    </div>
                    <div className="text-[11px] text-slate-500">
                      External ID: <code className="font-mono">{ch.external_id || "—"}</code> · Con trỏ Round-Robin: <b>#{ch.round_robin_index}</b>
                    </div>
                    {(ch.platform === "facebook" || ch.platform === "zalo_oa") && (
                      <div className="rounded-lg bg-slate-50 border border-slate-200 p-2.5">
                        <div className="mb-1.5 font-bold text-slate-700">Phân công nhân viên trực Round-Robin (ưu tiên người có ca hôm nay):</div>
                        <div className="flex flex-wrap gap-2">
                          {staffList
                            .filter((s) => s.is_active && s.role !== "warehouse")
                            .map((s) => {
                              const checked = assignedIds.includes(s.id);
                              return (
                                <label
                                  key={s.id}
                                  className={`inline-flex cursor-pointer items-center gap-1.5 rounded-lg border px-2.5 py-1 font-semibold transition ${
                                    checked
                                      ? "border-blue-400 bg-blue-50 text-blue-800"
                                      : "border-slate-200 bg-white text-slate-600"
                                  }`}
                                >
                                  <input
                                    type="checkbox"
                                    checked={checked}
                                    onChange={() => handleToggleChannelStaff(ch, s.id)}
                                    className="accent-blue-600"
                                  />
                                  {s.full_name}
                                </label>
                              );
                            })}
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-3 h-fit">
              <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
                <Plus className="h-4 w-4 text-indigo-600" /> Kết Nối Kênh / Fanpage Mới
              </div>
              <input
                value={newCh.channel_code}
                onChange={(e) => setNewCh({ ...newCh, channel_code: e.target.value })}
                placeholder="Mã kênh (vd: FB_PAGE_JEANS_NU)"
                className="w-full rounded-lg border border-slate-300 px-3 py-2"
              />
              <input
                value={newCh.name}
                onChange={(e) => setNewCh({ ...newCh, name: e.target.value })}
                placeholder="Tên hiển thị (vd: Fanpage Quần Jeans Nữ)"
                className="w-full rounded-lg border border-slate-300 px-3 py-2"
              />
              <select
                value={newCh.platform}
                onChange={(e) => setNewCh({ ...newCh, platform: e.target.value })}
                className="w-full rounded-lg border border-slate-300 px-3 py-2"
              >
                <option value="facebook">Facebook Fanpage</option>
                <option value="zalo_oa">Zalo OA</option>
                <option value="shopee">Shopee</option>
                <option value="tiktok_shop">TikTok Shop</option>
              </select>
              <input
                value={newCh.external_id}
                onChange={(e) => setNewCh({ ...newCh, external_id: e.target.value })}
                placeholder="Page ID / OA ID / Shop ID"
                className="w-full rounded-lg border border-slate-300 px-3 py-2"
              />
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="block font-semibold text-slate-600">Phí sàn (vd 0.105)</label>
                  <input
                    type="number"
                    step="0.01"
                    value={newCh.default_platform_fee_rate}
                    onChange={(e) => setNewCh({ ...newCh, default_platform_fee_rate: Number(e.target.value) })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5"
                  />
                </div>
                <div>
                  <label className="block font-semibold text-slate-600">Safety Buffer</label>
                  <input
                    type="number"
                    value={newCh.safety_stock_buffer}
                    onChange={(e) => setNewCh({ ...newCh, safety_stock_buffer: Number(e.target.value) })}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5"
                  />
                </div>
              </div>
              <button
                onClick={handleCreateChannel}
                className="w-full rounded-lg bg-indigo-600 py-2 font-bold text-white hover:bg-indigo-700"
              >
                + Thêm Kênh Bán Hàng
              </button>
            </div>
          </div>
        )}

        {/* Tab 3: Staff Account CRUD (Admin only) */}
        {tab === "staff" && (
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-3 text-xs">
            <div className="lg:col-span-2 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
              <h2 className="mb-3 text-sm font-bold text-slate-900">Danh Sách Tài Khoản Nhân Viên ({staffList.length})</h2>
              <div className="overflow-x-auto">
                <table className="w-full text-left">
                  <thead className="bg-slate-100 text-slate-700">
                    <tr>
                      <th className="px-3 py-2">Mã / Họ tên</th>
                      <th className="px-3 py-2">Phân quyền (Role)</th>
                      <th className="px-3 py-2 text-right">Lương/giờ</th>
                      <th className="px-3 py-2">Trạng thái</th>
                      <th className="px-3 py-2 text-right">Thao tác</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {staffList.map((st) => (
                      <tr key={st.id} className="hover:bg-slate-50">
                        <td className="px-3 py-2">
                          <div className="font-bold text-slate-900">{st.full_name}</div>
                          <div className="font-mono text-[11px] text-slate-500">@{st.staff_code}</div>
                        </td>
                        <td className="px-3 py-2">
                          <select
                            value={st.role}
                            onChange={(e) => handleUpdateStaff(st.id, { role: e.target.value }, `Đã đổi quyền @${st.staff_code} → ${e.target.value}`)}
                            className="rounded-md border border-slate-300 bg-white px-2 py-1 font-semibold"
                          >
                            <option value="admin">admin (Chủ shop)</option>
                            <option value="qa_reviewer">qa_reviewer (QA/Sale)</option>
                            <option value="sale">sale (Tư vấn)</option>
                            <option value="warehouse">warehouse (Kho GHTK)</option>
                          </select>
                        </td>
                        <td className="px-3 py-2 text-right font-semibold">{st.hourly_rate.toLocaleString("vi-VN")}đ</td>
                        <td className="px-3 py-2">
                          <span
                            className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                              st.is_active ? "bg-emerald-100 text-emerald-700" : "bg-rose-100 text-rose-700"
                            }`}
                          >
                            {st.is_active ? "Đang hoạt động" : "Đã khóa"}
                          </span>
                        </td>
                        <td className="px-3 py-2 text-right space-x-1">
                          {st.staff_code !== "admin" && (
                            <button
                              onClick={() =>
                                handleUpdateStaff(
                                  st.id,
                                  { is_active: !st.is_active },
                                  st.is_active ? `Đã khóa tài khoản @${st.staff_code}` : `Đã mở khóa @${st.staff_code}`
                                )
                              }
                              className={`rounded-md px-2 py-1 text-[11px] font-semibold ${
                                st.is_active
                                  ? "bg-rose-50 text-rose-700 border border-rose-200 hover:bg-rose-100"
                                  : "bg-emerald-50 text-emerald-700 border border-emerald-200 hover:bg-emerald-100"
                              }`}
                            >
                              {st.is_active ? "Khóa TK" : "Mở khóa"}
                            </button>
                          )}
                          <button
                            onClick={() => handleUpdateStaff(st.id, { new_password: "123456" }, `Đã reset mật khẩu @${st.staff_code} về 123456`)}
                            className="rounded-md bg-slate-100 px-2 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-200"
                          >
                            Reset MK
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-3 h-fit">
              <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
                <UserPlus className="h-4 w-4 text-emerald-600" /> Tạo Tài Khoản Nhân Viên Mới
              </div>
              <input
                value={newStaff.staff_code}
                onChange={(e) => setNewStaff({ ...newStaff, staff_code: e.target.value })}
                placeholder="Tên đăng nhập (vd: linh_sale)"
                className="w-full rounded-lg border border-slate-300 px-3 py-2"
              />
              <input
                value={newStaff.full_name}
                onChange={(e) => setNewStaff({ ...newStaff, full_name: e.target.value })}
                placeholder="Họ và tên hiển thị"
                className="w-full rounded-lg border border-slate-300 px-3 py-2"
              />
              <input
                type="password"
                value={newStaff.password}
                onChange={(e) => setNewStaff({ ...newStaff, password: e.target.value })}
                placeholder="Mật khẩu ban đầu"
                className="w-full rounded-lg border border-slate-300 px-3 py-2"
              />
              <div className="grid grid-cols-2 gap-2">
                <select
                  value={newStaff.role}
                  onChange={(e) => setNewStaff({ ...newStaff, role: e.target.value })}
                  className="rounded-lg border border-slate-300 px-2.5 py-2"
                >
                  <option value="qa_reviewer">QA & Sale</option>
                  <option value="sale">Sale</option>
                  <option value="warehouse">Kho vận</option>
                  <option value="admin">Admin</option>
                </select>
                <input
                  type="number"
                  value={newStaff.hourly_rate}
                  onChange={(e) => setNewStaff({ ...newStaff, hourly_rate: Number(e.target.value) })}
                  placeholder="Lương/giờ"
                  className="rounded-lg border border-slate-300 px-2.5 py-2"
                />
              </div>
              <button
                onClick={handleCreateStaff}
                className="w-full rounded-lg bg-emerald-600 py-2 font-bold text-white hover:bg-emerald-700"
              >
                + Tạo Tài Khoản Nhân Sự
              </button>
            </div>
          </div>
        )}

        {/* Tab 4: FB Ad Mappings & RAG Knowledge Base */}
        {tab === "kb" && (
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-2 text-xs">
            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
              <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
                <Megaphone className="h-4 w-4 text-indigo-600" /> Map FB Ad ID / Post ID → Sản phẩm ({adMaps.length})
              </div>
              <div className="grid grid-cols-2 gap-2 rounded-xl bg-slate-50 p-3 border border-slate-200">
                <input
                  value={newAd.ad_or_post_id}
                  onChange={(e) => setNewAd({ ...newAd, ad_or_post_id: e.target.value })}
                  placeholder="FB Ad ID / Post ID (vd: AD_BO03_12)"
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
                />
                <select
                  value={newAd.product_id}
                  onChange={(e) => setNewAd({ ...newAd, product_id: Number(e.target.value) })}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
                >
                  {products.map((p) => (
                    <option key={p.product_id} value={p.product_id}>
                      {p.product_name} ({p.sku_code})
                    </option>
                  ))}
                </select>
                <input
                  value={newAd.title}
                  onChange={(e) => setNewAd({ ...newAd, title: e.target.value })}
                  placeholder="Tên bài quảng cáo / chiến dịch..."
                  className="col-span-2 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
                />
                <button
                  onClick={addAdMapping}
                  className="col-span-2 inline-flex items-center justify-center gap-1 rounded-lg bg-indigo-600 py-1.5 font-semibold text-white hover:bg-indigo-700"
                >
                  <Plus className="h-3.5 w-3.5" /> Thêm Map Quảng Cáo
                </button>
              </div>
              <div className="space-y-1.5 max-h-80 overflow-y-auto">
                {adMaps.map((m) => (
                  <div key={m.id} className="flex items-center justify-between rounded-lg border border-slate-200 px-3 py-2">
                    <div>
                      <span className="font-mono font-bold text-indigo-700">{m.ad_or_post_id}</span>
                      <span className="ml-2 text-slate-600">{m.title}</span>
                    </div>
                    <span className="rounded bg-blue-100 px-2 py-0.5 font-bold text-blue-700">{m.product_name}</span>
                  </div>
                ))}
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-3">
              <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
                <BookOpen className="h-4 w-4 text-emerald-600" /> Kho Tri Thức RAG & Mẫu AI Đã Học Từ QA ({kb.length})
              </div>
              <div className="space-y-2 rounded-xl bg-slate-50 p-3 border border-slate-200">
                <input value={newKb.title} onChange={(e) => setNewKb({ ...newKb, title: e.target.value })} placeholder="Tiêu đề chính sách / FAQ mới..." className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5" />
                <input value={newKb.keywords} onChange={(e) => setNewKb({ ...newKb, keywords: e.target.value })} placeholder="Từ khóa (vd: freeship, doi hang, qua tang)" className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5" />
                <textarea rows={2} value={newKb.content} onChange={(e) => setNewKb({ ...newKb, content: e.target.value })} placeholder="Nội dung chuẩn để AI dựa vào trả lời..." className="w-full rounded-lg border border-slate-300 bg-white p-2" />
                <button onClick={addKnowledge} className="rounded-lg bg-emerald-600 px-3 py-1.5 font-semibold text-white hover:bg-emerald-700">
                  + Thêm vào Kho RAG
                </button>
              </div>
              <div className="max-h-80 overflow-y-auto space-y-2">
                {kb.map((a) => (
                  <div key={a.id} className="rounded-lg border border-slate-200 p-2.5">
                    <div className="flex items-center justify-between">
                      <span className="font-bold text-slate-800">{a.title}</span>
                      <span className={`rounded px-1.5 py-0.5 text-[10px] font-bold ${a.category === "qa_learned" ? "bg-purple-100 text-purple-700" : "bg-blue-100 text-blue-700"}`}>
                        {a.category}
                      </span>
                    </div>
                    <p className="mt-1 text-slate-600">{a.content}</p>
                  </div>
                ))}
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
