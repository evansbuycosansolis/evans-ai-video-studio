export type DirectorStatus = {
  configured: boolean;
  provider: string;
  model: string;
  remote: boolean;
  remote_enabled: boolean;
  message: string;
  providers?: { id: string; label: string }[];
  spend?: {
    request_limit_usd: number;
    session_limit_usd: number;
    accounted_usd: number;
    available_usd: number;
    rates_configured: boolean;
    note: string;
    requests: {
      id: string;
      model: string;
      status: string;
      accounted_usd: number;
      tokens: { input_tokens: number; output_tokens: number } | null;
    }[];
  } | null;
};
export type EditingPlan = {
  id: string;
  revision: number;
  status: string;
  description: string;
  changes: string[];
  affected_ids: string[];
  destructive: boolean;
  provider: string;
  model: string;
  operations: Record<string, unknown>[];
  created_at: string;
};
export type ConversationMessage = {
  id: string;
  role: string;
  content: string;
  plan_id: string | null;
  created_at: string;
};
export type Conversation = {
  messages: ConversationMessage[];
  plans: EditingPlan[];
};
