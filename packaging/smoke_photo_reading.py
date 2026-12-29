"""Check that a freshly installed desktop app can read a recipe photo.

    python packaging/smoke_photo_reading.py [http://127.0.0.1:5180]

The release workflow runs this against each built app: the reader's models and
native libraries are easy to leave out of a bundle, and the app would still
start. It creates the first account, so point it only at a new, empty install.
Needs Pillow; otherwise standard library.
"""
import http.cookiejar
import io
import json
import secrets
import sys
import urllib.error
import urllib.request

from PIL import Image, ImageDraw, ImageFont

LINES = ["Banana Bread", "2 cups flour", "3 ripe bananas", "150 g sugar"]
EXPECTED = ("banana", "flour", "150", "sugar")


def _picture() -> bytes:
    page = Image.new("RGB", (900, 420), "white")
    draw = ImageDraw.Draw(page)
    for i, line in enumerate(LINES):
        draw.text((60, 40 + i * 85), line, fill="black", font=ImageFont.load_default(size=48))
    out = io.BytesIO()
    page.save(out, "JPEG", quality=90)
    return out.getvalue()


def main() -> int:
    base = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5180").rstrip("/")
    # Dora's cookies are Secure. Browsers send those to 127.0.0.1 over plain HTTP;
    # Python has to be told to.
    jar = http.cookiejar.CookieJar(
        http.cookiejar.DefaultCookiePolicy(secure_protocols=("http", "https")))
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    def call(path: str, body: bytes | None = None, content_type: str = "application/json") -> dict:
        headers = {"Content-Type": content_type}
        headers.update({"X-CSRF-Token": c.value for c in jar if c.name == "dora_csrf"})
        request = urllib.request.Request(f"{base}/api/{path}", data=body, headers=headers)
        try:
            with opener.open(request, timeout=60) as response:
                return json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as exc:
            raise SystemExit(f"{path} answered {exc.code}: {exc.read().decode(errors='replace')}")

    call("health")
    call("auth/bootstrap-admin", json.dumps(
        {"username": "smoke", "password": secrets.token_urlsafe(24)}).encode())
    status = call("ocr")["status"]
    if status != "ready":
        print(f"The photo reader isn't in this build (status: {status})")
        return 1

    boundary = secrets.token_hex(16)
    body = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="page.jpg"\r\n'
        "Content-Type: image/jpeg\r\n\r\n"
    ).encode() + _picture() + f"\r\n--{boundary}--\r\n".encode()
    text = call("ocr/read", body, f"multipart/form-data; boundary={boundary}")["text"]
    missing = [word for word in EXPECTED if word not in text.lower()]
    if missing:
        print(f"Read the picture wrong; missing {missing} in:\n{text}")
        return 1
    print("Read a recipe photo: " + " / ".join(text.split("\n")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
