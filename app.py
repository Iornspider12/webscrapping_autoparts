import streamlit as st
import pandas as pd
import time
import requests
import re
import xml.etree.ElementTree as ET
from collections import Counter
from io import BytesIO
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager
import shutil
import sys
# BeautifulSoup (bs4) removed from top-level imports because it isn't used during import time.
# If you need to use BeautifulSoup later, add 'beautifulsoup4' to `requirements.txt` and import it inside the function that needs it.
import concurrent.futures

# -----------------------------
# DRIVER SETUP (CLOUD COMPATIBLE)
# -----------------------------
def get_driver():
    options = Options()
    options.add_argument("--headless")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("--window-size=1920,1080")
    
    # Check if running on Streamlit Cloud (Linux)
    if sys.platform == "linux":
        # Streamlit Cloud paths
        options.binary_location = "/usr/bin/chromium"
        # Often /usr/bin/chromedriver or just 'chromedriver' is in PATH
        # We try to use the installed valid driver
        return webdriver.Chrome(service=Service("/usr/bin/chromedriver"), options=options)
    else:
        # Local Windows/Mac
        return webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=options)

# -----------------------------
# PAGE CONFIG & ULTIMATE DARK THEME
# -----------------------------
st.set_page_config(
    page_title="AutoParts Downloader",
    page_icon="🚘",
    layout="wide"
)

# Premium Dark Theme Scoped Styling
st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700&display=swap');
    
    .stApp {
        background-color: #0F172A;
        color: #F8FAFC;
        font-family: 'Inter', sans-serif;
    }
    
    h1, h2, h3 {
        color: #F8FAFC !important;
        font-weight: 700 !important;
    }

    /* Cards */
    .metric-card {
        background-color: #1E293B;
        padding: 1.5rem;
        border-radius: 12px;
        border: 1px solid #334155;
        text-align: center;
        margin-bottom: 1rem;
    }
    .metric-val {
        color: #60A5FA;
        font-size: 2rem;
        font-weight: 700;
    }
    .metric-label {
        color: #94A3B8;
        text-transform: uppercase;
        font-size: 0.85rem;
        letter-spacing: 0.05em;
    }

    /* Buttons */
    .stButton > button {
        background: linear-gradient(135deg, #3B82F6 0%, #2563EB 100%) !important;
        color: white !important;
        border: none !important;
        border-radius: 8px;
        padding: 0.8rem 1.5rem;
        font-weight: 600;
        width: 100%;
        transition: transform 0.1s;
    }
    .stButton > button:active {
        transform: scale(0.98);
    }
    
    /* Inputs */
    .stTextInput > div > div > input {
        background-color: #1E293B !important;
        color: #F8FAFC !important;
        border: 1px solid #334155 !important;
    }

    /* Brand Chips */
    .brand-chip {
        display: inline-block;
        background-color: #334155;
        color: #F8FAFC;
        padding: 4px 12px;
        border-radius: 16px;
        margin: 4px;
        font-size: 0.85rem;
        border: 1px solid #475569;
    }
</style>
""", unsafe_allow_html=True)

# -----------------------------
# STATE MANAGEMENT
# -----------------------------
if 'product_links' not in st.session_state:
    st.session_state.product_links = []
if 'scraped_data' not in st.session_state:
    st.session_state.scraped_data = pd.DataFrame()
if 'brand_counts' not in st.session_state:
    st.session_state.brand_counts = {}
if 'is_scraping' not in st.session_state:
    st.session_state.is_scraping = False

KNOWN_BRANDS = ["Ford", "Toyota", "Holden", "Mazda", "Mitsubishi", "Nissan", "Hyundai", "Honda", "Subaru", "Kia", "Isuzu", "Volkswagen", "Lexus", "Suzuki", "Jeep", "Audi", "BMW", "Mercedes"]

# -----------------------------
# HELPERS
# -----------------------------
def analyze_brands(links):
    # Quick analysis of URLs to find brands
    counts = Counter()
    for link in links:
        # Simple heuristic: Brand name in URL
        l_lower = link.lower()
        found = False
        for b in KNOWN_BRANDS:
            if b.lower() in l_lower:
                counts[b] += 1
                found = True
                break
        if not found:
            counts["Other"] += 1
    return dict(counts.most_common())

def rerun_app():
    if hasattr(st, "rerun"): st.rerun()
    elif hasattr(st, "experimental_rerun"): st.experimental_rerun()

# -----------------------------
# SITEMAP PARSER (SELENIUM)
# -----------------------------
def fetch_sitemap_products(main_sitemap_url):
    product_urls = []
    
    # Use Selenium because Requests is blocked (429/403)
    driver = None
    try:
        driver = get_driver()
        
        # 1. Get Main Sitemap
        driver.get(main_sitemap_url)
        time.sleep(3) # Wait for Cloudflare check if any
        
        # Extract raw XML using JS to avoid browser XML-viewer HTML clutter
        # We use a simple fetch in the browser context which usually reuses auth cookies
        xml_content = driver.execute_script("return (await (await fetch(location.href)).text());")
        
        # Clean namespaces for easier parsing
        xml_content = re.sub(r' xmlns="[^"]+"', '', xml_content, count=1)
        root = ET.fromstring(xml_content)
        
        child_sitemaps = []
        for sitemap in root.findall('sitemap'):
            loc = sitemap.find('loc').text
            if "products" in loc: 
                child_sitemaps.append(loc)
        
        # 2. Fetch Child Sitemaps
        bar = st.progress(0)
        status = st.empty()
        
        for i, child_url in enumerate(child_sitemaps):
            status.text(f"Reading sitemap {i+1}/{len(child_sitemaps)}: {child_url.split('/')[-1]}")
            try:
                # Navigate to child sitemap
                driver.get(child_url)
                # Fetch content
                c_content = driver.execute_script("return (await (await fetch(location.href)).text());")
                
                c_content = re.sub(r' xmlns="[^"]+"', '', c_content, count=1)
                c_root = ET.fromstring(c_content)
                
                for url_tag in c_root.findall('url'):
                    loc = url_tag.find('loc').text
                    if "/products/" in loc:
                        product_urls.append(loc)
            except Exception as e:
                pass
            
            bar.progress((i + 1) / len(child_sitemaps))
            
        status.empty()
        bar.empty()
        
    except Exception as e:
        st.error(f"Sitemap Error: {e}")
    finally:
        if driver: driver.quit()
        
    return product_urls

# -----------------------------
# BROWSER EXTRACTION (ROBUST SELENIUM)
# -----------------------------
def scrape_urls(url_list):
    results = []
    
    driver = None
    
    def init_driver():
        try:
             d = get_driver()
             d.set_page_load_timeout(30)
             return d
        except Exception as e:
            st.error(f"Driver Init Error: {e}")
            return None

    driver = init_driver()
    if not driver: return pd.DataFrame()
    
    try:
        prog = st.progress(0)
        status = st.empty()
        table_spot = st.empty()
        
        total = len(url_list)
        
        for i, link in enumerate(url_list):
            if not st.session_state.is_scraping: break
            
            status.markdown(f"**Extracting {i+1}/{total}**\n`{link.split('/')[-1]}`")
            
            # Retry logic
            max_retries = 2
            success = False
            
            for attempt in range(max_retries + 1):
                try:
                    if driver is None:
                        driver = init_driver()
                        if not driver: break
                    
                    driver.get(link)
                    
                    # Enhanced Waiting
                    try:
                        WebDriverWait(driver, 5).until(EC.presence_of_element_located((By.TAG_NAME, "h1")))
                    except:
                        time.sleep(1) 
                    
                    success = True
                    break 
                except Exception as e:
                    try: driver.quit()
                    except: pass
                    driver = None
                    time.sleep(1)
            
            if not success: continue

            try:
                # --- 1. Product Name ---
                try: name = driver.find_element(By.CSS_SELECTOR, "h1, .product-shop-wrapper .mb-2").text
                except: name = "N/A"
                
                # --- 2. Price ---
                try: price = driver.find_element(By.CSS_SELECTOR, ".price, .price-item--sale, .price-item").text
                except: price = "N/A"
                
                # --- 3. Image ---
                img_url = "N/A"
                try:
                    imgs = driver.find_elements(By.CSS_SELECTOR, ".product-img-box img, .product-gallery__image img, .media--image img")
                    if imgs:
                        src = imgs[0].get_attribute("src")
                        if src:
                            img_url = "https:" + src if src.startswith("//") else src
                    else:
                         meta_img = driver.find_element(By.CSS_SELECTOR, "meta[property='og:image']")
                         if meta_img: img_url = meta_img.get_attribute("content")
                except: pass

                # --- 4. Brand Logic ---
                brand = "Unknown"
                if name != "N/A":
                    w1 = name.split(' ')[0]
                    w1_clean = re.sub(r'[^\w]', '', w1)
                    if not w1_clean.isdigit(): 
                        for b in KNOWN_BRANDS:
                            if b.lower() == w1_clean.lower():
                                brand = b
                                break
                        if brand == "Unknown": brand = w1_clean.capitalize()

                # --- 5. Part/OE # Splitting ---
                p_no_raw, oe_no = "N/A", "N/A"
                internal_sku = "N/A"
                manufacturer_part = "N/A"
                
                try:
                    skus = driver.find_elements(By.CSS_SELECTOR, ".sku")
                    if len(skus) > 0: p_no_raw = skus[0].text.strip()
                    if len(skus) > 1: oe_no = skus[1].text.strip()
                    
                    if p_no_raw == "N/A":
                         try:
                             el = driver.find_element(By.XPATH, "//*[contains(text(), 'Part #')]")
                             p_no_raw = el.text.replace("Part #", "").strip()
                         except: pass

                    if "/" in p_no_raw:
                        parts = p_no_raw.split("/")
                        internal_sku = parts[0].strip() 
                        manufacturer_part = parts[1].strip()
                    else:
                        if p_no_raw.startswith("MAP"):
                             internal_sku = p_no_raw
                        else:
                             manufacturer_part = p_no_raw
                except: pass

                # --- 6. Model / Compatibility (NEW) ---
                models_found = []
                try:
                    # Look for the accordion buttons in the compatible vehicles section
                    # Selector from investigation: #compatible_vehicles .accordion
                    accordions = driver.find_elements(By.CSS_SELECTOR, "#compatible_vehicles .accordion, #compatible_vehicles button")
                    for acc in accordions:
                        # Use textContent because .text is empty if the element is not visible (e.g. tab not clicked)
                        txt = acc.get_attribute("textContent").strip()
                        # Simple valid check: contains letters, isn't just "Year" etc
                        if txt and len(txt) > 3 and txt not in models_found:
                            models_found.append(txt)
                except: pass
                
                model_str = ", ".join(models_found) if models_found else "N/A"


                results.append({
                    "Image": img_url,
                    "Brand": brand,
                    "Model": model_str,
                    "Price": price,
                    "OE #": oe_no,
                    "Internal SKU": internal_sku,
                    "Manufacturer Part #": manufacturer_part,
                    "Product Name": name,
                    "URL": link
                })
                
                # REAL-TIME SAVE: Update global state so if stopped, data is kept
                st.session_state.scraped_data = pd.DataFrame(results)

            except Exception as e:
                # If scraping logic fails, just document failure for this row or skip
                continue
            
            prog.progress((i+1)/total)
            if i % 3 == 0:
                try:
                    table_spot.dataframe(
                        st.session_state.scraped_data.tail(3), 
                        column_config={"Image": st.column_config.ImageColumn("Img", width="small")},
                        use_container_width=True
                    )
                except AttributeError:
                     table_spot.dataframe(st.session_state.scraped_data.tail(3), use_container_width=True)
                
    finally:
        if driver:
            try: driver.quit()
            except: pass
        
    return pd.DataFrame(results)

# -----------------------------
# LIVE SEARCH ENGINE
# -----------------------------
def search_live(query):
    # This function uses the website's internal search for deep lookups
    results = []
    
    try:
        driver = get_driver()
    except Exception as e:
        st.error(f"Driver Init Error: {e}")
        return pd.DataFrame()
    
    try:
        status = st.empty()
        status.info(f"🔎 searching 'myautoparts.com.au' for '{query}'...")
        
        # 1. Search Query URL
        search_url = f"https://www.myautoparts.com.au/search?q={query}&type=product"
        driver.get(search_url)
        time.sleep(3) # Wait for JS search results
        
        # 2. Extract Result Links
        product_links = []
        # Try finding standard product cards in search results
        # Selectors vary, generic approach:
        links = driver.find_elements(By.CSS_SELECTOR, "a[href*='/products/']")
        for l in links:
            href = l.get_attribute("href")
            # Filter valid product links
            if href and "/products/" in href and href not in product_links:
                product_links.append(href)
        
        if not product_links:
            status.warning("No results found on website.")
            return pd.DataFrame()
            
        status.success(f"Found {len(product_links)} matches! Extracting details...")
        
        # 3. Scrape Details (Reuse existing logic pattern)
        # We can actually just call scrape_urls with this list!
        driver.quit() # Close this driver, scrape_urls makes its own
        return scrape_urls(product_links)
        
    except Exception as e:
        st.error(f"Search Error: {e}")
        driver.quit()
        return pd.DataFrame()

# -----------------------------
# APP UI
# -----------------------------
st.markdown('<div class="hero-title">🚘 AutoParts Stock Downloader</div>', unsafe_allow_html=True)
st.markdown('<div class="hero-subtitle">Simple tool to download product lists and photos to Excel.</div>', unsafe_allow_html=True)

# Step 1: Sitemap Reading
if not st.session_state.product_links:
    col1, col2 = st.columns([3, 1])
    with col1:
        st.write("### Step 1: Connect to Website")
        st.write("Click the green button to scan the website and find all available products.")
    with col2:
        if st.button("🟢 START: Scan Website"):
            with st.spinner("Scanning website for stock... this takes a few seconds..."):
                links = fetch_sitemap_products("https://www.myautoparts.com.au/sitemap.xml")
                st.session_state.product_links = links
                st.session_state.brand_counts = analyze_brands(links)
                rerun_app()

else:
    # Step 2: Statistics & Filtering
    st.markdown("### 📊 Catalog Statistics")
    
    # Brand Breakdown - The requested Subheading
    st.write("**Brands Found in Stock:**")
    st.caption("💡 Quick Select: Click a button below to automatically search for that brand.")
    
    # Grid layout for brand buttons
    top_brands = list(st.session_state.brand_counts.items())[:12]
    cols = st.columns(6)
    
    for i, (brand, count) in enumerate(top_brands):
        # Use columns to create a tidy grid
        with cols[i % 6]:
            # If button clicked, update session state search term and rerun
            if st.button(f"{brand}\n({count})", key=f"brand_btn_{i}", use_container_width=True):
                st.session_state.search_term = brand
                rerun_app()
    
    st.divider()
    
    # Filter Input (Linked to session state)
    if 'search_term' not in st.session_state:
        st.session_state.search_term = ""

    st.markdown("### Step 2: Choose what to download")
    st.caption("You can filter by Brand, or strict search by Part Number if you know it (e.g., from the URL).")
    
    c1, c2, c3 = st.columns(3)
    with c1:
        target_brand = st.text_input("Brand (e.g. Ford)", key="search_term", placeholder="Ford, Toyota...")
    with c2:
        target_part = st.text_input("Part Number (Optional)", placeholder="e.g. 12345")
    with c3:
        target_oe = st.text_input("OE Number (Optional)", placeholder="e.g. OEM-99")
    
    # New Row for Product Name Paste
    target_whole_name = st.text_input("Whole Product Name (Paste exact title)", placeholder="e.g. Genuine Radiator Support Panel suits Peugeot 208...")

    # Advanced Filtering Logic
    filtered_links = st.session_state.product_links
    
    # 1. Brand Filter
    if target_brand:
        if target_brand == "Other":
            filtered_links = [l for l in filtered_links if not any(b.lower() in l.lower() for b in KNOWN_BRANDS)]
        else:
            filtered_links = [l for l in filtered_links if target_brand.lower() in l.lower()]
    
    # 2. Part # Filter
    if target_part:
        filtered_links = [l for l in filtered_links if target_part.lower() in l.lower()]
        
    # 3. OE # Filter
    if target_oe:
        filtered_links = [l for l in filtered_links if target_oe.lower() in l.lower()]

    # 4. Whole Name Filter (Smart Keyword Match)
    if target_whole_name:
        # User might paste "Genuine Radiator Panel..."
        # We convert to a list of significant words (len > 3) to fuzzy match URL
        keywords = [w.lower() for w in target_whole_name.split() if len(w) > 3]
        if keywords:
            # Match if URL contains at least 70% of the keywords
            def match_score(url):
                hits = sum(1 for k in keywords if k in url.lower())
                return hits / len(keywords)
            
            filtered_links = [l for l in filtered_links if match_score(l) >= 0.6]

    st.markdown(f"**Found: {len(filtered_links)} products matching criteria**")

    # Step 3: Controls
    
    if len(filtered_links) == 0:
        st.warning("⚠️ No products found locally.")
        st.info("💡 Tip: Try the Live Search below if the item is not in the cached list.")
        
        # Determine query for live search
        live_query = target_whole_name if target_whole_name else (target_part if target_part else target_brand)
        
        # OFFER LIVE SEARCH
        if st.button(f"🔎 Search Website Live for '{live_query}'"):
             if live_query:
                 st.session_state.is_scraping = True
                 with st.spinner(f"Performing deep search for '{live_query}'..."):
                     df = search_live(live_query)
                     st.session_state.scraped_data = df
                     st.session_state.is_scraping = False
                     rerun_app()
        
    elif not st.session_state.is_scraping:
        limit = st.slider(f"Batch Size (Optional)", 1, len(filtered_links), min(50, len(filtered_links)))
        
        c1, c2, c3 = st.columns([1, 1, 1])
        
        with c1:
            # Batch Button
            if st.button(f"🚀 Download Top {limit}"):
                st.session_state.is_scraping = True
                target_list = filtered_links[:limit]
                with st.spinner(f"Downloading data and photos for {limit} items..."):
                    df = scrape_urls(target_list)
                    st.session_state.scraped_data = df
                    st.session_state.is_scraping = False
                    rerun_app()

        with c2:
             # ALL Button
             if st.button(f"⚡ Download ALL ({len(filtered_links)})"):
                st.session_state.is_scraping = True
                
                # Show STOP button
                stop_ph = st.empty()
                stop_ph.error("To STOP and save partial data, click the 'Stop' button in top-right or reload page. Data is saved automatically.")
                
                target_list = filtered_links # All
                with st.spinner(f"Downloading ALL {len(filtered_links)} items... This may take a while!"):
                    df = scrape_urls(target_list)
                    st.session_state.scraped_data = df
                    st.session_state.is_scraping = False
                    rerun_app()

        with c3:
             if st.button("🔄 Start Over"):
                 st.session_state.is_scraping = False # Reset flag just in case
                 st.session_state.product_links = []
                 st.session_state.brand_counts = {}
                 st.session_state.scraped_data = pd.DataFrame()
                 rerun_app()

# Step 4: Results
if not st.session_state.scraped_data.empty:
    st.divider()
    st.success(f"✅ Success! Downloaded information for {len(st.session_state.scraped_data)} items.")
    
    # Show Image Preview in App
    # Updated columns list to match the new splitting logic
    df_show = st.session_state.scraped_data[["Image", "Brand", "Model", "Price", "OE #", "Internal SKU", "Manufacturer Part #", "Product Name"]]
    
    try:
        st.dataframe(
            df_show,
            column_config={
                "Image": st.column_config.ImageColumn("Photo", width="medium"),
                "URL": st.column_config.LinkColumn("Website Link")
            },
            use_container_width=True
        )
    except AttributeError:
        # Fallback for older Streamlit
        st.dataframe(df_show, use_container_width=True)
    
    # Excel Export with Actual Images
    st.info("ℹ️ Generating Excel with embedded images... this takes a moment.")
    
    buf = BytesIO()
    # Use XlsxWriter engine for image support
    with pd.ExcelWriter(buf, engine='xlsxwriter') as writer:
        df_show.to_excel(writer, index=False, sheet_name='Products')
        workbook = writer.book
        worksheet = writer.sheets['Products']
        
        # Format: Taller rows for images
        cell_format = workbook.add_format({'align': 'center', 'valign': 'vcenter'})
        worksheet.set_column('A:A', 20, cell_format) # Image column width
        worksheet.set_column('B:H', 22, cell_format) # Text columns width
        
        # Insert Images
        for idx, row in df_show.iterrows():
            img_url = row['Image']
            row_num = idx + 1 # 1-based index (header is 0)
            worksheet.set_row(row_num, 80) # Set row height
            
            if img_url and img_url != "N/A":
                try:
                    # Download image bytes
                    img_data = requests.get(img_url, timeout=3).content
                    image_stream = BytesIO(img_data)
                    
                    # Insert into Column A (offset 0)
                    worksheet.insert_image(row_num, 0, "img.png", {
                        'image_data': image_stream,
                        'x_scale': 0.5, 'y_scale': 0.5, # Scale down
                        'object_position': 1
                    })
                except:
                    worksheet.write(row_num, 0, "No Image")
            else:
                worksheet.write(row_num, 0, "No Image")

    c1, c2 = st.columns(2)
    with c1:
        st.download_button(
            f"📸 Download Excel with Photos (Heavy)",
            buf.getvalue(),
            "autoparts_photos.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True
        )
    
    with c2:
        # Lite Export
        buf_lite = BytesIO()
        with pd.ExcelWriter(buf_lite, engine='openpyxl') as writer:
            df_show.to_excel(writer, index=False)
            
        st.download_button(
            f"📄 Download Data Only (Lite - Links)",
            buf_lite.getvalue(),
            "autoparts_data_lite.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True
        )
