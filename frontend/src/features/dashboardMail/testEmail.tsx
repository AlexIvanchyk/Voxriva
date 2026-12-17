import { Alert, Button, Form, Input, Modal, Select, Spin } from "antd";
import { useEffect, useRef, useState } from "react";
import { errorMessage } from "../../shared/api/client";
import { authenticatedRequest, type Session } from "../session/session";
import type { PreviewTarget } from "../templates/layoutPicker";
import type { Draft, Template } from "../templates/types";
import { type EmailSettings, providerOptions, settingsPath } from "./options";

interface Props {
  item: Template;
  session: Session;
  draft: Draft;
  target: PreviewTarget | null;
  close: () => void;
}

export function TestEmailDialog({ item, session, draft, target, close }: Props) {
  const [project, setProject] = useState(target?.project_id ?? (item.projects.length === 1 ? item.projects[0].id : undefined));
  const [recipient, setRecipient] = useState(session.account.email);
  const [provider, setProvider] = useState<string>();
  const [scenario, setScenario] = useState<string>();
  const [settings, setSettings] = useState<EmailSettings>();
  const [failure, setFailure] = useState("");
  const [success, setSuccess] = useState("");
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const ready = !!project || item.project_count === 0;
  useEffect(() => {
    if (!ready) return;
    let active = true;
    authenticatedRequest<EmailSettings>(session, settingsPath(project), "GET").then(result => {
      if (!active) return;
      setSettings(result);
      setProvider(result.effective.test_provider_id ?? undefined);
    }).catch(reason => { if (active) setFailure(errorMessage(reason)); });
    return () => { active = false; };
  }, [session, project, ready]);
  const options = settings ? providerOptions(settings) : [];
  const valid = options.some(item => item.value === provider);
  const allowed = settings?.can_manage;
  const canSend = valid && !!recipient.trim() && !busy && !success;
  async function send() {
    if (lock.current || !canSend) return;
    lock.current = true; setBusy(true); setFailure("");
    try {
      const result = await authenticatedRequest<{ message: string }>(session, `/templates/${item.id}/send-test`, "POST", {
        branch_id: item.branch_id, project_id: project, environment_id: target?.environment_id,
        provider_revision_id: provider, recipient: recipient.trim(),
        draft: scenario ? { ...draft, preview_context: draft.scenarios[scenario] } : draft,
      });
      setSuccess(result.message || "Provider accepted the test email.");
    } catch (reason) { setFailure(errorMessage(reason)); lock.current = false; }
    finally { setBusy(false); }
  }
  return <Modal open title="Send test email" onCancel={close} closable={!busy} maskClosable={!busy} keyboard={!busy}
    footer={success ? <Button type="primary" onClick={close}>Done</Button> : <>
      <Button disabled={busy} onClick={close}>Cancel</Button>
      <Button type="primary" loading={busy} disabled={!canSend} htmlType="submit" form="send-test-email">Send email</Button>
    </>}>
    {success ? <Alert type="success" message={success} showIcon /> : <>
      <p>{item.name} · {item.locale} · {item.branch_name}</p>
      <Alert type="info" showIcon message="This sends a real email using the current draft, including unsaved edits."
        description="Only this test uses your selections. The draft stays unpublished." />
      <Form layout="vertical" id="send-test-email" onFinish={send} disabled={busy}>
        {item.project_count > 0 && <Form.Item label="Project" required extra={target && "Change the preview target in the editor to use a different project."}>
          <Select aria-label="Project" disabled={busy || !!target} placeholder="Select project" value={project}
            options={item.projects.map(p => ({ value: p.id, label: p.name }))}
            onChange={value => { setProject(value); setSettings(undefined); setProvider(undefined); setRecipient(session.account.email); setFailure(""); }} />
        </Form.Item>}
        {ready && !settings && !failure && <Spin />}
        <Form.Item label="Recipient" required>
          <Input aria-label="Recipient" type="email" required maxLength={254} value={recipient} disabled={busy || !allowed} onChange={event => setRecipient(event.target.value)} />
        </Form.Item>
        <Form.Item label="Test email provider" required>
          <Select aria-label="Test email provider" disabled={busy || !allowed} options={options} value={valid ? provider : undefined}
            placeholder="Choose a provider" onChange={setProvider} />
        </Form.Item>
        {settings && !valid && (provider || !options.length || !allowed) &&
          <Alert type="warning" message={provider ? "The configured provider revision is unavailable." : "Ask an administrator to configure a test email provider in Email settings."} />}
        <Form.Item label="Scenario">
          <Select aria-label="Scenario" allowClear value={scenario} placeholder="Current test data"
            options={Object.keys(draft.scenarios).map(value => ({ value, label: value }))} onChange={setScenario} />
        </Form.Item>
        {failure && <Alert showIcon type="error" message={failure} />}
      </Form>
    </>}
  </Modal>;
}
