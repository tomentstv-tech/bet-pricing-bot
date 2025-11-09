import os, time, sqlite3, hashlib
from pathlib import Path
from io import BytesIO

from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.common.exceptions import NoSuchElementException
from webdriver_manager.chrome import ChromeDriverManager

from PIL import Image
import cv2, numpy as np

# ========= CONFIG =========
TARGET_URL = os.getenv("TICKER_URL", "https://ubo-prod.kingmakers.tech/trading/betticker/ticker/RSK27")
SLACK_TOKEN = os.getenv("SLACK_BOT_TOKEN")           # xoxb-...
SLACK_CHANNEL = os.getenv("SLACK_CHANNEL", "C02MLC4CRLL")  # channel ID or #channel-name

HEADLESS = True
CHECK_INTERVAL = int(os.getenv("CHECK_INTERVAL", "25"))  # seconds
OUTPUT_DIR = Path("./captures"); OUTPUT_DIR.mkdir(exist_ok=True)
DB_PATH = Path("./seen_bets.sqlite3")

# ---- Selectors (TUNE THESE after inspecting your page) ----
# Try several common patterns; replace with the exact classes from your DOM.
ROW_SELECTOR = "div.ticker-row, div.MuiTableRow-root, div.bet-row"
COLOR_MARKER_SELECTOR = ".status-dot, .MuiChip-colorError, .flag-red, .marker-red"

# Columns (event / selection / odds / stake / booking)
EVENT_SELECTOR = ".event, [data-col='event'], .MuiTableCell-root:nth-child(5)"
SELECTION_SELECTOR = ".selection, [data-col='selection'], .MuiTableCell-root:nth-child(6)"
ODDS_SELECTOR = ".odds, [data-col='odds'], .MuiTableCell-root:nth-child(9)"
STAKE_SELECTOR = ".stake, [data-col='stake']"
BOOKING_CODE_SELECTOR = ".booking-code, [data-col='booking']"

# Image fallback (red marker range)
HSV_LOWER = (0, 120, 70)
HSV_UPPER = (10, 255, 255)

# Optional daily reset for dedupe (0 = never expire)
FINGERPRINT_TTL_HOURS = int(os.getenv("FINGERPRINT_TTL_HOURS", "0"))
# ==========================

# -------- storage (dedupe) --------
class Seen:
    def __init__(self, db_path: Path):
        self.conn = sqlite3.connect(str(db_path))
        self.conn.execute("""CREATE TABLE IF NOT EXISTS seen(
            key TEXT PRIMARY KEY,
            first_seen_ts INTEGER NOT NULL
        )""")
        self.conn.commit()

    def has(self, key: str) -> bool:
        if FINGERPRINT_TTL_HOURS > 0:
            cutoff = int(time.time()) - FINGERPRINT_TTL_HOURS * 3600
            row = self.conn.execute("SELECT first_seen_ts FROM seen WHERE key=?", (key,)).fetchone()
            return bool(row and row[0] >= cutoff)
        return bool(self.conn.execute("SELECT 1 FROM seen WHERE key=?", (key,)).fetchone())

    def add(self, key: str):
        self.conn.execute("INSERT OR REPLACE INTO seen(key, first_seen_ts) VALUES (?,?)", (key, int(time.time())))
        self.conn.commit()

# -------- slack --------
slack = WebClient(token=SLACK_TOKEN)

def send_slack_image(path: Path, title: str, text: str):
    try:
        slack.files_upload(channels=SLACK_CHANNEL, file=str(path), title=title, initial_comment=text)
    except SlackApiError as e:
        print("Slack error:", e.response.get("error"))

# -------- browser --------
def driver_init(headless=True):
    opts = Options()
    if headless:
        opts.add_argument("--headless=new")
    opts.add_argument("--disable-gpu")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--window-size=1920,1200")
    opts.add_argument("--disable-dev-shm-usage")
    # Use system Chromium/Chromedriver installed in Dockerfile
    return webdriver.Chrome(ChromeDriverManager().install(), options=opts)

def screenshot_element(driver, el, out: Path):
    try:
        el.screenshot(str(out))
    except Exception:
        png = driver.get_screenshot_as_png()
        im = Image.open(BytesIO(png))
        loc, size = el.location, el.size
        box = (int(loc["x"]), int(loc["y"]), int(loc["x"] + size["width"]), int(loc["y"] + size["height"]))
        im.crop(box).save(str(out))

# -------- helpers --------
def norm(s: str) -> str:
    return " ".join((s or "").strip().lower().split())

def fp_key(event: str, selection: str, odds: str) -> str:
    """Fingerprint = event + selection + odds (so identical pricing alerts only once)."""
    raw = "||".join((norm(event), norm(selection), norm(odds)))
    return hashlib.sha256(raw.encode()).hexdigest()

def is_bad_marker(el) -> bool:
    cls = (el.get_attribute("class") or "").lower()
    style = (el.get_attribute("style") or "").lower()
    return ("bad" in cls) or ("flag-red" in cls) or ("error" in cls) or ("red" in style) or ("#f00" in style)

def safe_text(row, selector: str) -> str:
    if not selector: return ""
    try:
        return row.find_element(By.CSS_SELECTOR, selector).text
    except NoSuchElementException:
        return ""

def extract_fields(row):
    return (
        safe_text(row, EVENT_SELECTOR),
        safe_text(row, SELECTION_SELECTOR),
        safe_text(row, ODDS_SELECTOR),
        safe_text(row, STAKE_SELECTOR),
        safe_text(row, BOOKING_CODE_SELECTOR),
    )

def find_bad_rows_dom(driver):
    found = []
    rows = driver.find_elements(By.CSS_SELECTOR, ROW_SELECTOR)
    for r in rows:
        try:
            m = r.find_element(By.CSS_SELECTOR, COLOR_MARKER_SELECTOR)
        except NoSuchElementException:
            continue
        if is_bad_marker(m):
            found.append(r)
    return found

# ---- image fallback (red blobs) ----
def red_boxes(driver):
    png = driver.get_screenshot_as_png()
    arr = np.frombuffer(png, np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.array(HSV_LOWER), np.array(HSV_UPPER))
    kernel = np.ones((3,3), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel, iterations=1)
    cnts,_ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    h,w = img.shape[:2]
    boxes = []
    for c in cnts:
        x,y,ww,hh = cv2.boundingRect(c)
        top = max(0, y-20); bot = min(h, y+hh+20)
        boxes.append((x, top, ww, bot-top))
    return img, boxes

def save_crop(img, box, out: Path):
    x,y,w,h = box
    cv2.imwrite(str(out), img[y:y+h, x:x+w])

# ---- login if needed (stub) ----
def maybe_login(driver):
    # If your ticker requires SSO, script it here using driver.find_element(...)
    # user = os.getenv("TICKER_USER"); pwd = os.getenv("TICKER_PASS")
    # ...
    pass

# ---- main loop ----
def main():
    if not SLACK_TOKEN:
        raise RuntimeError("Set SLACK_BOT_TOKEN env var.")
    seen = Seen(DB_PATH)
    d = driver_init(HEADLESS)
    try:
        d.get(TARGET_URL)
        maybe_login(d)
        time.sleep(3)

        # Optional simple "I'm alive" ping:
        # try: slack.chat_postMessage(channel=SLACK_CHANNEL, text="✅ Bet Pricing Bot online.")
        # except Exception as e: print("Slack ping failed:", e)

        while True:
            # If page live-updates via websockets, you can remove refresh() to be gentler.
            d.refresh()
            time.sleep(1.2)

            rows = find_bad_rows_dom(d)
            if rows:
                for row in rows:
                    event, selection, odds, stake, booking = extract_fields(row)
                    if not (event and selection and odds):
                        continue
                    key = fp_key(event, selection, odds)
                    if seen.has(key):
                        continue
                    out = OUTPUT_DIR / f"{key[:16]}.png"
                    screenshot_element(d, row, out)
                    title = f"Pricing alert: {event}"
                    text = f"*Selection:* {selection}  •  *Odds:* {odds}"
                    if stake:   text += f"  •  Stake: {stake}"
                    if booking: text += f"\nBooking: `{booking}`"
                    send_slack_image(out, title, text)
                    seen.add(key)
            else:
                # image fallback
                img, boxes = red_boxes(d)
                for box in boxes:
                    crop = img[box[1]:box[1]+box[3], box[0]:box[0]+box[2]]
                    key = "img-" + hashlib.sha256(crop.tobytes()).hexdigest()[:20]
                    if seen.has(key):
                        continue
                    out = OUTPUT_DIR / f"{key}.png"
                    save_crop(img, box, out)
                    send_slack_image(out, "Pricing alert (image)", "Detected flagged marker (image fallback).")
                    seen.add(key)

            time.sleep(CHECK_INTERVAL)
    finally:
        d.quit()

if __name__ == "__main__":
    main()
