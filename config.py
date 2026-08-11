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

# --- ChatGPT prompt-writing step -------------------------------------------
# Step 2 uploads every original photo to ChatGPT and asks it to WRITE the
# Gemini prompts, instead of reusing one hardcoded prompt for every product.
# The ===PROMPT n=== markers are what the parser splits on — if you reword this,
# keep them.
CHATGPT_PROMPT_REQUEST = """I sell this product on Etsy. The attached photos are the real product.

Write 3 different image-generation prompts for Google Gemini that recreate THIS EXACT product as premium Etsy listing photos.

Requirements every prompt must state:
- Output exactly 1000 x 1000 pixels, square 1:1 aspect ratio.
- The product stays identical: same shape, proportions, colour, material, texture, pattern, finish and construction. Do not redesign, simplify or invent features.
- No logos, no watermarks, no brand names, no added text or graphic overlays.
- Photorealistic commercial product photography: sharp focus, natural colour, soft studio lighting, realistic shadows and subtle reflections.
- Product centred, filling roughly 80% of the frame, with clean margins so it reads well as a small marketplace thumbnail.

Make the 3 prompts visually different from each other:
1. Clean studio shot on a plain seamless background.
2. Styled lifestyle scene showing the product in use in a home setting.
3. Angled hero / close detail shot that shows texture and craftsmanship.

Each prompt must be self-contained (assume Gemini sees only that one prompt plus the photos) and 60-120 words. Describe the product specifically — name what it actually is, its colour and material — do not write "the product" generically.

Return ONLY the three prompts, in exactly this format, with no preamble, commentary or numbering of your own:
===PROMPT 1===
<prompt text>
===PROMPT 2===
<prompt text>
===PROMPT 3===
<prompt text>"""

# Used when ChatGPT is unreachable or its answer cannot be parsed, so the
# pipeline still produces images instead of stopping.
FALLBACK_SCENES = [
    "Place it on a plain seamless studio background in soft even light.",
    "Place it in a styled, bright home setting with tasteful minimal decor.",
    "Shoot it as an angled close hero shot that shows texture and craftsmanship.",
]

# Gemini refuses or errors on a perfectly good prompt fairly often, especially
# when recreating photos of religious or figurative items. Each attempt runs in
# a fresh chat with the photos re-attached.
MAX_GENERATION_ATTEMPTS = 4

# Backoff before each retry, in seconds. Gemini's failures are bursty: the same
# prompt and photos that error three times in five minutes generate fine a few
# minutes later, so retrying quickly just burns attempts. One entry per retry;
# the last value repeats if there are more retries than entries.
RETRY_BACKOFF_SECONDS = (30, 120, 240)

# Send prompts through the real Windows keyboard instead of the DevTools
# protocol (see os_input.py). This TAKES OVER your keyboard while a prompt is
# being sent, so leave it off unless you want it: in testing it did NOT change
# Gemini's behaviour — a refused prompt was refused just the same.
USE_OS_INPUT = False

# Send every prompt with a real mouse click on Gemini's Send button.
#
# This is THE fix for the "something went wrong" refusals. Uploading and typing
# through the DevTools protocol are accepted; only the send is checked. Measured
# on this machine:
#     protocol button click  -> refused
#     protocol Enter key     -> refused
#     real click by hand     -> image generated (debugger still attached)
#
# It moves your actual mouse for a second or two per prompt, so do not use the
# PC during the image step. Set False to fall back to a protocol click.
USE_OS_SEND = True
USE_OS_RETRY = True

# Assisted mode: the script does everything except the final click. It opens the
# chat, attaches the photos, types the prompt, then waits for YOU to click Send,
# and takes over again to download the image.
#
# A click by hand is the only send confirmed to produce an image on this
# machine, so this mode always works — at the cost of one click per prompt.
ASSISTED_SEND = False
ASSISTED_WAIT_SECONDS = 180

# Idle gaps (seconds, picked at random in range) so requests are not sent at a
# machine-perfect cadence. Raise these if Gemini starts refusing again.
# Gemini posts an error and then quietly retries itself, sometimes more than
# once. Keep watching for this long before treating an error as final.
ERROR_PATIENCE_SECONDS = 75

# The composer shows thumbnails within ~3s of attaching, but the photos are not
# usable server-side yet: across every run, the FIRST prompt after an upload
# errored while prompts 2 and 3 in that same chat succeeded. Waiting here before
# the first prompt is cheaper than discovering it through a 75s patience window
# and two retries.
UPLOAD_SETTLE_SECONDS = 25

PROMPT_GAP_SECONDS = (8, 20)     # between two prompts of the same product
RETRY_GAP_SECONDS = (20, 45)     # after a failed generation, before retrying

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

# --- Etsy listing fields ---------------------------------------------------
# Blank CATEGORY means "let Gemini suggest one per product" (step 4 writes it
# into listing.json). The rest fall back to these defaults when the UI leaves
# them empty.
CATEGORY = ""
SHOP_SECTION = "Gift Home Decor"
PROCESSING_PROFILE = "1-5 days"
DELIVERY_PROFILE = "Free"

# "About this listing" radios. These strings must match Etsy's own wording.
WHO_MADE_OPTIONS = ["I did", "A member of my shop", "Another company or person"]
WHAT_IS_OPTIONS = ["A finished product", "A supply or tool to make things"]
WHO_MADE = WHO_MADE_OPTIONS[0]
WHAT_IS = WHAT_IS_OPTIONS[0]

# SKU = the id at the end of the Amazon share link (https://amzn.in/d/06JcSLs8),
# read from product.json by etsy_listing.py. Falls back to the ASIN.

if SETTINGS_FILE.exists():
    import json
    try:
        _s = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        DOWNLOAD_LIMIT = int(_s.get("download_limit", DOWNLOAD_LIMIT))
        MAX_IMAGES_PER_PRODUCT = int(_s.get("recreate_limit", MAX_IMAGES_PER_PRODUCT))
        PRICE_MULT = float(_s.get("price_mult", PRICE_MULT))
        BATCH = str(_s.get("batch", ""))
        CATEGORY = str(_s.get("category", CATEGORY)).strip()
        SHOP_SECTION = str(_s.get("shop_section") or SHOP_SECTION).strip()
        PROCESSING_PROFILE = str(_s.get("processing_profile") or PROCESSING_PROFILE).strip()
        DELIVERY_PROFILE = str(_s.get("delivery_profile") or DELIVERY_PROFILE).strip()
        WHO_MADE = str(_s.get("who_made") or WHO_MADE).strip()
        WHAT_IS = str(_s.get("what_is") or WHAT_IS).strip()
    except Exception:
        pass

DATA_DIR.mkdir(exist_ok=True)
