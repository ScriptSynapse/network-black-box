import { ms, pct } from "../utils/format.js";

// Four cards: Wi-Fi link, gateway, internet, DNS. Values come from /api/status.
function Card({ title, ok, skipped, main, sub, foot }) {
  const cls = skipped ? "card-skipped" : ok === false ? "card-bad" : ok ? "card-ok" : "";
  return (
    <div className={`health-card ${cls}`}>
      <div className="health-title">
        <span className="dot" />
        {title}
      </div>
      <div className="health-main">{main}</div>
      <div className="health-sub">{sub}</div>
      {foot && <div className="health-foot">{foot}</div>}
    </div>
  );
}

const isSkipped = (p) => p?.status === "skipped";

export default function HealthCards({ status }) {
  const p = status?.probes || {};
  const link = status?.link || {};
  const iface = p.interface;
  const gw = p.gateway;
  const icmp = p.external_icmp;
  const tcp = p.external_tcp;
  const dns = p.dns;
  const internetOk = icmp || tcp ? Boolean(icmp?.ok || tcp?.ok) : undefined;

  return (
    <section className="health-grid">
      <Card
        title="Wi-Fi / Interface"
        ok={iface?.ok}
        main={iface ? (iface.ok ? link.ssid || link.interface || "Connected" : "Disconnected") : "—"}
        sub={iface?.ok && link.signal_pct != null ? `Signal ${link.signal_pct}%` : iface?.error || ""}
        foot={link.interface}
      />
      <Card
        title="Gateway"
        ok={gw?.ok}
        skipped={isSkipped(gw)}
        main={gw ? (gw.ok ? ms(gw.rtt_ms) : isSkipped(gw) ? "Not tested" : "No reply") : "—"}
        sub={gw?.target || ""}
      />
      <Card
        title="Internet"
        ok={internetOk}
        skipped={isSkipped(icmp)}
        main={icmp?.ok ? ms(icmp.rtt_ms) : tcp?.ok ? `${ms(tcp.rtt_ms)} (TCP)` : icmp ? "Unreachable" : "—"}
        sub={icmp && !isSkipped(icmp) ? `Packet loss ${pct(icmp.loss_pct)}` : ""}
        foot={icmp?.target}
      />
      <Card
        title="DNS"
        ok={dns?.ok}
        skipped={isSkipped(dns)}
        main={dns ? (dns.ok ? ms(dns.rtt_ms) : isSkipped(dns) ? "Not tested" : "Failing") : "—"}
        sub={dns?.ok ? dns.target : dns?.error || ""}
      />
    </section>
  );
}
