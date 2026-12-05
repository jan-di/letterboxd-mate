import { useEffect, useState } from "react";
import { api, ApiError, type AdminTask, type TaskStatus, type TaskSummary } from "../api";
import { useI18n } from "../i18n";

const PAGE = 50;
const STATUSES: TaskStatus[] = ["pending", "running", "done", "failed"];
const REFRESH_MS = 5000;

/** Read-only view of the task queue and its history (docs/spec/admin.md#tasks). */
export default function AdminTasks() {
  const { t, formatDateTime, formatNumber } = useI18n();
  const [summary, setSummary] = useState<TaskSummary | null>(null);
  const [status, setStatus] = useState("");
  const [queue, setQueue] = useState("");
  const [q, setQ] = useState("");
  const [type, setType] = useState(""); // debounced q
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<{ total: number; items: AdminTask[] } | null>(null);
  const [error, setError] = useState("");
  const [tick, setTick] = useState(0);

  useEffect(() => {
    const timer = setTimeout(() => {
      setType(q);
      setOffset(0);
    }, 250);
    return () => clearTimeout(timer);
  }, [q]);

  // The queue changes while one looks at it: refresh periodically.
  useEffect(() => {
    const timer = setInterval(() => setTick((n) => n + 1), REFRESH_MS);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => {
    let current = true;
    const fail = (e: unknown) =>
      current && setError(e instanceof ApiError ? e.message : t("common.requestFailed"));
    api
      .adminTaskSummary()
      .then((s) => current && setSummary(s))
      .catch(fail);
    api
      .adminTasks({ status, queue, type }, PAGE, offset)
      .then((d) => current && (setData(d), setError("")))
      .catch(fail);
    return () => {
      current = false;
    };
  }, [status, queue, type, offset, tick, t]);

  const duration = (task: AdminTask) => {
    if (!task.started_at || !task.finished_at) return "";
    const s = (Date.parse(task.finished_at) - Date.parse(task.started_at)) / 1000;
    return formatNumber(s, { style: "unit", unit: "second", unitDisplay: "short", maximumFractionDigits: 2 });
  };

  return (
    <>
      <div className="page-title">
        <h1 className="disp">{t("admin.tasks")}</h1>
      </div>
      <p className="muted">{t("admin.tasksNote")}</p>
      {error && <p className="error">{error}</p>}
      {summary && (
        <p className={`worker-status ${summary.worker?.alive ? "alive" : "dead"}`} role="status">
          {summary.worker === null
            ? t("admin.workerNever")
            : summary.worker.alive
              ? t("admin.workerAlive", {
                  since: formatDateTime(summary.worker.started_at),
                  seen: formatDateTime(summary.worker.last_seen),
                })
              : t("admin.workerDead", { seen: formatDateTime(summary.worker.last_seen) })}
          {summary.worker?.alive && summary.worker.current_task && (
            <>
              {" · "}
              {t("admin.workerRunning")} <code>{summary.worker.current_task}</code>
            </>
          )}
        </p>
      )}
      {summary && (
        <dl className="stats">
          {STATUSES.map((s) => (
            <div key={s} className={`stat ${s}`}>
              <dt>{t(`admin.status.${s}`)}</dt>
              <dd>{formatNumber(summary.counts[s])}</dd>
            </div>
          ))}
        </dl>
      )}
      <section className="panel">
        <div className="row">
          <label>
            {t("admin.search")}
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder={t("admin.searchTasksPlaceholder")}
              maxLength={100}
            />
          </label>
          <label>
            {t("admin.filterStatus")}
            <select
              value={status}
              onChange={(e) => {
                setStatus(e.target.value);
                setOffset(0);
              }}
            >
              <option value="">{t("admin.allStatuses")}</option>
              {STATUSES.map((s) => (
                <option key={s} value={s}>
                  {t(`admin.status.${s}`)}
                </option>
              ))}
            </select>
          </label>
          <label>
            {t("admin.filterQueue")}
            <select
              value={queue}
              onChange={(e) => {
                setQueue(e.target.value);
                setOffset(0);
              }}
            >
              <option value="">{t("admin.allQueues")}</option>
              {summary?.queues.map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </select>
          </label>
        </div>
        {data === null ? (
          <p className="muted">{t("common.loading")}</p>
        ) : data.items.length === 0 ? (
          <p className="muted">{t("admin.noEntries")}</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{t("admin.colTask")}</th>
                  <th>{t("admin.colStatus")}</th>
                  <th>{t("admin.colAttempts")}</th>
                  <th>{t("admin.colCreated")}</th>
                  <th>{t("admin.colRunAt")}</th>
                  <th>{t("admin.colDuration")}</th>
                  <th>{t("admin.colError")}</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((task) => (
                  <tr key={task.id}>
                    <td>
                      <code>{task.type}</code>
                      <span className="muted"> {task.queue}</span>
                    </td>
                    <td>{t(`admin.status.${task.status}`)}</td>
                    <td>
                      {task.attempts}/{task.max_attempts}
                    </td>
                    <td>{formatDateTime(task.created_at)}</td>
                    <td>{task.status === "pending" ? formatDateTime(task.run_at) : ""}</td>
                    <td>{duration(task)}</td>
                    <td>{task.error && <span className="task-error">{task.error}</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {data && data.total > PAGE && (
          <p className="row">
            <button className="secondary" disabled={offset === 0} onClick={() => setOffset(offset - PAGE)}>
              {t("admin.prev")}
            </button>
            <span className="muted">
              {t("admin.range", { from: offset + 1, to: Math.min(offset + PAGE, data.total), total: data.total })}
            </span>
            <button
              className="secondary"
              disabled={offset + PAGE >= data.total}
              onClick={() => setOffset(offset + PAGE)}
            >
              {t("admin.next")}
            </button>
          </p>
        )}
      </section>
    </>
  );
}
