# Etsy draft-listing creator — run inside browser-harness:
#     browser-harness < etsy_listing.py                 (does ALL pending products)
#     SLUG=some-folder browser-harness < etsy_listing.py  (force one product)
#
# Generic flow: for every data/<slug>/ that has listing.json + recreated images
# and is not already done (.etsy_done marker), it creates one Etsy DRAFT.
#
# Dynamic per product (from data/<slug>/): title, description, tags, images, price,
# and the SKU (the id at the end of the Amazon share link, e.g.
# https://amzn.in/d/06JcSLs8 -> SKU "06JcSLs8").
# Everything else is FIXED:
#   category "Home Accents", when made 2020-2026, who "I did",
#   what "A finished product", shop section "Gift Home Decor",
#   quantity 10, processing "Ready to dispatch 1-5 days", delivery "Free",
#   price = 3x Amazon price, same for all 3 regions.
# ("who made it" and "what is it" are configurable in the Streamlit app.)
#
# Helpers (js, fill_input, upload_file, click_at_xy, new_tab, wait,
# capture_screenshot, press_key, type_text) are pre-imported by browser-harness.
import os, re, json, sys
from pathlib import Path

ROOT = os.environ.get("ETSY_ROOT") or r"C:\amazon automation"
DATA = Path(ROOT) / "data"
sys.path.insert(0, ROOT)
import db  # noqa: E402  (shared SQLite state store)

# ---- settings written by the Streamlit app -------------------------------
try:
    SET = json.loads((Path(ROOT) / "settings.json").read_text(encoding="utf-8"))
except Exception:
    SET = {}

# Still fixed for every listing.
WHEN_MADE_TEXT = "2020 - 2026"
QUANTITY       = "10"
VALID_IMG      = (".png", ".jpg", ".jpeg", ".webp")

# Configurable in the UI.
DEFAULT_CATEGORY = "Home Accents"
UI_CATEGORY    = str(SET.get("category") or "").strip()
# Optional on Etsy: blank means "don't set a section at all".
SHOP_SECTION   = str(SET.get("shop_section") or "").strip()
# Mandatory on Etsy: blank is refused up front rather than guessed at, because
# a wrong profile name only shows up as a save-time validation failure.
PROCESSING_LBL = str(SET.get("processing_profile") or "").strip()
DELIVERY_LBL   = str(SET.get("delivery_profile") or "").strip()

try:
    PRICE_MULT = float(SET.get("price_mult", 3))
except Exception:
    PRICE_MULT = 3

# "About this listing" radios. Etsy's exact wording — anything else is ignored.
WHO_MADE_OPTIONS = ["I did", "A member of my shop", "Another company or person"]
WHAT_IS_OPTIONS  = ["A finished product", "A supply or tool to make things"]
WHO_MADE = str(SET.get("who_made") or "").strip() or WHO_MADE_OPTIONS[0]
WHAT_IS  = str(SET.get("what_is")  or "").strip() or WHAT_IS_OPTIONS[0]

# Follow-up questions Etsy only shows for some categories / some "who made it"
# answers. Skipped silently when they are not on the page.
PRODUCTION_ANSWERS = [
    ("How does your shop produce this item?", "It's made from scratch"),
    ("What tools are used to make this item?", "Handheld or hand-guided tools"),
]


def category_for(listing):
    """UI value wins; otherwise use the one Gemini suggested in listing.json."""
    return UI_CATEGORY or str(listing.get("category") or "").strip() or DEFAULT_CATEGORY


# ---- helpers -------------------------------------------------------------
def limit_specials(text):
    """Etsy allows %, &, : at most ONCE each. Keep the first, replace the rest."""
    text = str(text or "")
    for ch, repl in (("&", " and "), ("%", " percent "), (":", " -")):
        first = text.find(ch)
        if first != -1:
            text = text[:first + 1] + text[first + 1:].replace(ch, repl)
    return re.sub(r"\s{2,}", " ", text).strip()


def click_text(txt, exact=True):
    cond = "x.textContent.trim()===t" if exact else "x.textContent.trim().includes(t)"
    return js("""(()=>{const t=%s;const e=[...document.querySelectorAll('a,button,[role=tab]')]
        .find(x=> %s );if(e){e.click();return true;}return false;})()"""
        % (json.dumps(txt), cond))

def set_react(selector, val):
    js("""(()=>{const el=document.querySelector(%s);if(!el)return;
        const proto=el.tagName==='SELECT'?window.HTMLSelectElement:
                    el.tagName==='TEXTAREA'?window.HTMLTextAreaElement:window.HTMLInputElement;
        const set=Object.getOwnPropertyDescriptor(proto.prototype,'value').set;
        set.call(el,%s);
        el.dispatchEvent(new Event('input',{bubbles:true}));
        el.dispatchEvent(new Event('change',{bubbles:true}));
        el.dispatchEvent(new Event('blur',{bubbles:true}));})()"""
        % (json.dumps(selector), json.dumps(val)))

def select_by_text(selector, option_text):
    js("""(()=>{const s=document.querySelector(%s);if(!s)return;
        const o=[...s.options].find(o=>o.text.trim()===%s);if(!o)return;
        const set=Object.getOwnPropertyDescriptor(window.HTMLSelectElement.prototype,'value').set;
        set.call(s,o.value);s.dispatchEvent(new Event('change',{bubbles:true}));})()"""
        % (json.dumps(selector), json.dumps(option_text)))

def click_label(text):
    """Click the radio/checkbox label `text`. Falls back to a prefix match,
    because some Etsy options carry a help sentence inside the same label."""
    return js("""(()=>{const t=%s;
        const norm=s=>(s||'').replace(/\\s+/g,' ').trim();
        const ls=[...document.querySelectorAll('label')].filter(e=>e.offsetParent!==null);
        let l=ls.find(e=>norm(e.textContent)===t)
             || ls.find(e=>norm(e.textContent).startsWith(t))
             || ls.find(e=>norm(e.textContent).toLowerCase().includes(t.toLowerCase()));
        if(!l)return false;
        let inp=l.querySelector('input');
        if(!inp&&l.htmlFor)inp=document.getElementById(l.htmlFor);
        if(inp&&inp.checked)return true;
        l.click();return true;})()""" % json.dumps(text)) is True

def apply_profile(label_substr):
    """Click the visible 'Apply' button in a profile card containing label_substr, by coords."""
    coord = js("""(()=>{
        const btns=[...document.querySelectorAll('button')].filter(b=>/^Apply$/.test(b.textContent.trim())&&b.offsetParent!==null);
        for(const b of btns){let c=b;for(let i=0;i<5&&c;i++){if((c.innerText||'').includes(%s)){const r=b.getBoundingClientRect();return JSON.stringify({x:Math.round(r.x+r.width/2),y:Math.round(r.y+r.height/2)});}c=c.parentElement;}}
        return 'null';})()""" % json.dumps(label_substr))
    if coord == "null":
        return False
    c = json.loads(coord); click_at_xy(c["x"], c["y"]); return True


def sku_from_url(url, fallback=""):
    """Amazon share link -> SKU. https://amzn.in/d/06JcSLs8 -> '06JcSLs8'."""
    url = str(url or "")
    m = re.search(r"amzn\.[a-z.]+/d/([A-Za-z0-9]+)", url)
    if not m:                                    # full-length /dp/ links too
        m = re.search(r"/(?:dp|gp/product|gp/aw/d)/([A-Za-z0-9]{10})", url)
    return m.group(1) if m else str(fallback or "")


def set_sku(sku):
    """Reveal the SKU field ('Add SKU' button) and type the SKU into it."""
    if not sku:
        return False
    # The input only exists once the button has been clicked, so look first.
    sel = js("""(()=>{const s=[...document.querySelectorAll('input')]
        .find(i=>i.offsetParent!==null&&/sku/i.test((i.id||'')+(i.name||'')+(i.placeholder||'')));
        return s?(s.id?'#'+CSS.escape(s.id):'x'):'null';})()""")
    if sel == "null":
        clicked = js("""(()=>{const e=[...document.querySelectorAll('button,a')]
            .find(x=>x.offsetParent!==null&&/^\\+?\\s*add sku$/i.test(x.textContent.trim()));
            if(e){e.click();return true;}return false;})()""")
        if not clicked:
            return False
        wait(1.5)
    # Set it by walking the inputs, so it works whether or not the field has an id.
    return js("""(()=>{const i=[...document.querySelectorAll('input')]
        .find(x=>x.offsetParent!==null&&/sku/i.test((x.id||'')+(x.name||'')+(x.placeholder||'')));
        if(!i)return false;
        const set=Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set;
        set.call(i,%s);
        i.dispatchEvent(new Event('input',{bubbles:true}));
        i.dispatchEvent(new Event('change',{bubbles:true}));
        i.dispatchEvent(new Event('blur',{bubbles:true}));
        return true;})()""" % json.dumps(str(sku))) is True


def answer_question(question, answer):
    """Tick the radio/checkbox `answer` belonging to `question`.

    Scoped to the question's own container so 'Handheld or hand-guided tools'
    cannot match a same-worded option under a different question.
    Returns 'ok' | 'already' | 'no-question' | 'no-answer'.
    """
    return js("""(()=>{
        const q=%s.toLowerCase(), a=%s.toLowerCase();
        const norm=s=>(s||'').replace(/\\s+/g,' ').trim();
        const hits=[...document.querySelectorAll('h1,h2,h3,h4,h5,p,span,div,legend,label')]
            .filter(e=>e.offsetParent!==null&&norm(e.textContent).toLowerCase().includes(q));
        if(!hits.length)return 'no-question';
        // the tightest match is the element that holds the question and nothing else
        const qEl=hits.reduce((b,e)=>norm(e.textContent).length<norm(b.textContent).length?e:b);
        let c=qEl;
        for(let i=0;i<6&&c;i++){
            const opts=[...c.querySelectorAll('label,[role=radio],[role=checkbox]')]
                .filter(e=>e.offsetParent!==null&&norm(e.textContent).toLowerCase().includes(a));
            if(opts.length){
                const el=opts.reduce((b,e)=>norm(e.textContent).length<norm(b.textContent).length?e:b);
                let inp=el.querySelector('input');
                if(!inp&&el.htmlFor)inp=document.getElementById(el.htmlFor);
                if(!inp&&el.getAttribute&&el.getAttribute('aria-checked')==='true')return 'already';
                if(inp&&inp.checked)return 'already';   // never untick a ticked box
                el.click();return 'ok';
            }
            c=c.parentElement;
        }
        return 'no-answer';})()""" % (json.dumps(question), json.dumps(answer)))


def production_questions():
    """Answer the make/tools follow-ups. Returns the ones still unanswered."""
    left = []
    for question, answer in PRODUCTION_ANSWERS:
        res = answer_question(question, answer)
        if res in ("ok", "already"):
            print(f"  .. '{question}' -> '{answer}' ({res})")
            wait(0.6)
        else:
            left.append((question, answer, res))
    return left


def add_tags(tags, selector='input[placeholder^="Shape, colour"]'):
    """Etsy splits a comma-separated paste into separate tags on Enter."""
    fill_input(selector, ", ".join(tags)); wait(0.5)
    press_key('Enter'); wait(1.5)
    leftover = js("""(()=>{const i=document.querySelector(%s);
        return i?i.value.trim():'';})()""" % json.dumps(selector))
    if not leftover:
        return
    # Whatever is still sitting in the box was not turned into tags — add those
    # one by one. (If Etsy refused the whole paste, that is simply every tag.)
    rest = [t.strip() for t in leftover.split(",") if t.strip()]
    print(f"  .. bulk tag paste left {len(rest)} tag(s) unparsed, adding singly")
    fill_input(selector, ""); wait(0.3)
    for t in rest:
        fill_input(selector, t); wait(0.3)
        press_key('Enter'); wait(0.6)


# ---- create one draft ----------------------------------------------------
def create_draft(folder: Path):
    listing = json.loads((folder / "listing.json").read_text(encoding="utf-8"))
    product = json.loads((folder / "product.json").read_text(encoding="utf-8"))
    title = limit_specials(listing["title"])
    description = listing["description"]
    tags = listing["tags"][:13]
    images = sorted(str(p) for p in (folder / "images" / "recreated").iterdir()
                    if p.suffix.lower() in VALID_IMG)[:3]
    amazon = float(re.sub(r"[^0-9.]", "", product.get("price") or "0"))
    price = str(round(amazon * PRICE_MULT))
    category = category_for(listing)
    sku = sku_from_url(product.get("url"), product.get("asin"))
    print(f"  price {price} | {len(images)} imgs | {len(tags)} tags | "
          f"category '{category}' | section '{SHOP_SECTION}' | sku '{sku or '-'}'")

    new_tab("https://www.etsy.com/your/shops/me/tools/listings/create")
    wait(5)

    # 1. photos
    upload_file('input[type=file]', images); wait(6)

    # 2. Item Details
    click_text("Item Details"); wait(2)
    js("document.querySelector('#listing-editor_category-search-typeahead').focus()")
    type_text(category); wait(3)
    picked = js("""(()=>{const t=%s;const opts=[...document.querySelectorAll('li,[role=option],button')]
        .map(x=>[x,x.textContent.trim().replace(/Physical.*/,'').trim()]).filter(([,s])=>s);
        let hit=opts.find(([,s])=>s===t);
        if(!hit)hit=opts.find(([,s])=>s.toLowerCase()===t.toLowerCase());
        if(!hit)hit=opts.find(([,s])=>s.toLowerCase().includes(t.toLowerCase()));
        if(!hit)return 'null';hit[0].click();return hit[1];})()"""
        % json.dumps(category))
    if picked == "null":
        print(f"  !! category '{category}' matched nothing in Etsy's picker")
    elif picked != category:
        print(f"  .. category '{category}' -> matched '{picked}'")
    wait(1)
    select_by_text('#when-made-select', WHEN_MADE_TEXT)
    set_react('#listing-title-input', title); wait(0.4)
    set_react('#listing-description-textarea', description); wait(0.4)
    for label in (WHO_MADE, WHAT_IS):
        if not click_label(label):
            print(f"  !! option '{label}' not found on the page")
        wait(0.5)
    unanswered = production_questions()   # may only appear after the radios above
    for sel in ['#listing-domestic-price-input',
                '#field-variations-configuration\\.usPrice\\.valueInt',
                '#listing-price-input']:
        set_react(sel, price)
    js("""(()=>{const set=Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set;
        document.getElementsByName('variations.configuration.usPrice.valueInt').forEach(el=>{set.call(el,%s);el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));});})()""" % json.dumps(price))
    set_react('#listing-quantity-input', QUANTITY)
    sku_done = set_sku(sku)
    if SHOP_SECTION:
        select_by_text('#shop-section-select', SHOP_SECTION)
    else:
        print("  .. no shop section set — leaving it blank (optional on Etsy)")
    wait(1)

    # 3. tags (+ anything that lives on this tab instead of Item Details)
    click_text("Item Options"); wait(2)
    add_tags(tags)
    if not sku_done:
        sku_done = set_sku(sku)          # SKU sits on this tab in some layouts
    if unanswered:
        unanswered = production_questions()

    if sku and not sku_done:
        print(f"  !! SKU '{sku}': no 'Add SKU' button or SKU field found — left blank")
    for question, answer, res in unanswered:
        # 'no-question' just means Etsy didn't ask it for this category.
        if res != "no-question":
            print(f"  !! '{question}': could not tick '{answer}' ({res})")

    # 4. processing + delivery (both mandatory — Etsy refuses to save without them)
    problems = []
    click_text("Pricing & Delivery"); wait(2)
    click_text("Change profile"); wait(2.5)
    if not apply_profile(PROCESSING_LBL):
        problems.append(f"processing profile '{PROCESSING_LBL}' not found in your shop")
        print(f"  !! {problems[-1]}")
    wait(2)
    click_text("Select profile"); wait(2.5)
    if not apply_profile(DELIVERY_LBL):
        problems.append(f"delivery profile '{DELIVERY_LBL}' not found in your shop")
        print(f"  !! {problems[-1]}")
    wait(2)

    # 5. save as draft
    js("window.scrollTo(0,0)"); wait(1)
    click_text("Save as draft"); wait(6)
    err = js("""(()=>{const t=document.body.innerText;return t.includes('Please fix')?'VALIDATION:'+t.split('Please fix')[1].slice(0,120):(t.includes('problem saving')?'SAVE_ERROR':'OK');})()""")
    # A missing mandatory profile means the draft is incomplete even if Etsy
    # accepted the save, so never report it as a clean OK.
    if problems:
        return f"PROFILE_MISSING: {'; '.join(problems)} (save said {err})"
    return err


# ---- main: loop pending products ----------------------------------------
def pending():
    forced = os.environ.get("SLUG", "").strip()
    if forced:
        return [DATA / forced]
    # settings written by the Streamlit app
    try:
        s = json.loads((Path(ROOT) / "settings.json").read_text(encoding="utf-8"))
    except Exception:
        s = {}

    # Explicit hand-picked list from the UI takes priority over everything.
    only = [x for x in (s.get("only_slugs") or []) if x]
    if only:
        out = []
        for name in only:
            d = DATA / name
            rec = d / "images" / "recreated"
            has_img = rec.exists() and any(p.suffix.lower() in VALID_IMG for p in rec.iterdir())
            if d.is_dir() and (d / "listing.json").exists() and has_img:
                out.append(d)
        return out

    new_only = bool(s.get("list_new_only", True))   # default: only this batch
    batch = str(s.get("batch", ""))

    out = []
    for d in sorted(DATA.iterdir()):
        if not d.is_dir():
            continue
        rec = d / "images" / "recreated"
        has_img = rec.exists() and any(p.suffix.lower() in VALID_IMG for p in rec.iterdir())
        if not ((d / "listing.json").exists() and has_img):
            continue
        if db.stage_at_least(d.name, "drafted"):
            continue                                  # already on Etsy
        if new_only:
            row = db.get(d.name)
            if not row or row.get("batch") != batch:
                continue                              # not part of this run
        out.append(d)
    return out

missing_required = [name for name, val in (("Processing profile", PROCESSING_LBL),
                                          ("Delivery profile", DELIVERY_LBL)) if not val]
if missing_required:
    verb = "is" if len(missing_required) == 1 else "are"
    it = "it" if len(missing_required) == 1 else "them"
    print(f"Cannot create drafts: {' and '.join(missing_required)} {verb} empty, and "
          f"Etsy requires {it} on every listing.\nFill {it} in the Streamlit app "
          f"(must match a profile name in your Etsy shop), then run again.")
    sys.exit(1)

folders = pending()
if not folders:
    print("Nothing to list. (need listing.json + recreated images, and not already done)")
else:
    print(f"Creating {len(folders)} draft(s)...")
    for folder in folders:
        print(f"[{folder.name}]")
        try:
            result = create_draft(folder)
            print("  result:", result)
            if result == "OK":
                db.set_stage(folder.name, "drafted")
            else:
                db.set_stage(folder.name, "error", error=str(result))
        except Exception as e:
            print("  ! error:", e)
            db.set_stage(folder.name, "error", error=str(e))
    print("\nDone.")
