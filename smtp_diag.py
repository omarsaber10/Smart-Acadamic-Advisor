import os, smtplib, ssl, socket
host = os.getenv("SMTP_HOST", "")
user = os.getenv("SMTP_USER", "").strip()
pw = "".join(os.getenv("SMTP_PASSWORD", "").split())
print("host:", repr(host), "| port in file:", repr(os.getenv("SMTP_PORT")), "| user:", repr(user), "| password length:", len(pw))
try:
    print("DNS:", socket.gethostbyname(host))
except Exception as e:
    print("DNS FAILED:", repr(e))
for port in (465, 587):
    step = "connect"
    try:
        ctx = ssl.create_default_context()
        s = smtplib.SMTP_SSL(host, port, timeout=15, context=ctx) if port == 465 else smtplib.SMTP(host, port, timeout=15)
        step = "ehlo"; s.ehlo()
        if port == 587:
            step = "starttls"; s.starttls(context=ctx); s.ehlo()
        step = "login"; s.login(user, pw)
        print(f"PORT {port}: OK (connect + TLS + login all worked)")
        s.quit()
    except Exception as e:
        print(f"PORT {port}: FAILED at step '{step}': {type(e).__name__}: {e}")

