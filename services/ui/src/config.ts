export interface RuntimeEnvConfig {
  GATEWAY_URL: string;
  ORCHESTRATOR_URL: string;
  AGENTOPS_URL: string;
  CRITIC_URL: string;
}

declare global {
  interface Window {
    __ENV__?: Partial<RuntimeEnvConfig>;
  }
}

function readEnvKey(
  runtimeKey: keyof RuntimeEnvConfig,
  viteValue: string | undefined,
): string {
  const fromWindow =
    typeof window !== "undefined" ? window.__ENV__?.[runtimeKey] : undefined;
  const resolved = fromWindow && fromWindow.trim().length > 0 ? fromWindow : viteValue;
  return (resolved || "").trim().replace(/\/+$/, "");
}

export function getRuntimeConfig(): RuntimeEnvConfig {
  return {
    GATEWAY_URL: readEnvKey("GATEWAY_URL", import.meta.env.VITE_GATEWAY_URL),
    ORCHESTRATOR_URL: readEnvKey(
      "ORCHESTRATOR_URL",
      import.meta.env.VITE_ORCHESTRATOR_URL,
    ),
    AGENTOPS_URL: readEnvKey("AGENTOPS_URL", import.meta.env.VITE_AGENTOPS_URL),
    CRITIC_URL: readEnvKey("CRITIC_URL", import.meta.env.VITE_CRITIC_URL),
  };
}
