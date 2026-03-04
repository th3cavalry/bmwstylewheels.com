import os
import csv
import json
import time
import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

IMAGES_DIR = "./images"
HEADERS = {"User-Agent": "BMW-Wheels-Archive-Scraper/2.1"}

def get_session():
    session = requests.Session()
    retry = Retry(
        total=5,
        backoff_factor=1.0,
        status_forcelist=[429, 500, 502, 503, 504],
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session

def download_image(session, img_url, style_num):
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
        if resp.status_code == 200:
            with open(filepath, 'wb') as f:
                for chunk in resp.iter_content(chunk_size=8192):
                    f.write(chunk)
            return filepath
    except Exception as e:
        print(f"  [!] Failed to download image {img_url}: {e}")
    return None

def generate_readme(wheels_data):
    # Sort data by style number before generating
    wheels_data = sorted(wheels_data, key=lambda x: x['style_num'])
    print("Generating README.md index...")
    try:
        with open("README.md", "w", encoding="utf-8") as f:
            f.write("# BMW Style Wheels Archive\\n\\n")
            f.write("A reconstructed database of BMW style wheels recovered from the defunct `bmwstylewheels.com` via the Internet Archive.\\n\\n")
            f.write("## Wheels Gallery & Specifications\\n\\n")
            f.write("| Style | Image | Fitments (Chassis) | Dimensions | Offsets | Weights |\\n")
            f.write("|---|---|---|---|---|---|\\n")
            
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
                
                f.write(f"| Style {style_num} | {img_md} | {fitments_str} | {dims_str} | {offsets_str} | {weights_str} |\\n")
    except Exception as e:
        print(f"Failed to generate README.md: {e}")

def main():
    if not os.path.exists("wheels.json"):
        print("wheels.json not found.")
        return

    with open("wheels.json", "r", encoding="utf-8") as f:
        wheels_data = json.load(f)

    flat_specs = []
    if os.path.exists("wheels.csv"):
        with open("wheels.csv", "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            flat_specs = list(reader)

    existing_styles = {w["style_num"] for w in wheels_data}
    if not existing_styles:
        return

    max_style = max(existing_styles)
    missing_styles = [i for i in range(1, max_style + 1) if i not in existing_styles]
    
    print(f"Attempting to blind scrape {len(missing_styles)} missing styles...")
    
    session = get_session()
    new_found = 0

    for style_num in missing_styles:
        # Using the special /web/2/ shortcut which redirects to the latest snapshot
        target_url = f"http://web.archive.org/web/2/http://www.bmwstylewheels.com/bmw/{style_num}"
        print(f"Checking Style {style_num}...")
        
        try:
            time.sleep(1.0)
            # Allow redirects
            resp = session.get(target_url, headers=HEADERS, timeout=15, allow_redirects=True)
            
            # Check if we landed on a valid snapshot for this style, not the home page
            if resp.status_code == 200 and f"/bmw/{style_num}" in resp.url:
                soup = BeautifulSoup(resp.content, "html.parser")
                
                # Check if it's actually a style page (has an h1 or h2 with "style")
                header = soup.find(["h1", "h2"])
                if header and str(style_num) in header.text:
                    print(f"  [+] Found snapshot for Style {style_num}: {resp.url}")
                    
                    img_tags = soup.find_all("img")
                    valid_imgs = []
                    for img in img_tags:
                        src = img.get("src")
                        if not src: continue
                        if "yandex" in src or "watch" in src or "favicon" in src: continue
                        absolute_url = urljoin(resp.url, src)
                        valid_imgs.append(absolute_url)
                    
                    local_img_path = None
                    if valid_imgs:
                        primary_img_url = valid_imgs[0]
                        local_img_path = download_image(session, primary_img_url, style_num)
                    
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
                                
                                specs.append({
                                    "chassis": chassis,
                                    "dimensions": dimensions,
                                    "offset": offset,
                                    "weight": weight
                                })
                                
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
                        "url": resp.url,
                        "specs": specs,
                        "image_urls": valid_imgs,
                        "local_image": local_img_path
                    })
                    new_found += 1
                else:
                    pass # Not a real style page
        except Exception as e:
            print(f"  [!] Error checking Style {style_num}: {e}")

    if new_found > 0:
        print(f"\\nSuccessfully found and scraped {new_found} previously missing styles!")
        
        # Sort before saving
        wheels_data = sorted(wheels_data, key=lambda x: x['style_num'])
        flat_specs = sorted(flat_specs, key=lambda x: int(x['style_num']))

        print("Updating wheels.json...")
        with open("wheels.json", "w", encoding="utf-8") as f:
            json.dump(wheels_data, f, indent=4)
            
        print("Updating wheels.csv...")
        if flat_specs:
            keys = ["style_num", "chassis", "dimensions", "offset", "weight", "image_url", "local_image"]
            with open("wheels.csv", "w", encoding="utf-8", newline="") as f:
                dict_writer = csv.DictWriter(f, fieldnames=keys)
                dict_writer.writeheader()
                dict_writer.writerows(flat_specs)
                
        generate_readme(wheels_data)
    else:
        print("\\nNo missing styles could be recovered. They likely were never archived or never existed.")

if __name__ == "__main__":
    main()
