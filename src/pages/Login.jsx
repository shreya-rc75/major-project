import { useState } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import { Eye, EyeOff, KeyRound, Microscope } from "lucide-react";
import { useAuth } from "../context/AuthContext.jsx";
import { InlineError } from "../components/common/States.jsx";
import DisclaimerBanner from "../components/common/DisclaimerBanner.jsx";

export default function Login() {
  const { user, login, verify2fa, notice } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPw, setShowPw] = useState(false);
  const [tempToken, setTempToken] = useState(null);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  if (user) return <Navigate to={location.state?.from || "/dashboard"} replace />;

  const submitPassword = async (e) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const res = await login(email.trim(), password);
      if (res.requires2fa) setTempToken(res.tempToken);
      else navigate(location.state?.from || "/dashboard", { replace: true });
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };

  const submitCode = async (e) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await verify2fa(tempToken, code);
      navigate(location.state?.from || "/dashboard", { replace: true });
    } catch (err) {
      setError(err);
      if (err.status === 401 && /expired/i.test(err.message)) setTempToken(null);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="auth-page">
      <section className="auth-card">
        <div className="brand big">
          <Microscope size={30} aria-hidden="true" />
          <span>CerviNexa</span>
        </div>
        <p className="muted center">An integrated cervical cancer stage detection and future risk prediction system</p>

        {notice && <p className="notice">{notice}</p>}

        {!tempToken ? (
          <form onSubmit={submitPassword} noValidate>
            <h1>Sign in</h1>
            <label htmlFor="email">Email</label>
            <input id="email" type="email" autoComplete="username" value={email} required
              onChange={(e) => setEmail(e.target.value)} />
            <label htmlFor="password">Password</label>
            <div className="input-with-btn">
              <input id="password" type={showPw ? "text" : "password"} autoComplete="current-password"
                value={password} required onChange={(e) => setPassword(e.target.value)} />
              <button type="button" className="icon-btn" onClick={() => setShowPw((s) => !s)}
                aria-label={showPw ? "Hide password" : "Show password"}>
                {showPw ? <EyeOff size={18} /> : <Eye size={18} />}
              </button>
            </div>
            <InlineError error={error} />
            <button className="btn primary block" disabled={busy || !email || !password}>
              {busy ? "Signing in…" : "Sign in"}
            </button>
            <div className="auth-links">
              <Link to="/forgot-password">Forgot password?</Link>
              <span className="muted">New users are added by an administrator.</span>
            </div>
          </form>
        ) : (
          <form onSubmit={submitCode} noValidate>
            <h1>
              <KeyRound size={22} aria-hidden="true" /> Two-factor authentication
            </h1>
            <p className="muted">Enter the 6-digit code from your authenticator app.</p>
            <label htmlFor="code">Authentication code</label>
            <input id="code" inputMode="numeric" autoComplete="one-time-code" maxLength={6} pattern="\d{6}"
              className="code-input" value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} />
            <InlineError error={error} />
            <button className="btn primary block" disabled={busy || code.length !== 6}>
              {busy ? "Verifying…" : "Verify"}
            </button>
            <button type="button" className="btn ghost block" onClick={() => { setTempToken(null); setCode(""); }}>
              Back
            </button>
          </form>
        )}
        <DisclaimerBanner />
      </section>
    </div>
  );
}
