import React, { useState } from "react";
import {
  BookOpen,
  BarChart3,
  Code2,
  GraduationCap,
  Menu,
  MessageSquare,
  Settings,
  X,
} from "lucide-react";
import type { HealthResponse } from "../api/types";

export type ScreenId = "practice" | "codelab" | "mock" | "knowledge" | "progress" | "settings";

interface AppShellProps {
  activeScreen: ScreenId;
  onNavigate: (screen: ScreenId) => void;
  health: HealthResponse | null;
  children: React.ReactNode;
}

const NAV_ITEMS: { id: ScreenId; label: string; icon: React.ComponentType<{ className?: string }> }[] = [
  { id: "practice", label: "Practice", icon: MessageSquare },
  { id: "codelab", label: "Code Lab", icon: Code2 },
  { id: "mock", label: "Mock Viva", icon: GraduationCap },
  { id: "knowledge", label: "Knowledge", icon: BookOpen },
  { id: "progress", label: "Progress", icon: BarChart3 },
  { id: "settings", label: "Settings", icon: Settings },
];

export function AppShell({ activeScreen, onNavigate, health, children }: AppShellProps) {
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);

  return (
    <div className="min-h-screen flex bg-slate-950 text-slate-100">
      <aside
        className={`${
          sidebarCollapsed ? "w-16" : "w-60"
        } shrink-0 border-r border-slate-800 bg-slate-900/70 flex flex-col transition-all duration-150`}
      >
        <div className="h-14 px-3 flex items-center justify-between border-b border-slate-800">
          {!sidebarCollapsed && (
            <div className="flex items-center gap-2">
              <span className="inline-flex h-7 w-7 items-center justify-center rounded-md bg-emerald-600/20 text-emerald-400 font-bold text-sm border border-emerald-500/30">
                xv6
              </span>
              <span className="font-semibold tracking-tight text-slate-100">OS Viva</span>
            </div>
          )}
          <button
            type="button"
            onClick={() => setSidebarCollapsed((v) => !v)}
            aria-label={sidebarCollapsed ? "Mở thanh điều hướng" : "Thu gọn thanh điều hướng"}
            className="p-1.5 rounded-md text-slate-400 hover:text-slate-100 hover:bg-slate-800"
          >
            {sidebarCollapsed ? <Menu className="w-4 h-4" /> : <X className="w-4 h-4" />}
          </button>
        </div>

        <nav className="p-2 flex-1 space-y-1" aria-label="Điều hướng chính">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = activeScreen === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onNavigate(item.id)}
                className={`w-full flex items-center gap-3 px-3 py-2 rounded-lg text-sm font-medium transition-colors ${
                  active
                    ? "bg-emerald-600/20 text-emerald-300 border border-emerald-500/30"
                    : "text-slate-300 hover:bg-slate-800/80 hover:text-white border border-transparent"
                }`}
              >
                <Icon className="w-4 h-4 shrink-0" />
                {!sidebarCollapsed && <span>{item.label}</span>}
              </button>
            );
          })}
        </nav>

        {!sidebarCollapsed && health && (
          <div className="p-3 border-t border-slate-800 text-xs text-slate-400 space-y-1.5">
            <div className="flex items-center justify-between">
              <span>Labs sẵn sàng</span>
              <span className="font-mono text-slate-200">
                {health.readiness.ready_labs}/{health.readiness.total_labs}
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span>Provider</span>
              <span
                className={
                  health.readiness.provider_configured ? "text-emerald-400" : "text-amber-400"
                }
              >
                {health.readiness.provider_configured ? "Đã cấu hình" : "Chưa cấu hình"}
              </span>
            </div>
          </div>
        )}
      </aside>

      <main className="flex-1 min-w-0 flex flex-col">{children}</main>
    </div>
  );
}
