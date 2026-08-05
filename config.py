"""
Central settings for the Amazon automation project.
Change values here instead of hunting through the other files.
"""
from pathlib import Path

# --- Folders ---------------------------------------------------------------
ROOT = Path(__file__).parent                 # the "amazon automation" folder
DATA_DIR = ROOT / "data"                      # where every product folder goes
BROWSER_PROFILE = ROOT / "browser_profile"    # keeps you logged in between runs
LINKS_CSV = ROOT / "links.csv"                # your list of Amazon URLs

# --- Input CSV -------------------------------------------------------------
# Name of the column in links.csv that holds the Amazon URLs.
URL_COLUMN = "url"

# --- Scraper behaviour -----------------------------------------------------
HEADLESS = False        # False = show the browser window (needed to solve login/CAPTCHA)
MIN_DELAY = 3           # random wait (seconds) between products, low end...
MAX_DELAY = 7           # ...and high end. Keeps Amazon from flagging you.
PAGE_TIMEOUT = 60_000   # how long (ms) to wait for a page to load

# --- Gemini image step -----------------------------------------------------
# The instruction sent to Gemini for each photo. Tweak the wording to taste.
IMAGE_PROMPT = """Create a premium e-commerce product listing image using the provided product photo as the only reference.

PRIMARY GOAL
Recreate the product exactly as it appears while placing it in a beautiful, high-end home décor inspired scene that increases click-through rate and looks suitable for Amazon, Etsy, Shopify, or other online marketplaces.

PRODUCT ACCURACY (Highest Priority)
- Preserve the product's exact shape, dimensions, proportions, colours, materials, texture, finish, edges, patterns, and every physical detail.
- Do NOT redesign, simplify, enhance, or invent any product features.
- Do NOT change the product size, thickness, artwork, or construction.
- The product must be instantly recognizable as the original.

IMAGE IMPROVEMENTS
- Remove all logos, watermarks, trademarks, and branding.
- If any text exists on the product, recreate it in a clean modern font with a fresh layout while preserving the meaning.
- Improve sharpness, clarity, exposure, contrast, and colour accuracy.
- Use soft premium studio lighting with realistic shadows and subtle reflections.
- Make the product look new, clean, and professionally photographed.

BACKGROUND & STYLING
- Create a bright luxury home décor setting with a clean, elegant aesthetic.
- Use neutral colours such as white, beige, cream, light wood, marble, or soft grey.
- Add tasteful décor elements only if they complement the product (minimal plants, books, candles, ceramic vases, linen fabric, wooden shelves, etc.).
- Keep the background uncluttered and softly blurred so the product remains the clear focal point.
- Maintain a premium lifestyle feel without distracting from the product.

COMPOSITION
- 1:1 square aspect ratio (2048×2048 preferred).
- Center the product with balanced spacing.
- Occupy approximately 75–85% of the frame.
- Leave comfortable margins so the image works as a marketplace thumbnail.
- Use a slightly elevated front perspective unless the original angle should be preserved.

QUALITY
- Ultra-realistic product photography.
- Commercial advertising quality.
- High dynamic range.
- Crisp focus.
- Natural colours.
- Premium catalogue aesthetic.
- Marketplace-ready.

STRICT RULES
- Do not change the product itself.
- Do not add or remove physical features.
- Do not crop any part of the product.
- Do not distort proportions.
- Do not generate a different version of the product.
- Only enhance the presentation, lighting, background, and typography.

Output a single high-resolution square image with no borders, no extra text, no watermark, and no branding."""

# How many of the scraped photos to DOWNLOAD per product.
DOWNLOAD_LIMIT = 5

# How many photos to RECREATE per product (takes the FIRST N).
MAX_IMAGES_PER_PRODUCT = 3

# Etsy price = Amazon price x this multiplier.
PRICE_MULT = 3

# Every recreated image is resized to exactly this many pixels, square.
OUTPUT_SIZE = 1000

# --- UI overrides ----------------------------------------------------------
# The Streamlit app writes settings.json; if present it overrides the numbers
# above so you can change them without editing this file.
SETTINGS_FILE = ROOT / "settings.json"
BATCH = ""   # id of the current run, set by the Streamlit app
if SETTINGS_FILE.exists():
    import json
    try:
        _s = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        DOWNLOAD_LIMIT = int(_s.get("download_limit", DOWNLOAD_LIMIT))
        MAX_IMAGES_PER_PRODUCT = int(_s.get("recreate_limit", MAX_IMAGES_PER_PRODUCT))
        PRICE_MULT = float(_s.get("price_mult", PRICE_MULT))
        BATCH = str(_s.get("batch", ""))
    except Exception:
        pass

DATA_DIR.mkdir(exist_ok=True)
