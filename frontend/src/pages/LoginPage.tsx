/** Sign in / register. Minimal, centred, no marketing copy. */

import { useState, type FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";

import { Button, ErrorNote, Input, MicroLabel } from "../components/primitives";
import { ApiError } from "../lib/api";
import { useAuth } from "../lib/auth";
import "./login.css";

export default function LoginPage() {
  const { user, ready, login, register } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();

  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [orgName, setOrgName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (ready && user) {
    const from = (location.state as { from?: Location })?.from?.pathname ?? "/documents";
    return <Navigate to={from} replace />;
  }

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (mode === "login") await login(email, password);
      else await register(email, password, orgName);
      navigate("/documents", { replace: true });
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "Something went wrong. Try again.",
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="login">
      <form className="login__form" onSubmit={submit}>
        <h1 className="login__mark">Attest</h1>
        <p className="login__tagline">Verified structured data from business documents.</p>

        <div className="login__field">
          <MicroLabel htmlFor="email">Email</MicroLabel>
          <Input
            id="email"
            type="email"
            value={email}
            required
            autoComplete="username"
            autoFocus
            onChange={(event) => setEmail(event.target.value)}
          />
        </div>

        <div className="login__field">
          <MicroLabel htmlFor="password">Password</MicroLabel>
          <Input
            id="password"
            type="password"
            value={password}
            required
            minLength={10}
            autoComplete={mode === "login" ? "current-password" : "new-password"}
            onChange={(event) => setPassword(event.target.value)}
          />
        </div>

        {mode === "register" ? (
          <div className="login__field">
            <MicroLabel htmlFor="org">Organisation</MicroLabel>
            <Input
              id="org"
              value={orgName}
              required
              onChange={(event) => setOrgName(event.target.value)}
            />
          </div>
        ) : null}

        {error ? <ErrorNote>{error}</ErrorNote> : null}

        <Button emphasis="solid" type="submit" disabled={busy} className="login__submit">
          {busy ? "Signing in" : mode === "login" ? "Sign in" : "Create organisation"}
        </Button>

        <button
          type="button"
          className="login__switch"
          onClick={() => {
            setMode(mode === "login" ? "register" : "login");
            setError(null);
          }}
        >
          {mode === "login" ? "Create an organisation" : "Sign in to an existing account"}
        </button>
      </form>
    </div>
  );
}
