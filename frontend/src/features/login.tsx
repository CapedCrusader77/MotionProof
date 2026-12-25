import { useEffect, useState, type FormEvent, type KeyboardEvent } from "react";
import { Eye, EyeOff } from "lucide-react";
import { useApp } from "../stores/app";
import { ApiError, auth } from "../lib/api";
import "./login.css";
import { LongExposure } from "./LongExposure";
import { Mark } from "../components/Mark";

/** The three planets of the reference gearbox's first stage, exposed long while the sun turns. The
 *  still for reduced motion comes from scripts/make_signin_art.py. */
const Picture = () => (
  <aside className="lg-picture"><LongExposure className="lg-photo" />
    <p>Points on the three planet gears of the reference joint, drawn while its motor turns. The tooth counts are those of the model.</p></aside>
);

export function LoginScreen() {
  const login = useApp((s) => s.login);
  const [mode, setMode] = useState<"signin" | "register">("signin");
  // a server with closed registration makes its accounts itself (Settings, or `motionproof account`)
  const [registration, setRegistration] = useState<"open" | "closed">("open");
  useEffect(() => { auth.config().then((c) => setRegistration(c.registration), () => undefined); }, []);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [caps, setCaps] = useState(false);
  const [err, setErr] = useState<{ email?: string; password?: string; form?: string }>({});
  const register = mode === "register";

  async function submit(e: FormEvent) {
    e.preventDefault();
    const next: typeof err = {};
    if (!/^\S+@\S+\.\S+$/.test(email.trim())) next.email = "Enter an email address, like name@lab.org.";
    if (register && password.length < 8) next.password = "Use at least 8 characters.";
    else if (password.length < 1) next.password = "Enter your password.";
    setErr(next);
    if (next.email || next.password) return;
    setBusy(true);
    try {
      const { user } = register
        ? await auth.register(email.trim(), password, name.trim())
        : await auth.login(email.trim(), password);
      login(user.email);
    } catch (x) {
      setErr({ form: x instanceof ApiError && x.status === 0 ? x.message : (x as Error).message.replace(/^./, (c) => c.toUpperCase()) + "." });
      setBusy(false);
    }
  }

  function switchMode() {
    setMode(register ? "signin" : "register");
    setErr({});
  }

  return (
    <div className="lg">
      <main className="lg-side" id="main-content">
        <a className="lg-brand" href="#/"><Mark />MotionProof</a>
        <form className="lg-form" onSubmit={submit} noValidate>
          <h1>{register ? "Create an account" : "Sign in"}</h1>
          <p className="lg-lede">{register ? "The account lives on this MotionProof server. It keeps your password only as a salted hash." : "Your projects are where you left them."}</p>
          {err.form && <p className="lg-err form" role="alert">{err.form}</p>}
          {register && <label className="lg-f"><span>Name <em>optional</em></span><input className="input" autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} /></label>}
          <label className="lg-f"><span>Email</span>
            <input className="input" type="email" autoComplete="username" inputMode="email" value={email} autoFocus onChange={(e) => setEmail(e.target.value)} aria-invalid={!!err.email} aria-describedby={err.email ? "lg-e1" : undefined} />
            {err.email && <em id="lg-e1" className="lg-err">{err.email}</em>}</label>
          <label className="lg-f"><span>Password {register && <em>at least 8 characters</em>}</span>
            <div className="lg-pw">
              <input className="input" type={show ? "text" : "password"} autoComplete={register ? "new-password" : "current-password"} value={password}
                onChange={(e) => setPassword(e.target.value)} onKeyUp={(e: KeyboardEvent) => setCaps(e.getModifierState("CapsLock"))} onBlur={() => setCaps(false)} aria-invalid={!!err.password} aria-describedby={err.password ? "lg-e2" : undefined} />
              <button type="button" className="btn ghost" onClick={() => setShow(!show)} aria-label={show ? "Hide password" : "Show password"} aria-pressed={show}>{show ? <EyeOff /> : <Eye />}</button></div>
            {caps && <em className="lg-caps" role="status">Caps Lock is on.</em>}
            {err.password && <em id="lg-e2" className="lg-err">{err.password}</em>}</label>
          <button className="btn primary lg-go" type="submit" disabled={busy}>{busy ? (register ? "Creating account…" : "Signing in…") : register ? "Create account" : "Sign in"}</button>
          <p className="lg-other">{registration === "open" ? <>{register ? "You have an account?" : "New to this server?"} <button type="button" className="linkish" onClick={switchMode}>{register ? "Sign in" : "Create an account"}</button></> : "Accounts on this server are made by its administrator."}</p>
        </form>
        <a className="lg-about" href="#/">What MotionProof does</a>
      </main>
      <Picture />
    </div>
  );
}
