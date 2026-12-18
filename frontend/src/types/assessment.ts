export type RequirementDecision = "PASS" | "FAIL" | "INSUFFICIENT_EVIDENCE";
export type OverallDecision = "READY" | "NEEDS_REVIEW" | "BLOCKED";

export interface RequirementResult {
  requirement_id: string;
  jira_key: string;
  summary: string;
  mandatory: boolean;
  decision: RequirementDecision;
  explanation: string;
  evidence_refs: string[];
  outstanding_items: string[];
}

export interface TargetBuild {
  release: string;
  commit: string;
  prompt: string;
  environment: string;
  service: string;
}

export interface ToolTraceStep {
  step: number;
  tool_name: string;
  args: Record<string, unknown>;
  result_summary: string;
  timestamp: string;
}

export interface AssessmentReport {
  project_key: string;
  dataset_scope: string;
  target_release: string;
  target?: TargetBuild;
  overall_decision: OverallDecision;
  requirements: RequirementResult[];
  trace: ToolTraceStep[];
  execution_time_seconds: number;
  model_provider?: string;
  model_name?: string;
  investigation_errors?: string[];
  token_usage?: {
    input_tokens: number;
    output_tokens: number;
    total_tokens: number;
  };
}
