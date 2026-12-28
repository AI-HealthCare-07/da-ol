import { api } from "@/shared/api/client";

export type ServerLogLevel = "INFO" | "WARNING" | "ERROR";
export type ServerLogLogger = "daol.access" | "daol.error" | "daol.worker";

export interface ServerLogItem {
  id: number;
  level: ServerLogLevel;
  logger_name: ServerLogLogger;
  method: string;
  path: string;
  status_code: number;
  latency_ms: number | null;
  error_type: string | null;
  at: string | null;
  app_at: string | null;
  user_id: number | null;
  created_at: string;
}

export interface ServerLogListResponse {
  items: ServerLogItem[];
}

export interface ServerLogQuery {
  limit?: number;
  level?: ServerLogLevel | "";
  logger_name?: ServerLogLogger | "";
}

export function fetchServerLogs(query: ServerLogQuery, signal?: AbortSignal): Promise<ServerLogListResponse> {
  const params = new URLSearchParams();
  if (query.limit !== undefined) params.set("limit", String(query.limit));
  if (query.level) params.set("level", query.level);
  if (query.logger_name) params.set("logger_name", query.logger_name);
  const qs = params.toString();
  return api<ServerLogListResponse>(qs ? `/admin/server-logs?${qs}` : "/admin/server-logs", { signal });
}
