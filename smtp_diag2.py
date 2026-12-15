import os, smtplib, ssl, base64
host = os.getenv("SMTP_HOST", "")
user = os.getenv("SMTP_USER", "").strip()
pw = "".join(os.getenv("SMTP_PASSWORD", "").split())
print("user ascii:", user.isascii(), "| password: length", len(pw), "ascii", pw.isascii(), "letters only", pw.isalpha(), "lowercase", pw.islower())
b64 = lambda t: base64.b64encode(t.encode("utf-8")).decode()
ctx = ssl.create_default_context()
s = smtplib.SMTP(host, 587, timeout=20)
s.ehlo(); s.starttls(context=ctx)
print("EHLO after TLS:", s.ehlo()[1].decode(errors="replace").replace("\n", " | "))
for label, cmd in (("AUTH LOGIN", "AUTH LOGIN"), ("username", b64(user)), ("password", b64(pw))):
    try:
        code, resp = s.docmd(cmd)
        print(f"{label}: {code} {resp.decode(errors='replace')}")
    except Exception as e:
        print(f"{label}: DISCONNECTED -> {type(e)._name_}: {e}")
        break

