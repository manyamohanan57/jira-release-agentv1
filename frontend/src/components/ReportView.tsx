import type { AssessmentReport, RequirementDecision } from "@/types/assessment";

const decisionClass: Record<RequirementDecision, string> = {
  PASS: "pass",
  FAIL: "fail",
  INSUFFICIENT_EVIDENCE: "insufficient",
};

export default function ReportView({ report }: { report: AssessmentReport }) {
  const counts = {
    PASS: report.requirements.filter((item) => item.decision === "PASS").length,
    FAIL: report.requirements.filter((item) => item.decision === "FAIL").length,
    INSUFFICIENT_EVIDENCE: report.requirements.filter((item) => item.decision === "INSUFFICIENT_EVIDENCE").length,
  };

  return (
    <section className="report-section">
      <div className={`decision-banner ${report.overall_decision.toLowerCase()}`}>
        <div>
          <p>Overall release decision</p>
          <h2>{report.overall_decision}</h2>
        </div>
        <div className="decision-meta">
          <span>{report.target_release}</span>
          <span>{report.project_key}</span>
          <span>{report.requirements.length} requirements</span>
        </div>
      </div>

      {!!report.investigation_errors?.length && (
        <div className="error-banner" role="alert">
          <strong>Investigation incomplete</strong>
          <ul>
            {report.investigation_errors.map((error) => <li key={error}>{error}</li>)}
          </ul>
        </div>
      )}

      {report.target && (
        <div className="target-grid">
          <div><span>Release</span><strong>{report.target.release}</strong></div>
          <div><span>Commit</span><strong>{report.target.commit}</strong></div>
          <div><span>Service</span><strong>{report.target.service}</strong></div>
          <div><span>Environment</span><strong>{report.target.environment}</strong></div>
          <div><span>Prompt</span><strong>{report.target.prompt}</strong></div>
        </div>
      )}

      <div className="metric-grid">
        <div className="metric-card pass"><span>Passed</span><strong>{counts.PASS}</strong></div>
        <div className="metric-card fail"><span>Failed</span><strong>{counts.FAIL}</strong></div>
        <div className="metric-card insufficient"><span>Insufficient</span><strong>{counts.INSUFFICIENT_EVIDENCE}</strong></div>
        <div className="metric-card"><span>Execution</span><strong>{report.execution_time_seconds.toFixed(1)}s</strong></div>
      </div>

      <div className="requirements-header">
        <div>
          <p className="card-kicker">Requirement analysis</p>
          <h2>Evidence decisions</h2>
        </div>
        {report.token_usage && (
          <span className="token-chip">{report.token_usage.total_tokens.toLocaleString()} tokens</span>
        )}
        {report.model_provider && report.model_name && (
          <span className="token-chip">{report.model_provider} · {report.model_name}</span>
        )}
      </div>

      <div className="requirement-list">
        {report.requirements.map((req) => (
          <article className="requirement-card" key={req.requirement_id}>
            <div className="requirement-top">
              <div>
                <div className="requirement-id">{req.requirement_id}</div>
                <h3>{req.summary}</h3>
              </div>
              <span className={`decision-chip ${decisionClass[req.decision]}`}>
                {req.decision === "INSUFFICIENT_EVIDENCE" ? "INSUFFICIENT" : req.decision}
              </span>
            </div>

            <div className="requirement-meta">
              <span>Jira: <strong>{req.jira_key}</strong></span>
              <span>{req.mandatory ? "Mandatory" : "Optional"}</span>
            </div>

            <p className="explanation">{req.explanation}</p>

            {req.evidence_refs.length > 0 && (
              <div className="evidence-box">
                <span>Supporting evidence</span>
                <div>
                  {req.evidence_refs.map((ref) => (
                    <code key={ref}>{ref}</code>
                  ))}
                </div>
              </div>
            )}

            {req.outstanding_items.length > 0 && (
              <div className="outstanding-box">
                <span>Outstanding</span>
                <ul>
                  {req.outstanding_items.map((item) => <li key={item}>{item}</li>)}
                </ul>
              </div>
            )}
          </article>
        ))}
      </div>
    </section>
  );
}
