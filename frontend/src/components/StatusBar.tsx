import type { EngineStatus } from "../lib/types";
import { requestNotificationPermission } from "../lib/sound";

interface Props {
  status: EngineStatus | null;
  notifPerm: NotificationPermission;
  onNotifPermChange: (p: NotificationPermission) => void;
}

function formatAge(seconds: number | null | undefined): string {
  if (seconds == null) return "n/a";
  if (seconds < 60) return `${seconds}s ago`;
  const mins = Math.floor(seconds / 60);
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  const rem = mins % 60;
  return `${hrs}h ${rem}m ago`;
}

export function StatusBar({ status, notifPerm, onNotifPermChange }: Props) {
  const handleEnableAlerts = async () => {
    const p = await requestNotificationPermission();
    onNotifPermChange(p);
  };

  const ageSec = status?.latest_candle_age_seconds;
  const ageWarn = ageSec != null && status?.market_open && ageSec > 600;

  return (
    <>
      <div className="status-bar">
        <div className="status-group">
          <span className={`badge ${status?.market_open ? "badge-long" : "badge-muted"}`}>
            {status?.market_open ? "MARKET OPEN" : "MARKET CLOSED"}
          </span>
          <span
            className={`badge ${
              status?.data_status === "STALE" || status?.login_status === "ERROR"
                ? "badge-warn"
                : "badge-long"
            }`}
          >
            SOURCE: {status?.data_source ?? "unknown"}
          </span>
          <span className={`badge ${ageWarn ? "badge-warn" : "badge-muted"}`}>
            CANDLE AGE: {formatAge(ageSec)}
          </span>
          <span className="mono">
            Last candle: {status?.last_candle_time ? status.last_candle_time.slice(11, 16) : "—"} IST
          </span>
        </div>
        <div className="status-group">
          {notifPerm !== "granted" && (
            <button className="btn" onClick={handleEnableAlerts}>
              Enable Browser Alerts &amp; Sound
            </button>
          )}
        </div>
      </div>
      {status?.sleep_warning && (
        <div className="sleep-banner">
          Warning: No candle poll has completed in over 10 minutes during market hours (laptop sleep or feed stall).
        </div>
      )}
    </>
  );
}
