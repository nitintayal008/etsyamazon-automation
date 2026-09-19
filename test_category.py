import os, json, sys
from pathlib import Path

ROOT = r"C:\amazon automation"
DATA = Path(ROOT) / "data"
sys.path.insert(0, ROOT)

folder = DATA / "glass-water-set"
listing = json.loads((folder / "listing.json").read_text(encoding="utf-8"))
title = listing["title"]

new_tab("https://www.etsy.com/your/shops/me/tools/listings/create")
wait(5)

# 2. Item Details - test category
js("""(()=>{const e=[...document.querySelectorAll('a,button,[role=tab]')].find(x=>x.textContent.trim()==="Item Details");if(e)e.click();})()""")
wait(2)
js("""(()=>{ const el=document.querySelector('#listing-editor_category-search-typeahead'); if(el){ el.focus(); } })()""")
type_text("Home Accents"); wait(1.5)

# Find and click the correct category option
result = js("""(()=>{
    const candidates=[...document.querySelectorAll('li[role="option"], [role="option"], li, button, div[role="option"]')]
        .filter(el => {
            const txt=(el.textContent||'').replace(/\\s+/g,' ').trim();
            const rect = el.getBoundingClientRect ? el.getBoundingClientRect() : null;
            const visible = !!txt && (!rect || (rect.width > 0 && rect.height > 0));
            const inMenu = !!el.closest('[role="listbox"], [aria-expanded="true"], ul, div[role="list"]');
            return visible && inMenu;
        });
    const match = candidates.find(c => (c.textContent||'').trim().startsWith('Home Accents'));
    if (match) {
        match.click();
        return 'clicked: ' + match.textContent.trim();
    }
    return 'not found';
})()""")
print("Click result:", result)
wait(1)

# Check input value after click
val = js("""(()=>{const el=document.querySelector('#listing-editor_category-search-typeahead'); return el ? el.value : 'NOT_FOUND';})()""")
print("Input value after click:", val)
wait(2)