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
IMAGE_PROMPT = """# Product Image Recreation & Editing Prompt
Recreate the provided product image as a high-quality **1024 × 1024 px** e-commerce product image.

**FIRST, READ THE PRODUCT CONTEXT CAREFULLY:**

- Use the product's **title, description, keywords, material, size, purpose, and theme** as the primary guide for the final composition.
- Infer the product's real category and intended use from the title and product description before choosing the background or styling.
- Do **not** force a generic religious background or decorative theme if the title/description suggests a different product style.
- Match the background, props, and staging to the product's actual theme, setting, and proportions.
- The recreated scene should feel designed around this specific item, not a generic template.

**PRODUCT MUST REMAIN EXACTLY THE SAME:**

- Do **not** change the product in any way.
- Preserve the exact **shape, size, proportions, dimensions, color, finish, texture, material, design, patterns, details, edges, structure, and lighting on the product**.
- Do not redesign, retouch, reshape, recolor, enhance, or modify any part of the actual product.
- The final product must look exactly like the original reference.
- Keep the product scale realistic relative to the surrounding scene. If the product is small, do not make it look oversized; if it is large, do not shrink it unnaturally.

**THEME / BACKGROUND MATCHING RULES:**

- Choose the background and surroundings based on the product's actual title and description, not on a default religious or decorative style.
- If the product is spiritual or devotional, use a tasteful spiritual setting such as mandir/pooja-room styling, Indian temple décor, and devotional ambience that still feels premium and clean.
- If the product is non-religious, use a matching home-decor, lifestyle, or product-display scene appropriate to that theme.
- If the title suggests gifting, festive décor, kitchen use, home décor, office décor, handicraft, or utility, the surroundings should reflect that category and use-case.
- Props, accessories, and environment should support the product's theme and intended setting without overpowering it.
- Keep the product as the clear focal point in a balanced composition.
- The final background must be noticeably different from the original uploaded photo. Do not recreate the same backdrop, same room, same props, or same composition as the source image.
- If the product's theme is unclear or cannot be strongly inferred, still change the background substantially: use a new environment, different lighting, cleaner setup, and a lightly altered composition so it does not look like a duplicate of the original shot.

**REMOVE BRANDING:**

- Remove any **brand box, packaging box, brand name, brand logo, watermark, sticker, or manufacturer branding** visible in the image.
- Do not replace the removed branding with another brand or logo.

**MEASUREMENT INFORMATION:**

- If the original image contains a **measurement/dimension graphic** showing length, width, height, diameter, or other product dimensions, **keep the measurement graphic and measurements exactly as shown**.
- Do not change the actual measurement values.
- Keep dimension lines, arrows, and measurement indicators.
- If there is explanatory text about the measurements or product, rewrite it in a **different, clean, modern font** while preserving the meaning and accuracy.
- Make sure the measurement information remains clearly readable and professionally presented.

**BACKGROUND & ENVIRONMENT:**
Replace the original background with a realistic, premium **environment that matches the product's theme**. Suitable options may include:

- Elegant Indian home interiors
- Mandir / pooja-room styling for devotional items
- Living-room décor for home and gifting products
- Minimal modern luxury styling for premium decor pieces
- Festive or spiritual scene only when the title/description supports it
- Clean product-stand display for practical utility items

The background should complement the product without distracting from it. Keep the product as the **main focal point**.

**LIGHTING & QUALITY:**

- Use realistic professional studio/lifestyle lighting.
- Maintain the product's original colors and appearance accurately.
- Add natural shadows and realistic depth.
- Ensure sharp product details and clean edges.
- Create a premium, polished e-commerce appearance.
- Avoid excessive reflections, artificial effects, or over-processing.

**COMPOSITION:**

- Product should be clearly visible and properly centered.
- Use a clean, balanced composition suitable for an online marketplace listing.
- Do not crop or hide important parts of the product.
- Keep sufficient space around the product.
- Match the scene to the real item category and use-case.
- Make the final image look like a professionally photographed premium product shot.

**IMPORTANT:** The product itself is **locked**. Only the background, surrounding environment, and non-essential presentation elements may be changed. **Never alter the actual product.**

**Output size: 1024 × 1024 pixels.**"""

# How many of the scraped photos to DOWNLOAD per product.
DOWNLOAD_LIMIT = 5

# How many photos to RECREATE per product (takes the FIRST N).
MAX_IMAGES_PER_PRODUCT = 3

# Etsy price = Amazon price x this multiplier.
PRICE_MULT = 3

# Every recreated image is resized to exactly this many pixels, square.
OUTPUT_SIZE = 1024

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
