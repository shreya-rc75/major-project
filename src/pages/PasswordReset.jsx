import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Microscope } from "lucide-react";
import api from "../services/api.js";
import { InlineError } from "../components/common/States.jsx";

export function ForgotPassword() {
  const [email, setEmail] = useState("");
  const [done, setDone] = useState(null);
  const [error, setError] = useState(null);
  const submit = async (e) => {
    e.preventDefault();
    setError(null);
    try {
      setDone((await api.requestPasswordReset(email.trim())).message);
    } catch (err) {
      setError(err);
    }
  };
  return (
    <div className="auth-page">
      <section className="auth-card">
        <div className="brand big"><Microscope size={30} aria-hidden="true" /><span>NextCervical</span></div>
        <h1>Reset password</h1>
        {done ? (
          <>
            <p className="notice">{done}</p>
            <p className="muted small">
              This project has no email service: the reset link is printed in the backend server log.
            </p>
          </>
        ) : (
          <form onSubmit={submit}>
            <label htmlFor="email">Email</label>
            <input id="email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
            <InlineError error={error} />
            <button className="btn primary block" disabled={!email}>Send reset link</button>
          </form>
        )}
        <Link to="/login">Back to sign in</Link>
      </section>
    </div>
  );
}

export function ResetPassword() {
  const [params] = useSearchParams();
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [done, setDone] = useState(false);
  const [error, setError] = useState(null);
  const token = params.get("token");
  const submit = async (e) => {
    e.preventDefault();
    setError(null);
    if (pw !== pw2) return setError(new Error("Passwords do not match."));
    try {
      await api.confirmPasswordReset(token, pw);
      setDone(true);
    } catch (err) {
      setError(err);
    }
  };
  return (
    <div className="auth-page">
      <section className="auth-card">
        <div className="brand big"><Microscope size={30} aria-hidden="true" /><span>NextCervical</span></div>
        <h1>Choose a new password</h1>
        {!token ? <p className="inline-error">This reset link is missing its token.</p> : done ? (
          <p className="notice">Password updated. You can now sign in.</p>
        ) : (
          <form onSubmit={submit}>
            <label htmlFor="pw">New password</label>
            <input id="pw" type="password" autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} />
            <p className="hint">At least 8 characters, with letters and digits.</p>
            <label htmlFor="pw2">Confirm password</label>
            <input id="pw2" type="password" autoComplete="new-password" value={pw2} onChange={(e) => setPw2(e.target.value)} />
            <InlineError error={error} />
            <button className="btn primary block" disabled={!pw || !pw2}>Update password</button>
          </form>
        )}
        <Link to="/login">Back to sign in</Link>
      </section>
    </div>
  );
}
