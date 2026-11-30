import { useEffect, useState } from "react";

const LAST_SESSION_KEY = "os_viva_last_practice_session_id";

export function saveLastPracticeSessionId(sessionId: string | null): void {
  try {
    if (sessionId) {
      window.localStorage.setItem(LAST_SESSION_KEY, sessionId);
    } else {
      window.localStorage.removeItem(LAST_SESSION_KEY);
    }
  } catch {
    // ignore storage errors
  }
}

export function getLastPracticeSessionId(): string | null {
  try {
    return window.localStorage.getItem(LAST_SESSION_KEY);
  } catch {
    return null;
  }
}

export function useDraftStorage(sessionId: string | null | undefined, promptId: string | null | undefined) {
  const key = sessionId && promptId ? `os_viva_draft:${sessionId}:${promptId}` : null;
  const [draft, setDraft] = useState("");

  useEffect(() => {
    if (!key) {
      setDraft("");
      return;
    }
    try {
      setDraft(window.localStorage.getItem(key) ?? "");
    } catch {
      setDraft("");
    }
  }, [key]);

  const updateDraft = (value: string) => {
    setDraft(value);
    if (!key) return;
    try {
      if (value) {
        window.localStorage.setItem(key, value);
      } else {
        window.localStorage.removeItem(key);
      }
    } catch {
      // ignore storage quota errors
    }
  };

  const clearDraft = () => updateDraft("");

  return { draft, setDraft: updateDraft, clearDraft };
}
