import os
import csv
import json
import time
import requests
import re
from bs4 import BeautifulSoup
from urllib.parse import urljoin
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# --- Configuration ---
# CDX API Endpoint to find 200 OK snapshots of bmwstylewheels.com
# `collapse=urlkey` ensures we get at most one capture per unique URL
CDX_API_URL = "http://web.archive.org/cdx/search/cdx?url=bmwstylewheels.com/bmw/*&output=json&collapse=urlkey&filter=statuscode:200"
IMAGES_DIR = "./images"
HEADERS = {"User-Agent": "BMW-Wheels-Archive-Scraper/2.0"}

def get_session():
    """Create a requests session with robust retry logic and exponential backoff."""
    session = requests.Session()
    retry = Retry(
        total=7,
        read=7,
        connect=7,
        backoff_factor=1.5,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["HEAD", "GET", "OPTIONS"]
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session

def setup_environment():
    """Create necessary directories for saving outputs."""
    if not os.path.exists(IMAGES_DIR):
        os.makedirs(IMAGES_DIR)

def get_snapshot_urls(session):
    """Query the CDX API to retrieve snapshots of individual wheel pages."""
    print("Fetching snapshot URLs from Wayback Machine CDX API...")
    try:
        response = session.get(CDX_API_URL, headers=HEADERS, timeout=30)
        response.raise_for_status()
        data = response.json()
    except Exception as e:
        print(f"Failed to fetch CDX API: {e}")
        return []
        
    urls = []
    if not data or len(data) < 2:
        return urls
        
    api_headers = data[0]
    ts_idx = api_headers.index('timestamp')
    orig_idx = api_headers.index('original')
    
    for row in data[1:]:
        timestamp = row[ts_idx]
        original = row[orig_idx]
        
        match = re.search(r'/bmw/(\d+)/?$', original)
        if match:
            style_num = int(match.group(1))
            wayback_url = f"http://web.archive.org/web/{timestamp}/{original}"
            urls.append({
                "style": style_num,
                "url": wayback_url
            })
            
    unique_urls = {}
    for item in urls:
        if item['style'] not in unique_urls:
            unique_urls[item['style']] = item
            
    return sorted(list(unique_urls.values()), key=lambda x: x['style'])

def download_image(session, img_url, style_num):
    """Downloads the highest resolution image to the local directory."""
    ext = ".jpg"
    if ".png" in img_url.lower():
        ext = ".png"
    elif ".gif" in img_url.lower():
        ext = ".gif"
        
    filename = f"style_{style_num}{ext}"
    filepath = os.path.join(IMAGES_DIR, filename)
    
    if os.path.exists(filepath) and os.path.getsize(filepath) > 0:
        return filepath
        
    try:
        resp = session.get(img_url, headers=HEADERS, stream=True, timeout=30)
        resp.raise_for_status()
        with open(filepath, 'wb') as f:
            for chunk in resp.iter_content(chunk_size=8192):
                f.write(chunk)
        return filepath
    except Exception as e:
        print(f"  [!] Failed to download image {img_url}: {e}")
        return None

def generate_readme(wheels_data):
    """Programmatically generate a README.md indexing the scraped styles."""
    print("Generating README.md index...")
    try:
        with open("README.md", "w", encoding="utf-8") as f:
            f.write("# BMW Style Wheels Archive\n\n")
            f.write("A reconstructed database of BMW style wheels recovered from the defunct `bmwstylewheels.com` via the Internet Archive.\n\n")
            
            f.write("## Wheels Gallery & Specifications\n\n")
            f.write("| Style | Image | Fitments (Chassis) | Dimensions | Offsets | Weights |\n")
            f.write("|---|---|---|---|---|---|\n")
            
            for w in wheels_data:
                style_num = w['style_num']
                img_path = w.get('local_image', '')
                
                if img_path and img_path.startswith("./"):
                    img_md = f"![Style {style_num}]({img_path})"
                elif img_path:
                    img_md = f"![Style {style_num}](./{img_path})"
                else:
                    img_md = "No Image"
                
                fitments = list(set(r.get('chassis', '') for r in w['specs'] if r.get('chassis')))
                dims = list(set(r.get('dimensions', '') for r in w['specs'] if r.get('dimensions')))
                offsets = list(set(r.get('offset', '') for r in w['specs'] if r.get('offset')))
                weights = list(set(r.get('weight', '') for r in w['specs'] if r.get('weight')))
                
                fitments_str = ", ".join(fitments) if fitments else "-"
                dims_str = ", ".join(dims) if dims else "-"
                offsets_str = ", ".join(offsets) if offsets else "-"
                weights_str = ", ".join(weights) if weights else "-"
                
                f.write(f"| Style {style_num} | {img_md} | {fitments_str} | {dims_str} | {offsets_str} | {weights_str} |\n")
    except Exception as e:
        print(f"Failed to generate README.md: {e}")

def main():
    setup_environment()
    session = get_session()
    
    snapshots = get_snapshot_urls(session)
    print(f"Found {len(snapshots)} unique wheel styles to scrape.")
    
    # Load existing data to resume
    wheels_data = []
    flat_specs = []
    processed_styles = set()
    
    if os.path.exists("wheels.json"):
        try:
            with open("wheels.json", "r", encoding="utf-8") as f:
                wheels_data = json.load(f)
                for w in wheels_data:
                    processed_styles.add(w['style_num'])
        except Exception as e:
            print(f"Could not load existing wheels.json: {e}")
            
    if os.path.exists("wheels.csv"):
        try:
            with open("wheels.csv", "r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                flat_specs = list(reader)
        except Exception as e:
            print(f"Could not load existing wheels.csv: {e}")
            
    for snap in snapshots:
        style_num = snap['style']
        url = snap['url']
        
        # Check if image needs to be downloaded even if data was parsed
        img_filepath = os.path.join(IMAGES_DIR, f"style_{style_num}.jpg")
        img_exists = os.path.exists(img_filepath) and os.path.getsize(img_filepath) > 0
        
        if style_num in processed_styles and img_exists:
            print(f"Skipping Style {style_num} (already fully processed)...")
            continue
            
        print(f"Scraping Style {style_num} from {url} ...")
        
        try:
            time.sleep(1.0) # Still sleep, but rely on adapter for failures
            
            resp = session.get(url, headers=HEADERS, timeout=30)
            if resp.status_code != 200:
                print(f"  [!] HTTP {resp.status_code} skipping.")
                continue
                
            soup = BeautifulSoup(resp.content, "html.parser")
            
            img_tags = soup.find_all("img")
            valid_imgs = []
            for img in img_tags:
                src = img.get("src")
                if not src: 
                    continue
                if "yandex" in src or "watch" in src or "favicon" in src:
                    continue
                absolute_url = urljoin(url, src)
                valid_imgs.append(absolute_url)
            
            local_img_path = None
            if valid_imgs:
                primary_img_url = valid_imgs[0]
                local_img_path = download_image(session, primary_img_url, style_num)
            
            # If already processed data, but we only needed the image, update and continue
            if style_num in processed_styles:
                for w in wheels_data:
                    if w['style_num'] == style_num:
                        w['local_image'] = local_img_path
                for fs in flat_specs:
                    if int(fs['style_num']) == style_num:
                        fs['local_image'] = local_img_path
                continue

            specs = []
            table = soup.find("table")
            if table:
                rows = table.find_all("tr")
                for row in rows[1:]:
                    cols = row.find_all(["td", "th"])
                    if len(cols) >= 7:
                        chassis = cols[0].text.strip()
                        dimensions = cols[3].text.strip()
                        offset = cols[5].text.strip()
                        weight = cols[6].text.strip()
                        
                        spec_entry = {
                            "chassis": chassis,
                            "dimensions": dimensions,
                            "offset": offset,
                            "weight": weight
                        }
                        specs.append(spec_entry)
                        
                        flat_specs.append({
                            "style_num": style_num,
                            "chassis": chassis,
                            "dimensions": dimensions,
                            "offset": offset,
                            "weight": weight,
                            "image_url": primary_img_url if valid_imgs else "",
                            "local_image": local_img_path or ""
                        })
                        
            wheels_data.append({
                "style_num": style_num,
                "url": url,
                "specs": specs,
                "image_urls": valid_imgs,
                "local_image": local_img_path
            })
            
            # Save incrementally in case of crash
            with open("wheels.json", "w", encoding="utf-8") as f:
                json.dump(wheels_data, f, indent=4)
                
            if flat_specs:
                keys = ["style_num", "chassis", "dimensions", "offset", "weight", "image_url", "local_image"]
                with open("wheels.csv", "w", encoding="utf-8", newline="") as f:
                    dict_writer = csv.DictWriter(f, fieldnames=keys)
                    dict_writer.writeheader()
                    dict_writer.writerows(flat_specs)
                    
        except Exception as e:
            print(f"  [!] Error scraping Style {style_num}: {e}")
        
    print("Final save...")
    with open("wheels.json", "w", encoding="utf-8") as f:
        json.dump(wheels_data, f, indent=4)
        
    if flat_specs:
        keys = ["style_num", "chassis", "dimensions", "offset", "weight", "image_url", "local_image"]
        with open("wheels.csv", "w", encoding="utf-8", newline="") as f:
            dict_writer = csv.DictWriter(f, fieldnames=keys)
            dict_writer.writeheader()
            dict_writer.writerows(flat_specs)
            
    generate_readme(wheels_data)
    print("Scraping completed successfully.")

if __name__ == "__main__":
    main()
