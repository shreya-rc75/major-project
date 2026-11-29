import { useState } from "react";
import { ShieldCheck, ShieldOff } from "lucide-react";
import api from "../services/api.js";
import { useAuth } from "../context/AuthContext.jsx";
import { InlineError } from "../components/common/States.jsx";

export default function Security() {
  const { user, refreshUser } = useAuth();
  return (
    <div className="page narrow">
      <header className="page-head"><h1>Security</h1></header>
      <TwoFactorCard enabled={user.totp_enabled} onChange={refreshUser} />
      <PasswordCard />
    </div>
  );
}

function TwoFactorCard({ enabled, onChange }) {
  const [setup, setSetup] = useState(null);
  const [code, setCode] = useState("");
  const [msg, setMsg] = useState("");
  const [error, setError] = useState(null);
  const act = (fn) => async (e) => {
    e?.preventDefault();
    setError(null);
    setMsg("");
    try {
      await fn();
    } catch (err) {
      setError(err);
    }
  };
  return (
    <section className="card">
      <h2>{enabled ? <ShieldCheck size={20} aria-hidden="true" /> : <ShieldOff size={20} aria-hidden="true" />} Two-factor authentication</h2>
      <p className="muted">
        {enabled ? "Enabled. You will be asked for a code from your authenticator app at every sign-in."
          : "Add a second step to sign-in using an authenticator app (Google Authenticator, Microsoft Authenticator, Authy)."}
      </p>
      {msg && <p className="notice">{msg}</p>}
      {!enabled && !setup && (
        <button type="button" className="btn primary" onClick={act(async () => setSetup(await api.setup2fa()))}>Set up 2FA</button>
      )}
      {!enabled && setup && (
        <form onSubmit={act(async () => { await api.enable2fa(code); setSetup(null); setCode(""); setMsg("Two-factor authentication enabled."); await onChange(); })}>
          <ol className="steps">
            <li>Scan this QR code with your authenticator app.</li>
          </ol>
          <img className="qr" src={`data:image/png;base64,${setup.qr_png_base64}`} alt="2FA QR code" width={180} height={180} />
          <details><summary>Can't scan? Enter the key manually</summary><code className="mono">{new URL(setup.otpauth_uri).searchParams.get("secret")}</code></details>
          <label htmlFor="code">Enter the 6-digit code to confirm</label>
          <input id="code" className="code-input" inputMode="numeric" maxLength={6} value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} />
          <button className="btn primary" disabled={code.length !== 6}>Enable</button>
        </form>
      )}
      {enabled && (
        <form onSubmit={act(async () => { await api.disable2fa(code); setCode(""); setMsg("Two-factor authentication disabled."); await onChange(); })}>
          <label htmlFor="dcode">Enter a current code to disable 2FA</label>
          <input id="dcode" className="code-input" inputMode="numeric" maxLength={6} value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} />
          <button className="btn danger" disabled={code.length !== 6}>Disable 2FA</button>
        </form>
      )}
      <InlineError error={error} />
    </section>
  );
}

function PasswordCard() {
  const [f, setF] = useState({ current: "", next: "", confirm: "" });
  const [msg, setMsg] = useState("");
  const [error, setError] = useState(null);
  const set = (k) => (e) => setF((s) => ({ ...s, [k]: e.target.value }));
  const submit = async (e) => {
    e.preventDefault();
    setError(null);
    setMsg("");
    if (f.next !== f.confirm) return setError(new Error("New passwords do not match."));
    try {
      setMsg((await api.changePassword(f.current, f.next)).message);
      setF({ current: "", next: "", confirm: "" });
    } catch (err) {
      setError(err);
    }
  };
  return (
    <section className="card">
      <h2>Change password</h2>
      <form onSubmit={submit}>
        <label htmlFor="cur">Current password</label>
        <input id="cur" type="password" autoComplete="current-password" value={f.current} onChange={set("current")} />
        <label htmlFor="new">New password</label>
        <input id="new" type="password" autoComplete="new-password" value={f.next} onChange={set("next")} />
        <p className="hint">At least 8 characters, with letters and digits.</p>
        <label htmlFor="conf">Confirm new password</label>
        <input id="conf" type="password" autoComplete="new-password" value={f.confirm} onChange={set("confirm")} />
        {msg && <p className="notice">{msg}</p>}
        <InlineError error={error} />
        <button className="btn primary" disabled={!f.current || !f.next}>Change password</button>
      </form>
    </section>
  );
}
