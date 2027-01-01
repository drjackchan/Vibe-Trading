import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router";
import { authHeaders } from "@/lib/apiAuth";
import "./paperDesk.css";

type Desk = {
  paused: boolean;
  updated_at: string;
  polymarket_trade_count?: number;
  starting_note: string;
  currency_note: string;
  fx: { rate: number; source: string; live: boolean };
  totals: { pnl_hkd: number; worst_drop_hkd: number; risk_limit_hit: boolean };
  accounts: Array<Record<string, any>>;
  trades: Array<Record<string, any>>;
  ideas: Array<Record<string, any>>;
  risk_log: Array<Record<string, any>>;
  limits: Record<string, any>;
  feed: Array<{ id: string; at: string; text: string }>;
  bots: Array<{ role: string; status: string; detail: string }>;
  real_accounts: Record<string, { label: string; mode_label: string }>;
  switch_to_real: { available: boolean; reason: string };
  explanations: Record<string, string>;
};

const PAGES = [
  { id: "overview", to: "/paper-desk", label: "Overview" },
  { id: "trades", to: "/paper-desk/trades", label: "Trades" },
  { id: "ideas", to: "/paper-desk/ideas", label: "Ideas" },
  { id: "risk", to: "/paper-desk/risk", label: "Risk" },
];

function money(value: number | null | undefined) {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  const sign = value < 0 ? "-" : "";
  return `${sign}HK$${Math.abs(value).toLocaleString(undefined, { maximumFractionDigits: 2 })}`;
}

function tone(value: number | null | undefined) {
  if (!value) return "";
  return value > 0 ? "desk-up" : "desk-down";
}

function formatHkt(value: string | undefined) {
  if (!value) return "—";
  if (value.endsWith(" HKT")) return value;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Hong_Kong",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).formatToParts(date);
  const pick = (type: string) => parts.find((part) => part.type === type)?.value || "";
  return `${pick("year")}-${pick("month")}-${pick("day")} ${pick("hour")}:${pick("minute")}:${pick("second")} HKT`;
}

async function loadDesk(): Promise<Desk> {
  const response = await fetch("/api/paper-desk", { headers: await authHeaders(), credentials: "same-origin" });
  if (response.status === 401) {
    window.location.assign("/login");
    throw new Error("Login required");
  }
  if (!response.ok) throw new Error("Trading desk is unavailable");
  return response.json();
}

async function postDesk(path: string): Promise<Desk> {
  const response = await fetch(path, { method: "POST", headers: await authHeaders(), credentials: "same-origin" });
  if (response.status === 401) {
    window.location.assign("/login");
    throw new Error("Login required");
  }
  if (!response.ok) throw new Error("Could not update the desk");
  return response.json();
}

function Spark({ points }: { points: Array<{ equity_usd: number }> }) {
  if (!points.length) return <svg className="desk-spark" viewBox="0 0 120 56" aria-hidden="true" />;
  const values = points.map((point) => point.equity_usd);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const d = values
    .map((value, index) => {
      const x = (index / Math.max(values.length - 1, 1)) * 120;
      const y = 50 - ((value - min) / span) * 44;
      return `${index === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  return (
    <svg className="desk-spark" viewBox="0 0 120 56" role="img" aria-label="Paper account value chart">
      <path d={d} fill="none" stroke="#7fb3d5" strokeWidth="1.6" />
    </svg>
  );
}

export function PaperDesk() {
  const { page } = useParams();
  const current = page && PAGES.some((item) => item.id === page) ? page : "overview";
  const [desk, setDesk] = useState<Desk | null>(null);
  const [error, setError] = useState("");
  const [market, setMarket] = useState("all");
  const [status, setStatus] = useState("all");

  useEffect(() => {
    let alive = true;
    const tick = () => {
      loadDesk()
        .then((payload) => {
          if (alive) {
            setDesk(payload);
            setError("");
          }
        })
        .catch((err: Error) => {
          if (alive) setError(err.message);
        });
    };
    tick();
    const timer = window.setInterval(tick, 700);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, []);

  const trades = useMemo(() => {
    return (desk?.trades ?? []).filter((trade) => {
      if (market !== "all" && trade.market !== market) return false;
      if (status !== "all" && trade.status !== status) return false;
      return true;
    });
  }, [desk, market, status]);

  async function togglePause() {
    if (!desk) return;
    setDesk(await postDesk(desk.paused ? "/api/paper-desk/resume" : "/api/paper-desk/pause"));
  }

  return (
    <div className="paper-desk">
      <div className="desk-top">
        <div>
          <div className="desk-brand">Trading desk</div>
          <div className="desk-muted">Local pretend-money monitor. Live trading is hard-disabled.</div>
        </div>
        <div className="desk-tabs">
          <span className="desk-chip">PAPER</span>
          <span className="desk-chip real">REAL accounts not connected</span>
          <button className="desk-pause" type="button" onClick={() => void togglePause()}>
            {desk?.paused ? "Resume" : "Pause"}
          </button>
        </div>
      </div>

      <nav className="desk-tabs" aria-label="Trading desk pages">
        {PAGES.map((item) => (
          <Link key={item.id} to={item.to} className={current === item.id ? "active" : ""}>
            {item.label}
          </Link>
        ))}
      </nav>

      {error && <p className="desk-note">{error}</p>}
      {!desk && !error && <p className="desk-note">Loading the trading desk…</p>}

      {desk && current === "overview" && (
        <>
          <div className="desk-kpis">
            <div className="desk-kpi">
              <span>Total pretend profit or loss</span>
              <strong className={tone(desk.totals.pnl_hkd)}>{money(desk.totals.pnl_hkd)}</strong>
              <div className="desk-muted">{desk.explanations.pnl}</div>
            </div>
            <div className="desk-kpi">
              <span>Worst drop from a peak</span>
              <strong>{money(desk.totals.worst_drop_hkd)}</strong>
              <div className="desk-muted">{desk.explanations.drawdown}</div>
            </div>
            <div className="desk-kpi">
              <span>Risk limit hit</span>
              <strong>{desk.totals.risk_limit_hit ? "Yes" : "No"}</strong>
              <div className="desk-muted">Last updated {formatHkt(desk.updated_at)}</div>
            </div>
          </div>

          <div className="desk-tickers">
            {desk.accounts.map((account) => (
              <div className="desk-card" key={`ticker-${account.id}`}>
                <div className="desk-muted">{account.label} ticker · {account.quote?.label || account.quote?.symbol || account.watch}</div>
                <strong>{account.price_hkd == null ? "Quote unavailable" : money(account.price_hkd)}</strong>
                <div className="desk-muted">{account.quote?.source || "Public market data"}</div>
              </div>
            ))}
          </div>

          <div className="desk-accounts" style={{ marginTop: 12 }}>
            {desk.accounts.map((account) => (
              <article className="desk-card" key={account.id}>
                <h2>
                  {account.label} <span className="desk-chip">{account.mode_label}</span>
                </h2>
                <div>Balance {money(account.equity_hkd)}</div>
                <div className={tone(account.pnl_hkd)}>Profit or loss {money(account.pnl_hkd)}</div>
                <div>
                  Versus simply holding {money(account.vs_hold_hkd)} · {account.beat_hold ? "ahead of holding" : "not ahead of holding"}
                </div>
                <div className="desk-muted">{desk.explanations.hold}</div>
                <Spark points={account.curve || []} />
                <div className="desk-muted">{account.starting_note}</div>
              </article>
            ))}
          </div>

          <div className="desk-bots">
            {desk.bots.map((bot) => (
              <div className={`desk-bot ${bot.status === "working" ? "working" : ""} ${bot.status === "paused" ? "paused" : ""}`} key={bot.role}>
                <h3>
                  <span className="desk-pulse" />
                  {bot.role}
                </h3>
                <div className="desk-status">{bot.status === "working" ? "Working" : bot.status}</div>
                <div>{bot.detail}</div>
              </div>
            ))}
          </div>

          <div className="desk-feed">
            <strong>Activity</strong>
            <ul>
              {desk.feed.map((item) => (
                <li key={item.id}>
                  {item.text} <span className="desk-muted">{formatHkt(item.at)}</span>
                </li>
              ))}
            </ul>
          </div>
        </>
      )}

      {desk && current === "trades" && (
        <>
          <p className="desk-note">
            Polymarket paper trades: {desk.polymarket_trade_count ?? desk.trades.filter((trade) => trade.market === "polymarket").length}. Each fill is labeled PAPER.
          </p>
          <div className="desk-filters">
            <select value={market} onChange={(event) => setMarket(event.target.value)} aria-label="Filter by market">
              <option value="all">All markets</option>
              <option value="stocks">Stocks</option>
              <option value="crypto">Crypto</option>
              <option value="polymarket">Polymarket</option>
            </select>
            <select value={status} onChange={(event) => setStatus(event.target.value)} aria-label="Filter by open or closed">
              <option value="all">Open and closed</option>
              <option value="open">Open</option>
              <option value="closed">Closed</option>
            </select>
          </div>
          <div className="desk-table-wrap">
            <table className="desk-table">
              <thead>
                <tr>
                  <th>Market</th>
                  <th>Bought or sold</th>
                  <th>Time</th>
                  <th>Price</th>
                  <th>Size</th>
                  <th>Fees</th>
                  <th className="wrap">Reason</th>
                  <th>Open or closed</th>
                  <th>Profit or loss</th>
                </tr>
              </thead>
              <tbody>
                {trades.map((trade) => (
                  <tr key={trade.id}>
                    <td>{trade.market} · {trade.symbol} · PAPER</td>
                    <td>{trade.side}</td>
                    <td>{formatHkt(trade.time)}</td>
                    <td>{money(trade.price_hkd)}</td>
                    <td>{trade.size}</td>
                    <td>{money(trade.fees_hkd)}</td>
                    <td className="wrap">{trade.reason}</td>
                    <td>{trade.status}</td>
                    <td className={tone(trade.pnl_hkd)}>{money(trade.pnl_hkd)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      {desk && current === "ideas" && (
        <div className="desk-table-wrap">
          <table className="desk-table">
            <thead>
              <tr>
                <th className="wrap">Idea</th>
                <th className="wrap">Why it might work</th>
                <th className="wrap">What would make it fail</th>
                <th>Critic verdict</th>
              </tr>
            </thead>
            <tbody>
              {desk.ideas.map((idea) => (
                <tr key={idea.id}>
                  <td className="wrap">{idea.market} · {idea.side} {idea.symbol}</td>
                  <td className="wrap">{idea.thesis}</td>
                  <td className="wrap">{idea.fail_if}</td>
                  <td>{idea.critic || idea.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {desk && current === "risk" && (
        <>
          <div className="desk-accounts" style={{ marginTop: 12 }}>
            <article className="desk-card">
              <h2>Limits in force</h2>
              <p>Max loss on one trade: {money(desk.limits.max_loss_per_trade_hkd)}</p>
              <p className="desk-muted">{desk.limits.max_loss_per_trade_note}</p>
              <p>Daily loss limit: {money(desk.limits.daily_loss_limit_hkd)}</p>
              <p className="desk-muted">{desk.limits.daily_loss_note}</p>
            </article>
            {Object.values(desk.real_accounts).map((account) => (
              <article className="desk-card" key={account.label}>
                <h2>{account.label}</h2>
                <span className="desk-chip real">{account.mode_label}</span>
                <p className="desk-muted">Shown separately from paper. Not connected.</p>
              </article>
            ))}
          </div>
          <div className="desk-table-wrap">
            <table className="desk-table">
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Account</th>
                  <th>Limit</th>
                  <th>What happened</th>
                </tr>
              </thead>
              <tbody>
                {desk.risk_log.map((row) => (
                  <tr key={row.id}>
                    <td>{formatHkt(row.at)}</td>
                    <td>{row.account_id}</td>
                    <td>{row.limit}</td>
                    <td>{row.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      {desk && (
        <div className="desk-note">
          <p>{desk.starting_note}</p>
          <p>{desk.currency_note} USD/HKD {desk.fx.rate} · {desk.fx.source}</p>
          <p>{desk.explanations.paper} {desk.explanations.real}</p>
          <p>{desk.switch_to_real.reason}</p>
        </div>
      )}
    </div>
  );
}
