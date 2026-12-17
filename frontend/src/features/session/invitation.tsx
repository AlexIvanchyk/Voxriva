import { Alert, Button, Form, Input, Spin, Typography } from "antd";
import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { ApiError, apiRequest, errorMessage } from "../../shared/api/client";
import { BrandLogo } from "../../shared/ui/BrandLogo";
import { authenticatedRequest, SignIn, type Session } from "./session";

const header = { "X-Voxriva-Client": "dashboard" };
const roleLabels = { project_admin: "Project admin", template_editor: "Template editor", operator: "Operator", viewer: "Viewer" };
type Invitation = {
  email: string;
  existing_account: boolean;
  expires_at: string;
  projects: { project_id: string; project_name: string; role: keyof typeof roleLabels }[];
};
type Registration = { display_name: string; password: string };

export function InvitationPage({ session, update, sessionError, retry }: {
  session: Session | null | undefined;
  update: (session: Session | null) => void;
  sessionError: string;
  retry: () => void;
}) {
  const location = useLocation();
  const navigate = useNavigate();
  // Retain the bearer token only in this component, including during MFA.
  const [token, setToken] = useState(() => new URLSearchParams(location.hash.slice(1)).get("token"));
  const [details, setDetails] = useState<Invitation>();
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const [accepted, setAccepted] = useState(false);
  const [login, setLogin] = useState(false);

  useEffect(() => {
    if (location.hash) navigate("/accept-invitation", { replace: true });
  }, [location.hash, navigate]);

  useEffect(() => {
    if (!token || accepted) return;
    let active = true;
    apiRequest<Invitation>("/api/v1/invitations/inspect", {
      method: "POST", headers: header, body: JSON.stringify({ token }),
    }).then(data => { if (active) setDetails(data); })
      .catch(e => { if (active) setError(errorMessage(e)); });
    return () => { active = false; };
  }, [token, accepted]);

  function signedIn(view: Session) {
    update(view);
    setLogin(false);
    if (accepted) navigate("/", { replace: true });
  }

  async function accept(registration?: Registration) {
    if (pending) return;
    setError("");
    setPending(true);
    try {
      await apiRequest("/api/v1/invitations/accept", {
        method: "POST",
        headers: session ? { ...header, "X-CSRF-Token": session.csrf_token } : header,
        body: JSON.stringify({ token, ...registration }),
      });
      setAccepted(true);
      setToken(null);
    } catch (e) {
      // The email may have acquired an account since the initial inspection.
      if (registration && e instanceof ApiError && e.statusCode === 409 && details) {
        try {
          const refreshed = await apiRequest<Invitation>("/api/v1/invitations/inspect", {
            method: "POST", headers: header, body: JSON.stringify({ token }),
          });
          setDetails(refreshed);
        } catch (failure) { setError(errorMessage(failure)); return; }
      }
      setError(errorMessage(e));
    } finally { setPending(false); }
  }

  async function switchAccount() {
    if (!session) return;
    setPending(true);
    try {
      await authenticatedRequest(session, "/auth/logout", "POST");
      update(null);
      setError("");
    } catch (e) { setError(errorMessage(e)); }
    finally { setPending(false); }
  }

  if (details && (login || (accepted && !session))) {
    return <SignIn email={details.email} onSignIn={signedIn} notice={accepted
      ? "Invitation accepted. Sign in with your new password."
      : "Sign in to confirm your invitation."} />;
  }
  return <main className="sign-in-page">
    <div className="sign-in-card" style={{ overflowWrap: "anywhere" }}>
      <div className="sign-in-brand"><BrandLogo /></div>
      <Typography.Title level={1}>{accepted ? "Invitation accepted" : "Project invitation"}</Typography.Title>
      {error && <Alert type="error" showIcon message={error} />}
      {accepted ? <Button type="primary" block onClick={() => navigate("/", { replace: true })}>Open dashboard</Button>
        : !token ? <Alert type="warning" showIcon message="Reopen the original link in your invitation email." />
        : sessionError ? <><Alert type="error" message={sessionError} /><Button onClick={retry}>Try again</Button></>
        : (!details || session === undefined) ? (error ? <Link to="/">Return to Voxriva</Link> : <Spin aria-label="Checking invitation" />)
        : <>
          <Typography.Paragraph>Invited as <strong>{details.email}</strong></Typography.Paragraph>
          <ul>{details.projects.map(project => <li key={project.project_id}>
            <strong>{project.project_name}</strong> · {roleLabels[project.role]}
          </li>)}</ul>
          <Typography.Paragraph type="secondary">Expires {new Date(details.expires_at).toLocaleString()}</Typography.Paragraph>
          {session && session.account.email !== details.email ? <>
            <Alert type="warning" showIcon message={`You are signed in as ${session.account.email}. Sign out to continue.`} />
            <Button block loading={pending} onClick={switchAccount}>Sign out</Button>
          </> : details.existing_account ? session
            ? <Button block type="primary" loading={pending} onClick={() => void accept()}>Accept invitation</Button>
            : <Button block type="primary" onClick={() => { setError(""); setLogin(true); }}>Sign in to continue</Button>
          : <Form layout="vertical" requiredMark={false} onFinish={({ display_name, password }: Registration) => accept({ display_name: display_name.trim(), password })}>
            <input hidden readOnly autoComplete="username" value={details.email} />
            <Form.Item label="Full name" name="display_name" rules={[{ required: true, whitespace: true }]}>
              <Input maxLength={100} autoComplete="name" />
            </Form.Item>
            <Form.Item label="New password" name="password" extra="Use 12–256 characters." rules={[{ required: true, min: 12, max: 256 }]}>
              <Input.Password autoComplete="new-password" />
            </Form.Item>
            <Form.Item label="Confirm new password" name="confirmation" dependencies={["password"]} rules={[
              { required: true },
              ({ getFieldValue }) => ({ async validator(_, value) {
                if (value && value !== getFieldValue("password")) throw new Error("The new passwords do not match.");
              } }),
            ]}>
              <Input.Password autoComplete="new-password" />
            </Form.Item>
            <Button type="primary" htmlType="submit" block loading={pending}>Create account and accept</Button>
          </Form>}
        </>}
    </div>
  </main>;
}
