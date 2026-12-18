"use client";

import { useState } from "react";
import AssessmentForm from "@/components/AssessmentForm";
import ReportView from "@/components/ReportView";
import TraceViewer from "@/components/TraceViewer";
import type { AssessmentReport } from "@/types/assessment";

export default function HomePage() {
  const [report, setReport] = useState<AssessmentReport | null>(null);
  const [activeView, setActiveView] = useState<"report" | "trace">("report");

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">R</div>
          <div>
            <strong>Release Agent</strong>
            <span>Evidence workspace</span>
          </div>
        </div>

        <nav className="side-nav" aria-label="Main navigation">
          <button className="nav-item active" type="button">
            <span className="nav-icon">▦</span>
            Assess release
          </button>
        </nav>

        <div className="sidebar-footer">
          <span className="source-dot" />
          Jira Cloud evidence
        </div>
      </aside>

      <main className="main-area">
        <header className="topbar">
          <div>
            <p className="eyebrow">Release readiness</p>
            <h1>Evidence assessment</h1>
          </div>
          {report && (
            <button className="secondary-button" type="button" onClick={() => setReport(null)}>
              New assessment
            </button>
          )}
        </header>

        <div className="content">
          <AssessmentForm
            onReportGenerated={(nextReport) => {
              setReport(nextReport);
              setActiveView("report");
            }}
          />

          {report && (
            <div className="results">
              <div className="view-tabs" role="tablist">
                <button
                  type="button"
                  role="tab"
                  aria-selected={activeView === "report"}
                  className={activeView === "report" ? "tab active" : "tab"}
                  onClick={() => setActiveView("report")}
                >
                  Release report
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={activeView === "trace"}
                  className={activeView === "trace" ? "tab active" : "tab"}
                  onClick={() => setActiveView("trace")}
                >
                  Investigation trace
                  <span className="tab-count">{report.trace.length}</span>
                </button>
              </div>

              {activeView === "report" ? (
                <ReportView report={report} />
              ) : (
                <TraceViewer trace={report.trace} />
              )}
            </div>
          )}
        </div>
      </main>
    </div>
  );
}
