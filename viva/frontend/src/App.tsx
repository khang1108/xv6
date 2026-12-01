import { useCallback, useEffect, useState } from "react";
import { api } from "./api/client";
import type { HealthResponse } from "./api/types";
import { AppShell, type ScreenId } from "./components/AppShell";
import { CodeLabPage } from "./features/codelab/CodeLabPage";
import { KnowledgePage } from "./features/knowledge/KnowledgePage";
import { MockVivaPage } from "./features/mock-viva/MockVivaPage";
import { PracticePage } from "./features/practice/PracticePage";
import { ProgressPage } from "./features/progress/ProgressPage";
import { SettingsPage } from "./features/settings/SettingsPage";

export function App() {
  const [screen, setScreen] = useState<ScreenId>("practice");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [practiceInitialScope, setPracticeInitialScope] = useState<{
    lab_ids: ("lab01" | "lab02" | "lab03")[];
    topic_ids: string[];
  } | null>(null);

  const refreshHealth = useCallback(async () => {
    try {
      const res = await api.getHealth();
      setHealth(res);
    } catch {
      // keep existing state on transient poll
    }
  }, []);

  useEffect(() => {
    void refreshHealth();
  }, [refreshHealth]);

  const handlePracticeTopics = useCallback(
    (labIds: ("lab01" | "lab02" | "lab03")[], topicIds: string[]) => {
      setPracticeInitialScope({ lab_ids: labIds, topic_ids: topicIds });
      setScreen("practice");
    },
    []
  );

  return (
    <AppShell activeScreen={screen} onNavigate={setScreen} health={health}>
      {screen === "settings" && <SettingsPage onSettingsChanged={() => void refreshHealth()} />}
      {screen === "practice" && (
        <PracticePage
          health={health}
          initialScope={practiceInitialScope}
          onClearInitialScope={() => setPracticeInitialScope(null)}
          onNavigateSettings={() => setScreen("settings")}
          onNavigateKnowledge={() => setScreen("knowledge")}
        />
      )}
      {screen === "codelab" && <CodeLabPage />}
      {screen === "mock" && (
        <MockVivaPage
          health={health}
          onPracticeWeakTopics={handlePracticeTopics}
          onNavigateKnowledge={() => setScreen("knowledge")}
          onNavigateSettings={() => setScreen("settings")}
        />
      )}
      {screen === "knowledge" && <KnowledgePage onLabsChanged={() => void refreshHealth()} />}
      {screen === "progress" && <ProgressPage onPracticeTopics={handlePracticeTopics} />}
    </AppShell>
  );
}

export default App;
