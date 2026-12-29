import type { Metadata } from "next";
import "./globals.css";
import AppShell from "@/components/AppShell";

export const metadata: Metadata = {
  title: "Fashion AI-Ops | Chatbot Bán Quần Áo FB, Pancake UI & GHTK",
  description: "Hệ thống quản lý bán hàng quần áo online tích hợp 3 Chatbot LLM, giao diện Pancake, kho vận GHTK và 4 Dashboard thời gian thực.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="vi">
      <body>
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
