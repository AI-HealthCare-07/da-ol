import { useEffect, useState } from "react";
import { ApiError } from "@/shared/api/client";
import {
  type ServerLogItem,
  type ServerLogLevel,
  type ServerLogLogger,
  fetchServerLogs,
} from "./api";
import styles from "./AdminLogsPage.module.css";

interface ErrorState {
  message: string;
  forbidden: boolean;
}

const TIME_FORMAT = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});

function formatTime(iso: string): string {
  const parsed = new Date(iso);
  return Number.isNaN(parsed.getTime()) ? iso : TIME_FORMAT.format(parsed);
}

function levelBadgeClass(level: ServerLogLevel): string {
  if (level === "ERROR") return styles.badgeError;
  if (level === "WARNING") return styles.badgeWarning;
  return styles.badgeInfo;
}

export function AdminLogsPage() {
  const [items, setItems] = useState<ServerLogItem[]>([]);
  const [level, setLevel] = useState<ServerLogLevel | "">("");
  const [loggerName, setLoggerName] = useState<ServerLogLogger | "">("");
  const [limit, setLimit] = useState<number>(50);
  const [refreshTick, setRefreshTick] = useState<number>(0);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<ErrorState | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetchServerLogs({ limit, level, logger_name: loggerName }, controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        setItems(res.items);
        setError(null);
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiError && err.status === 403 && err.code === "ADMIN_REQUIRED") {
          setError({ message: err.message, forbidden: true });
        } else if (err instanceof ApiError) {
          setError({ message: err.message, forbidden: false });
        } else {
          setError({ message: "로그를 불러오지 못했어요. 잠시 후 다시 시도해 주세요.", forbidden: false });
        }
        setLoading(false);
      });
    return () => controller.abort();
  }, [level, loggerName, limit, refreshTick]);

  const handleRefresh = () => {
    setLoading(true);
    setError(null);
    setRefreshTick((prev) => prev + 1);
  };

  const handleLevelChange = (next: ServerLogLevel | "") => {
    setLoading(true);
    setError(null);
    setLevel(next);
  };

  const handleLoggerChange = (next: ServerLogLogger | "") => {
    setLoading(true);
    setError(null);
    setLoggerName(next);
  };

  const handleLimitChange = (next: number) => {
    setLoading(true);
    setError(null);
    setLimit(next);
  };

  if (error?.forbidden) {
    return (
      <section className={styles.container}>
        <div className={styles.stateBox} role="alert">
          <p>{error.message}</p>
        </div>
      </section>
    );
  }

  return (
    <section className={styles.container}>
      <div className={styles.toolbar}>
        <label className={styles.field}>
          <span>레벨</span>
          <select
            className={styles.select}
            value={level}
            onChange={(e) => handleLevelChange(e.target.value as ServerLogLevel | "")}
          >
            <option value="">전체</option>
            <option value="INFO">INFO</option>
            <option value="WARNING">WARNING</option>
            <option value="ERROR">ERROR</option>
          </select>
        </label>

        <label className={styles.field}>
          <span>종류</span>
          <select
            className={styles.select}
            value={loggerName}
            onChange={(e) => handleLoggerChange(e.target.value as ServerLogLogger | "")}
          >
            <option value="">전체</option>
            <option value="daol.access">daol.access</option>
            <option value="daol.error">daol.error</option>
            <option value="daol.worker">daol.worker</option>
          </select>
        </label>

        <label className={styles.field}>
          <span>개수</span>
          <select
            className={styles.select}
            value={limit}
            onChange={(e) => handleLimitChange(Number(e.target.value))}
          >
            <option value={50}>50개</option>
            <option value={100}>100개</option>
            <option value={200}>200개</option>
            <option value={500}>500개</option>
            <option value={1000}>1000개</option>
          </select>
        </label>

        <button type="button" className={styles.refreshButton} onClick={handleRefresh} disabled={loading}>
          새로고침
        </button>
      </div>

      {loading ? (
        <div className={styles.stateBox} role="status">
          <p>로그를 불러오는 중이에요...</p>
        </div>
      ) : error ? (
        <div className={styles.stateBox} role="alert">
          <p>{error.message}</p>
          <button type="button" className={styles.refreshButton} onClick={handleRefresh}>
            다시 시도
          </button>
        </div>
      ) : items.length === 0 ? (
        <div className={styles.stateBox}>
          <p>조건에 맞는 로그가 없어요.</p>
        </div>
      ) : (
        <div className={styles.tableWrap}>
          <table className={styles.table}>
            <thead>
              <tr>
                <th>시각</th>
                <th>레벨 / 종류</th>
                <th>메서드 · 경로</th>
                <th>상태</th>
                <th>처리 시간</th>
                <th>에러 종류</th>
                <th>발생 위치</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => {
                const location = item.app_at ?? item.at ?? "-";
                return (
                  <tr key={item.id}>
                    <td>{formatTime(item.created_at)}</td>
                    <td>
                      <span className={`${styles.badge} ${levelBadgeClass(item.level)}`}>{item.level}</span>
                      <div className={styles.subText}>{item.logger_name}</div>
                    </td>
                    <td className={styles.mono}>
                      {item.method} {item.path}
                    </td>
                    <td>{item.status_code}</td>
                    <td>{item.latency_ms !== null ? `${item.latency_ms}ms` : "-"}</td>
                    <td className={styles.mono}>{item.error_type ?? "-"}</td>
                    <td className={styles.mono}>
                      {location}
                      {item.app_at && item.at && item.app_at !== item.at && (
                        <div className={styles.subText}>{item.at}</div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
