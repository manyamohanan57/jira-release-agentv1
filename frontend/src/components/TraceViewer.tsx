import type { ToolTraceStep } from "@/types/assessment";

const toolLabels: Record<string, string> = {
  search_issues: "Search Jira",
  get_issue: "Get issue",
  get_issue_comments: "Read comments",
  get_linked_issues: "Follow links",
  model_request: "Model request",
  model_response: "Model response",
};

export default function TraceViewer({ trace }: { trace: ToolTraceStep[] }) {
  return (
    <section className="trace-section">
      <div className="requirements-header">
        <div>
          <p className="card-kicker">Audit trail</p>
          <h2>Investigation trace</h2>
        </div>
        <span className="token-chip">{trace.length} actions</span>
      </div>

      <div className="timeline">
        {trace.map((item) => (
          <article className="timeline-item" key={item.step}>
            <div className="timeline-node">{item.step}</div>
            <div className="timeline-card">
              <div className="timeline-heading">
                <strong>{toolLabels[item.tool_name] ?? item.tool_name}</strong>
                <time>{new Date(item.timestamp).toLocaleTimeString()}</time>
              </div>
              <p>{item.result_summary}</p>
              {Object.keys(item.args).length > 0 && (
                <details>
                  <summary>View parameters</summary>
                  <pre>{JSON.stringify(item.args, null, 2)}</pre>
                </details>
              )}
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}
