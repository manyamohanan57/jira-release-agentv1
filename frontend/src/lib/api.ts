import type { AssessmentReport } from "@/types/assessment";

const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

export async function checkBackendHealth(): Promise<{ status: string }> {
  const response = await fetch(`${API_BASE_URL}/health`, {
    cache: "no-store",
  });

  if (!response.ok) {
    throw new Error(`Health check failed: ${response.status}`);
  }

  return response.json();
}

export async function runAssessment(params: {
  project_key: string;
  dataset_scope: string;
  target_release: string;
}): Promise<AssessmentReport> {
  const response = await fetch(`${API_BASE_URL}/assess`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(params),
  });

  if (!response.ok) {
    const errorBody = await response.json().catch(() => null);
    const detail = errorBody?.detail ?? `Assessment request failed: ${response.status}`;
    throw new Error(detail);
  }

  return response.json();
}
