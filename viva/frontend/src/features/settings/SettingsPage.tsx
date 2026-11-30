import React, { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, KeyRound, Loader2, ShieldAlert, Trash2 } from "lucide-react";
import { ApiClientError, api } from "../../api/client";
import type { ConnectionTestResponse, ProviderMode, SettingsView } from "../../api/types";

interface SettingsPageProps {
  onSettingsChanged?: () => void;
}

export function SettingsPage({ onSettingsChanged }: SettingsPageProps) {
  const [settings, setSettings] = useState<SettingsView | null>(null);
  const [providerMode, setProviderMode] = useState<ProviderMode>("openai_compatible");
  const [baseUrl, setBaseUrl] = useState("https://api.openai.com/v1");
  const [model, setModel] = useState("gpt-4o-mini");
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [contextLimit, setContextLimit] = useState(32768);
  const [soOverride, setSoOverride] = useState<"auto" | "supported" | "unsupported">("auto");
  const [tcOverride, setTcOverride] = useState<"auto" | "supported" | "unsupported">("auto");
  const [showAdvanced, setShowAdvanced] = useState(false);

  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<ConnectionTestResponse | null>(null);

  const loadSettings = async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const view = await api.getSettings();
      setSettings(view);
      setProviderMode(view.provider_mode);
      setBaseUrl(view.base_url);
      setModel(view.model);
      setContextLimit(view.context_limit);
      setSoOverride(view.capabilities.structured_output_override);
      setTcOverride(view.capabilities.tool_calling_override);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Không tải được cấu hình.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadSettings();
  }, []);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setStatusMsg(null);
    setErrorMsg(null);
    try {
      const updated = await api.updateSettings({
        provider_mode: providerMode,
        base_url: baseUrl,
        model,
        api_key: apiKeyInput.trim() ? apiKeyInput.trim() : undefined,
        context_limit: contextLimit,
        structured_output_override: soOverride,
        tool_calling_override: tcOverride,
      });
      setSettings(updated);
      setApiKeyInput("");
      setStatusMsg("Đã lưu cấu hình thành công. API key chỉ lưu tại backend.");
      onSettingsChanged?.();
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Lỗi khi lưu cấu hình.");
    } finally {
      setSaving(false);
    }
  };

  const handleClearKey = async () => {
    setSaving(true);
    setStatusMsg(null);
    setErrorMsg(null);
    try {
      const updated = await api.updateSettings({ clear_key: true });
      setSettings(updated);
      setApiKeyInput("");
      setStatusMsg("Đã xóa API key khỏi lưu trữ cục bộ.");
      onSettingsChanged?.();
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Không thể xóa API key.");
    } finally {
      setSaving(false);
    }
  };

  const handleTest = async () => {
    setTesting(true);
    setErrorMsg(null);
    setTestResult(null);
    try {
      const res = await api.testSettings({
        provider_mode: providerMode,
        base_url: baseUrl,
        model,
        api_key: apiKeyInput.trim() ? apiKeyInput.trim() : undefined,
      });
      setTestResult(res);
      await loadSettings();
      onSettingsChanged?.();
    } catch (err) {
      setErrorMsg(err instanceof ApiClientError ? err.detail.message : "Kiểm tra kết nối thất bại.");
    } finally {
      setTesting(false);
    }
  };

  if (loading) {
    return (
      <div className="p-8 flex items-center gap-2 text-slate-400">
        <Loader2 className="w-4 h-4 animate-spin" /> Đang tải cấu hình...
      </div>
    );
  }

  return (
    <div className="p-6 max-w-3xl mx-auto w-full space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-100">Settings — Cấu hình Model & Bảo mật</h1>
        <p className="text-sm text-slate-400 mt-1">
          Ứng dụng chạy hoàn toàn ở localhost cho 1 người dùng. API key chỉ lưu trên backend và không bao giờ trả lại giao diện.
        </p>
      </div>

      {settings?.remote_privacy_notice && (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-4 flex items-start gap-3 text-sm text-amber-200">
          <ShieldAlert className="w-5 h-5 shrink-0 text-amber-400 mt-0.5" />
          <div>{settings.remote_privacy_notice}</div>
        </div>
      )}

      {statusMsg && (
        <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-sm text-emerald-300 flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{statusMsg}</span>
        </div>
      )}

      {errorMsg && (
        <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-sm text-rose-300 flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}

      <form onSubmit={handleSave} className="rounded-xl border border-slate-800 bg-slate-900/60 p-6 space-y-5">
        <div>
          <label className="block text-sm font-medium text-slate-300 mb-1.5" htmlFor="provider-mode">
            Chế độ Provider
          </label>
          <select
            id="provider-mode"
            value={providerMode}
            onChange={(e) => setProviderMode(e.target.value as ProviderMode)}
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
          >
            <option value="openai_compatible">OpenAI-Compatible API (Remote HTTPS hoặc Local Ollama/vLLM)</option>
            <option value="stub">Stub Local Provider (Kiểm thử offline không cần API key)</option>
          </select>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label className="block text-sm font-medium text-slate-300 mb-1.5" htmlFor="base-url">
              Base URL
            </label>
            <input
              id="base-url"
              type="url"
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              disabled={providerMode === "stub"}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 disabled:opacity-50"
              placeholder="https://api.openai.com/v1"
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-slate-300 mb-1.5" htmlFor="model-id">
              Model ID
            </label>
            <input
              id="model-id"
              type="text"
              value={model}
              onChange={(e) => setModel(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
              placeholder="gpt-4o-mini"
            />
          </div>
        </div>

        <div>
          <div className="flex items-center justify-between mb-1.5">
            <label className="text-sm font-medium text-slate-300 flex items-center gap-1.5" htmlFor="api-key">
              <KeyRound className="w-4 h-4 text-slate-400" />
              API Key (Write-only)
            </label>
            <span className={`text-xs font-medium ${settings?.key_configured ? "text-emerald-400" : "text-slate-400"}`}>
              {settings?.key_configured ? "Trạng thái: Đã lưu trên máy" : "Trạng thái: Chưa cấu hình"}
            </span>
          </div>
          <div className="flex gap-2">
            <input
              id="api-key"
              type="password"
              value={apiKeyInput}
              onChange={(e) => setApiKeyInput(e.target.value)}
              autoComplete="off"
              disabled={providerMode === "stub"}
              className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 disabled:opacity-50"
              placeholder={
                settings?.key_configured
                  ? "Để trống để giữ nguyên API key hiện tại"
                  : "Nhập API key mới..."
              }
            />
            {settings?.key_configured && (
              <button
                type="button"
                onClick={handleClearKey}
                disabled={saving}
                className="px-3 py-2 rounded-lg border border-rose-500/40 text-rose-300 hover:bg-rose-500/10 text-sm inline-flex items-center gap-1.5"
              >
                <Trash2 className="w-4 h-4" /> Xóa key
              </button>
            )}
          </div>
        </div>

        <div>
          <button
            type="button"
            onClick={() => setShowAdvanced((v) => !v)}
            className="text-xs text-slate-400 hover:text-slate-200 underline"
          >
            {showAdvanced ? "Ẩn tùy chọn nâng cao" : "Hiện tùy chọn nâng cao (Context limit & Capabilities)"}
          </button>
          {showAdvanced && (
            <div className="mt-3 pt-3 border-t border-slate-800 grid grid-cols-1 md:grid-cols-3 gap-3">
              <div>
                <label className="block text-xs text-slate-400 mb-1" htmlFor="ctx-limit">
                  Context limit (tokens)
                </label>
                <input
                  id="ctx-limit"
                  type="number"
                  min={2048}
                  max={2000000}
                  value={contextLimit}
                  onChange={(e) => setContextLimit(Number(e.target.value) || 32768)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs text-slate-400 mb-1" htmlFor="so-override">
                  Structured output
                </label>
                <select
                  id="so-override"
                  value={soOverride}
                  onChange={(e) => setSoOverride(e.target.value as "auto" | "supported" | "unsupported")}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm"
                >
                  <option value="auto">Tự động phát hiện</option>
                  <option value="supported">Bắt buộc bật</option>
                  <option value="unsupported">Tắt (dùng JSON repair)</option>
                </select>
              </div>
              <div>
                <label className="block text-xs text-slate-400 mb-1" htmlFor="tc-override">
                  Tool calling
                </label>
                <select
                  id="tc-override"
                  value={tcOverride}
                  onChange={(e) => setTcOverride(e.target.value as "auto" | "supported" | "unsupported")}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm"
                >
                  <option value="auto">Tự động phát hiện</option>
                  <option value="supported">Bắt buộc bật</option>
                  <option value="unsupported">Tắt (chỉ dùng static context)</option>
                </select>
              </div>
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-3 pt-2">
          <button
            type="submit"
            disabled={saving}
            className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-sm font-medium disabled:opacity-50"
          >
            {saving ? "Đang lưu..." : "Lưu cấu hình"}
          </button>
          <button
            type="button"
            onClick={handleTest}
            disabled={testing}
            className="px-4 py-2 rounded-lg border border-slate-700 bg-slate-800 hover:bg-slate-700 text-slate-100 text-sm font-medium inline-flex items-center gap-2 disabled:opacity-50"
          >
            {testing && <Loader2 className="w-4 h-4 animate-spin" />}
            Kiểm tra kết nối
          </button>
        </div>
      </form>

      {(testResult || (settings && settings.last_test.status !== "untested")) && (
        <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-4 text-sm space-y-2">
          <div className="font-medium text-slate-200">Kết quả kiểm tra gần nhất (không gửi dữ liệu lab)</div>
          <div className="text-slate-300">
            {testResult?.message ?? settings?.last_test.message}
          </div>
          {testResult && (
            <div className="flex gap-4 text-xs text-slate-400">
              <span>Structured Output: {testResult.capabilities.structured_output}</span>
              <span>Tool Calling: {testResult.capabilities.tool_calling}</span>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
