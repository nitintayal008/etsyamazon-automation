# Etsy draft-listing creator — run inside browser-harness:
#     browser-harness < etsy_listing.py                 (does ALL pending products)
#     SLUG=some-folder browser-harness < etsy_listing.py  (force one product)
#
# Generic flow: for every data/<slug>/ that has listing.json + recreated images
# and is not already done (.etsy_done marker), it creates one Etsy DRAFT.
#
# Dynamic per product (from data/<slug>/): title, description, tags, images, price.
# Everything else is FIXED:
#   category "Home Accents", when made 2020-2026, who "I did",
#   what "A finished product", shop section "Gift Home Decor",
#   quantity 10, processing "Ready to dispatch 1-5 days", delivery "Free",
#   price = 3x Amazon price, same for all 3 regions.
#
# Helpers (js, fill_input, upload_file, click_at_xy, new_tab, wait,
# capture_screenshot, press_key, type_text) are pre-imported by browser-harness.
import os, re, json, sys
from pathlib import Path

ROOT = r"C:\amazon automation"
DATA = Path(ROOT) / "data"
sys.path.insert(0, ROOT)
import db  # noqa: E402  (shared SQLite state store)

# ---- fixed choices -------------------------------------------------------
CATEGORY       = "Home Accents"
WHEN_MADE_TEXT = "2020 - 2026"
SHOP_SECTION   = "Gift Home Decor"
QUANTITY       = "10"
PROCESSING_LBL = "1-5 days"
DELIVERY_LBL   = "Free"
VALID_IMG      = (".png", ".jpg", ".jpeg", ".webp")

# price multiplier from settings.json (written by the Streamlit app), else 3
try:
    PRICE_MULT = float(json.loads((DATA.parent / "settings.json").read_text(encoding="utf-8")).get("price_mult", 3))
except Exception:
    PRICE_MULT = 3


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
    js("""(()=>{const l=[...document.querySelectorAll('label')]
        .find(e=>e.textContent.trim()===%s);if(l)l.click();})()""" % json.dumps(text))

def apply_profile(label_substr):
    """Click the visible 'Apply' button in a profile card containing label_substr, by coords."""
    coord = js("""(()=>{
        const btns=[...document.querySelectorAll('button')].filter(b=>/^Apply$/.test(b.textContent.trim())&&b.offsetParent!==null);
        for(const b of btns){let c=b;for(let i=0;i<5&&c;i++){if((c.innerText||'').includes(%s)){const r=b.getBoundingClientRect();return JSON.stringify({x:Math.round(r.x+r.width/2),y:Math.round(r.y+r.height/2)});}c=c.parentElement;}}
        return 'null';})()""" % json.dumps(label_substr))
    if coord == "null":
        return False
    c = json.loads(coord); click_at_xy(c["x"], c["y"]); return True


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
    print(f"  price {price} | {len(images)} imgs | {len(tags)} tags")

    new_tab("https://www.etsy.com/your/shops/me/tools/listings/create")
    wait(5)

    # 1. photos
    upload_file('input[type=file]', images); wait(6)

    # 2. Item Details
    click_text("Item Details"); wait(2)
    js("""(()=>{ const el=document.querySelector('#listing-editor_category-search-typeahead'); if(el){ el.focus(); } })()""")
    type_text(CATEGORY); wait(1.5)
    category_selected = js("""(()=>{
        const t=%s;
        const input = document.querySelector('#listing-editor_category-search-typeahead');
        const listbox = input ? input.closest('[role="combobox"]')?.querySelector('[role="listbox"]') : null;
        const menu = listbox || document.querySelector('[aria-expanded="true"] [role="listbox"], [role="listbox"]');
        if (!menu) return false;
        const candidates=[...menu.querySelectorAll('[role="option"], li, button')]
            .filter(el => {
                const txt=(el.textContent||'').replace(/\\s+/g,' ').trim();
                const rect = el.getBoundingClientRect ? el.getBoundingClientRect() : null;
                return !!txt && (!rect || (rect.width > 0 && rect.height > 0));
            });
        if (!candidates.length) return false;
        candidates[0].click();
        return true;
    })()""" % json.dumps(CATEGORY))
    if not category_selected:
        js("""(()=>{
            const candidates=[...document.querySelectorAll('li[role="option"], [role="option"], li, button, div[role="option"]')]
                .filter(el => {
                    const txt=(el.textContent||'').replace(/\\s+/g,' ').trim();
                    const rect = el.getBoundingClientRect ? el.getBoundingClientRect() : null;
                    const visible = !!txt && (!rect || (rect.width > 0 && rect.height > 0));
                    const inMenu = !!el.closest('[role="listbox"], [aria-expanded="true"], ul, div[role="list"]');
                    return visible && inMenu;
                });
            if (!candidates.length) return false;
            candidates[0].click();
            return true;
        })()""")
    wait(1)
    select_by_text('#when-made-select', WHEN_MADE_TEXT)
    set_react('#listing-title-input', title); wait(0.4)
    set_react('#listing-description-textarea', description); wait(0.4)
    click_label("I did")
    click_label("A finished product")
    for sel in ['#listing-domestic-price-input',
                '#field-variations-configuration\\.usPrice\\.valueInt',
                '#listing-price-input']:
        set_react(sel, price)
    js("""(()=>{const set=Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set;
        document.getElementsByName('variations.configuration.usPrice.valueInt').forEach(el=>{set.call(el,%s);el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));});})()""" % json.dumps(price))
    set_react('#listing-quantity-input', QUANTITY)
    select_by_text('#shop-section-select', SHOP_SECTION)
    wait(1)

    # 3. tags
    click_text("Item Options"); wait(2)
    for t in tags:
        fill_input('input[placeholder^="Shape, colour"]', t); wait(0.3)
        press_key('Enter'); wait(0.6)

    # 4. processing + delivery
    click_text("Pricing & Delivery"); wait(2)
    click_text("Change profile"); wait(2.5)
    if not apply_profile(PROCESSING_LBL): print("  !! processing profile not found")
    wait(2)
    click_text("Select profile"); wait(5.5)
    if not apply_profile(DELIVERY_LBL): print("  !! delivery profile not found")
    wait(2)

    # 5. save as draft
    js("window.scrollTo(0,0)"); wait(1)
    click_text("Save as draft"); wait(6)
    err = js("""(()=>{const t=document.body.innerText;return t.includes('Please fix')?'VALIDATION:'+t.split('Please fix')[1].slice(0,120):(t.includes('problem saving')?'SAVE_ERROR':'OK');})()""")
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
