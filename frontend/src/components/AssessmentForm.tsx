"use client";

import { useEffect, useState } from "react";
import { checkBackendHealth, runAssessment } from "@/lib/api";
import type { AssessmentReport } from "@/types/assessment";

interface AssessmentFormProps {
  onReportGenerated: (report: AssessmentReport) => void;
}

export default function AssessmentForm({ onReportGenerated }: AssessmentFormProps) {
  const [projectKey, setProjectKey] = useState("KAN");
  const [datasetScope, setDatasetScope] = useState("tyn-release-assessment-v2");
  const [targetRelease, setTargetRelease] = useState("R2.4");
  const [backendStatus, setBackendStatus] = useState<"checking" | "connected" | "offline">("checking");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    checkBackendHealth()
      .then(() => setBackendStatus("connected"))
      .catch(() => setBackendStatus("offline"));
  }, []);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const report = await runAssessment({
        project_key: projectKey.trim(),
        dataset_scope: datasetScope.trim(),
        target_release: targetRelease.trim(),
      });
      onReportGenerated(report);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to run assessment");
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="assessment-card">
      <div className="card-heading">
        <div>
          <p className="card-kicker">Assessment setup</p>
          <h2>Configure Jira scope</h2>
        </div>
        <div className={`status-pill ${backendStatus}`}>
          <span />
          {backendStatus === "connected"
            ? "Backend connected"
            : backendStatus === "offline"
              ? "Backend offline"
              : "Checking backend"}
        </div>
      </div>

      <form className="assessment-form" onSubmit={handleSubmit}>
        <label className="field">
          <span>Jira project key</span>
          <input
            value={projectKey}
            onChange={(e) => setProjectKey(e.target.value)}
            required
            placeholder="KAN"
          />
          <small>Only issues in this project are searched.</small>
        </label>

        <label className="field">
          <span>Dataset scope label</span>
          <input
            value={datasetScope}
            onChange={(e) => setDatasetScope(e.target.value)}
            required
            placeholder="tyn-release-assessment-v2"
          />
          <small>Limits the agent to imported assessment records.</small>
        </label>

        <label className="field">
          <span>Target release</span>
          <input
            value={targetRelease}
            onChange={(e) => setTargetRelease(e.target.value)}
            required
            placeholder="R2.4"
          />
          <small>Evidence must match this release.</small>
        </label>

        <button className="run-button" type="submit" disabled={loading || backendStatus === "offline"}>
          {loading ? (
            <>
              <span className="spinner" />
              Investigating Jira evidence
            </>
          ) : (
            <>
              Run release assessment
              <span aria-hidden="true">→</span>
            </>
          )}
        </button>
      </form>

      {loading && (
        <div className="loading-panel" role="status">
          <div className="loading-track"><span /></div>
          <div className="loading-copy">
            <strong>Agent is investigating Jira</strong>
            <span>Searching requirements, reading comments, and following linked evidence.</span>
          </div>
        </div>
      )}

      {error && (
        <div className="error-banner" role="alert">
          <strong>Assessment could not complete</strong>
          <span>{error}</span>
        </div>
      )}
    </section>
  );
}
