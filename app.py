"""
Streamlit control panel for the Amazon -> Etsy pipeline.

Run it with:
    venv\\Scripts\\python.exe -m streamlit run app.py
"""
import csv
import json
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path

import streamlit as st

import config
import db

ROOT = Path(__file__).parent
PY = ROOT / "venv" / "Scripts" / "python.exe"
LINKS_CSV = ROOT / "links.csv"
SETTINGS = ROOT / "settings.json"
ETSY_SCRIPT = ROOT / "etsy_listing.py"

STEPS = ["Scrape", "Write prompts", "Recreate images", "Generate listings", "Etsy drafts"]
VALID_IMG = (".png", ".jpg", ".jpeg", ".webp")

st.set_page_config(page_title="Amazon → Etsy Pipeline", page_icon="🛒", layout="wide")
st.markdown(
    "<h1 style='margin-bottom:0'>🛒 Amazon → Etsy Pipeline</h1>"
    "<p style='color:gray;margin-top:4px'>Paste links · set numbers · run. "
    "Scrape → ChatGPT writes the image prompts → Gemini recreates the photos → "
    "title/description/tags → Etsy drafts.</p>",
    unsafe_allow_html=True,
)


# ---------------------------------------------------------------------------
# shared UI helpers
# ---------------------------------------------------------------------------
def step_tracker():
    box = st.empty()

    def render(cur, done=False):
        GREEN, BLUE, GRAY = "#16a34a", "#2563eb", "#475569"
        cells = []
        for i, name in enumerate(STEPS):
            finished = done or i < cur
            active = (not done) and i == cur
            if finished:
                c, txt, ring, label = GREEN, "✓", "none", GREEN
            elif active:
                c, txt, ring, label = BLUE, str(i + 1), f"0 0 0 5px {BLUE}22", BLUE
            else:
                c, txt, ring, label = "transparent", str(i + 1), "none", GRAY
            border = f"2px solid {GRAY}" if (not finished and not active) else "none"
            fg = GRAY if (not finished and not active) else "#fff"
            line = ""
            if i > 0:
                lc = GREEN if (done or i <= cur) else "#cbd5e1"
                line = (f"<div style='position:absolute;top:22px;left:-50%;width:100%;"
                        f"height:3px;background:{lc};z-index:0'></div>")
            cells.append(
                f"<div style='flex:1;position:relative;text-align:center'>{line}"
                f"<div style='position:relative;z-index:1;width:44px;height:44px;border-radius:50%;"
                f"margin:0 auto;background:{c};border:{border};box-shadow:{ring};color:{fg};"
                f"display:flex;align-items:center;justify-content:center;font-size:18px;"
                f"font-weight:700'>{txt}</div>"
                f"<div style='margin-top:8px;font-weight:600;color:{label}'>{name}</div>"
                f"<div style='font-size:12px;color:#94a3b8'>Step {i+1}</div></div>"
            )
        box.markdown(
            "<div style='display:flex;align-items:flex-start;max-width:820px;"
            "margin:18px auto 26px'>" + "".join(cells) + "</div>",
            unsafe_allow_html=True,
        )
    return render


def nice_activity(line):
    """Turn a raw log line into a friendly 'Now: ...' message."""
    l = line.strip()
    if not l:
        return None
    if re.match(r"^\[.+\]", l) or "photo" in l.lower() or "saved" in l.lower() \
       or "generat" in l.lower() or "recreat" in l.lower() or "result" in l.lower() \
       or "draft" in l.lower() or "opening" in l.lower() or "title" in l.lower():
        return l
    return None


def run_stream(proc, show_batch=None):
    """Stream a subprocess with step tracker, live activity, live status table."""
    render = step_tracker()
    render(0)
    activity = st.empty()
    table_ph = st.empty()
    with st.expander("Full log"):
        log_ph = st.empty()

    def refresh_table():
        rows = []
        for r in db.all_rows():
            if show_batch and r.get("batch") != show_batch:
                continue
            rows.append({"product": r["slug"], "stage": r.get("stage") or "-",
                         "imgs": _img_count(r["slug"]), "error": (r.get("error") or "")[:40]})
        if rows:
            table_ph.dataframe(rows, use_container_width=True, hide_index=True)

    lines, cur = [], 0
    for line in proc.stdout:
        line = line.rstrip("\n")
        lines.append(line)
        m = re.search(r"STEP (\d)", line)
        if m:
            cur = int(m.group(1)) - 1
            render(cur)
        msg = nice_activity(line)
        if msg:
            activity.markdown(
                "<div style='background:#eff6ff;border-left:4px solid #2563eb;"
                "padding:10px 14px;border-radius:8px;font-size:15px'>"
                f"⚙️ <b>Now:</b> {msg}</div>", unsafe_allow_html=True)
        refresh_table()
        log_ph.code("\n".join(lines[-250:]), language="text")
    proc.wait()
    render(len(STEPS), done=(proc.returncode == 0))
    refresh_table()
    return proc.returncode


def _img_count(slug):
    rec = ROOT / "data" / slug / "images" / "recreated"
    return len(list(rec.glob("*.png"))) if rec.exists() else 0


def has_assets(slug):
    d = ROOT / "data" / slug
    rec = d / "images" / "recreated"
    return (d / "listing.json").exists() and rec.exists() and any(
        p.suffix.lower() in VALID_IMG for p in rec.iterdir())


# ===========================================================================
# SECTION 1 — run the full pipeline on pasted links
# ===========================================================================
st.header("1 · Run pipeline on new links")

with st.expander("⚠️ First-time setup"):
    st.markdown("- One-time: `start_chrome.bat`, sign into **ChatGPT** + **Gemini** "
                "in that window. After that the pipeline auto-starts Chrome.\n"
                "- Etsy runs in your everyday Chrome instead: open "
                "`chrome://inspect/#remote-debugging` there and tick "
                "**Allow remote debugging for this browser instance** "
                "(re-tick it after each Chrome restart).\n"
                "- Click **Allow** if Chrome asks about remote debugging.")

links = st.text_area("Amazon product links (one per line)", height=150,
                     placeholder="https://www.amazon.in/dp/XXXXXXXXXX")
c1, c2, c3 = st.columns(3)
download_limit = c1.number_input("Photos to DOWNLOAD / product", 1, 20, 5)
recreate_limit = c2.number_input("Images to GENERATE / product", 1, 10, 3,
                                 help="Also how many prompts ChatGPT is asked to write.")
price_mult = c3.number_input("Price multiplier (× Amazon)", 1.0, 20.0, 3.0, 0.5)

with st.expander("Etsy listing fields", expanded=True):
    e1, e2 = st.columns(2)
    category = e1.text_input(
        "Category", value="",
        placeholder="leave blank — Gemini picks one per product",
        help="Typed into Etsy's category search. Blank means each product uses "
             "the category Gemini suggested in step 4.")
    shop_section = e2.text_input(
        "Shop section (optional)", value="Gift Home Decor",
        placeholder="leave blank for no section",
        help="Optional on Etsy. Blank means the listing gets no shop section.")
    e3, e4 = st.columns(2)
    processing_profile = e3.text_input(
        "Processing profile *", value="1-5 days",
        help="Required by Etsy. Must match a profile name in your shop exactly.")
    delivery_profile = e4.text_input(
        "Delivery profile *", value="Free",
        help="Required by Etsy. Must match a profile name in your shop exactly.")
    e5, e6 = st.columns(2)
    who_made = e5.selectbox(
        "Who made it?", config.WHO_MADE_OPTIONS,
        index=config.WHO_MADE_OPTIONS.index(config.WHO_MADE)
        if config.WHO_MADE in config.WHO_MADE_OPTIONS else 0)
    what_is = e6.selectbox(
        "What is it?", config.WHAT_IS_OPTIONS,
        index=config.WHAT_IS_OPTIONS.index(config.WHAT_IS)
        if config.WHAT_IS in config.WHAT_IS_OPTIONS else 0)
    st.caption("\\* required — Etsy refuses to save a listing without these. "
               "Quantity (10) and 'when made' (2020 - 2026) are still fixed in "
               "etsy_listing.py. SKU comes from the Amazon link "
               "(https://amzn.in/d/**06JcSLs8** → SKU `06JcSLs8`).")

if st.button("▶ Run pipeline", type="primary", use_container_width=True):
    urls = [ln.strip() for ln in links.splitlines() if ln.strip().lower().startswith("http")]
    if not urls:
        st.error("Paste at least one http(s) Amazon URL.")
        st.stop()
    missing = [n for n, v in (("Processing profile", processing_profile),
                              ("Delivery profile", delivery_profile)) if not v.strip()]
    if missing:
        st.error(f"{' and '.join(missing)} is required — Etsy will not save a "
                 f"listing without it. Fill it in under 'Etsy listing fields'.")
        st.stop()
    with open(LINKS_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["url"])
        for u in urls:
            w.writerow([u])
    batch = datetime.now().strftime("%Y%m%d-%H%M%S")
    SETTINGS.write_text(json.dumps({
        "download_limit": int(download_limit), "recreate_limit": int(recreate_limit),
        "price_mult": float(price_mult), "batch": batch,
        "category": category.strip(), "shop_section": shop_section.strip(),
        "processing_profile": processing_profile.strip(),
        "delivery_profile": delivery_profile.strip(),
        "who_made": who_made, "what_is": what_is,
        "list_new_only": True, "only_slugs": [],
    }, indent=2), encoding="utf-8")
    st.caption(f"Batch {batch} · {len(urls)} link(s)")
    env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.Popen([str(PY), "-u", "run_all.py"], cwd=str(ROOT), env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace", bufsize=1)
    rc = run_stream(proc, show_batch=batch)
    st.success("✅ Done. Check your Etsy drafts.") if rc == 0 else st.error(f"Exited {rc}.")


# ===========================================================================
# SECTION 2 — push hand-picked existing products to Etsy
# ===========================================================================
st.divider()
st.header("2 · Push selected products to Etsy")
st.caption("Products that have images + a listing but aren't drafted yet. Tick the ones to push.")

candidates = []
for r in db.all_rows():
    slug = r["slug"]
    if r.get("stage") == "drafted":
        continue
    if not has_assets(slug):
        continue
    candidates.append({"push": False, "product": slug, "stage": r.get("stage") or "-",
                       "amazon_price": r.get("price_amazon") or "-", "imgs": _img_count(slug)})

if not candidates:
    st.info("Nothing pending. (Everything with assets is already drafted.)")
else:
    edited = st.data_editor(
        candidates, hide_index=True, use_container_width=True,
        column_config={"push": st.column_config.CheckboxColumn("push", default=False),
                       "product": st.column_config.TextColumn(disabled=True),
                       "stage": st.column_config.TextColumn(disabled=True),
                       "amazon_price": st.column_config.TextColumn(disabled=True),
                       "imgs": st.column_config.NumberColumn(disabled=True)},
        key="picker",
    )
    picked = [row["product"] for row in edited if row.get("push")]
    if st.button(f"▶ Push {len(picked)} selected to Etsy", disabled=not picked,
                 use_container_width=True):
        missing = [n for n, v in (("Processing profile", processing_profile),
                                  ("Delivery profile", delivery_profile)) if not v.strip()]
        if missing:
            st.error(f"{' and '.join(missing)} is required — fill it in under "
                     f"'Etsy listing fields' above.")
            st.stop()
        base = json.loads(SETTINGS.read_text(encoding="utf-8")) if SETTINGS.exists() else {}
        base["only_slugs"] = picked
        # Use whatever is currently typed in the Etsy fields above.
        base.update({"category": category.strip(), "shop_section": shop_section.strip(),
                     "processing_profile": processing_profile.strip(),
                     "delivery_profile": delivery_profile.strip(),
                     "who_made": who_made, "what_is": what_is,
                     "price_mult": float(price_mult)})
        SETTINGS.write_text(json.dumps(base, indent=2), encoding="utf-8")
        st.caption(f"Pushing: {', '.join(picked)}")
        env = {k: v for k, v in os.environ.items() if k != "SLUG"}
        env["ETSY_ROOT"] = str(ROOT)
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env.setdefault("CDP_PORT", os.environ.get("ETSY_CDP_PORT", "9222"))
        src = ETSY_SCRIPT.read_text(encoding="utf-8")
        proc = subprocess.Popen([str(PY), "-u", str(ROOT / "browser_harness.py")],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                errors="replace", cwd=str(ROOT), env=env)
        proc.stdin.write(src); proc.stdin.close()
        # simple live log for this one-step push
        act = st.empty()
        with st.expander("Full log", expanded=True):
            lp = st.empty()
        buf = []
        for line in proc.stdout:
            buf.append(line.rstrip("\n"))
            m = nice_activity(line.rstrip("\n"))
            if m:
                act.info(f"**Now:** {m}")
            lp.code("\n".join(buf[-250:]), language="text")
        proc.wait()
        st.success("✅ Push finished.") if proc.returncode == 0 else st.error(f"Exited {proc.returncode}.")


# ===========================================================================
# SECTION 3 — full status
# ===========================================================================
st.divider()
st.header("3 · All products")
rows = [{"product": r["slug"], "stage": r.get("stage") or "-", "batch": r.get("batch") or "-",
         "amazon_price": r.get("price_amazon") or "-", "imgs": _img_count(r["slug"]),
         "error": (r.get("error") or "")[:60], "updated": r.get("updated_at") or ""}
        for r in db.all_rows()]
if rows:
    st.dataframe(rows, use_container_width=True, hide_index=True)
else:
    st.info("No products yet. Run the pipeline above.")
