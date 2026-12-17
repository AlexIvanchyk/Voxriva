"""English invitation shared by the template editor and dashboard mail."""

LINK = "https://example.invalid/accept-invitation"
BUTTON_STYLE = (
    "display:block;padding:15px 12px;color:#ffffff;text-decoration:none;"
    "font:bold 16px/22px Arial,Helvetica,sans-serif;border-radius:10px"
)

TEXT = """{{ inviter }} invited you to join their team on Voxriva.

Project access
{{ projects }}

Accept invitation
https://example.invalid/accept-invitation

This invitation expires on {{ expires_at }}.

If you weren't expecting this invitation, you can ignore this email."""

# The artwork is decorative. The wordmark, access details and action work even
# when a mail client drops gradients, rounded corners or the illustration.
HTML = """<div lang="en" style="background:#f1f3fa;padding:32px 4%;font-family:Arial,Helvetica,sans-serif;color:#151d39">
  <table role="presentation" align="center" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;margin:0 auto;background:#ffffff;border-radius:20px;border-spacing:0;table-layout:fixed;box-shadow:0 8px 32px rgba(31,39,90,0.08)">
    <tr>
      <td bgcolor="#182143" style="border-radius:20px 20px 0 0;padding:0 7%;background-image:radial-gradient(circle at 78% 55%,transparent 0 53px,#ffffff26 54px,transparent 55px 82px,#ffffff20 83px,transparent 84px 114px,#ffffff19 115px,transparent 116px 149px,#ffffff12 150px,transparent 151px),linear-gradient(115deg,#111934 10%,#242d68 60%,#5556dc)">
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0">
          <tr>
            <td height="132" valign="middle" style="color:#ffffff;font:bold 26px/32px Arial,Helvetica,sans-serif;letter-spacing:-1.2px">
              <span aria-hidden="true" style="display:inline-block;vertical-align:middle;margin:0 6px 4px 0;width:35px;height:26px;background-image:linear-gradient(135deg,#a9bdff,#7377ff);clip-path:polygon(0 0,36% 0,49% 34%,62% 0,100% 0,64% 100%,36% 100%,20% 56%,31% 44%,50% 65%,74% 34%,50% 48%,31% 33%,16% 44%)"></span>Voxriva
            </td>
            <td aria-hidden="true" width="100" align="center" valign="middle" style="font-size:0;background-image:radial-gradient(circle at 5% 28%,#d4dbff 1.5px,transparent 2px),radial-gradient(circle at 88% 78%,#d4dbff 1.5px,transparent 2px),radial-gradient(circle at 33% 13%,white 1px,transparent 1.5px)">
              <span style="display:inline-block;width:84px;height:78px;background-image:linear-gradient(145deg,#ffffff 0 45%,#99aaff 45% 54%,#d9e1ff 54%);clip-path:polygon(0 39%,100% 0,73% 100%,44% 72%,30% 88%,30% 57%)"></span>
            </td>
          </tr>
        </table>
      </td>
    </tr>
    <tr>
      <td style="padding:34px 7% 30px;overflow-wrap:anywhere;word-break:break-word">
        <p style="margin:0 0 10px;color:#5154cd;font-size:11px;line-height:16px;font-weight:bold;letter-spacing:1.8px">TEAM INVITATION</p>
        <h1 style="margin:0 0 14px;color:#151d39;font-size:32px;line-height:38px;letter-spacing:-1px">You're invited!</h1>
        <p style="margin:0 0 24px;color:#505971;font-size:16px;line-height:25px"><strong style="color:#19213c">{{ inviter }}</strong> invited you to join their team on Voxriva.</p>
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="table-layout:fixed">
          <tr>
            <td bgcolor="#f4f5ff" style="padding:16px 20px;border-radius:12px">
              <p style="margin:0 0 5px;color:#626986;font-size:13px;line-height:18px">Project access</p>
              <p style="margin:0;color:#222b50;font-size:17px;line-height:24px;font-weight:bold">{{ projects }}</p>
            </td>
          </tr>
        </table>
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin-top:24px">
          <tr>
            <td bgcolor="#4b50dc" align="center" style="border-radius:10px;mso-padding-alt:15px 12px">
              <a href="__LINK__" style="__BUTTON__">Accept invitation</a>
            </td>
          </tr>
        </table>
        <p style="margin:15px 0 0;text-align:center;color:#636d85;font-size:13px;line-height:20px">Expires {{ expires_at }}</p>
      </td>
    </tr>
  </table>
  <p style="max-width:460px;margin:22px auto 0;text-align:center;color:#606981;font-size:13px;line-height:20px">If you weren't expecting this invitation, you can ignore this email.</p>
</div>""".replace("__LINK__", LINK).replace("__BUTTON__", BUTTON_STYLE)
